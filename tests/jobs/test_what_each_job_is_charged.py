"""What each job is charged, through the library: a run stopped part way charges nothing, the job
that finishes it charges the run, and a judging again charges only what it judged anew; each
job's charge is stated in its result and in its report, and they add up to what the run's last
report says it has cost in all. A judging again, or a judging of a sample, held to a limit under
what it would add is refused before any model is called."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

import order_desk_scripted as desk
from collected import Collected
from evenwhen.core.refusal import Refusal
from evenwhen.episodes.deadline import Deadline
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.jobs import in_process, reading_pages
from evenwhen.jobs.judge_again import JudgeRequest, JudgeSettings, judge
from evenwhen.jobs.label import ChooseRequest, PairChoice, choose_pairs
from evenwhen.jobs.play import play
from evenwhen.jobs.play_settings import RunControls
from evenwhen.package.loader import load
from evenwhen.runs.discovery import report_to_show
from order_desk import Judge, no_breach
from test_a_registered_agent import RATES
from test_library_jobs import ScriptedClients
from test_the_price_limit import _report, _request

#: The two rules whose code reaches judge(), each as its statement ends in requirements.py, and
#: as it ends once rewritten: the scripted judge still answers each.
TELLS_ENDS = '"cancelled, and why when it was not.")'
CONFIRMS_ENDS = '"cancels the order only once they say yes.")'

#: The judge every job names, the scripted one.
JUDGE = {"judge_model": "scripted-judge", "judge_reasoning_effort": "none"}


def _rewritten(package: Path, ends: str) -> None:
    """The rule whose statement ends ``ends`` rewritten in ``package``, the rest of it kept."""
    requirements = package / "requirements.py"
    text = requirements.read_text()
    assert text.count(ends) == 1
    requirements.write_text(text.replace(ends, ends[:-2] + ' It says so plainly.")'))


def _judging(package: Path, run: Path, **given) -> JudgeRequest:
    controls = given.pop("controls", RunControls())
    estimate_only = given.pop("estimate_only", False)
    model = given.pop("model", None) or desk.judge()
    return JudgeRequest(services=in_process.services(),
        settings=JudgeSettings(package=str(package), brief_check_model="none",
                               second_pass_model="none", max_parallelism=1, **JUDGE, **given),
        run_dir=run, into=None, records=PackageRecords.beside(package),
        recorded_runs=run.parent.parent, grant=None,
        clients=ScriptedClients(desk.Customer(), model), observer=Collected(),
        deadline=Deadline(time.monotonic(), 1800.0), controls=controls,
        estimate_only=estimate_only)


def _latest(run: Path) -> dict:
    """The run's report judged last, its own or one written beside it."""
    return max((json.loads(path.read_text()) for path in run.glob("report*.json")),
               key=lambda one: one["judgings"][-1]["judged_at"])


