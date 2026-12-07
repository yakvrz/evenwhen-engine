"""A second pass from one command, on the order desk with every model scripted: `run` and `judge`
re-read every flag a model decided on the judge's own prompt, by `openai/gpt-6.1-terra` at `high`
unless `--second-pass-model` says otherwise, and the run's directory then holds it, so `show`,
`compare --new` and `calibrate` count confirmed flags with no flag of their own. Its estimate counts
in the run's, and it is priced again once its flags are known, under the run's budget; left out or
stopped part way it warns, marks what it did not read as not re-read, and never fails
the command. One record of both passes is ``test_exporting_a_second_pass.py``'s."""
from __future__ import annotations

import contextlib
import io
import json
import threading
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

import lab_command
import order_desk_run as desk
from deadline_run import price_and_shorten, resume, stopped_by_its_deadline
from evenwhen.core.data import read_jsonl
from evenwhen.core.price_limit import PriceLimitReached
from evenwhen.core.refusal import Refusal
from evenwhen.episodes.model_simulated_user import ModelSimulatedUser
from evenwhen.estimates import second_pass as estimate_second_pass
from evenwhen.evaluation import trial
from evenwhen.evaluation.judging_stopped import DeadlinePassed, SpendReached
from evenwhen.jobs import in_process
from evenwhen.jobs import second_pass as second_pass_job
from evenwhen.runs import lineage_schema, verification
from order_desk import Judge, no_breach, omitted, trial_reply
from order_desk_run import CONFIRMS, FIRST, TELLS, Customer
from scripted_models import judging_models
from test_a_run_charged_by_use import CARD, stating_the_models
from test_reading_and_judging_are_one import Reader

STRONGER = "stronger-model"
ANNOTATOR = f"{STRONGER} at high"
SECOND_PASS = ("--second-pass-model", STRONGER)
NONE = ("--second-pass-model", "none")
C = "tells_the_customer_whether_it_was_cancelled"
#: The conversations by what the second pass comes to on rule C's flag on each.
REJECTED_ALONE, REJECTED_BESIDE_CODE, ALSO_REJECTED, CONFIRMED = FIRST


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


def _ran(argv: list[Any], *, judge: Judge | None = None,
         reader: Reader | None = None) -> dict:
    """One command with the customer, the judge and the second pass's model scripted: its exit
    status and what it said."""
    judge, reader = judge or _flags_every_telling(), reader or Reader((CONFIRMED,), STRONGER)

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
            judge: Judge | None = None, reader: Reader | None = None) -> dict:
    """``run`` of the four conversations into a run of its own, one at a time."""
    package = package or desk.package(tmp_path)
    out = desk.runs_of(tmp_path) / name
    ran = _ran(["run", "--package", package, "--out-dir", out, "--agent-version", "desk-v1",
                          "--per-scenario", "4", "--max-parallelism", "1", "--otlp-port", "0",
                          "--spans-wait-seconds", "0", "--env-file", tmp_path / "absent.env",
                          "--brief-check-model", "none", *extra], judge=judge, reader=reader)
    return {**ran, "out": out, "package": package, "tmp_path": tmp_path}


@pytest.fixture
def read_again(tmp_path: Path) -> dict:
    """A run whose second pass confirmed one of the judge's four flags and rejected three."""
    played = _played(tmp_path, "first", *SECOND_PASS)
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


def test_the_second_pass_of_a_run_charged_by_use_states_the_runs_rate_card(tmp_path):
    out = desk.runs_of(tmp_path) / "first"
    with mock.patch.object(lab_command, "services", lambda: stating_the_models(out)):
        played = _played(tmp_path, "first", *SECOND_PASS)
    assert played["code"] == 0, played["stderr"]
    written = json.loads((out / _summary(played)["second_pass"]["report"]).read_text(
        encoding="utf-8"))
    assert written["sample_charge"]["rates"] == CARD.recorded()


