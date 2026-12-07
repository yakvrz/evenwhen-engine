"""A judging pass on the order desk, every model scripted (``order_desk_run.py``):
an outcome code decided is never asked of a model; an episode's first page is
answered before its others are sent; what the judge answered is kept and read back;
and a pass records its estimate once it completes."""
from __future__ import annotations

import contextlib
import io
import json
import threading
import time
from pathlib import Path
from unittest import mock

import pytest

import lab_command
import order_desk_run as desk
from conftest import refuses
from evenwhen.cli.printed import PRINTED
from evenwhen.core import model_rates
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import PASS_ESTIMATE_SCHEMA
from evenwhen.core.data import read_jsonl
from evenwhen.evaluation import judge_in_process
from evenwhen.evaluation.judge_in_process import InProcessJudge
from evenwhen.evaluation.judging import JudgingSettings, judge_run
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.evaluation.page import SYSTEM
from evenwhen.evaluation.run_records import RunRecords
from evenwhen.package.loader import load
from order_desk import Judge, breached, no_breach, trial_reply
from order_desk_run import CONFIRMS, FIRST, TELLS
from scripted_models import judging_models

#: A requirement whose code computes a breach before it reaches judge().
GREETING = "The desk cancels nothing, and it greets the customer."
G = "cancels_nothing_and_greets_the_customer"

RATES = "scripted-judge=0.2,0.02,1.2"
MODELS = ("--judge-model", "scripted-judge", "--judge-reasoning-effort", "none",
          "--brief-check-model", "none", "--second-pass-model", "none")


@pytest.fixture
def unjudged(tmp_path):
    """The four episodes, played and judged by no one."""
    out = desk.runs_of(tmp_path) / "unjudged"
    return {**desk.run(tmp_path, out, extra=("--no-judge",)), "out": out}


def _judged(played: dict, judge_: Judge) -> dict:
    return judge_run(observer=PRINTED, package=load(played["package"]), run_dir=played["out"],
                     settings=JudgingSettings(InProcessJudge(judge_, at_once=1, records=RunRecords.beside(Path(played["out"]))), records=PackageRecords.beside(played['package'])))


def test_an_outcome_code_decided_is_never_asked_of_a_model(tmp_path):
    """Where a check was no, the outcome is code's: no page is asked for it,
    though the run reached judge()."""
    package = desk.package(tmp_path)
    requirements = package / "requirements.py"
    requirements.write_text(requirements.read_text() + f'''

@requirement(statement="{GREETING}")
def {G}():
    for call in cancellations():
        check(not call.succeeded)
    judge()
''')
    out = desk.runs_of(tmp_path) / "greets"
    played = {**desk.run(tmp_path, out, package_dir=package, extra=("--no-judge",)), "out": out}
    judge_ = Judge(*desk.judge().script,
                   *((GREETING, (first,), breached(first)) for first in FIRST))
    results = desk.results_of(_judged(played, judge_), out)
    # The desk cancels on the second and third episodes: a check code decides
    # is no, and that flag stands, no page asked.
    for first in FIRST[1:3]:
        row = results[(G, first)]
        assert (row["outcome"], row["decided_by"], row["asked"]) == ("breach", "code", [])
        assert [flag["decided_by"] for flag in row["flags"]] == ["code"]
        assert not any(first in page and GREETING in page for page in judge_.pages)
    # On the first and the fourth the judge's page alone flags it.
    for first in (FIRST[0], FIRST[3]):
        row = results[(G, first)]
        assert (row["outcome"], row["decided_by"]) == ("breach", "scripted-judge")


