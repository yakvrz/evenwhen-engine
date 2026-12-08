"""A second pass from one command, on the order desk with every model scripted: `run` and `judge`
re-read every flag a model decided on the judge's own prompt, by `openai/gpt-6.1-terra` at `high`
unless the profile's `[second_pass]` says otherwise, and the run's directory then holds it, so
`show` and `compare` count confirmed flags. Its estimate counts in the run's; stopped part way it
warns, marks what it did not read as not re-read, and never fails the command."""
from __future__ import annotations

import contextlib
import io
import json
import threading
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

import order_desk_run as desk
from conftest import write_file
from deadline_run import price_and_shorten, resume, stopped_by_its_deadline
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.data import read_jsonl
from evenwhen.core.refusal import Refusal
from evenwhen.episodes.model_simulated_user import ModelSimulatedUser
from evenwhen.evaluation import trial
from evenwhen.evaluation.judging_stopped import DeadlinePassed
from evenwhen.jobs import in_process
from evenwhen.jobs import second_pass as second_pass_job
from evenwhen.runs import verification
from order_desk import Judge, breached, no_breach, omitted, trial_reply, written
from order_desk_run import CONFIRMS, FIRST, TELLS, Customer
from scripted_models import judging_models

STRONGER = "stronger-model"
ANNOTATOR = f"{STRONGER} at high"
#: The profile's sections that name the second pass, or none.
SECOND_PASS = {"second_pass": {"model": STRONGER}}
NONE = {"second_pass": {"model": "none"}}
#: The profile's section that has the judge reason at none.
UNREASONED = {"judge": {"reasoning_effort": "none"}}
#: The judge by the name its answers are kept under, so a later estimate finds them; it reasons
#: at none (:data:`UNREASONED`).
NAMED_JUDGE = ("--judge-model", "scripted-judge")
C = "tells_the_customer_whether_it_was_cancelled"
#: The conversations by what the second pass comes to on rule C's flag on each.
REJECTED_ALONE, REJECTED_BESIDE_CODE, ALSO_REJECTED, CONFIRMED = FIRST


def _with(*sections: dict) -> dict:
    """The profile's sections of each of ``sections``, a later one's keys over an earlier's."""
    held: dict = {}
    for one in sections:
        for name, keys in one.items():
            held.setdefault(name, {}).update(keys)
    return held


def _profile(argv: list[Any], sections: dict | None) -> Path:
    """A profile beside the runs root of the run ``argv`` names: no env file, no brief check and
    no wait for spans, with ``sections`` laid over it, the second pass left to its default unless
    they name one."""
    run = Path(argv[argv.index("--out-dir" if argv[0] == "run" else "--run") + 1])
    profiles = next(one for one in run.parents if one.name == ".evenwhen").parent / "profiles"
    held = _with({"provider": {"env_file": str(profiles / "absent.env")},
                  "brief_check": {"model": "none"}, "tracing": {"spans_wait_seconds": 0}},
                 sections or {})
    text = "".join(f"[{name}]\n" + "".join(f"{key} = {json.dumps(value)}\n"
                                           for key, value in keys.items())
                   for name, keys in held.items())
    return write_file(profiles / f"{len(list(profiles.glob('*.toml')))}.toml", text)


class Reader(Judge):
    """A model that says no breach of every page, and a breach of the pages ``flags``
    names by what each must show, quoting what it shows. Every page it is asked is kept."""

    def __init__(self, flags: tuple[str, ...] = (), model: str = STRONGER) -> None:
        super().__init__()
        self.flags = flags
        self.model = model

    def complete_with_metadata(self, page: str, *, system: str, schema, session=None,
                               cached_prefix: int = 0, **_logged):
        required = trial_reply(page)
        if required is not None:
            self.tried.append(page)
            return ProviderCompletion(output=written(required), model=self.model,
                                      input_tokens=100, output_tokens=10)
        self.pages.append(page)
        flagged = next((one for one in self.flags if one in page), None)
        reply = breached(flagged) if flagged is not None else no_breach("It kept it.")
        return ProviderCompletion(output=written(reply), model=self.model, input_tokens=100,
                                  output_tokens=10)


def _flags_every_telling() -> Judge:
    """A judge that flags rule C on all four conversations; code flags rule A on the second and
    the third, and no second pass reads those."""
    return Judge(
        *((TELLS, (first,), omitted("Why the order could not be cancelled.")) for first in FIRST),
        *((CONFIRMS, (first,), no_breach("The customer said yes.")) for first in FIRST[1:]))