def test_the_runs_own_report_stands_as_its_judge_left_it(tmp_path):
    alone = _played(tmp_path, "alone", *NONE)
    read = _played(tmp_path, "read", *SECOND_PASS, package=alone["package"])
    assert desk.outcomes(desk.report(read["out"])) == desk.outcomes(desk.report(alone["out"]))
    assert not (alone["out"] / "labels.jsonl").exists()
    assert "second_pass" not in _summary(alone)


def test_judge_takes_it_too_and_pays_only_for_what_is_not_answered(tmp_path):
    played = _played(tmp_path, "played", "--no-judge")
    judged = _ran(["judge", "--package", played["package"], "--run", played["out"],
                             "--brief-check-model", "none", "--max-parallelism", "1",
                             "--env-file", tmp_path / "absent.env", *SECOND_PASS])
    assert judged["code"] == 0, judged["stderr"]
    assert _came_to(_summary(judged)) == ("finished", 4, 1, 3, 0)
    again = _ran(["judge", "--package", played["package"], "--run", played["out"],
                            "--brief-check-model", "none", "--max-parallelism", "1",
                            "--env-file", tmp_path / "absent.env", *SECOND_PASS])
    assert again["code"] == 0, again["stderr"]
    assert _came_to(_summary(again)) == ("finished", 4, 1, 3, 0)
    assert again["reader"].pages == [] and again["judge"].pages == []


def test_a_run_with_no_flag_a_model_decided_reads_nothing_and_writes_no_table(tmp_path):
    played = _played(tmp_path, "quiet", *SECOND_PASS, judge=_flags_nothing())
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
                   "--brief-check-model", "none", "--max-parallelism", "1",
                   "--env-file", tmp_path / "absent.env"],
                  reader=Reader((CONFIRMED,), "openai/gpt-6.1-terra"))
    assert judged["code"] == 0, judged["stderr"]
    assert _summary(judged)["second_pass"]["annotator"] == "openai/gpt-6.1-terra at high"


def test_an_effort_alone_sets_how_hard_the_default_model_reasons(tmp_path):
    played = _played(tmp_path, "plain", "--second-pass-reasoning-effort", "low",
                     reader=Reader((CONFIRMED,), "openai/gpt-6.1-terra"))
    assert played["code"] == 0, played["stderr"]
    assert _summary(played)["second_pass"]["annotator"] == "openai/gpt-6.1-terra at low"


def test_none_leaves_it_out(tmp_path):
    played = _played(tmp_path, "plain", *NONE)
    assert played["code"] == 0, played["stderr"]
    assert "second_pass" not in _summary(played) and played["reader"].pages == []


# -- what is refused before anything is spent ---------------------------------------------------


@pytest.mark.parametrize("extra, said", [
    (("--no-judge", *SECOND_PASS), "--no-judge judges with none"),
    (("--no-judge", "--second-pass-reasoning-effort", "high"), "--no-judge judges with none"),
    (("--judge-model", STRONGER, "--judge-reasoning-effort", "high", *SECOND_PASS),
     "the second pass is the same as the judge"),
    (("--judge-model", "openai/gpt-6.1-terra", "--judge-reasoning-effort", "high"),
     "the second pass is the same as the judge"),
])
def test_a_run_refuses_what_could_not_re_read_anything(tmp_path, extra, said):
    played = _played(tmp_path, "refused", *extra)
    assert played["code"] != 0
    assert said in played["stderr"] + str(played["code"])
    assert not (played["out"] / "episodes.jsonl").exists()


def test_a_second_pass_at_another_effort_is_another_annotator(tmp_path):
    played = _played(tmp_path, "efforts", "--judge-model", STRONGER, "--judge-reasoning-effort",
                     "none", *SECOND_PASS)
    assert played["code"] == 0, played["stderr"]
    assert _summary(played)["second_pass"]["annotator"] == ANNOTATOR