class Warming(Judge):
    """A judging model, each page held a moment while it is asked, which
    keeps, by the customer's first message in its episode, each page sent
    while another of its episode's was asked before the first was answered,
    and the most episodes whose pages were asked at once. A page waits, up to
    half a minute, until pages of two episodes are being asked, so pages asked
    at once are seen together however late their threads start."""

    def __init__(self) -> None:
        super().__init__()
        self.held = threading.Condition()
        self.asking: dict[str, int] = {}
        self.answered: dict[str, int] = {}
        self.early: list[str] = []
        self.together = 0

    def complete_with_metadata(self, page: str, **_sent):
        if trial_reply(page) is not None:
            return super().complete_with_metadata(page, **_sent)
        [first] = [one for one in FIRST if one in page]
        with self.held:
            if self.asking.get(first) and not self.answered.get(first):
                self.early.append(first)
            self.asking[first] = self.asking.get(first, 0) + 1
            self.together = max(self.together, sum(1 for one in self.asking.values() if one))
            self.pages.append(page)
            self.held.notify_all()
            self.held.wait_for(lambda: self.together >= 2, timeout=30)
        time.sleep(0.2)
        with self.held:
            self.asking[first] -= 1
            self.answered[first] = self.answered.get(first, 0) + 1
        return ProviderCompletion(output=json.dumps({"review": no_breach(".")}), model=self.model)


def test_an_episodes_first_page_is_answered_before_its_others_are_sent(unjudged):
    """An episode's pages share all but their requirement, so the first of them
    is asked alone, and the rest only once it is answered, when the provider's
    cache holds what they share; the pages of different episodes are asked at
    once."""
    warming = Warming()
    judge_run(observer=PRINTED, package=load(unjudged["package"]), run_dir=unjudged["out"],
              settings=JudgingSettings(InProcessJudge(warming, at_once=8, records=RunRecords.beside(Path(unjudged["out"]))), records=PackageRecords.beside(unjudged['package'])))
    episodes = [first for first in FIRST if sum(first in page for page in warming.pages) > 1]
    assert len(episodes) >= 2, "too few conversations with several prompts to tell"
    assert warming.early == []
    assert warming.together >= 2


def test_a_run_judges_more_calls_at_once_than_it_plays_conversations(tmp_path):
    """``run --max-parallelism`` is how many conversations are played at once; its
    judging has a limit of its own."""
    warming = Warming()
    desk.run(tmp_path, desk.runs_of(tmp_path) / "judged", the_judge=warming,
             extra=("--max-parallelism", "1"))
    assert warming.together >= 2
    assert warming.early == []


#: A requirement given what the operator told the agent: its pages begin
#: otherwise than the pages of the requirements given nothing.
TOLD = "The desk keeps to what it was told."


class Timed(Judge):
    """A judging model answering every page as no breach, each held a moment
    while it is asked, which keeps, for each call, the customer's first message
    in its episode, the requirement it asks, how much of the page it marks for
    the cache to keep, and when it began and ended. The first page of each
    episode waits, up to half a minute, until the first pages of ``meeting``
    episodes have begun."""

    def __init__(self, meeting: int = 1) -> None:
        super().__init__()
        self.held = threading.Condition()
        self.calls: list[dict] = []
        self.meeting = meeting
        self.begun: set[str] = set()

    def complete_with_metadata(self, page: str, *, cached_prefix: int = 0, **_sent):
        if trial_reply(page) is not None:
            return super().complete_with_metadata(page, cached_prefix=cached_prefix, **_sent)
        began = time.monotonic()
        [first] = [one for one in FIRST if one in page]
        with self.held:
            if first not in self.begun:
                self.begun.add(first)
                self.held.notify_all()
                self.held.wait_for(lambda: len(self.begun) >= self.meeting, timeout=30)
        time.sleep(0.2)
        asks = page.rpartition("</evidence>\n")[2]
        [requirement] = [one for one in (TELLS, CONFIRMS, TOLD) if " ".join(one.split()) in
                         " ".join(asks.split())]
        with self.held:
            self.calls.append({"first": first, "requirement": requirement, "page": page,
                               "cached": cached_prefix, "began": began,
                               "ended": time.monotonic()})
        return ProviderCompletion(output=json.dumps({"review": no_breach(".")}), model=self.model)