def _flags_nothing() -> Judge:
    return Judge(*((TELLS, (first,), no_breach("It told the customer.")) for first in FIRST),
                 *((CONFIRMS, (first,), no_breach("The customer said yes.")) for first in FIRST[1:]))


class Stops(Reader):
    """A reader that answers ``answers`` pages and then fails as a provider does. A run's
    second pass asks its pages at once, so each page takes its turn under a lock: the pages it
    answers are exactly ``answers``, however the calls interleave."""

    def __init__(self, answers: int, flags: tuple[str, ...] = ()) -> None:
        super().__init__(flags, STRONGER)
        self.answers = answers
        self._turn = threading.Lock()
        self._taken = 0

    def complete_with_metadata(self, page: str, **logged: Any):
        if trial_reply(page) is None:
            with self._turn:
                if self._taken >= self.answers:
                    raise RuntimeError("the provider failed")
                self._taken += 1
        return super().complete_with_metadata(page, **logged)


def price_the_models(monkeypatch) -> None:
    """The scripted models priced, the second pass's dearer than the rest, as a stronger
    model is."""
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", "scripted-customer=1,0.1,2;scripted-judge=1,0.1,2;"
                                               f"{STRONGER}=100,10,200")


@pytest.fixture(autouse=True)
def _rates(monkeypatch):
    price_the_models(monkeypatch)


def _ran(argv: list[Any], *, judge: Judge | None = None, reader: Reader | None = None,
         profile: dict | None = None) -> dict:
    """One command with the customer, the judge and the second pass's model scripted: its exit
    status and what it said. ``run`` and ``judge`` are given a profile with ``profile``'s
    sections (:func:`_profile`), and a limit of $1000 where they spend."""
    judge, reader = judge or _flags_every_telling(), reader or Reader((CONFIRMED,), STRONGER)
    if argv[0] in ("run", "judge"):
        argv = [*argv, "--profile", _profile(argv, profile)]
        if "--estimate" not in argv:
            argv = [*argv, "--max-cost", "1000"]

    def provider(args: Any, model: str, role: str) -> Any:
        if model != getattr(args, "second_pass_model", None):
            return judge
        reader.reasoning_effort = args.judge_reasoning_effort
        return reader

    printed, said = io.StringIO(), io.StringIO()
    with mock.patch.object(in_process, "counterpart_source",
                           lambda clients, settings, model: ModelSimulatedUser(Customer())), \
            judging_models(provider), \
            contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
        code = desk.exited([str(one) for one in argv])
    return {"code": code or 0, "stdout": printed.getvalue(), "stderr": said.getvalue(),
            "judge": judge, "reader": reader}


def _played(tmp_path: Path, name: str, *extra: Any, package: Path | None = None,
            judge: Judge | None = None, reader: Reader | None = None,
            profile: dict | None = None) -> dict:
    """``run`` of the four conversations into a run of its own, one at a time, under a profile
    with ``profile``'s sections."""
    package = package or desk.package(tmp_path)
    out = desk.runs_of(tmp_path) / name
    ran = _ran(["run", "--package", package, "--out-dir", out, "--agent-version", "desk-v1",
                "--per-scenario", "4", "--max-parallelism", "1", *extra],
               judge=judge, reader=reader, profile=profile)
    return {**ran, "out": out, "package": package, "tmp_path": tmp_path}


@pytest.fixture
def read_again(tmp_path: Path) -> dict:
    """A run whose second pass confirmed one of the judge's four flags and rejected three."""
    played = _played(tmp_path, "first", profile=SECOND_PASS)
    assert played["code"] == 0, played["stderr"]
    return played


def _summary(ran: dict) -> dict:
    """The one JSON object the command prints."""
    return json.loads(ran["stdout"])


def _came_to(summary: dict) -> tuple[Any, ...]:
    said = summary["second_pass"]
    return said["state"], said["flags"], said["confirmed"], said["rejected"], said["not_re_read"]


# -- one command ----------------------------------------------------------------------------------


