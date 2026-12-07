"""A run held to a limit on its customer's price, through the library: refused before any model
is called where its price can come to more, stopped before a charge that would take it over, and
finished once resumed with a higher limit; and every run played here charged no more than the most
its estimate says its fee can be."""
from __future__ import annotations

import dataclasses
import json
import os
import time
from pathlib import Path

import pytest

import order_desk_scripted as desk
from collected import Collected
from evenwhen.core.json_contracts import canonical_json
from evenwhen.core.pricing import DEFAULT_RATES
from evenwhen.core.refusal import Refusal
from evenwhen.core.report_format import dollars
from evenwhen.core.unfinished import BY_JUDGING, Unfinished
from evenwhen.episodes.deadline import Deadline
from evenwhen.episodes.receiver import Receiver
from evenwhen.evaluation.charged_so_far import played_usd
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.evaluation.price_so_far import price_so_far
from evenwhen.jobs import in_process
from evenwhen.jobs.judge_again import JudgeRequest, JudgeSettings, judge
from evenwhen.jobs.play import play
from evenwhen.jobs.play_settings import PlayRequest, PlaySettings, RunControls
from four_files import variant
from test_library_jobs import ScriptedClients, _apart_from_each_run

#: What the desk adds to every reply, so that each prompt the judge reads on its conversations
#: is long.
PADDING = " We value your custom and thank you for your patience." * 3_000


class Sized:
    """A scripted judge that reports, as each prompt's input tokens, the bytes of what it is
    sent: as many as a model's tokenizer can count."""

    def __init__(self, judge: desk.Judge) -> None:
        self.judge = judge
        self.model = judge.model

    def complete_with_metadata(self, page, *, system, schema, **sent):
        answered = self.judge.complete_with_metadata(page, system=system, schema=schema, **sent)
        size = sum(len(part.encode("utf-8")) for part in (system, page, canonical_json(schema)))
        return dataclasses.replace(answered, input_tokens=size)


def _padded(tmp_path: Path) -> Path:
    """The scripted desk whose every reply ends with :data:`PADDING`."""
    agent = desk.SCRIPTED_AGENT.replace(
        '        text, call = SCRIPT[messages[-1]["text"]]\n',
        '        text, call = SCRIPT[messages[-1]["text"]]\n'
        f'        text += {PADDING!r}\n')
    return variant(tmp_path, files={"agent.py": agent})


def _request(package: Path, run: Path, clients: ScriptedClients, **given) -> PlayRequest:
    settings = given.pop("settings", {})
    given.setdefault("deadline", Deadline(time.monotonic(), 1800.0))
    given.setdefault("services", in_process.services())
    return PlayRequest(
        settings=PlaySettings(package=str(package), agent_version="desk-v1", per_scenario=4,
                              max_parallelism=1, spans_wait_seconds=0, allow_no_spans=True,
                              brief_check_model="none", second_pass_model="none", **settings),
        run_dir=run, records=PackageRecords.beside, recorded_runs=run.parent.parent,
        variables=os.environ.get, grant=None, clients=clients, observer=Collected(),
        spans=lambda wait: Receiver(0, wait).start(), **given)


def _clients() -> ScriptedClients:
    return ScriptedClients(desk.Customer(), Sized(desk.judge()))


def _report(run: Path) -> dict:
    return json.loads((run / "report.json").read_text())


def _without_prompts(value):
    """``value`` without the fingerprint of any prompt it names."""
    if isinstance(value, dict):
        return {key: _without_prompts(one) for key, one in value.items()
                if key not in ("asked", "prompt_sha256")}
    if isinstance(value, list):
        return [_without_prompts(one) for one in value]
    return value


def _compared(report: dict) -> dict:
    """``report`` apart from what differs on every run (:func:`_apart_from_each_run`), the
    fingerprints of its prompts among it, since a prompt shows the time the desk's records were
    read, and apart from its cost."""
    held = _without_prompts(_apart_from_each_run(report))
    held.pop("cost")
    return held


def _trial_calls(run: Path) -> int:
    """How many calls the run's judge made to answer the trial."""
    return sum(1 for line in (run / "call_logs" / "judge.jsonl").read_text().splitlines()
               if json.loads(line).get("trial"))


def _estimated(run: Path) -> dict:
    """The price the run's lineage records it was estimated at before it was played."""
    return json.loads((run / "lineage.json").read_text())["config"]["estimate"]["price"]