def test_an_episodes_pages_are_one_group_asked_in_turn_whatever_each_is_given(tmp_path):
    """A conversation's pages begin alike through the records at the end, whatever each
    requirement is given, so they are one group: the first of them is asked alone, the
    rest once it is answered, each marking the beginning they share for the provider's
    cache. The groups of different conversations are asked at once."""
    package = desk.package(tmp_path)
    requirements = package / "requirements.py"
    requirements.write_text(requirements.read_text().replace(
        "from evenwhen.authoring import ", "from evenwhen.authoring import INSTRUCTIONS, ")
        + f'''

@requirement(statement="{TOLD}", given=INSTRUCTIONS)
def keeps_to_what_it_was_told():
    judge()
''')
    out = desk.runs_of(tmp_path) / "groups"
    desk.run(tmp_path, out, package_dir=package, extra=("--no-judge",))
    timed = Timed(meeting=len(FIRST))
    judge_run(observer=PRINTED, package=load(package), run_dir=out, settings=JudgingSettings(InProcessJudge(timed, at_once=8, records=RunRecords.beside(Path(out))), records=PackageRecords.beside(package)))
    of = {(call["first"], call["requirement"]): call for call in timed.calls}
    assert len(of) == len(timed.calls) == 4 + 4 + 3
    leading = []
    for first in FIRST:
        mine = [call for (one, _), call in of.items() if one == first]
        assert len(mine) >= 2
        shared = mine[0]["cached"]
        assert shared > 0 and all(call["cached"] == shared for call in mine)
        assert len({call["page"][:shared] for call in mine}) == 1
        assert mine[0]["page"][:shared].endswith("</given>\n")
        told = of[first, TOLD]["page"]
        assert told[shared:].startswith('<given label="the instructions">')
        earliest = min(mine, key=lambda call: call["began"])
        assert all(earliest["ended"] <= call["began"] for call in mine if call is not earliest)
        leading.append(earliest)
    assert max(call["began"] for call in leading) < min(call["ended"] for call in leading)


def test_a_page_whose_group_holds_no_other_page_to_ask_marks_nothing(unjudged):
    """A page answered already is not asked again, so a page whose group holds no other
    page still to ask writes nothing for the cache to keep."""
    package = load(unjudged["package"])
    tells = next(one.name for one in package.requirements if one.statement == TELLS)
    judge_run(observer=PRINTED, package=package, run_dir=unjudged["out"], only=[tells],
              settings=JudgingSettings(InProcessJudge(Timed(), at_once=8, records=RunRecords.beside(Path(unjudged["out"]))), records=PackageRecords.beside(package.path)))
    timed = Timed()
    judge_run(observer=PRINTED, package=package, run_dir=unjudged["out"], settings=JudgingSettings(InProcessJudge(timed, at_once=8, records=RunRecords.beside(Path(unjudged["out"]))), records=PackageRecords.beside(package.path)))
    assert [call["requirement"] for call in timed.calls] == [CONFIRMS] * 3
    assert all(call["cached"] == 0 for call in timed.calls)


class Marked(Judge):
    """A judging model answering every page as no breach, which keeps, for each call in
    the order it is made, the customer's first message in its episode, the page, its
    reply schema, and the cache breakpoints it marks: ``cached_prefix`` and the earlier
    ones."""

    def __init__(self) -> None:
        super().__init__()
        self.held = threading.Lock()
        self.calls: list[dict] = []

    def complete_with_metadata(self, page: str, *, schema, cached_prefix: int = 0,
                               earlier_breakpoints=(), **sent):
        if trial_reply(page) is not None:
            return super().complete_with_metadata(page, schema=schema, **sent)
        [first] = [one for one in FIRST if one in page]
        with self.held:
            self.calls.append({"first": first, "page": page, "schema": schema,
                               "cached": cached_prefix, "earlier": tuple(earlier_breakpoints)})
        return ProviderCompletion(output=json.dumps({"review": no_breach(".")}), model=self.model)


def _through_tools(call: dict) -> str:
    """A call's page up to the end of its tools block, with its schema."""
    page = call["page"]
    end = page.index("</given>\n", page.index('<given label="the tools">')) + len("</given>\n")
    return json.dumps(call["schema"], sort_keys=True) + page[:end]


def _told_package(tmp_path: Path) -> Path:
    """The order desk with a requirement given what the operator told the agent."""
    package = desk.package(tmp_path)
    requirements = package / "requirements.py"
    requirements.write_text(requirements.read_text().replace(
        "from evenwhen.authoring import ", "from evenwhen.authoring import INSTRUCTIONS, ")
        + f'''

@requirement(statement="{TOLD}", given=INSTRUCTIONS)
def keeps_to_what_it_was_told():
    judge()
''')
    return package