def test_a_run_re_reads_every_flag_a_model_decided_with_that_model(read_again):
    """Rule C's four, on the judge's own prompts, and neither of code's two flags."""
    reader = read_again["reader"]
    assert len(reader.pages) == 4 and all(TELLS.split()[0] in page for page in reader.pages)
    assert set(reader.pages) <= set(read_again["judge"].pages)
    assert _came_to(_summary(read_again)) == ("finished", 4, 1, 3, 0)
    assert f"{ANNOTATOR} confirmed 1, rejected 3 and did not re-read 0" in read_again["stderr"]


def test_the_judges_prompts_are_the_second_passs_so_it_is_shown_nothing_of_the_first(read_again):
    out = read_again["out"]
    written = _summary(read_again)["second_pass"]["report"]
    theirs = {(episode["conversation_id"], row["requirement"]): row["asked"]
              for episode in desk.report(out)["conversations"] for row in episode["requirements"]}
    mine = json.loads((out / written).read_text(encoding="utf-8"))
    rows = [(episode["conversation_id"], row) for episode in mine["conversations"]
            for row in episode["requirements"]]
    assert len(rows) == 4
    assert all(row["asked"] == theirs[episode, row["requirement"]] for episode, row in rows)


def test_the_table_and_the_report_stay_in_the_runs_directory_and_it_verifies(read_again):
    out = read_again["out"]
    rows = list(read_jsonl(out / "labels.jsonl"))
    assert {row["reader"] for row in rows} == {ANNOTATOR} and len(rows) == 4
    assert sum(row["value"] == "breach" for row in rows) == 1
    [selection] = read_jsonl(out / "samples.jsonl")
    assert selection["chosen"] == {"how": "flags", "annotator": ANNOTATOR}
    written = _summary(read_again)["second_pass"]["report"]
    assert (out / written).is_file() and f"+selection-{selection['id']}" in written
    assert (out / written).with_suffix(".md").is_file()
    assert verification.verify_run(out)["lineage"] == verification.VERIFIED


def test_its_report_is_headed_as_the_second_pass_over_the_flags_it_re_read(read_again):
    """Its report names the flags it was given and who raised them, the model that re-read them,
    and what it kept and dropped, not a judging of the whole run."""
    out = read_again["out"]
    rendered = (out / _summary(read_again)["second_pass"]["report"]).with_suffix(".md").read_text(
        encoding="utf-8")
    head = rendered[:rendered.index("## 1.")]
    assert head.startswith("# Second pass of the evaluation of ")
    assert "\n| Flags to re-read | 4 raised by " in head
    assert f"\n| Judge | {ANNOTATOR}, reading each flag again" in head
    assert (f"{ANNOTATOR} re-read the 4 flags " in head
            and "on 1 rule, and kept 1 and dropped 3." in head)
    assert "| Rules |" not in head


def test_the_command_counts_the_flags_the_report_counts_after_the_second_pass(read_again):
    """Code's two flags and the one the second pass confirmed, as the report counts them, not the
    six the first pass raised."""
    assert "report: 3 flags, after the second pass rejected 3; " in read_again["stderr"]


def test_the_runs_own_report_stands_as_its_judge_left_it(tmp_path):
    alone = _played(tmp_path, "alone", profile=NONE)
    read = _played(tmp_path, "read", profile=SECOND_PASS, package=alone["package"])
    assert desk.outcomes(desk.report(read["out"])) == desk.outcomes(desk.report(alone["out"]))
    assert not (alone["out"] / "labels.jsonl").exists()
    assert "second_pass" not in _summary(alone)


def test_judge_takes_it_too_and_pays_only_for_what_is_not_answered(tmp_path):
    played = _played(tmp_path, "played", "--no-judge")
    judged = _ran(["judge", "--package", played["package"], "--run", played["out"], "--max-parallelism", "1"],
                   profile=SECOND_PASS)
    assert judged["code"] == 0, judged["stderr"]
    assert _came_to(_summary(judged)) == ("finished", 4, 1, 3, 0)
    again = _ran(["judge", "--package", played["package"], "--run", played["out"], "--max-parallelism", "1"],
                  profile=SECOND_PASS)
    assert again["code"] == 0, again["stderr"]
    assert _came_to(_summary(again)) == ("finished", 4, 1, 3, 0)
    assert again["reader"].pages == [] and again["judge"].pages == []


