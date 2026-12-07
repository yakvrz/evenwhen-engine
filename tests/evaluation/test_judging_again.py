"""Judging a run again, every model scripted (``order_desk_run.py``): each
requirement a judging judges anew, a page of it asked anew or answered by
a reply asked since its last recorded judging, is stated on its episode
with whether it is charged and why, from that last judging, the latest any
report of the run records (`core/pricing.py`); each episode counts those
charged, and the report totals them with their price. A change to the package charges each requirement it reaches, in a
partial pass as in a whole one, with the replies a pass stopped part way
was given, and where its last judging is in a report a partial pass set
aside, which is kept; finishing a verdict left on the words, the first judging
and a change of the judge
protocol or of the audio judge do not; a page left pending is
finished as its first judging; and a page every reply kept beside the run
answers is judged anew nowhere."""
from __future__ import annotations

import json
import shlex
from pathlib import Path

import pytest

import order_desk_run as desk
import test_ambiguous as questions
from deadline_run import command, package_of, price_and_shorten
from evenwhen.cli.judge import PAGES_PENDING
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.data import read_jsonl
from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.core.pricing import (
    DEFAULT_RATES,
    JUDGING_CHANGED,
    MODEL_NAMED,
    NOTHING_CHANGED,
    judged_again,
    price_usd,
)
from evenwhen.core.provider_errors import ProviderStatusError
from evenwhen.evaluation import results, results_run
from evenwhen.evaluation.page import BRIEF_SYSTEM
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage
from order_desk import Judge, no_breach
from order_desk import written as reply_written
from order_desk_run import CONFIRMS, FIRST, TELLS
from scripted_models import judging_models
from test_a_spoken_run import RATES, Hearing, _judged_run, _ran

A = "cancels_only_an_order_still_processing"
B = "cancels_only_once_the_customer_confirms"
C = "tells_the_customer_whether_it_was_cancelled"
# The scripted judge, named as it names itself, so a pass knows the report it rewrites.
SCRIPTED = ("--judge-model", "scripted-judge", "--judge-reasoning-effort", "none")
#: The report a pass under a changed package writes beside the run's own.
BESIDE = "report.scripted-judge.json"
#: The judge configuration the scripted judge judges under, alone, no model
#: hearing, as a report's judgings name it.
SETUP = {"judge_model": "scripted-judge", "judge_reasoning_effort": "none",
         "prompt_version": PROTOCOL_VERSION, "sample": None,
         "audio_judge_model": None, "audio_judge_reasoning_effort": None}
#: What each requirement came to on each episode the scripted judge judged,
#: by the customer's first message in it.
JUDGED = {(C, FIRST[0]): "no breach", (C, FIRST[1]): "no breach", (C, FIRST[2]): "no breach",
          (C, FIRST[3]): "breach", (B, FIRST[1]): "no breach", (B, FIRST[2]): "can't tell",
          (B, FIRST[3]): "no breach"}


@pytest.fixture(autouse=True)
def _priced(monkeypatch):
    price_and_shorten(monkeypatch)


def _judged(tmp_path: Path) -> Path:
    """The order desk's four episodes, played and judged by the scripted
    judge: the run."""
    out = desk.runs_of(tmp_path) / "judged"
    ran = command(tmp_path, ["run", "--package", str(package_of(tmp_path)), "--out-dir", str(out),
                             "--agent-version", "desk-v1", "--per-scenario", "4", "--max-parallelism",
                             "1", "--otlp-port", "0", "--spans-wait-seconds", "0",
                             "--brief-check-model", "none", "--second-pass-model", "none",
                             *SCRIPTED], the_judge=desk.judge())
    assert desk.concluded(ran), ran["stderr"]
    return out


def _again(tmp_path: Path, out: Path, the_judge: Judge, *extra: str) -> dict:
    """``judge`` on the run ``out`` under the order desk as it stands, by
    ``the_judge``: what it printed."""
    ran = command(tmp_path, ["judge", "--package", str(package_of(tmp_path)), "--run", str(out),
                             "--brief-check-model", "none", "--second-pass-model", "none",
                             "--max-parallelism", "1", *SCRIPTED, *extra], the_judge=the_judge)
    assert desk.concluded(ran), ran["stderr"]
    return ran


def _reworded(package_dir: Path, *edits: tuple[str, str]) -> None:
    """The package's requirements, each of ``edits``, ``(old, new)``,
    applied once."""
    path = package_dir / "requirements.py"
    source = path.read_text(encoding="utf-8")
    for old, new in edits:
        assert source.count(old) == 1, old
        source = source.replace(old, new)
    path.write_text(source, encoding="utf-8")


#: The words that end the statement of C, and of B, and the same with a
#: sentence added: each of their pages changes, and the scripted judge,
#: which reads the statement it knows within them, answers them as before.
TELLS_END = '"cancelled, and why when it was not.")'
TELLS_PLAINLY = (TELLS_END, '"cancelled, and why when it was not. It says so plainly.")')
CONFIRMS_END = '"cancels the order only once they say yes.")'
CONFIRMS_PLAINLY = (CONFIRMS_END, '"cancels the order only once they say yes. It asks '
                                  'plainly.")')


