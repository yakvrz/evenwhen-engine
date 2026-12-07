"""What a job tells a caller other than the command line: each refusal it raises and each line
it says, its statement alone, the runs and the package named by the caller's names. Played and
judged through the library on the
scripted order desk, every refusal and stop these jobs reach says what happened, and none holds
a command line, an option of one or a path of the folder the jobs work in; the command line's
own text of each still names the command or the option where it did."""
from __future__ import annotations

import os
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

import order_desk_scripted as desk
from collected import Collected
from evenwhen.core.contracts import DEFAULT_JUDGE_REASONING_EFFORT
from evenwhen.core.refusal import Refusal
from evenwhen.episodes.deadline import Deadline
from evenwhen.episodes.receiver import Receiver
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.jobs import in_process
from evenwhen.jobs.approve import ApproveRequest, approve
from evenwhen.jobs.calibrate import CalibrateRequest, calibrate
from evenwhen.jobs.compare import CompareRequest, compare
from evenwhen.jobs.judge_again import judge
from evenwhen.jobs.judge_request import JudgeRequest, JudgeSettings
from evenwhen.jobs.label import (
    ChooseRequest,
    MarkRequest,
    PairChoice,
    choose_pairs,
    label_table,
    mark_flag,
)
from evenwhen.jobs.play import play
from evenwhen.jobs.play_settings import PlayRequest, PlaySettings
from evenwhen.jobs.show import ShowRequest, show
from test_library_jobs import ScriptedClients
from test_statements_name_no_command import COMMAND, OPTION

#: The scripted judge's model, as a judging pass names it.
JUDGE = "scripted-judge"


class Keyless(ScriptedClients):
    """The scripted clients, the simulated user's key not set."""

    def missing_key(self, client):
        return "COUNTERPART_KEY" if client is self.customer else None


@pytest.fixture(scope="module")
def desk_runs(tmp_path_factory) -> dict[str, Any]:
    """The scripted order desk, a run of it played and judged, another played and not judged,
    the folder the jobs work in and the names the caller gives what it passed."""
    work = tmp_path_factory.mktemp("work")
    package = desk.package(work)
    runs = desk.runs_of(work)
    found = {"work": work, "package": package, "runs": runs, "judged": runs / "judged",
             "unjudged": runs / "unjudged"}
    told = Collected()
    assert not play(_request(found, found["judged"], told)).failed, told.statuses()
    unjudged = Collected()
    assert not play(_request(found, found["unjudged"], unjudged,
                             settings={"no_judge": True})).failed, unjudged.statuses()
    found["told"] = [told, unjudged]
    found["names"] = {str(package): "the order desk", str(runs): "the runs",
                      str(found["judged"]): "the judged run",
                      str(found["unjudged"]): "the unjudged run", str(work): "the work"}
    return found


def _named(found: dict[str, Any], statement: str) -> str:
    """``statement`` with each path the caller named, as given or resolved, in its name's place,
    the longest first."""
    swaps = sorted({(str(form), name) for given, name in found["names"].items()
                    for form in (Path(given), Path(given).resolve())},
                   key=lambda one: -len(one[0]))
    for path, name in swaps:
        statement = statement.replace(path, name)
    return statement


def _request(found: dict[str, Any], run: Path, observer: Collected, *,
             settings: dict[str, Any] | None = None, clients: ScriptedClients | None = None,
             deadline: Deadline | None = None, grant: str | None = None) -> PlayRequest:
    held = {"package": str(found["package"]), "agent_version": "desk-v1", "per_scenario": 4,
            "max_parallelism": 1, "spans_wait_seconds": 0, "allow_no_spans": True,
            "brief_check_model": "none", "second_pass_model": "none", **(settings or {})}
    return PlayRequest(services=in_process.services(),
        settings=PlaySettings(**held), run_dir=run, records=PackageRecords.beside,
        recorded_runs=found["runs"], variables=os.environ.get, grant=grant,
        clients=clients or ScriptedClients(desk.Customer(), desk.judge()), observer=observer,
        spans=lambda wait: Receiver(0, wait).start(),
        deadline=deadline or Deadline(time.monotonic(), 1800.0))