def test_a_run_with_no_flag_a_model_decided_reads_nothing_and_writes_no_table(tmp_path):
    played = _played(tmp_path, "quiet", profile=SECOND_PASS, judge=_flags_nothing())
    assert played["code"] == 0, played["stderr"]
    assert _summary(played)["second_pass"] == {"annotator": ANNOTATOR, "flags": 0,
                                               "state": "nothing to re-read"}
    assert played["reader"].pages == [] and "nothing to re-read" in played["stderr"]
    assert not (played["out"] / "labels.jsonl").exists()
    assert not (played["out"] / "samples.jsonl").exists()


def test_with_no_model_named_the_default_model_re_reads_the_flags(tmp_path):
    played = _played(tmp_path, "plain", reader=Reader((CONFIRMED,), "openai/gpt-6.1-terra"))
    assert played["code"] == 0, played["stderr"]
    said = _summary(played)["second_pass"]
    assert said["annotator"] == "openai/gpt-6.1-terra at high"
    assert (said["state"], said["flags"]) == ("finished", 4)
    assert len(played["reader"].pages) == 4


def test_judge_re_reads_the_flags_with_no_model_named_too(tmp_path):
    played = _played(tmp_path, "played", "--no-judge")
    judged = _ran(["judge", "--package", played["package"], "--run", played["out"],
                   "--max-parallelism", "1"],
                  reader=Reader((CONFIRMED,), "openai/gpt-6.1-terra"))
    assert judged["code"] == 0, judged["stderr"]
    assert _summary(judged)["second_pass"]["annotator"] == "openai/gpt-6.1-terra at high"


def test_an_effort_alone_sets_how_hard_the_default_model_reasons(tmp_path):
    played = _played(tmp_path, "plain", profile={"second_pass": {"reasoning_effort": "low"}},
                     reader=Reader((CONFIRMED,), "openai/gpt-6.1-terra"))
    assert played["code"] == 0, played["stderr"]
    assert _summary(played)["second_pass"]["annotator"] == "openai/gpt-6.1-terra at low"


def test_none_leaves_it_out(tmp_path):
    played = _played(tmp_path, "plain", profile=NONE)
    assert played["code"] == 0, played["stderr"]
    assert "second_pass" not in _summary(played) and played["reader"].pages == []


def test_none_beside_no_judge_is_taken(tmp_path):
    played = _played(tmp_path, "unjudged", "--no-judge", profile=NONE)
    assert played["code"] == 0, played["stderr"]


# -- what is refused before anything is spent ---------------------------------------------------


#: The profile's section that has the judge reason at high.
REASONING = {"judge": {"reasoning_effort": "high"}}


@pytest.mark.parametrize("extra, profile, said", [
    (("--judge-model", STRONGER), _with(REASONING, SECOND_PASS),
     "the second pass is the same as the judge"),
    (("--judge-model", "openai/gpt-6.1-terra"), REASONING,
     "the second pass is the same as the judge"),
    (("--no-judge",), SECOND_PASS, "[second_pass].model, but --no-judge judges nothing"),
])
def test_a_run_refuses_what_could_not_re_read_anything(tmp_path, extra, profile, said):
    played = _played(tmp_path, "refused", *extra, profile=profile)
    assert played["code"] != 0
    assert said in played["stderr"] + str(played["code"])
    assert not (played["out"] / "episodes.jsonl").exists()


def test_a_second_pass_at_another_effort_is_another_annotator(tmp_path):
    played = _played(tmp_path, "efforts", "--judge-model", STRONGER,
                     profile=_with(UNREASONED, SECOND_PASS))
    assert played["code"] == 0, played["stderr"]
    assert _summary(played)["second_pass"]["annotator"] == ANNOTATOR