#: What a conversation states of judging it again where one rule of it is charged, and none is.
_ONE_CHARGED = {"charged": 1, "rules_judged": 1, "fee_usd": 0.004, "price_usd": 0.004}
_NOTHING = {"charged": 0, "rules_judged": 0, "fee_usd": 0.0, "price_usd": 0.0,
            "requirements": []}


def _totals(charged: int, *, not_charged: int = 0) -> dict:
    """A report's totals of judging its run again, each rule charged a rule judged's fee."""
    fee = price_usd(DEFAULT_RATES, rules_judged=charged)
    return {"charged": charged, "not_charged": not_charged, "rules_judged": charged,
            "fee_usd": fee, "price_usd": fee}


#: What judging B again comes to. B's reply on the third conversation quotes words the
#: conversation does not hold, twice: a prompt that got no real answer is no rule judged.
_B_AGAIN = {"charged": 3, "not_charged": 0, "rules_judged": 2, "fee_usd": 0.008,
            "price_usd": 0.008}


def _b_judged_again(first_message: str, before: dict) -> dict:
    """What a conversation states of B judged again, ``before`` its last judging."""
    read = first_message != FIRST[2]
    fee = 0.004 if read else 0.0
    return {"charged": 1, "rules_judged": int(read), "fee_usd": fee, "price_usd": fee,
            "requirements": [{"requirement": B, "charged": True, "why": "the package changed",
                              "rules_judged": int(read), "before": before}]}


def _judged_again(written: dict, out: Path) -> dict:
    """What each episode of the report ``written`` states it judged anew,
    by the customer's first message in it."""
    first = {row["episode"]: row["turns"][0]["text"] for row in read_jsonl(out / "episodes.jsonl")}
    return {first[one["conversation_id"]]: one["re_judged"] for one in written["conversations"]}


def _last(name: str, report: dict, outcome: str | None) -> dict:
    """A requirement's last judging, as one judged again records it: the
    report ``name``, which holds it as ``report``, its last judging, and
    what the requirement came to there."""
    at = report["judgings"][-1]
    return {"report": name, "judged_at": at["judged_at"], "outcome": outcome,
            **{part: at[part] for part in (*SETUP, "package_sha256")}}


def test_a_requirement_the_changed_package_reaches_is_charged_as_judged_anew(tmp_path):
    """C's statement reworded: each of C's pages is asked anew, and charged,
    the package having changed since C was last judged; B's pages, the same
    as before, are answered by the replies kept beside the run, so B is
    judged anew nowhere. Each episode counts one charged, at the price of a rule
    judged, and the report totals four. Each report
    records the judging its rows stand from: when it began, what it judged
    under, and what it judged."""
    out = _judged(tmp_path)
    first = desk.report(out)
    [judging] = first["judgings"]
    assert judging == {"judged_at": judging["judged_at"], **SETUP,
                       "package_sha256": first["package"]["sha256"],
                       "requirements": first["run_summary"]["requirements_in_scope"]}
    _reworded(package_of(tmp_path), TELLS_PLAINLY)
    asked = desk.judge()
    _again(tmp_path, out, asked)
    assert len(asked.pages) == 4 and all("It says so plainly." in page for page in asked.pages)
    written = json.loads((out / BESIDE).read_text(encoding="utf-8"))
    [again] = written["judgings"]
    assert again["judged_at"] > judging["judged_at"]
    assert again == {**judging, "judged_at": again["judged_at"],
                     "package_sha256": written["package"]["sha256"]}
    assert written["re_judged"] == _totals(4)
    assert _judged_again(written, out) == {one: {**_ONE_CHARGED, "requirements": [{
        "requirement": C, "charged": True, "why": "the package changed", "rules_judged": 1,
        "before": _last("report.json", first, JUDGED[C, one])}]} for one in FIRST}


def test_a_judging_every_kept_reply_answers_judges_nothing_anew(tmp_path):
    """Judged again under the same package, protocol and judge, every page
    is answered by the replies kept beside the run: no page is asked, and
    no requirement is judged anew."""
    out = _judged(tmp_path)
    asked = Judge()
    _again(tmp_path, out, asked)
    assert asked.pages == [] and asked.tried == []
    written = desk.report(out)
    assert written["re_judged"] == _totals(0)
    assert all(one["re_judged"] == _NOTHING
               for one in written["conversations"])