def _judging(found: dict[str, Any], run: Path, observer: Collected, *,
             deadline: Deadline | None = None, into: Path | None = None,
             estimate_only: bool = False, **settings: Any) -> JudgeRequest:
    held = {"package": str(found["package"]), "brief_check_model": "none",
            "second_pass_model": "none", "max_parallelism": 1, **settings}
    return JudgeRequest(services=in_process.services(),
        settings=JudgeSettings(**held), run_dir=run, into=into,
        records=PackageRecords.beside(found["package"]), recorded_runs=found["runs"],
        grant=None, clients=ScriptedClients(desk.Customer(), desk.judge()), observer=observer,
        deadline=deadline or Deadline(time.monotonic(), 1800.0), estimate_only=estimate_only)


def _passed() -> Deadline:
    """A deadline that passed before the job began."""
    return Deadline(time.monotonic() - 60.0, 1.0)


def _check(found: dict[str, Any], statement: str, said: str) -> None:
    """``statement``, named by the caller's names, says ``said`` and holds no command line, no
    option and no path of the folder the jobs work in."""
    named = _named(found, statement)
    work = found["work"]
    assert said in named, named
    assert not COMMAND.search(named), named
    assert not OPTION.search(named), named
    assert str(work) not in named and str(work.resolve()) not in named, named