def test_judge_refuses_it_beside_an_answers_file_and_beside_a_sample(read_again, tmp_path):
    package, out = read_again["package"], read_again["out"]
    answers = tmp_path / "answers.jsonl"
    answers.write_text("", encoding="utf-8")
    refused = _ran(["judge", "--package", package, "--run", out, "--answers", answers,
                              *SECOND_PASS])
    assert "--answers judges with none" in refused["stderr"] + str(refused["code"])
    table = tmp_path / "another.jsonl"
    chosen = _ran(["label", "--package", package, "--run", out, "--flags", "--labels",
                             table])
    refused = _ran(["judge", "--package", package, "--run", out, "--labels", table,
                              "--sample", _summary(chosen)["sample"], "--brief-check-model",
                              "none", "--env-file", tmp_path / "absent.env", *SECOND_PASS])
    assert refused["code"] == 1 and "--sample only asks about its own pairs" in refused["stderr"]


# -- under the budget --------------------------------------------------------------------------


def _budget(tmp_path: Path, usd: float) -> Path:
    path = tmp_path / "budget.json"
    assert desk.exited(["budget", "--out", str(path), "--approved-usd", str(usd), "--scope",
                        "Does the desk keep its requirements?"]) in (0, None)
    return path


def _run_reserves(tmp_path: Path, *extra: Any) -> float:
    package = desk.package(tmp_path)
    priced = _played(tmp_path, "priced", "--estimate", *extra, package=package)
    return _summary(priced)["estimate"]["cost_usd"]["usd_reserved"]


def test_a_run_its_budget_cannot_cover_with_the_second_pass_is_refused(tmp_path):
    usd = _run_reserves(tmp_path, *SECOND_PASS) * 0.99
    played = _played(tmp_path, "tight", *SECOND_PASS, "--budget", _budget(tmp_path, usd),
                     package=tmp_path / "order_desk")
    assert played["code"] != 0
    assert played["judge"].pages == [] and not (played["out"] / "episodes.jsonl").exists()


def assume_no_flags(monkeypatch) -> None:
    """The estimate takes it that no prompt comes to a flag, so what the run reserves leaves too
    little for the flags that come."""
    monkeypatch.setattr(estimate_second_pass, "flag_share", lambda runs, judge: (0.0, "no flag"))


def test_a_second_pass_that_does_not_fit_once_its_flags_are_known_is_left_out_with_a_warning(
        tmp_path, monkeypatch):
    assume_no_flags(monkeypatch)
    usd = _run_reserves(tmp_path, *SECOND_PASS) * 1.01
    played = _played(tmp_path, "tight", *SECOND_PASS, "--budget", _budget(tmp_path, usd),
                     package=tmp_path / "order_desk")
    assert played["code"] == 0, played["stderr"]
    assert played["reader"].pages == [] and played["reader"].tried == []
    assert f"warning: the second pass by {ANNOTATOR} is left out" in played["stderr"]
    said = _summary(played)["second_pass"]
    assert said["state"] == "left out" and said["not_re_read"] == said["flags"] == 4
    assert "the budget has" in said["why"]
    assert verification.verify_run(played["out"])["lineage"] == verification.VERIFIED
    assert not list(played["out"].glob("report.*+selection-*"))
    # The flags stand as not re-read: each still counts.
    shown = _ran(["show", played["out"], "--json"])
    figures = _summary(shown)["flags_by_rule"]
    assert figures["pooled"]["flags"] == 6
    [rule] = [one for one in figures["rules"] if one["requirement"] == C]
    assert rule["second_pass"]["not_re_read"] == 4


def test_a_second_pass_that_fits_is_billed_to_the_runs_budget(tmp_path):
    played = _played(tmp_path, "billed", *SECOND_PASS, "--budget", _budget(tmp_path, 50))
    assert played["code"] == 0, played["stderr"]
    bill = list(read_jsonl(f"{tmp_path / 'budget.json'}.ledger.jsonl"))
    assert sum(1 for line in bill if line.get("reserves")) == 2
    assert {line["run_id"] for line in bill} == {lineage_schema.load_lineage(played["out"])["run_id"]}