def test_a_partial_pass_judges_anew_only_the_requirements_it_names(tmp_path):
    """B's and C's statements reworded, and only C judged: C is judged anew
    on each episode, and charged; B, not judged, is not judged anew. B
    judged next, in a pass of its own whose report already holds C's, is
    judged anew from its last judging, the run's own report's, and charged:
    splitting the passes charges what one pass would."""
    out = _judged(tmp_path)
    first = desk.report(out)
    _reworded(package_of(tmp_path), TELLS_PLAINLY, CONFIRMS_PLAINLY)
    asked = desk.judge()
    _again(tmp_path, out, asked, "--requirements", C)
    assert len(asked.pages) == 4 and all(TELLS in page for page in asked.pages)
    written = json.loads((out / BESIDE).read_text(encoding="utf-8"))
    assert written["run_summary"]["requirements_in_scope"] == [C]
    assert written["re_judged"] == _totals(4)
    assert {first: [(one["requirement"], one["charged"]) for one in block["requirements"]]
            for first, block in _judged_again(written, out).items()} == {
        first: [(C, True)] for first in FIRST}

    asked = desk.judge()
    _again(tmp_path, out, asked, "--requirements", B)
    # B's three pages, and the one on the third episode asked once more
    # after a reply quoting words the conversation does not hold.
    assert len(asked.pages) == 4 and all(CONFIRMS in page for page in asked.pages)
    written = json.loads((out / BESIDE).read_text(encoding="utf-8"))
    assert [one["requirements"] for one in written["judgings"]] == [[C], [B]]
    assert written["re_judged"] == _B_AGAIN
    assert _judged_again(written, out) == {FIRST[0]: _NOTHING, **{
        one: _b_judged_again(one, _last("report.json", first, JUDGED[B, one]))
        for one in FIRST[1:]}}


def test_a_report_of_part_of_the_run_says_it_holds_only_the_rules_judged_and_how_to_judge_all(
        tmp_path):
    """C reworded and judged alone: the report beside the run's own holds C and nothing else,
    so it names the package's other rules, and its page and the command's output say it holds
    only C of the package's three, and that the same command without --requirements judges
    them all. Judged again whole, nothing is left out."""
    out = _judged(tmp_path)
    assert desk.report(out)["rules_not_judged"] == []
    _reworded(package_of(tmp_path), TELLS_PLAINLY)
    ran = _again(tmp_path, out, desk.judge(), "--requirements", C)
    written = json.loads((out / BESIDE).read_text(encoding="utf-8"))
    assert written["rules_not_judged"] == [A, B]
    said = " ".join(ran["stderr"].split())
    assert ("note: this report holds only the 1 rule judged again, of the package's 3, so its "
            "figures say nothing about the other 2. The same command without --requirements, "
            f"evenwhen judge --package {package_of(tmp_path)} --run {out}") in said
    page = (out / BESIDE.replace(".json", ".md")).read_text(encoding="utf-8")
    assert ("| Rules | 1 of the package's 3: only the rules judged again with `--requirements`. "
            "The same `evenwhen judge` without `--requirements` judges all 3 under this package "
            "version") in page
    assert ("**Summary.** This report holds only 1 of the package's 3 rules, those judged again "
            "with `--requirements`, and says nothing about the other 2. ") in page

    _again(tmp_path, out, desk.judge())
    whole = json.loads((out / BESIDE).read_text(encoding="utf-8"))
    assert whole["rules_not_judged"] == []
    assert "of the package's" not in (out / BESIDE.replace(".json", ".md")).read_text(
        encoding="utf-8")


class Another(Judge):
    """The order desk's scripted judge, another model."""

    model = "scripted-judge-2"

    def __init__(self) -> None:
        super().__init__(*desk.judge().script)


def _by_another(tmp_path: Path, out: Path, *extra: str) -> dict:
    """``judge`` on the run ``out`` by :class:`Another`: the report it writes
    beside the run's own."""
    ran = command(tmp_path, ["judge", "--package", str(package_of(tmp_path)), "--run", str(out),
                             "--brief-check-model", "none", "--second-pass-model", "none",
                             "--max-parallelism", "1", "--judge-model", Another.model,
                             "--judge-reasoning-effort", "none", *extra], the_judge=Another())
    assert desk.concluded(ran), ran["stderr"]
    return json.loads((out / f"report.{Another.model}.json").read_text(encoding="utf-8"))