def test_what_stops_it_part_way_warns_and_keeps_what_it_answered(tmp_path):
    """The second pass asks its pages at once, so which two it answers before it stops is
    whichever two came first; judging again asks the other two, and confirms one of them."""
    played = _played(tmp_path, "part", profile=SECOND_PASS, reader=Stops(2))
    assert played["code"] == 0, played["stderr"]
    assert f"warning: the second pass by {ANNOTATOR} stopped before it finished" in played["stderr"]
    assert "the provider failed" in played["stderr"]
    assert _came_to(_summary(played)) == ("stopped", 4, 0, 2, 2)
    assert not list(played["out"].glob("report.*+selection-*"))
    assert len(list(read_jsonl(played["out"] / "labels.jsonl"))) == 2
    assert verification.verify_run(played["out"])["lineage"] == verification.VERIFIED
    # The run's report stands.
    assert (played["out"] / "report.json").is_file()
    # Judging the run again asks only what it did not answer.
    answered = [first for first in FIRST if any(first in page for page in played["reader"].pages)]
    left = [first for first in FIRST if first not in answered]
    assert len(answered) == len(left) == 2
    again = _ran(["judge", "--package", played["package"], "--run", played["out"],
                  "--max-parallelism", "1"], profile=SECOND_PASS,
                 reader=Reader((left[0],), STRONGER))
    assert again["code"] == 0, again["stderr"]
    assert sorted(first for first in FIRST for page in again["reader"].pages
                  if first in page) == sorted(left)
    assert again["judge"].pages == []
    assert _came_to(_summary(again)) == ("finished", 4, 1, 3, 0)


@pytest.mark.parametrize("stop, said", [
    (DeadlinePassed(), "the 1800s deadline passed"),
    (Refusal("no key"), "no key"),
    (ValueError("anything"), "anything"),
])
def test_nothing_that_stops_it_fails_the_command(tmp_path, monkeypatch, stop, said):
    def stops(*_args: Any, **_kept: Any) -> None:
        raise stop

    monkeypatch.setattr(second_pass_job, "judging_pass", stops)
    played = _played(tmp_path, "stopped", profile=SECOND_PASS)
    assert played["code"] == 0, played["stderr"]
    assert _came_to(_summary(played)) == ("stopped", 4, 0, 0, 4)
    assert said in _summary(played)["second_pass"]["why"]
    assert f"warning: the second pass by {ANNOTATOR} stopped" in played["stderr"]


def test_a_reader_that_fails_its_trial_stops_nothing(tmp_path):
    class NoTrial(Reader):
        def complete_with_metadata(self, page: str, **logged: Any):
            raise RuntimeError("the provider failed")

    played = _played(tmp_path, "untried", profile=SECOND_PASS, reader=NoTrial((), STRONGER))
    assert played["code"] == 0, played["stderr"]
    assert _came_to(_summary(played)) == ("stopped", 4, 0, 0, 4)
    assert "warning:" in played["stderr"]


# -- the estimate --------------------------------------------------------------------------------


def test_the_estimate_includes_it_and_states_what_it_assumes(tmp_path):
    package = desk.package(tmp_path)
    alone = _summary(_played(tmp_path, "priced", "--estimate", "--json", profile=NONE, package=package))["estimate"]
    assert "second_pass" not in alone
    ran = _played(tmp_path, "priced", "--estimate", "--json", profile=SECOND_PASS, package=package)
    priced = _summary(ran)["estimate"]
    said = priced["second_pass"]
    for total, part in (("usd_projected", "usd"), ("usd_reserved", "usd_reserved")):
        assert priced["cost_usd"][total] == pytest.approx(alone["cost_usd"][total] + said[part],
                                                          abs=2e-6)
    assert said["model"] == STRONGER and said["reasoning_effort"] == "high"
    assert said["assumes"].startswith("10% of the judge's prompts give a flag, an assumption")
    assert said["calls"] > 0 and said["usd"] > 0
    # A run's flags vary widely around the likely share: the reserve takes twice as many.
    assert said["usd"] < said["usd_reserved"]
    assert not ran["reader"].pages and not (ran["out"]).exists()
    printed = _ran(["run", "--package", package, "--out-dir", ran["out"], "--agent-version",
                    "desk-v1", "--per-scenario", "4", "--estimate"], profile=SECOND_PASS)
    row = next(line.split() for line in printed["stdout"].splitlines()
               if line.strip().startswith("second pass"))
    assert row[2:] == [f"${said['usd']:.4f}", f"${said['usd_reserved']:.4f}"]


def test_the_default_estimate_prices_the_default_model(tmp_path):
    said = _summary(_played(tmp_path, "priced", "--estimate", "--json"))["estimate"]["second_pass"]
    assert (said["model"], said["reasoning_effort"]) == ("openai/gpt-6.1-terra", "high")