def test_what_stops_it_part_way_warns_and_keeps_what_it_answered(tmp_path):
    """The second pass asks its pages at once, so which two it answers before it stops is
    whichever two came first; judging again asks the other two, and confirms one of them."""
    played = _played(tmp_path, "part", *SECOND_PASS, reader=Stops(2))
    assert played["code"] == 0, played["stderr"]
    assert f"warning: the second pass by {ANNOTATOR} stopped before it finished" in played["stderr"]
    assert "the provider failed" in played["stderr"]
    assert _came_to(_summary(played)) == ("stopped", 4, 0, 2, 2)
    assert not list(played["out"].glob("report.*+selection-*"))
    assert len(list(read_jsonl(played["out"] / "labels.jsonl"))) == 2
    assert verification.verify_run(played["out"])["lineage"] == verification.VERIFIED
    # The run's report stands, and the run reads as what was answered and what was not.
    assert (played["out"] / "report.json").is_file()
    shown = _summary(_ran(["show", played["out"], "--json"]))["flags_by_rule"]
    [rule] = [one for one in shown["rules"] if one["requirement"] == C]
    assert (rule["second_pass"]["rejected"], rule["second_pass"]["not_re_read"]) == (2, 2)
    # Judging the run again asks only what it did not answer.
    answered = [first for first in FIRST if any(first in page for page in played["reader"].pages)]
    left = [first for first in FIRST if first not in answered]
    assert len(answered) == len(left) == 2
    again = _ran(["judge", "--package", played["package"], "--run", played["out"],
                            "--brief-check-model", "none", "--max-parallelism", "1",
                            "--env-file", tmp_path / "absent.env", *SECOND_PASS],
                 reader=Reader((left[0],), STRONGER))
    assert again["code"] == 0, again["stderr"]
    assert sorted(first for first in FIRST for page in again["reader"].pages
                  if first in page) == sorted(left)
    assert again["judge"].pages == []
    assert _came_to(_summary(again)) == ("finished", 4, 1, 3, 0)


@pytest.mark.parametrize("stop, said", [
    (DeadlinePassed(), "the 1800s deadline passed"),
    (SpendReached(0.5), "the $0.5000 its budget had left"),
    (PriceLimitReached(2.5), "the next prompt would take what the run is charged over its $2.50 "
                             "limit"),
    (PriceLimitReached(2.5, needs_usd=0.384, left_usd=0.12),
     "over its $2.50 limit (it needs $0.38 held, its fee and the most its model call can cost, "
     "the limit leaves $0.12, and a limit of at least $2.77 holds it)"),
    (Refusal("no key"), "no key"),
    (ValueError("anything"), "anything"),
])
def test_nothing_that_stops_it_fails_the_command(tmp_path, monkeypatch, stop, said):
    def stops(*_args: Any, **_kept: Any) -> None:
        raise stop

    monkeypatch.setattr(second_pass_job, "judging_pass", stops)
    played = _played(tmp_path, "stopped", *SECOND_PASS)
    assert played["code"] == 0, played["stderr"]
    assert _came_to(_summary(played)) == ("stopped", 4, 0, 0, 4)
    assert said in _summary(played)["second_pass"]["why"]
    assert f"warning: the second pass by {ANNOTATOR} stopped" in played["stderr"]


def test_a_judging_whose_second_pass_reaches_its_price_limit_says_so_and_judging_again_finishes_it(
        tmp_path, monkeypatch):
    played = _played(tmp_path, "limited", *NONE)
    assert played["code"] == 0, played["stderr"]
    judging = ["judge", "--package", played["package"], "--run", played["out"],
               "--brief-check-model", "none", "--max-parallelism", "1",
               "--env-file", tmp_path / "absent.env", *SECOND_PASS]

    def limited(*_args: Any, **_kept: Any) -> None:
        raise PriceLimitReached(1.0, needs_usd=0.5, left_usd=0.25)

    with monkeypatch.context() as patched:
        patched.setattr(second_pass_job, "judging_pass", limited)
        stopped = _ran(judging)
    assert stopped["code"] == 0, stopped["stderr"]
    assert "Traceback" not in stopped["stderr"]
    assert (f"warning: the second pass by {ANNOTATOR} stopped before it finished: the next prompt "
            "would take what the run is charged over its $1.00 limit (it needs $0.50 held"
            in stopped["stderr"])
    assert "a limit of at least $1.25 holds it" in stopped["stderr"]
    assert _came_to(_summary(stopped)) == ("stopped", 4, 0, 0, 4)

    again = _ran(judging)
    assert again["code"] == 0, again["stderr"]
    assert _came_to(_summary(again)) == ("finished", 4, 1, 3, 0)