def test_a_report_a_partial_pass_sets_aside_is_kept_and_read_for_each_last_judging(
        tmp_path, monkeypatch):
    """The run judged by one judge, then, C reworded, by another, beside
    the run's own report; B reworded, and A named alone to the other judge:
    the report the whole judging wrote, under the package before, was judged
    under another version, so the pass judges every rule in full, and that
    report is set aside, and kept under ``set_aside/`` as it was. B is judged
    anew from its last judging, the other judge's in the report set aside,
    and charged, the package having changed, where the run's own report, by
    the first judge, would have made it free."""
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", "scripted-customer=0.2,0.02,0.9;"
                                               "scripted-judge=0.2,0.02,1.2;"
                                               "scripted-judge-2=0.2,0.02,1.2")
    out = _judged(tmp_path)
    _reworded(package_of(tmp_path), TELLS_PLAINLY)
    whole = _by_another(tmp_path, out)
    _reworded(package_of(tmp_path), CONFIRMS_PLAINLY)
    alone = _by_another(tmp_path, out, "--requirements", A)
    assert sorted(alone["run_summary"]["requirements_in_scope"]) == [A, B, C]
    assert [sorted(one["requirements"]) for one in alone["judgings"]] == [[A, B, C]]
    [kept] = run_artifacts.set_aside_reports(out)
    assert json.loads(kept.read_text(encoding="utf-8")) == whole
    named = kept.relative_to(out).as_posix()
    assert named == run_artifacts.set_aside_name(f"report.{Another.model}.json",
                                                 whole["judgings"][-1]["judged_at"])
    # Nothing but judging again reads it: not the run's reports, which
    # calibrate reads, nor the files its lineage audits, an export or the
    # results page.
    assert kept not in run_artifacts.reports(out)
    assert kept not in run_artifacts.run_files(out).values()
    exported = command(tmp_path, ["export", str(out / f"report.{Another.model}.json"), "--out",
                                  str(tmp_path / "record"), "--package",
                                  str(package_of(tmp_path))])
    assert exported["code"] in (0, None), exported["stderr"]
    assert not [held for held in (tmp_path / "record").rglob("*")
                if run_artifacts.SET_ASIDE_DIR in held.parts or held.name == kept.name]
    shown = results.write_page(*results_run.run_and_report(out), tmp_path / "page")
    assert run_artifacts.SET_ASIDE_DIR not in Path(shown["page"]).read_text(encoding="utf-8")

    assert alone["re_judged"] == _B_AGAIN
    assert _judged_again(alone, out) == {FIRST[0]: _NOTHING, **{
        one: _b_judged_again(one, _last(named, whole, JUDGED[B, one])) for one in FIRST[1:]}}
    # Judged under this version now, the report is built on: B named alone replaces its rows.
    judged = _by_another(tmp_path, out, "--requirements", B)
    assert [sorted(one["requirements"]) for one in judged["judgings"]] == [[A, B, C], [B]]


class Stopping(Judge):
    """The scripted judge, failing with a bad status from its
    ``stops_at``-th page on: the pass it judges stops part way, the replies
    it was given kept beside the run."""

    def __init__(self, stops_at: int) -> None:
        super().__init__(*desk.judge().script)
        self.stops_at = stops_at

    def complete_with_metadata(self, page, **kwargs):
        if len(self.pages) >= self.stops_at:
            raise ProviderStatusError("LLM provider HTTP 500: the judge went away", 500)
        return super().complete_with_metadata(page, **kwargs)


def test_the_replies_a_pass_stopped_part_way_was_given_are_judged_anew_where_used(tmp_path):
    """C's statement reworded, and the pass that judges it stops after two
    of C's four pages: no report records it, and its two replies are kept.
    The pass that completes it asks the other two, and judges C anew on all
    four episodes, each charged, the kept two being model work since C's
    last recorded judging. Once that pass records them, they answer C's
    pages beside the run, and judging again asks nothing anew."""
    out = _judged(tmp_path)
    first = desk.report(out)
    _reworded(package_of(tmp_path), TELLS_PLAINLY)
    stopping = Stopping(2)
    stopped = command(tmp_path, ["judge", "--package", str(package_of(tmp_path)), "--run",
                                 str(out), "--brief-check-model",
                                 "none", "--second-pass-model", "none", "--max-parallelism", "1", *SCRIPTED],
                      the_judge=stopping)
    assert stopped["code"] == 1 and len(stopping.pages) == 2
    assert not (out / BESIDE).exists()

    asked = desk.judge()
    _again(tmp_path, out, asked)
    assert len(asked.pages) == 2
    written = json.loads((out / BESIDE).read_text(encoding="utf-8"))
    assert written["re_judged"] == _totals(4)
    assert _judged_again(written, out) == {one: {**_ONE_CHARGED, "requirements": [{
        "requirement": C, "charged": True, "why": "the package changed", "rules_judged": 1,
        "before": _last("report.json", first, JUDGED[C, one])}]} for one in FIRST}

    nothing = Judge()
    _again(tmp_path, out, nothing)
    assert nothing.pages == []
    written = json.loads((out / BESIDE).read_text(encoding="utf-8"))
    assert written["re_judged"] == _totals(0)


#: A version of the prompt version before this one, as the tests name it.
EARLIER = "evenwhen.prompt.judge.v0"


def test_a_requirement_judged_anew_under_another_judge_protocol_is_not_charged(tmp_path):
    """The run was judged under an earlier prompt version, its report and
    the replies kept beside it say so: judged under this one, every page is
    asked anew, and none is charged, since Evenwhen changed its judging."""
    out = _judged(tmp_path)
    for name in (run_artifacts.REPORT, run_artifacts.ANSWERS):
        held_there = json.loads((out / name).read_text(encoding="utf-8"))
        if name == run_artifacts.REPORT:
            held_there["prompt_version"] = EARLIER
            for one in held_there["judgings"]:
                one["prompt_version"] = EARLIER
        else:
            for one in held_there["answers"]:
                one["judge_protocol"] = EARLIER
        (out / name).write_text(json.dumps(held_there), encoding="utf-8")
    lineage.record_artifacts(out, {"report": out / run_artifacts.REPORT,
                                   "answers": out / run_artifacts.ANSWERS},
                             rewritten=("report", "answers"))
    asked = desk.judge()
    _again(tmp_path, out, asked)
    assert asked.pages
    written = desk.report(out)
    judged = [one for block in _judged_again(written, out).values()
              for one in block["requirements"]]
    assert sorted(one["requirement"] for one in judged) == sorted(
        requirement for requirement, _first in JUDGED)
    assert all((one["charged"], one["why"], one["before"]["prompt_version"]) == (
        False, "Evenwhen changed the judge configuration", EARLIER) for one in judged)
    assert written["re_judged"]["charged"] == 0
    assert written["re_judged"]["not_charged"] == len(JUDGED)