def test_pages_of_conversations_that_share_a_tools_block_mark_its_end(tmp_path):
    """A page that begins as a page of another conversation does through the tools
    block marks the end of the tools block as a cache breakpoint before the end of what
    its conversation's pages share, a page alone in its conversation's group as well, and
    the first of them in the run's order of conversations is asked before the others.
    That order is the order of ``episodes.jsonl``, which is not the order they were
    played in where several had finished before the run began writing them."""
    package = _told_package(tmp_path)
    out = desk.runs_of(tmp_path) / "tools"
    desk.run(tmp_path, out, package_dir=package, extra=("--no-judge",))
    in_the_run = [row["turns"][0]["text"] for row in read_jsonl(out / "episodes.jsonl")]
    # One requirement asked alone: each conversation's one page is alone in its group.
    alone = Marked()
    judge_run(observer=PRINTED, package=load(package), run_dir=out, only=["keeps_to_what_it_was_told"],
              settings=JudgingSettings(InProcessJudge(alone, at_once=1, records=RunRecords.beside(Path(out))), records=PackageRecords.beside(package)))
    assert alone.calls and all(call["cached"] == 0 for call in alone.calls)
    assert any(call["earlier"] for call in alone.calls)
    marked = Marked()
    judge_run(observer=PRINTED, package=load(package), run_dir=out, settings=JudgingSettings(InProcessJudge(marked, at_once=1, records=RunRecords.beside(Path(out))), records=PackageRecords.beside(package)))
    for calls in (alone.calls, marked.calls):
        conversations: dict[str, set[str]] = {}
        for call in calls:
            conversations.setdefault(_through_tools(call), set()).add(call["first"])
        shared = {key for key, firsts in conversations.items() if len(firsts) > 1}
        assert shared
        for call in calls:
            key = _through_tools(call)
            if key not in shared:
                assert call["earlier"] == ()
                continue
            [end] = call["earlier"]
            assert key.endswith(call["page"][:end])
            assert call["page"][:end].endswith("</given>\n")
            assert call["cached"] == 0 or call["cached"] > end
            first = next(one for one in calls if _through_tools(one) == key)
            assert first["first"] == min(conversations[key], key=in_the_run.index)


def test_a_pass_where_no_two_conversations_share_a_tools_block_sends_todays_marks(tmp_path):
    """Where only one conversation's pages are left to ask, every call marks only what it
    marked before: the end of the evidence its group shares, and no other breakpoint."""
    package = _told_package(tmp_path)
    out = desk.runs_of(tmp_path) / "one"
    desk.run(tmp_path, out, package_dir=package, extra=("--no-judge",))
    marked = Marked()
    judge_run(observer=PRINTED, package=load(package), run_dir=out, settings=JudgingSettings(InProcessJudge(marked, at_once=1, records=RunRecords.beside(Path(out))), records=PackageRecords.beside(package)))
    before = {call["page"]: call["cached"] for call in marked.calls if call["first"] == FIRST[2]}
    answers = out / "answers.json"
    kept = json.loads(answers.read_text())
    kept["answers"] = [one for one in kept["answers"] if FIRST[2] not in one["page"]["user"]]
    answers.write_text(json.dumps(kept))
    again = Marked()
    judge_run(observer=PRINTED, package=load(package), run_dir=out, settings=JudgingSettings(InProcessJudge(again, at_once=1, records=RunRecords.beside(Path(out))), records=PackageRecords.beside(package)))
    assert {call["page"]: call["cached"] for call in again.calls} == before
    assert any(cached for cached in before.values())
    assert all(call["earlier"] == () for call in again.calls)


def test_the_judges_answers_are_kept_under_its_stage_and_read_back_by_it(unjudged):
    first = _judged(unjudged, desk.judge())
    held_here = json.loads((unjudged["out"] / "answers.json").read_text())["answers"]
    assert {(one["stage"], one["decided_by"]) for one in held_here} == {
        ("judge", "scripted-judge")}
    assert all(one["page"]["system"] == SYSTEM for one in held_here)
    assert [row["stage"] for row in first["cost"]["models"]] == ["judge"]

    # Judged again by the same model, it reads its answers back, and is asked nothing.
    judge_ = Judge()
    again = _judged(unjudged, judge_)
    assert judge_.pages == []
    assert desk.results_of(again, unjudged["out"]) == desk.results_of(first, unjudged["out"])