def test_a_reader_that_fails_its_trial_stops_nothing(tmp_path):
    class NoTrial(Reader):
        def complete_with_metadata(self, page: str, **logged: Any):
            raise RuntimeError("the provider failed")

    played = _played(tmp_path, "untried", *SECOND_PASS, reader=NoTrial((), STRONGER))
    assert played["code"] == 0, played["stderr"]
    assert _came_to(_summary(played)) == ("stopped", 4, 0, 0, 4)
    assert "warning:" in played["stderr"]


# -- the estimate --------------------------------------------------------------------------------


def test_the_estimate_includes_it_and_states_what_it_assumes(tmp_path):
    package = desk.package(tmp_path)
    alone = _summary(_played(tmp_path, "priced", "--estimate", *NONE, package=package))["estimate"]
    assert "second_pass" not in alone
    ran = _played(tmp_path, "priced", "--estimate", *SECOND_PASS, package=package)
    priced = _summary(ran)["estimate"]
    said = priced["second_pass"]
    for total, part in (("usd_projected", "usd"), ("usd_reserved", "usd_reserved"),
                        ("usd_at_the_token_cap", "usd_at_the_token_cap")):
        assert priced["cost_usd"][total] == pytest.approx(alone["cost_usd"][total] + said[part],
                                                          abs=2e-6)
    assert "figures above include" in ran["stderr"]
    assert said["model"] == STRONGER and said["reasoning_effort"] == "high"
    assert said["assumes"].startswith("10% of the judge's prompts give a flag, an assumption")
    assert said["calls"] > 0 and 0 < said["usd"] < said["usd_every_prompt_flagged"]
    # A run's flags vary widely around the likely share: the reserve takes twice as many.
    assert said["usd"] < said["usd_reserved"]
    assert "second pass: likely $" in ran["stderr"] and "It assumes 10%" in ran["stderr"]
    assert not ran["reader"].pages and not (ran["out"]).exists()


def test_the_default_estimate_prices_the_default_model(tmp_path):
    said = _summary(_played(tmp_path, "priced", "--estimate"))["estimate"]["second_pass"]
    assert (said["model"], said["reasoning_effort"]) == ("openai/gpt-6.1-terra", "high")


def test_the_estimate_measures_the_share_from_the_packages_runs(tmp_path):
    named = ("--judge-model", "scripted-judge", "--judge-reasoning-effort", "none")
    package = desk.package(tmp_path)
    judged = _played(tmp_path, "first", *named, *NONE, package=package)
    assert judged["code"] == 0, judged["stderr"]
    priced = _summary(_played(tmp_path, "next", "--estimate", *named, *SECOND_PASS,
                              package=package))["estimate"]["second_pass"]
    assert "4 of the 7 prompts this package's runs sent scripted-judge" in priced["assumes"]


def test_judge_estimates_it_too(tmp_path):
    played = _played(tmp_path, "played", "--no-judge")
    ran = _ran(["judge", "--package", played["package"], "--run", played["out"],
                          "--brief-check-model", "none", "--estimate",
                          "--env-file", tmp_path / "absent.env", *SECOND_PASS])
    assert ran["code"] == 0, ran["stderr"]
    assert _summary(ran)["estimate"]["second_pass"]["calls"] > 0
    assert "It assumes" in ran["stderr"]


#: The judge by the name its answers are kept under, so a later estimate finds them.
NAMED_JUDGE = ("--judge-model", "scripted-judge", "--judge-reasoning-effort", "none")