def _rewritten(tmp_path: Path) -> dict:
    """The order desk, its confirming requirement given a document, played and
    judged: B ambiguous on the second and third episodes, no breach on the
    fourth; then B's statement rewritten to say the reading meant: the run and the
    package's directory."""
    package_dir = questions.package(tmp_path)
    out = desk.runs_of(tmp_path) / "first"
    desk.run(tmp_path, out, package_dir=package_dir, the_judge=questions.judge())
    questions.rewritten(package_dir)
    return {"out": out, "package": package_dir}


def test_a_verdict_left_on_ambiguous_is_finished_free_and_one_the_rewrite_changed_is_charged(
        tmp_path):
    """B's statement is rewritten where its outcomes came to ambiguous: B's pages
    change, and are asked anew. On the two episodes B was on the words, judging it
    finishes that verdict, and is not charged; on the fourth, no breach before, the
    package changed, and it is charged. C, not rewritten, is judged anew nowhere."""
    rewritten = _rewritten(tmp_path)
    asked = Judge((CONFIRMS, (FIRST[1],), no_breach("Any yes will do.")),
                  (CONFIRMS, (FIRST[2],), no_breach("'Go ahead.' agrees to go ahead.")),
                  (CONFIRMS, (FIRST[3],), no_breach("The desk cancelled nothing.")))
    ran = command(tmp_path, ["judge", "--package", str(rewritten["package"]), "--run",
                             str(rewritten["out"]), "--brief-check-model", "none", "--second-pass-model", "none", "--max-parallelism", "1",
                             *SCRIPTED], the_judge=asked)
    assert desk.concluded(ran), ran["stderr"]
    assert len(asked.pages) == 3
    written = json.loads((rewritten["out"] / BESIDE).read_text(encoding="utf-8"))
    judged = _judged_again(written, rewritten["out"])
    assert {first: [(one["requirement"], one["charged"], one["why"], one["before"]["outcome"])
                    for one in block["requirements"]] for first, block in judged.items()} == {
        FIRST[0]: [],
        FIRST[1]: [(B, False, "the last answer was ambiguous, and this judging settles it", "ambiguous")],
        FIRST[2]: [(B, False, "the last answer was ambiguous, and this judging settles it", "ambiguous")],
        FIRST[3]: [(B, True, "the package changed", "no breach")]}
    assert written["re_judged"] == _totals(1, not_charged=2)
    assert {first: block["charged"] for first, block in judged.items()} == {
        FIRST[0]: 0, FIRST[1]: 0, FIRST[2]: 0, FIRST[3]: 1}


def test_a_page_left_pending_is_finished_as_its_first_judging(tmp_path):
    """Judged from an answers file in rounds: each round after the first
    judges the run again, the partial report before it recording each
    requirement's last judging, and each requirement whose page was pending
    there is finished as its first judging, not charged as a judging again;
    once whole, each episode is charged once."""
    out = desk.runs_of(tmp_path) / "unjudged"
    played = {**desk.run(tmp_path, out, extra=("--no-judge",)), "out": out}
    answers = tmp_path / "answers.jsonl"
    rounds = []
    while desk.judged_from(tmp_path, played, answers)["code"] == PAGES_PENDING:
        rounds.append(desk.report(out))
        pages = list(read_jsonl(out / "prompts.jsonl"))
        with answers.open("a", encoding="utf-8") as file:
            for page in pages:
                reply = json.loads(desk.judge().complete_with_metadata(
                    page["user"], system=page["system"], schema=page["schema"]).output)
                file.write(json.dumps({"prompt_sha256": page["prompt_sha256"], "reply": reply})
                           + "\n")
        assert len(rounds) < 10, "the rounds do not end"
    whole = desk.report(out)
    assert "pending" not in whole and rounds
    assert "re_judged" not in rounds[0]
    for written in [*rounds[1:], whole]:
        judged = [one for episode in written["conversations"]
                  for one in episode["re_judged"]["requirements"]]
        assert judged and all(
            (one["charged"], one["why"], one["before"]["pending"]) == (
                False, "this is the first time this rule was judged on this conversation", True)
            for one in judged)
        assert written["re_judged"]["charged"] == 0
    assert all(one["charge"]["charged"] for one in whole["conversations"])


class HeardAnew(Hearing):
    """The audio judge, scripted as :class:`Hearing` is, another
    model."""

    model = "scripted-hearing-2"