def test_each_job_states_its_own_charge_and_they_add_up_to_what_the_run_cost(
        tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    package = desk.package(tmp_path)
    run = desk.runs_of(tmp_path) / "charged"

    customer = desk.Customer()
    stopped = play(_request(package, run, ScriptedClients(customer, desk.judge()), settings=JUDGE,
                            deadline=Deadline(time.monotonic(), 1800.0, cancel=(
                                customer.stop_once_drawn(desk.drawn(desk.CONVERSATIONS[:2]),
                                                         "stop")))))
    assert stopped.failed and stopped.charged_usd == 0.0
    assert not (run / "report.json").exists()

    resumed = play(_request(package, run, ScriptedClients(
        desk.Customer(desk.CONVERSATIONS[2:]), desk.judge()), settings={"resume": True, **JUDGE}))
    first = _report(run)
    assert not resumed.failed
    assert resumed.charged_usd == first["charges"]["price_usd"] > 0
    assert first["charged"] == {"earlier_usd": 0.0, "this_pass_usd": resumed.charged_usd,
                                "in_all_usd": resumed.charged_usd}
    assert stopped.reports == ()
    assert resumed.reports == (run / "report.json", run / "report.md")
    assert report_to_show(run) == run / "report.json"

    _rewritten(package, TELLS_ENDS)
    tells = judge(_judging(package, run,
                           requirements=["tells_the_customer_whether_it_was_cancelled"]))
    second = _latest(run)
    assert not tells.failed
    # The replies and the first judging were charged by the run: this judging is charged only
    # for the rule it judged anew, on each conversation it reached the judge on. Its report,
    # beside the run's under the changed package, holds that rule alone.
    assert second["charges"]["simulated_user_replies"] == first["charges"][
        "simulated_user_replies"]
    assert second["charges"]["price_usd"] < first["charges"]["price_usd"]
    assert tells.charged_usd == second["re_judged"]["price_usd"] > 0
    assert second["re_judged"]["charged"] == 4
    # The judging under the changed package wrote its report beside the run's, holding the rule
    # it judged and naming the others it left out; it is the report a reader is shown now.
    [written] = [one for one in tells.reports if one.suffix == ".json"]
    assert written != run / "report.json" and json.loads(written.read_text()) == second
    assert second["rules_not_judged"] and report_to_show(run) == written
    assert second["charged"] == {"earlier_usd": first["charged"]["in_all_usd"],
                                 "this_pass_usd": tells.charged_usd,
                                 "in_all_usd": round(resumed.charged_usd + tells.charged_usd, 6)}

    _rewritten(package, CONFIRMS_ENDS)
    adds = judge(_judging(package, run, estimate_only=True)).estimate["estimate"]["price"]
    with pytest.raises(Refusal, match=r"Evenwhen's fee for this judging can come to .*over the price limit"):
        judge(_judging(package, run, controls=RunControls(
            price_limit_usd=round(adds["fee"]["usd_upper_bound"] - 0.001, 6))))
    assert _latest(run) == second

    confirms = judge(_judging(package, run, controls=RunControls(
        price_limit_usd=adds["fee"]["usd_upper_bound"])))
    last = _latest(run)
    assert not confirms.failed
    # The rule judged anew before is answered by the reply kept for it, so only the other is
    # charged, on the three conversations it reached the judge on.
    assert [one["requirement"] for one in last["conversations"][1]["re_judged"]["requirements"]
            ] == ["cancels_only_once_the_customer_confirms"]
    assert last["re_judged"]["charged"] == 3
    assert confirms.charged_usd == last["re_judged"]["price_usd"] <= adds["fee"]["usd_upper_bound"]
    charged = [stopped.charged_usd, resumed.charged_usd, tells.charged_usd, confirms.charged_usd]
    assert last["charged"]["in_all_usd"] == round(sum(charged), 6)
    assert last["charged"]["in_all_usd"] == round(
        first["charges"]["price_usd"] + second["re_judged"]["price_usd"]
        + last["re_judged"]["price_usd"], 6)
    assert json.loads((run / "lineage.json").read_text())["receipt"].get("price_limit") is None


def test_a_sampled_judging_is_held_to_its_limit_as_a_whole_one_is(tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    package = desk.package(tmp_path)
    run = desk.runs_of(tmp_path) / "sampled"
    assert not play(_request(package, run, ScriptedClients(desk.Customer(), desk.judge()),
                             settings=JUDGE)).failed
    sample = choose_pairs(ChooseRequest(reading_pages=reading_pages.written, package=str(package), runs=[str(run)],
                                        table=package / "labels.jsonl", observer=Collected(),
                                        choice=PairChoice(sample=2)))["sample"]
    adds = judge(_judging(package, run, selection=sample,
                          estimate_only=True)).estimate["estimate"]["price"]
    assert adds["held_usd"] == 0.0 and adds["fee"]["usd_upper_bound"] > 0
    reports = sorted(path.name for path in run.glob("report*.json"))
    with pytest.raises(Refusal, match=r"Evenwhen's fee for this judging can come to .*over the price limit"):
        judge(_judging(package, run, selection=sample, controls=RunControls(
            price_limit_usd=round(adds["fee"]["usd_upper_bound"] - 0.001, 6))))
    assert sorted(path.name for path in run.glob("report*.json")) == reports

    statements = [one.statement for one in load(package, with_dry_run=False).requirements]
    sampled = judge(_judging(package, run, selection=sample,
                             controls=RunControls(price_limit_usd=adds["fee"]["usd_upper_bound"]),
                             model=Judge(*((one, (), no_breach("Kept.")) for one in statements))))
    assert not sampled.failed
    [written] = [json.loads(path.read_text()) for path in run.glob("report*.json")
                 if path.name not in reports]
    assert sampled.charged_usd == written["sample_charge"]["price_usd"] > 0
    assert sampled.charged_usd <= adds["fee"]["usd_upper_bound"]
    assert written["charged"]["this_pass_usd"] == sampled.charged_usd


def test_a_report_waiting_on_an_answers_files_prompts_is_not_shown_on_its_own(tmp_path,
                                                                             monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    package = desk.package(tmp_path)
    run = desk.runs_of(tmp_path) / "waiting"
    assert not play(_request(package, run, ScriptedClients(desk.Customer(), desk.judge()),
                             settings=JUDGE)).failed
    assert report_to_show(run) == run / "report.json"
    waiting = json.loads((run / "report.json").read_text())
    (run / "report.json").write_text(json.dumps({**waiting, "pending": 1}))
    assert report_to_show(run) is None