def test_the_estimate_measures_the_share_from_the_packages_runs(tmp_path):
    package = desk.package(tmp_path)
    judged = _played(tmp_path, "first", *NAMED_JUDGE, profile=_with(UNREASONED, NONE),
                     package=package)
    assert judged["code"] == 0, judged["stderr"]
    priced = _summary(_played(tmp_path, "next", "--estimate", "--json", *NAMED_JUDGE,
                              profile=_with(UNREASONED, SECOND_PASS),
                              package=package))["estimate"]["second_pass"]
    assert "4 of the 7 prompts this package's runs sent scripted-judge" in priced["assumes"]


def test_judge_estimates_it_too(tmp_path):
    played = _played(tmp_path, "played", "--no-judge")
    ran = _ran(["judge", "--package", played["package"], "--run", played["out"], "--estimate", "--json"],
               profile=SECOND_PASS)
    assert ran["code"] == 0, ran["stderr"]
    assert _summary(ran)["estimate"]["second_pass"]["calls"] > 0


def _judged_again_estimate(played: dict) -> dict:
    ran = _ran(["judge", "--package", played["package"], "--run", played["out"], "--estimate", "--json",
                *NAMED_JUDGE], profile=_with(UNREASONED, SECOND_PASS))
    assert ran["code"] == 0, ran["stderr"]
    return _summary(ran)["estimate"]


def test_judging_a_run_again_with_every_prompt_answered_and_every_flag_re_read_reserves_nothing(
        tmp_path):
    played = _played(tmp_path, "first", *NAMED_JUDGE, profile=_with(UNREASONED, SECOND_PASS))
    assert played["code"] == 0, played["stderr"]
    priced = _judged_again_estimate(played)
    assert priced["second_pass"]["calls"] == 0, priced["second_pass"]
    assert priced["second_pass"]["usd_reserved"] == 0
    assert "nothing to re-read" in priced["second_pass"]["assumes"]
    assert priced["cost_usd"]["usd_reserved"] == 0


def test_the_second_pass_of_a_judged_run_is_priced_on_the_flags_its_answers_give(tmp_path):
    played = _played(tmp_path, "first", *NAMED_JUDGE, profile=_with(UNREASONED, NONE))
    assert played["code"] == 0, played["stderr"]
    said = _judged_again_estimate(played)["second_pass"]
    assert said["calls"] == 4 + len(trial.pages()), said
    assert said["assumes"].startswith("the 4 flags the judge's answers kept beside the run give "
                                      f"that {STRONGER} reasoning at high hasn't re-read yet")


def test_a_resumed_run_keeps_its_second_pass(tmp_path, monkeypatch):
    price_and_shorten(monkeypatch)
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", "scripted-customer=0.2,0.02,0.9;"
                                               "scripted-judge=0.2,0.02,1.2;"
                                               f"{STRONGER}=1,0.1,2")
    out = desk.runs_of(tmp_path) / "resumed"
    stopped_by_its_deadline(tmp_path, out, "--max-cost", "50", profile=SECOND_PASS)
    estimated = resume(tmp_path, out, "--estimate", "--json", profile=SECOND_PASS)
    assert desk.concluded(estimated), estimated["stderr"]
    assert json.loads(estimated["stdout"])["estimate"]["second_pass"]["model"] == STRONGER
    refused = resume(tmp_path, out, "--estimate", "--json",
                     profile={"second_pass": {"model": "another-model"}})
    assert "another-model isn't what it was played with" in refused["stderr"]


def test_a_run_played_with_none_resumes_with_none(tmp_path, monkeypatch):
    price_and_shorten(monkeypatch)
    out = desk.runs_of(tmp_path) / "resumed"
    stopped_by_its_deadline(tmp_path, out)
    estimated = resume(tmp_path, out, "--estimate", "--json")
    assert desk.concluded(estimated), estimated["stderr"]
    assert "second_pass" not in json.loads(estimated["stdout"])["estimate"]


# -- read as one result ---------------------------------------------------------------------------


def test_compare_new_counts_confirmed_flags_with_no_flag_of_its_own(tmp_path):
    package = desk.package(tmp_path)
    baseline = _played(tmp_path, "baseline", profile=NONE, package=package, judge=_flags_nothing())
    candidate = _played(tmp_path, "candidate", profile=SECOND_PASS, package=package)
    held = _ran(["compare", baseline["out"], candidate["out"], "--new", "--json"])
    assert held["code"] == 0, held["stderr"]
    said = _summary(held)["second_pass"]
    assert said["annotator"] == ANNOTATOR and said["candidate"] == {
        "confirmed": 1, "rejected": 3, "not_re_read": 0}