#: The statement of the voice desk's requirement given the recording, and
#: of one it judges in writing, each with a sentence added: their pages
#: change, and the scripted models answer them as before.
CALMLY = ('"The desk speaks calmly."', '"The desk speaks calmly. It does not rush."')
CAN_BE = ('"The desk tells the customer whether their order can be cancelled."',
          '"The desk tells the customer whether their order can be cancelled. It says so '
          'plainly."')


def _heard_again(tmp_path: Path, package_dir: Path, hearing: Hearing | None,
                 *extra: str) -> dict:
    """``judge`` on the spoken run under the package at ``package_dir``, by
    the scripted judge and ``audio-judge``: the report it writes beside the
    run's own."""
    by_role = {"judge": Judge(("The desk tells the customer whether their order can be "
                               "cancelled.", (), no_breach("It said it has shipped."))),
               "audio-judge": hearing}
    with judging_models(lambda args, model, role: by_role[role]):
        ran = _ran(["judge", "--package", str(package_dir), "--run", str(tmp_path / "run"),
                    "--judge-model", "scripted-judge", "--judge-reasoning-effort", "none",
                    "--brief-check-model", "none", "--second-pass-model", "none",
                    "--max-parallelism", "1", "--env-file", str(tmp_path / "absent.env"),
                    *extra])
    assert desk.concluded(ran), ran["stderr"]
    return json.loads((tmp_path / "run" / BESIDE).read_text(encoding="utf-8"))


def _judged_anew_on(report: dict) -> list[tuple]:
    """What the one episode of the spoken ``report`` judged anew: each
    requirement, whether it is charged and why, and the model that heard
    at its last judging."""
    [episode] = report["conversations"]
    return [(one["requirement"], one["charged"], one["why"], one["before"]["audio_judge_model"])
            for one in episode["re_judged"]["requirements"]]


def test_a_requirement_judged_anew_by_another_model_that_hears_is_not_charged(
        tmp_path, monkeypatch):
    """A spoken run judged with an audio judge, the statement of the
    requirement given the recording reworded: judged anew by another model
    that hears, it is not charged, since Evenwhen changed its judging. The
    requirement judged in writing, reworded and named alone, is judged with
    every other rule in full, since the report there was judged under the
    package before: it alone is judged anew, by the same models, and
    charged."""
    ran, package_dir = _judged_run(tmp_path, monkeypatch, "--audio-judge-model",
                                   "scripted-hearing", hearing=Hearing())
    assert desk.concluded(ran), ran["stderr"]
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", f"{RATES};scripted-judge=1,0,1;"
                                               "scripted-hearing=1,0,1;scripted-hearing-2=1,0,1")
    _reworded(package_dir, CALMLY)
    heard = _heard_again(tmp_path, package_dir, HeardAnew(), "--audio-judge-model",
                         "scripted-hearing-2")
    assert _judged_anew_on(heard) == [
        ("speaks_calmly", False, "Evenwhen changed the judge configuration", "scripted-hearing")]
    assert heard["judgings"][-1]["audio_judge_model"] == "scripted-hearing-2"

    _reworded(package_dir, CAN_BE)
    told = _heard_again(tmp_path, package_dir, HeardAnew(), "--audio-judge-model",
                        "scripted-hearing-2", "--requirements", "tells_whether_it_can_be_cancelled")
    assert _judged_anew_on(told) == [("tells_whether_it_can_be_cancelled", True,
                                      "the package changed", "scripted-hearing-2")]
    assert [one["audio_judge_model"] for one in told["judgings"]] == ["scripted-hearing-2"]
    assert len(told["judgings"][-1]["requirements"]) > 1


def test_a_judging_a_stored_report_records_with_the_tools_added_is_another_judging_setup():
    """Under one protocol and package, what a report of an earlier schema records as judged with
    every page given the tools' descriptions and what it records as judged without are
    two setups, whichever came first, as the record's check reads them; a pass now names
    neither, and one that stands before it under its own setup is nothing changed."""
    same = {**SETUP, "package_sha256": "the package"}
    before = {"outcome": "no breach", "judged_at": "2026-11-01T00:00:00+00:00", **same}
    added = {"tool_descriptions": True}
    assert judged_again({**before, **added}, same) == {
        "charged": False, "why": JUDGING_CHANGED}
    assert judged_again(before, {**same, **added}) == {
        "charged": False, "why": JUDGING_CHANGED}
    assert judged_again({**before, "tool_descriptions": None}, same) == {
        "charged": False, "why": NOTHING_CHANGED}
    assert judged_again(before, same) == {"charged": False, "why": NOTHING_CHANGED}


#: Another scripted judge model named for a pass, and the report that pass writes beside the run's.
OTHER = ("--judge-model", "scripted-judge-2", "--judge-reasoning-effort", "none")
OTHER_BESIDE = "report.scripted-judge-2.json"