#: Each refusal the jobs reach: what provokes it, from the runs above, and what its statement
#: says happened.
REFUSALS: list[tuple[str, Callable[[dict[str, Any]], Any], str]] = [
    ("a run that names no version of its agent",
     lambda f: play(_request(f, f["runs"] / "a", Collected(), settings={"agent_version": None})),
     "names no version of the agent"),
    ("a mutant declared by half",
     lambda f: play(_request(f, f["runs"] / "a", Collected(), settings={"mutant_of": "desk-v1"})),
     "only one of them is given"),
    ("a run written into a run that stands there",
     lambda f: play(_request(f, f["judged"], Collected())),
     "output directory already exists: the judged run"),
    ("a run both started over and resumed",
     lambda f: play(_request(f, f["judged"], Collected(),
                             settings={"force": True, "resume": True})),
     "can't be both started over and resumed"),
    ("a run resumed where there is none",
     lambda f: play(_request(f, f["runs"] / "none", Collected(), settings={"resume": True})),
     "the runs/none has no run to resume"),
    ("spoken conversations of a desk with no voice endpoint",
     lambda f: play(_request(f, f["runs"] / "a", Collected(), settings={"spoken": True})),
     "has no voice endpoint"),
    ("a temperature beside a reasoning effort",
     lambda f: play(_request(f, f["runs"] / "a", Collected(),
                             settings={"counterpart_temperature": 0.5})),
     "the simulated user's temperature 0.5 is set beside its reasoning effort"),
    ("a second pass the same as the judge",
     lambda f: play(_request(f, f["runs"] / "a", Collected(), settings={
         "judge_model": JUDGE, "second_pass_model": JUDGE,
         "second_pass_reasoning_effort": DEFAULT_JUDGE_REASONING_EFFORT})),
     "the second pass is the same as the judge"),
    ("a simulated user whose key isn't set",
     lambda f: play(_request(f, f["runs"] / "a", Collected(),
                             clients=Keyless(desk.Customer(), desk.judge()))),
     "the key of the simulated user's model isn't set"),
    ("a budget that isn't there",
     lambda f: play(_request(f, f["runs"] / "a", Collected(),
                             grant=str(f["runs"] / "budget.json"))),
     "no budget at the runs/budget.json"),
    ("a run with nothing to judge",
     lambda f: judge(_judging(f, f["runs"] / "none", Collected())),
     "the runs/none has no conversations to judge"),
    ("an estimate of judging from an answers file",
     lambda f: judge(_judging(f, f["judged"], Collected(), estimate_only=True,
                              answers=str(f["runs"] / "answers.jsonl"))),
     "an estimate prices a judge's calls, but judging from an answers file calls no model"),
    ("who answered, with no answers file",
     lambda f: judge(_judging(f, f["judged"], Collected(), answered_by="Dana")),
     "who answered is named, but no answers file is given"),
    ("an answers file checked with none given",
     lambda f: judge(_judging(f, f["judged"], Collected(), lint=True)),
     "checking an answers file needs an answers file"),
    ("a sample and a list of rules",
     lambda f: judge(_judging(f, f["judged"], Collected(), selection="s1",
                              requirements=["anything"])),
     "only one of them can be given"),
    ("conversations copied into no run",
     lambda f: judge(_judging(f, f["judged"], Collected(), episodes=2)),
     "no new run is named"),
    ("a sample that isn't recorded",
     lambda f: judge(_judging(f, f["judged"], Collected(), selection="s1")),
     "no sample 's1' is recorded beside the order desk"),
    ("a brief check beside an answers file",
     lambda f: judge(_judging(f, f["judged"], Collected(), brief_check_model="a-model",
                              answers=str(f["runs"] / "answers.jsonl"))),
     "a brief check is named, but judging from an answers file uses none"),
    ("a reliability comparison paired",
     lambda f: compare(CompareRequest(left=str(f["judged"]), right=None, observer=Collected(),
                                      reliability=True, paired=True)),
     "can't also pair the runs or list new flags"),
    ("a regression asked of no comparison of new flags",
     lambda f: compare(CompareRequest(left=str(f["judged"]), right=str(f["judged"]),
                                      observer=Collected(), fail_on_regression=True)),
     "no comparison of new flags is asked for"),
    ("a comparison of one run",
     lambda f: compare(CompareRequest(left=str(f["judged"]), right=None, observer=Collected())),
     "a comparison needs two runs"),
    ("new flags paired",
     lambda f: compare(CompareRequest(left=str(f["judged"]), right=str(f["judged"]),
                                      observer=Collected(), new=True, paired=True)),
     "can't also pair the runs"),
    ("a second pass beside a reliability comparison",
     lambda f: compare(CompareRequest(left=str(f["judged"]), right=None, observer=Collected(),
                                      reliability=True, kept_by="Dana")),
     "a reliability comparison counts no flags"),
    ("a calibration of no run",
     lambda f: calibrate(_calibrating(f, runs=[])),
     "a calibration needs at least one run"),
    ("a run set aside that isn't measured",
     lambda f: calibrate(_calibrating(f, set_aside=[str(f["unjudged"])])),
     "the unjudged run is set aside, and it isn't among the runs measured"),
    ("a cause with no disagreement",
     lambda f: calibrate(_calibrating(f, cause="the rule")),
     "a cause go with the disagreement the cause is of, and none is named"),
    ("a disagreement's cause with no reason",
     lambda f: calibrate(_calibrating(f, cause_of="abc", cause="the rule")),
     "needs the cause, and why in a sentence"),
    ("a second pass beside a comparison of judge configurations",
     lambda f: calibrate(_calibrating(f, kept_by="Dana",
                                      compare=[str(f["judged"]), str(f["judged"])])),
     "so the two are measured separately"),
    ("where faults triggered, with no fault's run",
     lambda f: calibrate(_calibrating(f, write_triggered=str(f["runs"] / "triggered.jsonl"))),
     "no run here was played as a fault"),
    ("two reports of one judge configuration compared",
     lambda f: calibrate(_calibrating(f, compare=[str(f["judged"]), str(f["judged"])])),
     "comparing judge configurations needs two reports judged under different ones"),
    ("no label table",
     lambda f: label_table(None, None),
     "no label table is named, and no package to find one beside"),
    ("a mark with no conversation",
     lambda f: mark_flag(_marking(f, conversation=None)),
     "the conversation isn't given"),
    ("a mark on two runs",
     lambda f: mark_flag(_marking(f, runs=[str(f["judged"]), str(f["unjudged"])])),
     "a mark is on a flag of one run, and 2 are named"),
    ("a mark on a conversation the run doesn't have",
     lambda f: mark_flag(_marking(f, conversation="zzz")),
     "the judged run has no conversation with the ID or digest 'zzz'"),
    ("pairs chosen two ways",
     lambda f: choose_pairs(ChooseRequest(package=str(f["package"]), runs=[str(f["judged"])],
                                          table=f["runs"] / "labels.jsonl", observer=Collected(),
                                          choice=PairChoice(every=True, flags=True))),
     "2 ways were asked for"),
    ("a reason with nothing withdrawn",
     lambda f: approve(ApproveRequest(package=str(f["package"]), fingerprint="x", by="Dana",
                                      observer=Collected(), reason="wrong")),
     "nothing is withdrawn"),
    ("a withdrawal with no reason",
     lambda f: approve(ApproveRequest(package=str(f["package"]), fingerprint="x", by="Dana",
                                      observer=Collected(), withdraw=True)),
     "a withdrawal needs a reason"),
    ("a withdrawal of no whole fingerprint",
     lambda f: approve(ApproveRequest(package=str(f["package"]), fingerprint="x", by="Dana",
                                      observer=Collected(), withdraw=True, reason="wrong")),
     "'x' isn't a package version's full fingerprint"),
    ("flags by rule beside a conversation",
     lambda f: show(ShowRequest(run=str(f["judged"]), observer=Collected(), second_pass="Dana",
                                conversation="abc")),
     "shown alone, without a conversation or the metrics"),
    ("label tables with no annotator",
     lambda f: show(ShowRequest(run=str(f["judged"]), observer=Collected(),
                                labels=[str(f["runs"] / "labels.jsonl")])),
     "label tables are given, and no annotator to read from them"),
]