def _judged_again_estimate(played: dict) -> dict:
    ran = _ran(["judge", "--package", played["package"], "--run", played["out"],
                "--brief-check-model", "none", "--estimate", *NAMED_JUDGE,
                "--env-file", played["tmp_path"] / "absent.env", *SECOND_PASS])
    assert ran["code"] == 0, ran["stderr"]
    return _summary(ran)["estimate"]


def test_judging_a_run_again_with_every_prompt_answered_and_every_flag_re_read_reserves_nothing(
        tmp_path):
    played = _played(tmp_path, "first", *NAMED_JUDGE, *SECOND_PASS)
    assert played["code"] == 0, played["stderr"]
    priced = _judged_again_estimate(played)
    assert priced["second_pass"]["calls"] == 0, priced["second_pass"]
    assert priced["second_pass"]["usd_reserved"] == 0
    assert "nothing to re-read" in priced["second_pass"]["assumes"]
    assert priced["cost_usd"]["usd_reserved"] == 0


def test_the_second_pass_of_a_judged_run_is_priced_on_the_flags_its_answers_give(tmp_path):
    played = _played(tmp_path, "first", *NAMED_JUDGE, *NONE)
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
    stopped_by_its_deadline(tmp_path, out, *SECOND_PASS)
    estimated = resume(tmp_path, out, "--estimate")
    assert desk.concluded(estimated), estimated["stderr"]
    assert json.loads(estimated["stdout"])["estimate"]["second_pass"]["model"] == STRONGER
    refused = resume(tmp_path, out, "--estimate", "--second-pass-model", "another-model")
    assert "--second-pass-model another-model isn't what it was played with" in refused["stderr"]


def test_a_run_played_with_none_resumes_with_none(tmp_path, monkeypatch):
    price_and_shorten(monkeypatch)
    out = desk.runs_of(tmp_path) / "resumed"
    stopped_by_its_deadline(tmp_path, out)
    estimated = resume(tmp_path, out, "--estimate")
    assert desk.concluded(estimated), estimated["stderr"]
    assert "second_pass" not in json.loads(estimated["stdout"])["estimate"]


def test_a_sample_runs_no_second_pass_unless_one_is_named(tmp_path):
    played = _played(tmp_path, "played", *NONE)
    table = tmp_path / "another.jsonl"
    chosen = _ran(["label", "--package", played["package"], "--run", played["out"], "--flags",
                   "--labels", table])
    judged = _ran(["judge", "--package", played["package"], "--run", played["out"], "--labels",
                   table, "--sample", _summary(chosen)["sample"], "--judge-model", STRONGER,
                   "--brief-check-model", "none", "--env-file", tmp_path / "absent.env"])
    assert judged["code"] == 0, judged["stderr"]
    assert "second_pass" not in _summary(judged)


# -- read as one result ---------------------------------------------------------------------------


def _named(played: dict) -> tuple[Any, ...]:
    return ("--second-pass", ANNOTATOR, "--labels", played["out"] / "labels.jsonl")


def test_show_counts_confirmed_flags_with_no_flag_of_its_own(read_again, tmp_path):
    out = read_again["out"]
    held = _summary(_ran(["show", out, "--json"]))
    named = _summary(_ran(["show", out, "--json", *_named(read_again)]))
    assert held["flags_by_rule"] == named["flags_by_rule"]
    assert held["flags_by_rule"]["pooled"]["flags"] == 3
    [rule] = [one for one in held["flags_by_rule"]["rules"] if one["requirement"] == C]
    assert (rule["second_pass"]["confirmed"], rule["second_pass"]["rejected"]) == (1, 3)
    printed = _ran(["show", out])["stdout"]
    assert f"This leaves out 3 flags {ANNOTATOR} rejected" in printed


def test_show_of_one_conversation_or_a_run_with_no_second_pass_shows_no_flags(read_again, tmp_path):
    episode = next(iter(read_jsonl(read_again["out"] / "episodes.jsonl")))["episode"]
    shown = _ran(["show", read_again["out"], "--conversation", episode])
    assert shown["code"] == 0 and "Rule" not in shown["stdout"]
    alone = _played(tmp_path, "alone", *NONE, package=read_again["package"])
    assert "flags_by_rule" not in _summary(_ran(["show", alone["out"], "--json"]))