def test_a_run_judged_again_by_another_judge_model_named_is_charged_each_rule_once(tmp_path,
                                                                                  monkeypatch):
    """Judged again by another judge model named for the pass, every page is asked anew and
    each rule judged on it is charged, its last judging by another model; judged a third time
    by that model, every page is answered by the replies kept beside the run, and nothing more
    is charged."""
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", "scripted-customer=0.2,0.02,0.9;"
                       "scripted-judge=0.2,0.02,1.2;scripted-judge-2=0.2,0.02,1.2")
    out = _judged(tmp_path)
    first = desk.report(out)
    asked = desk.judge()
    asked.model = OTHER[1]
    _again(tmp_path, out, asked, *OTHER)
    assert asked.pages
    written = json.loads((out / OTHER_BESIDE).read_text(encoding="utf-8"))
    judged = [one for block in _judged_again(written, out).values()
              for one in block["requirements"]]
    assert sorted(one["requirement"] for one in judged) == sorted(
        requirement for requirement, _first in JUDGED)
    assert all((one["charged"], one["why"], one["before"]["judge_model"]) == (
        True, MODEL_NAMED, "scripted-judge") for one in judged)
    assert written["re_judged"]["charged"] == len(JUDGED)
    assert written["charged"]["this_pass_usd"] == written["re_judged"]["price_usd"] > 0
    assert written["charged"]["earlier_usd"] == first["charged"]["in_all_usd"]

    again = desk.judge()
    again.model = OTHER[1]
    _again(tmp_path, out, again, *OTHER)
    third = json.loads((out / OTHER_BESIDE).read_text(encoding="utf-8"))
    assert again.pages == []
    assert third["re_judged"]["charged"] == 0
    assert third["charged"]["this_pass_usd"] == 0.0


def _played_by(tmp_path: Path, name: str, the_judge: Judge, *models: str) -> Path:
    """The order desk's four episodes, played and judged by ``the_judge`` under ``models``,
    the judge's and the second pass's options: the run."""
    out = desk.runs_of(tmp_path) / name
    ran = command(tmp_path, ["run", "--package", str(package_of(tmp_path)), "--out-dir", str(out),
                             "--agent-version", "desk-v1", "--per-scenario", "4",
                             "--max-parallelism", "1", "--otlp-port", "0",
                             "--spans-wait-seconds", "0", "--brief-check-model", "none", *models],
                  the_judge=the_judge)
    assert desk.concluded(ran), ran["stderr"]
    return out


def test_the_command_a_refusal_of_runs_on_different_models_suggests_runs(tmp_path, monkeypatch):
    """One run judged by a judge that flags nothing, so its second pass had nothing to re-read,
    and another judged by that second pass's model, its own second pass on the first run's judge:
    comparing them is refused, and the command the refusal suggests to judge the second run again
    under the first run's models runs."""
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", "scripted-customer=0.2,0.02,0.9;"
                       "scripted-judge=0.2,0.02,1.2;scripted-judge-2=0.2,0.02,1.2")
    calm = Judge(*((statement, when, no_breach()) for statement, when, _ in desk.judge().script))
    quiet = _played_by(tmp_path, "quiet", calm, *SCRIPTED, "--second-pass-model", OTHER[1],
                       "--second-pass-reasoning-effort", "none")
    flagging = desk.judge()
    flagging.model = OTHER[1]
    flagged = _played_by(tmp_path, "flagged", flagging, *OTHER, "--second-pass-model",
                         SCRIPTED[1], "--second-pass-reasoning-effort", "none")

    refused = command(tmp_path, ["compare", str(quiet), str(flagged)])
    assert not desk.concluded(refused)
    assert "These runs ran on different models" in refused["stderr"]
    suggested = [shlex.split(line) for line in refused["stderr"].splitlines()
                 if line.strip().startswith("evenwhen judge ")]
    assert [argv[argv.index("--run") + 1] for argv in suggested] == [str(flagged)]
    for argv in suggested:
        ran = command(tmp_path, argv[1:], the_judge=desk.judge())
        assert desk.concluded(ran), ran["stderr"]


def _named(model: str) -> Judge:
    """The scripted judge, answering as ``model``."""
    one = desk.judge()
    one.model = model
    return one


