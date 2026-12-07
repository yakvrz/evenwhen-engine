"""A run charged at a rate card of its own, through the library: its report states the card and
the charges at it, and judging it again without a card charges it at the run's own."""
from __future__ import annotations

import json
import time

import order_desk_scripted as desk
from collected import Collected
from evenwhen.core.pricing import Rates
from evenwhen.episodes.deadline import Deadline
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.jobs import in_process
from evenwhen.jobs.judge_again import JudgeRequest, JudgeSettings, judge
from evenwhen.jobs.play import play
from evenwhen.jobs.play_settings import RunControls
from test_library_jobs import ScriptedClients
from test_the_price_limit import _report, _request

#: A card other than the default one, every rate of it different.
CARD = Rates(simulated_user_reply=0.05, call_minute=0.30, rule_judged=0.01)


def test_a_run_charged_at_its_own_card_states_it_and_is_judged_again_at_it(tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", "scripted-customer=0.2,0.02,0.9;scripted-judge=0.2,0.02,1.2")
    package = desk.package(tmp_path)
    run = desk.runs_of(tmp_path) / "carded"
    played = play(_request(package, run, ScriptedClients(desk.Customer(), desk.judge()),
                           controls=RunControls(rates=CARD)))
    assert not played.failed
    charges = _report(run)["charges"]
    assert charges["rates"] == CARD.recorded()
    assert charges["price_usd"] == round(charges["simulated_user_replies"] * 0.05
                                         + charges["rules_judged"] * 0.01, 6)
    assert json.loads((run / "lineage.json").read_text())["config"]["rates"] == CARD.recorded()

    again = judge(JudgeRequest(services=in_process.services(),
        settings=JudgeSettings(package=str(package), brief_check_model="none",
                               second_pass_model="none", max_parallelism=1),
        run_dir=run, into=None, records=PackageRecords.beside(package),
        recorded_runs=run.parent.parent, grant=None,
        clients=ScriptedClients(desk.Customer(), desk.judge()), observer=Collected(),
        deadline=Deadline(time.monotonic(), 1800.0)))
    assert not again.failed
    judged_again = _report(run)
    assert judged_again["charges"] == charges
    assert judged_again["re_judged"]["price_usd"] == round(
        judged_again["re_judged"]["rules_judged"] * 0.01, 6)