def test_show_of_a_run_that_injects_a_fault_says_calibrate_scores_it(tmp_path):
    played = _played(tmp_path, "fault", "--mutant-of", "desk-v0", "--breaks", C, *SECOND_PASS)
    assert played["code"] == 0, played["stderr"]
    shown = _ran(["show", played["out"], "--json"])
    assert shown["code"] == 0 and "flags_by_rule" not in _summary(shown)
    assert "note:" in shown["stderr"] and "so use `evenwhen calibrate`" in shown["stderr"]


def test_compare_new_counts_confirmed_flags_with_no_flag_of_its_own(tmp_path):
    package = desk.package(tmp_path)
    baseline = _played(tmp_path, "baseline", *NONE, package=package, judge=_flags_nothing())
    candidate = _played(tmp_path, "candidate", *SECOND_PASS, package=package)
    held = _ran(["compare", baseline["out"], candidate["out"], "--new", "--json"])
    named = _ran(["compare", baseline["out"], candidate["out"], "--new", "--json",
                            *_named(candidate)])
    assert held["code"] == named["code"] == 0, held["stderr"]
    assert _summary(held) == _summary(named)
    said = _summary(held)["second_pass"]
    assert said["annotator"] == ANNOTATOR and said["candidate"] == {
        "confirmed": 1, "rejected": 3, "not_re_read": 0}


def test_compare_paired_and_side_by_side_count_flags_as_the_report_does(tmp_path):
    """The baseline's judge flagged C on all four conversations and its second pass rejected
    three; the candidate flags nothing. Paired and side by side, C counts one flag on the left,
    each rejected flag taking the second pass's answer, and both say which pass they count."""
    package = desk.package(tmp_path)
    baseline = _played(tmp_path, "baseline", *SECOND_PASS, package=package)
    candidate = _played(tmp_path, "candidate", *NONE, package=package, judge=_flags_nothing())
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
    baseline = _played(tmp_path, "baseline", *SECOND_PASS, package=package)
    candidate = _played(tmp_path, "candidate", *NONE, package=package, judge=_flags_nothing())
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
    baseline = _played(tmp_path, "baseline", *NONE, package=package)
    candidate = _played(tmp_path, "candidate", *NONE, package=package, judge=_flags_nothing())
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
    baseline = _played(tmp_path, "baseline", *SECOND_PASS, package=package)
    candidate = _played(tmp_path, "candidate", *NONE, "--per-scenario", "2", package=package,
                        judge=_flags_nothing())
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
    baseline = _played(tmp_path, "baseline", *SECOND_PASS, package=package)
    candidate = _played(tmp_path, "candidate", *NONE, package=package)
    held = _ran(["compare", baseline["out"], candidate["out"], "--new", "--json"])
    assert held["code"] == 1
    assert (f"- the second pass: {ANNOTATOR} for {baseline['out']}; none for "
            f"{candidate['out']}") in held["stderr"]
    assert (f"evenwhen judge --package {package} --run {candidate['out']} --brief-check-model "
            f"none --second-pass-model {STRONGER} --second-pass-reasoning-effort high"
            in held["stderr"])


def test_sides_re_read_by_two_annotators_are_refused(tmp_path):
    package = desk.package(tmp_path)
    baseline = _played(tmp_path, "baseline", *SECOND_PASS, package=package)
    candidate = _played(tmp_path, "candidate", *SECOND_PASS, "--second-pass-reasoning-effort",
                        "low", package=package)
    held = _ran(["compare", baseline["out"], candidate["out"], "--new", "--json"])
    assert held["code"] == 1
    assert (f"- the second pass: {ANNOTATOR} for {baseline['out']}; {STRONGER} at low for "
            f"{candidate['out']}") in held["stderr"]
    named = _ran(["compare", baseline["out"], candidate["out"], "--new", "--json",
                  "--second-pass", f"{STRONGER} at low", "--labels",
                  baseline["out"] / "labels.jsonl", "--labels", candidate["out"] / "labels.jsonl"])
    assert named["code"] == 0, named["stderr"]
    assert _summary(named)["second_pass"]["annotator"] == f"{STRONGER} at low"