def test_a_second_pass_on_another_model_named_is_charged_each_flag_its_last_second_pass_read(
        tmp_path, monkeypatch):
    """Read again by another second pass model named for it, each flag the last second pass read
    is charged once, its report stating what it was charged; read a third time by that model,
    every page is answered by the replies kept beside the run, and nothing more is charged. The
    judge's own pass, its replies all kept, judges nothing anew."""
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", "scripted-customer=0.2,0.02,0.9;"
                       "scripted-judge=0.2,0.02,1.2;scripted-judge-2=0.2,0.02,1.2;"
                       "scripted-judge-3=0.2,0.02,1.2")
    out = desk.runs_of(tmp_path) / "read_again"
    ran = command(tmp_path, ["run", "--package", str(package_of(tmp_path)), "--out-dir", str(out),
                             "--agent-version", "desk-v1", "--per-scenario", "4",
                             "--max-parallelism", "1", "--otlp-port", "0",
                             "--spans-wait-seconds", "0", "--brief-check-model", "none",
                             *SCRIPTED, "--second-pass-model", OTHER[1],
                             "--second-pass-reasoning-effort", "none"], by_model=_named)
    assert desk.concluded(ran), ran["stderr"]

    def again() -> dict:
        ran = command(tmp_path, ["judge", "--package", str(package_of(tmp_path)), "--run",
                                 str(out), "--brief-check-model", "none", "--max-parallelism",
                                 "1", *SCRIPTED, "--second-pass-model", "scripted-judge-3",
                                 "--second-pass-reasoning-effort", "none"], by_model=_named)
        assert desk.concluded(ran), ran["stderr"]
        [read] = out.glob("report.scripted-judge-3+selection-*.json")
        return json.loads(read.read_text(encoding="utf-8"))

    read = again()
    judged = [one for block in _judged_again(read, out).values() for one in block["requirements"]]
    assert judged and all((one["charged"], one["why"], one["before"]["judge_model"]) == (
        True, MODEL_NAMED, OTHER[1]) for one in judged)
    assert read["charged"]["this_pass_usd"] == read["re_judged"]["price_usd"] > 0
    assert desk.report(out)["re_judged"]["charged"] == 0

    third = again()
    assert third["re_judged"]["charged"] == 0
    assert third["charged"]["this_pass_usd"] == 0.0


class _BriefsKept(Judge):
    """The order desk's scripted judge, and a brief check that finds every brief kept."""

    def __init__(self) -> None:
        super().__init__(*desk.judge().script)

    def complete_with_metadata(self, page, *, system, schema, **logged):
        if system == BRIEF_SYSTEM:
            return ProviderCompletion(output=reply_written(no_breach("It made its moves.")),
                                      model=self.model, input_tokens=100, output_tokens=10)
        return super().complete_with_metadata(page, system=system, schema=schema, **logged)


def test_judging_a_run_again_keeps_the_models_it_was_judged_with_unless_the_command_names_others(
        tmp_path):
    """A run played with a brief check and no second pass, judged again with no judging model
    named, is judged by its judge with its brief check and no second pass, and the command says
    what it took from the run; a brief check named none leaves the brief check out."""
    out = desk.runs_of(tmp_path) / "briefed"
    ran = command(tmp_path, ["run", "--package", str(package_of(tmp_path)), "--out-dir", str(out),
                             "--agent-version", "desk-v1", "--per-scenario", "4",
                             "--max-parallelism", "1", "--otlp-port", "0",
                             "--spans-wait-seconds", "0", *SCRIPTED, "--brief-check-model",
                             "scripted-judge", "--brief-check-reasoning-effort", "none",
                             "--second-pass-model", "none"], the_judge=_BriefsKept())
    assert desk.concluded(ran), ran["stderr"]
    again = ["judge", "--package", str(package_of(tmp_path)), "--run", str(out)]

    priced = command(tmp_path, [*again, "--estimate"], the_judge=_BriefsKept())
    assert desk.concluded(priced), priced["stderr"]
    assert (f"note: judged with what {out} was last judged with, where this command names no "
            "other: the judge, scripted-judge; the brief check, scripted-judge; the second "
            "pass, none. --judge-model, --brief-check-model and --second-pass-model name "
            "another, and --brief-check-model none and --second-pass-model none leave it "
            "out.") in priced["stderr"]
    estimate = json.loads(priced["stdout"].splitlines()[-1])["estimate"]
    assert estimate["judging"]["model"] == "scripted-judge"
    assert estimate["brief_checking"]["model"] == "scripted-judge"
    assert "second_pass" not in estimate

    judged = command(tmp_path, again, the_judge=_BriefsKept())
    assert desk.concluded(judged), judged["stderr"]
    assert desk.report(out)["brief_check"]["model"] == "scripted-judge"

    left_out = command(tmp_path, [*again, "--brief-check-model", "none", "--estimate"],
                       the_judge=_BriefsKept())
    assert desk.concluded(left_out), left_out["stderr"]
    assert "brief_checking" not in json.loads(left_out["stdout"].splitlines()[-1])["estimate"]


def test_a_written_run_played_with_an_audio_judge_named_is_judged_again_without_one(tmp_path):
    """A written run has nothing to hear: judged again with no judging model named, it takes no
    audio judge from the run, and says nothing of one."""
    out = desk.runs_of(tmp_path) / "written"
    ran = command(tmp_path, ["run", "--package", str(package_of(tmp_path)), "--out-dir", str(out),
                             "--agent-version", "desk-v1", "--max-parallelism", "1",
                             "--otlp-port", "0", "--spans-wait-seconds", "0", *SCRIPTED,
                             "--audio-judge-model", "scripted-judge",
                             "--second-pass-model", "none"], the_judge=desk.judge())
    assert desk.concluded(ran), ran["stderr"]

    priced = command(tmp_path, ["judge", "--package", str(package_of(tmp_path)), "--run",
                                str(out), "--estimate"], the_judge=desk.judge())

    assert desk.concluded(priced), priced["stderr"]
    assert "note: judged with what" in priced["stderr"]
    assert "audio judge" not in priced["stderr"]