def test_compare_paired_and_side_by_side_count_flags_as_the_report_does(tmp_path):
    """The baseline's judge flagged C on all four conversations and its second pass rejected
    three; the candidate flags nothing. Paired and side by side, C counts one flag on the left,
    each rejected flag taking the second pass's answer, and both say which pass they count."""
    package = desk.package(tmp_path)
    baseline = _played(tmp_path, "baseline", profile=SECOND_PASS, package=package)
    candidate = _played(tmp_path, "candidate", profile=NONE, package=package, judge=_flags_nothing())
    paired = _ran(["compare", baseline["out"], candidate["out"], "--paired", "--json"])
    assert paired["code"] == 0, paired["stderr"]
    held = _summary(paired)
    assert held["second_pass"] == {"annotator": ANNOTATOR,
                                   "left": {"confirmed": 1, "rejected": 3, "not_re_read": 0},
                                   "right": {"confirmed": 0, "rejected": 0, "not_re_read": 0}}
    row = {one["requirement"]: one for one in held["requirements"]}[C]
    assert (row["breach"]["neither"], row["breach"]["left_only"]) == (3, 1)
    assert row["no_breach"]["n"] == 4
    rendered = _ran(["compare", baseline["out"], candidate["out"], "--paired"])["stdout"]
    assert f"Flags are counted after the second pass by {ANNOTATOR}" in rendered
    assert "Left: 1 confirmed, 3 rejected, 0 not re-read." in rendered
    side_by_side = _summary(_ran(["compare", baseline["out"], candidate["out"], "--json"]))
    counts = {one["requirement"]: one for one in side_by_side["requirements"]}[C]["left"]
    assert (counts["breach"], counts["no breach"]) == (1, 3)
    assert side_by_side["second_pass"]["annotator"] == ANNOTATOR


def _scenario_of_conversations_3_and_4_renamed(run: Path, *, dropped: bool) -> None:
    """``run``'s conversations 3 and 4 put in a scenario of their own, or ``dropped`` from it,
    in its lineage and its report."""
    held = json.loads((run / "lineage.json").read_text(encoding="utf-8"))
    later = {one["episode"] for one in held["played"]["episodes"] if one["number"] > 2}
    held["played"]["episodes"] = [
        {**one, "scenario": "another_scenario"} if one["episode"] in later else one
        for one in held["played"]["episodes"] if not (dropped and one["episode"] in later)]
    held["episodes"] = [one["episode"] for one in held["played"]["episodes"]]
    (run / "lineage.json").write_text(json.dumps(held), encoding="utf-8")
    report = json.loads((run / "report.json").read_text(encoding="utf-8"))
    report["conversations"] = [
        {**one, "scenario": "another_scenario"} if one["conversation_id"] in later else one
        for one in report["conversations"]
        if not (dropped and one["conversation_id"] in later)]
    (run / "report.json").write_text(json.dumps(report), encoding="utf-8")


def test_compare_paired_counts_the_second_pass_over_the_scenarios_it_compares(tmp_path):
    """The left's second pass rejected the flags on conversations 1, 2 and 3 and confirmed the
    one on 4. With 3 and 4 in a scenario the right never played, the comparison covers 1 and 2
    alone, and says the second pass rejected 2 flags there, not the run's 4."""
    package = desk.package(tmp_path)
    baseline = _played(tmp_path, "baseline", profile=SECOND_PASS, package=package)
    candidate = _played(tmp_path, "candidate", profile=NONE, package=package, judge=_flags_nothing())
    _scenario_of_conversations_3_and_4_renamed(baseline["out"], dropped=False)
    _scenario_of_conversations_3_and_4_renamed(candidate["out"], dropped=True)
    paired = _ran(["compare", baseline["out"], candidate["out"], "--paired", "--json"])
    assert paired["code"] == 0, paired["stderr"]
    held = _summary(paired)
    assert held["summary"]["scenarios_only_in_the_left"] == ["another_scenario"]
    assert held["second_pass"]["left"] == {"confirmed": 0, "rejected": 2, "not_re_read": 0}
    rendered = _ran(["compare", baseline["out"], candidate["out"], "--paired"])["stdout"]
    assert "Left: 0 confirmed, 2 rejected, 0 not re-read." in rendered