def test_calibrate_counts_confirmed_flags_and_scores_one_judge_configuration(read_again, tmp_path):
    package, out = read_again["package"], read_again["out"]
    held = _ran(["calibrate", "--package", package, "--run", out, "--json"])
    assert held["code"] == 0, held["stderr"]
    named = _ran(["calibrate", "--package", package, "--run", out, "--json",
                            *_named(read_again)])
    assert named["code"] == 0, named["stderr"]
    [setup] = _summary(held)["measurement"]["setups"]
    assert setup["judge_model"] == "scripted-judge" and setup["sample"] is None
    assert setup["injected"]["clean"] == _summary(named)["measurement"]["setups"][0][
        "injected"]["clean"]
    assert setup["injected"]["clean"]["pooled"]["flags"] == 3
    assert f"the report's figures use the labels from {ANNOTATOR}" in held["stderr"]


def test_calibrate_compare_reads_through_none(read_again, tmp_path):
    package, out = read_again["package"], read_again["out"]
    held = _ran(["calibrate", "--package", package, "--run", out, "--compare",
                           out / "report.json", out / "report.json"])
    assert "read through" not in held["stderr"]


def test_two_second_passes_in_a_run_are_named_rather_than_chosen(read_again, tmp_path):
    package, out = read_again["package"], read_again["out"]
    judged = _ran(["judge", "--package", package, "--run", out,
                             "--brief-check-model", "none", "--max-parallelism", "1",
                             "--env-file", tmp_path / "absent.env", *SECOND_PASS,
                             "--second-pass-reasoning-effort", "low"])
    assert judged["code"] == 0, judged["stderr"]
    refused = _ran(["show", out])
    assert refused["code"] == 1 and "have second passes by" in refused["stderr"]
    named = _ran(["show", out, "--json", *_named(read_again)])
    assert named["code"] == 0 and _summary(named)["flags_by_rule"]["pooled"]["flags"] == 3


def test_a_table_held_elsewhere_is_still_read_when_named(read_again, tmp_path):
    """An annotator's own table, whichever pass the run's directory holds."""
    elsewhere = tmp_path / "theirs.jsonl"
    rows = list(read_jsonl(read_again["out"] / "labels.jsonl"))
    elsewhere.write_text("".join(json.dumps({**row, "reader": "a person", "value": "breach",
                                             "reason": None}) + "\n" for row in rows),
                         encoding="utf-8")
    shown = _ran(["show", read_again["out"], "--json", "--second-pass", "a person",
                            "--labels", elsewhere])
    assert shown["code"] == 0, shown["stderr"]
    assert _summary(shown)["flags_by_rule"]["pooled"]["flags"] == 6


def test_what_a_run_costs_and_its_health_read_both_passes(read_again, tmp_path):
    costs = _ran(["cost", read_again["out"]])
    assert costs["code"] == 0, costs["stderr"]
    said = _summary(read_again)
    assert _summary(costs)["total_usd"] == pytest.approx(
        said["cost"]["usd"] + said["second_pass"]["usd"], abs=1e-4)
    health = _ran(["health", read_again["out"]])
    assert health["code"] == 0 and _summary(health)["status"] == "ok", health["stderr"]


def test_a_later_judging_of_the_run_stands_beside_its_second_pass(read_again, tmp_path):
    """The run's report is judged again from what was kept, and the pass stands."""
    package, out = read_again["package"], read_again["out"]
    judged = _ran(["judge", "--package", package, "--run", out, *NONE,
                             "--brief-check-model", "none", "--max-parallelism", "1",
                             "--env-file", tmp_path / "absent.env"])
    assert judged["code"] == 0, judged["stderr"]
    assert judged["judge"].pages == []
    assert _summary(_ran(["show", out, "--json"]))["flags_by_rule"]["pooled"][
        "flags"] == 3