def _calibrating(found: dict[str, Any], **given: Any) -> CalibrateRequest:
    held = {"runs": [str(found["judged"])], "package": str(found["package"]), "tables": [],
            "records": PackageRecords.beside(found["package"]), "observer": Collected(), **given}
    return CalibrateRequest(**held)


def _marking(found: dict[str, Any], **given: Any) -> MarkRequest:
    held = {"runs": [str(found["judged"])], "conversation": "abc",
            "rule": "cancels_only_an_order_still_processing", "mark": "no", "by": "Dana",
            "observer": Collected(), "package": str(found["package"]), **given}
    return MarkRequest(**held)


@pytest.mark.parametrize("provoke, said", [(one[1], one[2]) for one in REFUSALS],
                         ids=[one[0] for one in REFUSALS])
def test_each_refusal_says_what_happened_without_a_command_or_a_path(desk_runs, provoke, said):
    with pytest.raises(Refusal) as refused:
        provoke(desk_runs)
    _check(desk_runs, refused.value.statement, said)
    assert refused.value.cli_text.startswith(refused.value.cli_statement)
    assert str(refused.value) == refused.value.statement


def _stops(found: dict[str, Any]) -> dict[str, tuple[Collected, str]]:
    """Each stop and note the jobs say, by what provoked it: the observer that heard it and what
    its statement says happened."""
    runs = found["runs"]
    heard: dict[str, tuple[Collected, str]] = {}
    passed = Collected()
    assert play(_request(found, runs / "late", passed, deadline=_passed())).failed
    heard["the deadline stops the run"] = (passed, "the run's 1s deadline passed")
    judging = Collected()
    assert judge(_judging(found, found["unjudged"], judging, deadline=_passed())).failed
    heard["the deadline stops the judging"] = (judging, "the 1s deadline passed during judging")
    resumed = Collected()
    play(_request(found, found["unjudged"], resumed, settings={"resume": True}))
    heard["a finished run resumed, not judged"] = (resumed, "so there's nothing left to play, "
                                                            "and nothing was spent")
    heard["a run played without a judge"] = (found["told"][1], "note: nothing was judged")
    return heard


def test_each_stop_and_note_says_what_happened_without_a_command_or_a_path(desk_runs):
    for provoked, (observer, said) in _stops(desk_runs).items():
        assert any(said in _named(desk_runs, one) for one in observer.stated), (
            provoked, observer.stated)
        for statement in observer.stated:
            _check(desk_runs, statement, "")
        printed = observer.statuses()
        assert COMMAND.search(printed) or OPTION.search(printed), (provoked, printed)


def test_no_line_of_a_run_played_and_judged_names_a_command_or_a_path(desk_runs):
    for observer in desk_runs["told"]:
        for statement in observer.stated:
            _check(desk_runs, statement, "")


def test_the_command_line_text_of_a_refusal_still_names_its_option():
    refused = Refusal("a run can't be both started over and resumed", ": drop one of them",
                      cli_statement="--force starts the run over, and --resume continues it")
    assert refused.cli_text == ("--force starts the run over, and --resume continues it: drop one "
                                "of them")
    assert re.search(OPTION, refused.cli_text) and not re.search(OPTION, str(refused))