def test_a_run_whose_price_can_pass_its_limit_is_refused_before_any_model_is_called(tmp_path):
    package = desk.package(tmp_path)
    run = desk.runs_of(tmp_path) / "limited"
    price = play(_request(package, run, _clients(), estimate_only=True)).estimate
    upper = price["estimate"]["price"]["fee"]["usd_upper_bound"]
    clients = _clients()
    with pytest.raises(Refusal, match=rf"can come to \${upper:.2f}, over the price limit"):
        play(_request(package, run, clients,
                      controls=RunControls(price_limit_usd=round(upper - 0.01, 2))))
    assert clients.asked == []
    assert not run.exists()


def test_a_run_stopped_at_its_limit_is_finished_by_a_higher_one_as_if_given_it_at_first(
        tmp_path, monkeypatch):
    """A fee's upper bound counts every unit the settings allow, so a limit at it is never
    reached; the model's cost, which Evenwhen's service holds beside the fees, can be. Here the
    limit is set two rules short of what the run comes to, past the check that refuses a limit
    under the fee's upper bound, and stops the run before the charge that would pass it."""
    package = _padded(tmp_path)
    runs = desk.runs_of(tmp_path)
    turns = {"max_turns": 6}
    whole = play(_request(package, runs / "whole", _clients(), settings=turns,
                          controls=RunControls(price_limit_usd=10.0)))
    assert not whole.failed
    limit = round(_report(runs / "whole")["charges"]["price_usd"] - 2 * DEFAULT_RATES.rule_judged,
                  6)
    monkeypatch.setattr("evenwhen.jobs.play.refuse_over_the_limit", lambda *given: None)

    asked = _request(package, runs / "stopped", _clients(), settings=turns,
                     controls=RunControls(price_limit_usd=limit))
    stopped = play(asked)
    assert stopped.failed
    assert stopped.unfinished == Unfinished("price_limit", BY_JUDGING)
    # The statement gives the limit as it was set; the command line's text, to the cent.
    assert f"over its {dollars(limit)} limit, so judging stopped" in asked.observer.stated[-1]
    assert (f"run: the next prompt would have taken what this run is charged over its "
            f"${limit:.2f} limit") in asked.observer.statuses()
    summary = json.loads((runs / "stopped" / "lineage.json").read_text())["receipt"]
    assert summary["price_limit"] == {"usd": limit, "not_played": 0, "during": "judging"}
    assert not (runs / "stopped" / "report.json").exists()
    assert price_so_far(runs / "stopped", DEFAULT_RATES,
                        played_usd(runs / "stopped", DEFAULT_RATES)) <= limit
    # A run that wrote no report is charged nothing: the judging that finishes it is charged
    # for the whole run.
    assert stopped.charged_usd == 0.0

    finished = judge(JudgeRequest(services=in_process.services(),
        settings=JudgeSettings(package=str(package), brief_check_model="none",
                               second_pass_model="none", max_parallelism=1),
        run_dir=runs / "stopped", into=None, records=PackageRecords.beside(package),
        recorded_runs=runs.parent, grant=None, clients=_clients(), observer=Collected(),
        deadline=Deadline(time.monotonic(), 1800.0), controls=RunControls(price_limit_usd=10.0)))
    assert not finished.failed
    resumed, uninterrupted = _report(runs / "stopped"), _report(runs / "whole")
    assert resumed["charges"]["price_usd"] > limit
    assert finished.charged_usd == resumed["charged"]["in_all_usd"] == resumed["charges"][
        "price_usd"]
    assert "price_limit" not in resumed["run_summary"]
    assert _compared(resumed) == _compared(uninterrupted)
    # The judging resumed asks the trial again, and nothing else is asked twice.
    assert (resumed["cost"]["calls"] - uninterrupted["cost"]["calls"]
            == _trial_calls(runs / "stopped") - _trial_calls(runs / "whole") > 0)


def test_every_run_played_here_is_charged_no_more_than_its_estimate_says_it_can_be(tmp_path):
    runs = desk.runs_of(tmp_path)
    played = {"plain": (desk.package(tmp_path / "plain"), {}),
              "cut_off": (desk.package(tmp_path / "cut"), {"max_turns": 2}),
              "padded": (_padded(tmp_path / "padded"), {})}
    for name, (package, settings) in played.items():
        customer = desk.Customer([(said,) for said in desk.CUT_OFF]
                                 if settings else desk.CONVERSATIONS)
        judged = Sized(desk.cut_off_judge() if settings else desk.judge())
        result = play(_request(package, runs / name, ScriptedClients(customer, judged),
                               settings=settings))
        assert result.summary is not None, name
        charged = _report(runs / name)["charges"]["price_usd"]
        assert 0 < charged <= _estimated(runs / name)["fee"]["usd_upper_bound"], name