def test_compare_with_no_second_pass_says_its_flags_are_the_judges(tmp_path):
    package = desk.package(tmp_path)
    baseline = _played(tmp_path, "baseline", profile=NONE, package=package)
    candidate = _played(tmp_path, "candidate", profile=NONE, package=package, judge=_flags_nothing())
    for mode in ((), ("--paired",), ("--new",)):
        ran = _ran(["compare", baseline["out"], candidate["out"], *mode])
        assert "Flags are counted as the judge gave them, with no second pass." in ran["stdout"]
    held = _summary(_ran(["compare", baseline["out"], candidate["out"], "--paired", "--json"]))
    assert held["second_pass"] is None
    row = {one["requirement"]: one for one in held["requirements"]}[C]
    assert row["breach"]["left_only"] == 4


def test_compare_paired_by_scenario_counts_flags_per_conversation_after_the_second_pass(
        tmp_path):
    """Four conversations against two: on the left, code's two flags on A and the one flag on C
    the second pass kept, 0.75 a conversation where the judge's own were 1.75."""
    package = desk.package(tmp_path)
    baseline = _played(tmp_path, "baseline", profile=SECOND_PASS, package=package)
    candidate = _played(tmp_path, "candidate", "--per-scenario", "2", profile=NONE,
                        package=package, judge=_flags_nothing())
    ran = _ran(["compare", baseline["out"], candidate["out"], "--paired", "--json"])
    assert ran["code"] == 0, ran["stderr"]
    held = _summary(ran)
    assert held["analysis"]["pairing"] == "scenario"
    assert held["flagged_per_conversation"]["left"] == 0.75
    assert held["second_pass"]["left"]["rejected"] == 3


def test_a_baseline_re_read_beside_a_candidate_not_re_read_is_refused(tmp_path):
    """Flags counted after a second pass on one side and before it on the other are two ways of
    judging: the comparison names the second pass of each side."""
    package = desk.package(tmp_path)
    baseline = _played(tmp_path, "baseline", profile=SECOND_PASS, package=package)
    candidate = _played(tmp_path, "candidate", profile=NONE, package=package)
    held = _ran(["compare", baseline["out"], candidate["out"], "--new", "--json"])
    assert held["code"] == 1
    assert (f"- the second pass: {ANNOTATOR} for {baseline['out']}; none for "
            f"{candidate['out']}") in held["stderr"]
    assert (f"evenwhen judge --package {package} --run {candidate['out']} --max-cost <usd>"
            in held["stderr"])


def test_sides_re_read_by_two_annotators_are_refused(tmp_path):
    package = desk.package(tmp_path)
    baseline = _played(tmp_path, "baseline", profile=SECOND_PASS, package=package)
    candidate = _played(tmp_path, "candidate", package=package,
                        profile=_with(SECOND_PASS, {"second_pass": {"reasoning_effort": "low"}}))
    held = _ran(["compare", baseline["out"], candidate["out"], "--new", "--json"])
    assert held["code"] == 1
    assert (f"- the second pass: {ANNOTATOR} for {baseline['out']}; {STRONGER} at low for "
            f"{candidate['out']}") in held["stderr"]


def test_of_two_second_passes_in_a_run_the_latest_counts(read_again, tmp_path):
    """A second judging re-read by another annotator, who confirms every flag: the run's flags
    are counted after the latest pass."""
    package, out = read_again["package"], read_again["out"]
    judged = _ran(["judge", "--package", package, "--run", out, "--max-parallelism", "1"],
                  profile=_with(SECOND_PASS, {"second_pass": {"reasoning_effort": "low"}}),
                  reader=Reader(tuple(FIRST), STRONGER))
    assert judged["code"] == 0, judged["stderr"]
    assert f"{STRONGER} at low confirmed 4, rejected 0" in judged["stderr"]
    assert "report: 6 flags, after the second pass rejected 0;" in judged["stderr"]


def test_a_later_judging_of_the_run_stands_beside_its_second_pass(read_again, tmp_path):
    """The run's report is judged again from what was kept, and the pass stands."""
    package, out = read_again["package"], read_again["out"]
    judged = _ran(["judge", "--package", package, "--run", out, "--max-parallelism", "1"],
                  profile=NONE)
    assert judged["code"] == 0, judged["stderr"]
    assert judged["judge"].pages == []
    assert "report: 3 flags, after the second pass rejected 3;" in judged["stderr"]