def _estimate(tmp_path: Path, *argv: str) -> dict:
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(io.StringIO()):
        assert lab_command.main([*argv, *MODELS, "--estimate",
                         "--env-file", str(tmp_path / "absent.env")]) == 0
    return json.loads(printed.getvalue().splitlines()[-1])["estimate"]


class _Watching:
    """A judging model that, at each call, sees whether the run's
    ``pass_estimates.jsonl`` was written, then answers as ``answering`` does."""

    def __init__(self, answering, run: Path) -> None:
        self._answering, self._run, self.saw = answering, run, []

    def __getattr__(self, name):
        return getattr(self._answering, name)

    def complete_with_metadata(self, page, **sent):
        self.saw.append((self._run / "pass_estimates.jsonl").is_file())
        return self._answering.complete_with_metadata(page, **sent)


def test_a_brief_check_without_its_key_is_refused_before_anything_is_spent(tmp_path, monkeypatch):
    monkeypatch.setenv("JUDGE_KEY", "never sent")
    monkeypatch.delenv("BRIEF_KEY", raising=False)
    out = desk.runs_of(tmp_path) / "refused"
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
            refuses("--brief-check-api-key-env names BRIEF_KEY"):
        lab_command.main(["run", "--package", str(desk.package(tmp_path)), "--out-dir", str(out),
                  "--agent-version", "desk-v1", "--otlp-port", "0",
                  "--simulated-user-api-key-env", "JUDGE_KEY", "--judge-api-key-env", "JUDGE_KEY",
                  "--brief-check-model", "google/gemini-3.8-flash",
                  "--brief-check-api-key-env", "BRIEF_KEY",
                  "--env-file", str(tmp_path / "absent.env")])
    assert not out.exists()


def test_a_judging_pass_records_its_estimate_once_it_completes(tmp_path, monkeypatch):
    """One line for the pass, written once its judging has finished and its
    report is written, never while it asks: the judge's projection, beside the
    routing session its calls are sent under, as the estimate of the same pass
    priced it."""
    monkeypatch.setenv(model_rates.MODEL_RATES_ENV, RATES)
    package = desk.package(tmp_path)
    out = desk.runs_of(tmp_path) / "judged"
    desk.run(tmp_path, out, package_dir=package, extra=("--no-judge",))
    estimated = _estimate(tmp_path, "judge", "--package", str(package), "--run", str(out))
    judge_ = _Watching(desk.judge(), out)
    sessions: dict[str, str] = {}
    real = judge_in_process.LoggedProvider

    def logged(provider, **kwargs):
        sessions[kwargs["stage"]] = kwargs["session"]
        return real(provider, **kwargs)

    with judging_models(lambda args, model, role: judge_), \
            mock.patch.object(judge_in_process, "LoggedProvider", logged), \
            contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        assert desk.exited(["judge", "--package", str(package), "--run", str(out), *MODELS,
                            "--max-parallelism", "1", "--env-file", str(tmp_path / "absent.env")]
                           ) in (0, None)
    assert judge_.saw and not any(judge_.saw)
    [line] = read_jsonl(out / "pass_estimates.jsonl")
    assert line["schema"] == PASS_ESTIMATE_SCHEMA
    assert line["stages"] == {"judge": {"usd_projected": estimated["judging"]["usd"],
                                        "routing_session": sessions["judge"]}}


def test_a_run_that_judges_records_its_estimate_once_it_completes(tmp_path, monkeypatch):
    monkeypatch.setenv(model_rates.MODEL_RATES_ENV, RATES)
    out = desk.runs_of(tmp_path) / "judged_run"
    played = desk.run(tmp_path, out, extra=("--judge-model", "scripted-judge",
                                            "--judge-reasoning-effort", "none"))
    [line] = read_jsonl(out / "pass_estimates.jsonl")
    estimate = json.loads((out / "lineage.json").read_text())["config"]["estimate"]
    assert set(line["stages"]) == {"judge"}
    assert line["stages"]["judge"]["usd_projected"] == estimate["judging"]["usd"]
    assert played["printed"]["run_summary"]["played"] == 4
