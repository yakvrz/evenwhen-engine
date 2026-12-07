"""A run whose caller charges by use, as the developer's install does: the run is charged at the
fee card the caller gives, its estimate prints and records the price, the fee and the models'
cost apart, and nothing of what Evenwhen's model calls cost it; a report whose cost the judge
gave without money says what the run is charged in the place of its model cost, each
conversation's models' cost as the caller states it; and where the caller states the most it
holds for each unit the run issues, the estimate states the least ceiling the run finishes under
where its fee is what is likely and its models cost no more than the estimate reserves for them."""
from __future__ import annotations

import contextlib
import dataclasses
import io
import json
import math
import re
from typing import Any
from unittest import mock

import pytest

import lab_command
import order_desk_run as desk
import voice_desk
from deadline_run import price_and_shorten, resume, stopped_by_its_deadline
from evenwhen.cli.printed_estimate import price_lines
from evenwhen.core.data import read_jsonl
from evenwhen.core.pricing import Rates
from evenwhen.episodes import attempt_id
from evenwhen.estimates.ceiling import (
    BRIEF_CHECK,
    CALL,
    HEARD,
    REPLY,
    RULE,
    SECOND_PASS,
    with_the_ceiling,
)
from evenwhen.jobs import in_process
from evenwhen.jobs.services import Services
from evenwhen.runs.withheld import cost_without_money

#: A rate card no default comes to.
CARD = Rates(simulated_user_reply=0.03, call_minute=0.25, rule_judged=0.01)


class WithoutMoney:
    """The judge in the engine's process, giving what the run's calls cost without money, as a
    service that charges by use gives it."""

    def __init__(self, judge: Any) -> None:
        self._judge = judge

    def __getattr__(self, name: str) -> Any:
        return getattr(self._judge, name)

    def cost(self, run: str, *, whole_run: bool) -> dict[str, Any]:
        return cost_without_money(self._judge.cost(run, whole_run=whole_run))


#: What the caller says it charged for the model calls of each conversation's play.
PLAYED_MODELS_USD = "0.001234"


def charged_by_use() -> Services:
    built = in_process.services()
    return dataclasses.replace(
        built, rate_card=lambda: CARD,
        judge=lambda asked: WithoutMoney(in_process.judge(asked)),
        model_cost=lambda run: cost_without_money(in_process.model_cost(run)),
        charged=lambda run: [])


def stating_the_models(out: Any) -> Services:
    """:func:`charged_by_use`, the caller stating for each conversation of the run at ``out``
    what it charged for the models of its play, under its first attempt as the service charges
    a reply, and a pass no report of the run records."""

    def charged(run: str) -> list[dict[str, Any]]:
        played = [row["episode"] for row in read_jsonl(out / "episodes.jsonl")]
        return [*({"conversation": attempt_id(one, 1), "judged_in": None, "fee_usd": "0.00",
                   "model_usd": PLAYED_MODELS_USD} for one in played),
                {"conversation": played[0], "judged_in": "2000-01-01T00:00:00Z",
                 "fee_usd": "0.00", "model_usd": "1.00"}]

    return dataclasses.replace(charged_by_use(), charged=charged)


@pytest.fixture(scope="module")
def ran(tmp_path_factory) -> dict[str, Any]:
    tmp_path = tmp_path_factory.mktemp("charged")
    out = desk.runs_of(tmp_path) / "charged"
    package = desk.package(tmp_path)
    with mock.patch.object(lab_command, "services", charged_by_use):
        estimated = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(estimated[0]), contextlib.redirect_stderr(estimated[1]):
            code = desk.exited(["run", "--package", str(package), "--out-dir",
                                str(desk.runs_of(tmp_path) / "estimated"), "--agent-version",
                                "desk-v1", "--env-file", str(tmp_path / "absent.env"),
                                "--estimate"])
        assert code in (0, None), estimated[1].getvalue()
        played = desk.run(tmp_path, out, package_dir=package)
    return {"out": out, "played": played, "stdout": estimated[0].getvalue(),
            "stderr": estimated[1].getvalue()}


def test_the_estimate_prints_the_price_at_the_callers_rate_card(ran):
    said = ran["stderr"]
    assert "\nprice: likely $" in said and "at your rate card" in said
    assert "model cost" not in said and "budget" not in said
    printed = json.loads(ran["stdout"].splitlines()[-1])["estimate"]
    assert set(printed) <= {"price", "conversations", "second_pass"}
    assert "$0.03 each" in printed["price"]["assumes"]
    assert "usd_upper_bound" not in printed["price"]
    assert set(printed["price"]["models"]) == {"usd_likely", "usd_covered"}
    assert printed["price"]["models"]["usd_covered"] >= printed["price"]["models"]["usd_likely"]


@pytest.mark.parametrize(("balance", "warned"), [(1.19, True), (1.2, False), (30.0, False)])
def test_the_balance_is_set_against_the_fee_at_its_most_and_the_models_likely_cost(balance,
                                                                                   warned):
    """The fee's most, $1, with the models' likely cost, $0.20: a balance under $1.20 is warned
    of, whatever a model's reply at its longest could cost."""
    said = "\n".join(price_lines({"usd_likely": 0.5, "fee": {"usd_likely": 0.3,
                                                             "usd_upper_bound": 1.0},
                                  "models": {"usd_likely": 0.2, "usd_covered": 0.3},
                                  "balance_usd": balance}))
    assert ("doesn't cover the fee at its most and the models' likely cost, $1.20 in all"
            in said) is warned
    assert ("models: likely $0.20, as each provider charges for the models the run uses, and the "
            "least ceiling covers them up to $0.30") in said
    assert "price: likely $0.50." in said


def test_the_balance_is_said_to_the_cent_rounded_down():
    said = "\n".join(price_lines({"usd_likely": 0.5, "fee": {"usd_likely": 0.3,
                                                             "usd_upper_bound": 1.0},
                                  "models": {"usd_likely": 0.2, "usd_covered": 0.3},
                                  "balance_usd": 1.199999}))
    assert "Your balance of $1.19 doesn't cover" in said


def test_the_run_is_charged_at_the_callers_rate_card_and_records_only_its_price(ran):
    lineage = json.loads((ran["out"] / "lineage.json").read_text(encoding="utf-8"))
    assert lineage["config"]["rates"] == CARD.recorded()
    assert set(lineage["config"]["estimate"]) <= {"price", "conversations", "second_pass"}
    assert "usd" not in lineage["cost"]
    report = desk.report(ran["out"])
    assert report["charges"]["rates"] == CARD.recorded()
    assert "usd" not in report["cost"] and "billed_from" not in report["cost"]


def test_the_report_says_what_the_run_is_charged_in_the_place_of_its_model_cost(ran):
    report = desk.report(ran["out"])
    rendered = (ran["out"] / "report.md").read_text(encoding="utf-8")
    row = next(line for line in rendered.splitlines() if line.startswith("| Charged |"))
    assert f"${report['charges']['price_usd']:.2f}" in row
    assert "simulated user replies" in row and "rules judged" in row
    assert "Model cost" not in rendered
    assert "usd" not in json.dumps(ran["played"]["printed"]["cost"])


def test_each_conversation_states_the_models_cost_the_caller_charged_beside_its_fee(tmp_path):
    out = desk.runs_of(tmp_path) / "stated"
    with mock.patch.object(lab_command, "services", lambda: stating_the_models(out)):
        desk.run(tmp_path, out)
    report = desk.report(out)
    models = float(PLAYED_MODELS_USD)
    for one in report["conversations"]:
        charge = one["charge"]
        assert charge["model_usd"] == models
        assert charge["price_usd"] == round(charge["fee_usd"] + models, 6)
    total = report["charges"]
    assert total["model_usd"] == round(models * len(report["conversations"]), 6)
    assert total["price_usd"] == round(total["fee_usd"] + total["model_usd"], 6)
    row = next(line for line in (out / "report.md").read_text(encoding="utf-8").splitlines()
               if line.startswith("| Charged |"))
    assert "in Evenwhen's fees" in row and "for the models" in row


def test_a_cost_without_money_keeps_the_calls_and_tokens_of_each_model():
    held = cost_without_money({"usd": 0.1, "why": None, "calls": 3, "billed_from": {},
                               "models": [{"model": "m", "usd": 0.1, "calls": 3}]})
    assert held == {"calls": 3, "models": [{"model": "m", "calls": 3}]}


def test_the_reports_commands_name_no_model_and_its_settings_name_each(ran):
    rendered = (ran["out"] / "report.md").read_text(encoding="utf-8")
    commands = rendered[rendered.index("evenwhen verify"):]

    assert "evenwhen judge --package" in commands and "evenwhen run --package" in commands
    assert re.search(r"--[a-z-]+-model\b", commands) is None
    assert "| Simulated user |" in rendered and "| Judge |" in rendered


class PriceOnly:
    """The estimate in the engine's process, giving a run's figures and a judging's with
    nothing of what the model calls cost, as a service that charges by use gives them."""

    def __init__(self, estimating: Any) -> None:
        self._estimating = estimating

    def __getattr__(self, name: str) -> Any:
        return getattr(self._estimating, name)

    def run(self, request: Any) -> dict[str, Any]:
        return _price_only(self._estimating.run(request))

    def judging(self, request: Any) -> dict[str, Any]:
        return _price_only(self._estimating.judging(request))


def _price_only(figures: dict[str, Any]) -> dict[str, Any]:
    held = figures["estimate"]
    kept = {key: held[key] for key in ("price", "conversations") if key in held}
    if "second_pass" in held:
        kept["second_pass"] = {key: held["second_pass"][key]
                               for key in ("model", "reasoning_effort")}
    if "judging" in held:
        kept["judging"] = {"calls": held["judging"]["calls"]}
    return {"estimate": kept}


def test_a_run_resumed_is_priced_from_estimates_that_hold_no_model_cost(tmp_path, monkeypatch):
    price_and_shorten(monkeypatch)

    def priced_only() -> Services:
        built = charged_by_use()
        return dataclasses.replace(
            built, estimates=lambda runs_root, run: PriceOnly(built.estimates(runs_root, run)))

    out = desk.runs_of(tmp_path) / "resumed"
    with mock.patch.object(lab_command, "services", priced_only):
        stopped_by_its_deadline(tmp_path, out)
        estimated = resume(tmp_path, out, "--estimate")

    assert desk.concluded(estimated), estimated["stderr"]
    price = json.loads(estimated["stdout"].splitlines()[-1])["estimate"]["price"]
    assert price["fee"]["usd_upper_bound"] >= price["fee"]["usd_likely"] > 0
    assert price["usd_likely"] > 0 and "usd_upper_bound" not in price
    assert price["held"]["usd_likely"] > 0


#: What the service is taken to hold for one of each unit, and what the run was charged before a
#: judging of it.
HOLDS = {REPLY: 0.08, RULE: 0.07, BRIEF_CHECK: 0.09, SECOND_PASS: 0.38, HEARD: 0.26, CALL: 2.04}
CHARGED_BEFORE = 0.31


class Holding:
    """The estimate in the engine's process, each price given the least ceiling as a service
    that charges by use gives it, each unit held for :data:`HOLDS`, a judging's run charged
    :data:`CHARGED_BEFORE` before it; the units each estimate sized kept in ``sized``."""

    def __init__(self, estimating: Any, sized: list[dict[str, Any]]) -> None:
        self._estimating, self.sized = estimating, sized

    def __getattr__(self, name: str) -> Any:
        return getattr(self._estimating, name)

    def run(self, request: Any) -> dict[str, Any]:
        figures = self._estimating.run(request)
        figures["estimate"]["price"] = self._held(figures["estimate"]["price"], 0.0)
        return figures

    def price(self, request: Any) -> dict[str, Any]:
        return self._held(self._estimating.price(request), CHARGED_BEFORE)

    def _held(self, price: dict[str, Any], charged: float) -> dict[str, Any]:
        units = price.pop("units")
        self.sized.append(units)
        if not units:
            return price
        unit = max(units, key=HOLDS.__getitem__)
        return with_the_ceiling(price, (unit, HOLDS[unit]), charged)


def _ran(*argv: object) -> dict[str, Any]:
    """A command: its exit status, and what it printed on stdout and stderr."""
    printed, said = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
        code = desk.exited([str(one) for one in argv])
    return {"code": code, "stdout": printed.getvalue(), "stderr": said.getvalue()}


def _holding(sized: list[dict[str, Any]]) -> Services:
    built = charged_by_use()
    return dataclasses.replace(
        built, estimates=lambda runs_root, run: Holding(built.estimates(runs_root, run), sized))


def test_the_least_ceiling_is_the_likely_fee_the_models_reserve_and_the_largest_hold():
    """To the cent above: a run that costs more than is likely in its models, up to what the
    estimate reserves for them, still finishes."""
    price = with_the_ceiling({"usd_likely": 0.195075, "fee": {"usd_likely": 0.1547},
                              "models": {"usd_likely": 0.040375, "usd_covered": 0.07}},
                             (SECOND_PASS, 0.384312), 0.0)
    assert price["least_ceiling_usd"] == 0.61
    assert (price["largest_hold"], price["largest_hold_usd"], price["charged_usd"]) == (
        SECOND_PASS, 0.384312, 0.0)
    assert with_the_ceiling({"usd_likely": 0.2, "fee": {"usd_likely": 0.1},
                             "models": {"usd_likely": 0.1, "usd_covered": 0.1}},
                            (RULE, 0.05), 0.25)["least_ceiling_usd"] == 0.5


def test_the_estimate_of_a_run_says_the_least_ceiling_under_its_price_lines():
    price = with_the_ceiling({"usd_likely": 0.195075, "fee": {"usd_likely": 0.1547,
                                                             "usd_upper_bound": 0.624},
                              "models": {"usd_likely": 0.040375, "usd_covered": 0.07},
                              "likely": {"simulated_user_replies": 7, "rules_judged": 4},
                              "upper_bound": {"simulated_user_replies_a_conversation": 16,
                                              "rules_judged_a_conversation": 2},
                              "conversations": 2, "assumes": "it"}, (SECOND_PASS, 0.38), 0.0)
    said = price_lines(price)
    assert said[-2] == (
        "  ceiling: $0.61 lets the run finish if its fee is what is likely and its models cost no "
        "more than it covers for them: the likely fee, $0.1547, the models up to $0.07, "
        "and $0.38, which Evenwhen holds while the second pass reads a prompt again. "
        "A cheaper --second-pass-model lowers that. A lower ceiling is allowed: the run then "
        "stops before a prompt it has no room for, and --resume or evenwhen judge finishes it "
        "under a higher ceiling")
    assert said[-1].endswith(" and the ceiling that lets the work finish "
                             "estimate.price.least_ceiling_usd.")


def test_the_least_ceiling_of_a_call_run_says_one_call_at_its_longest_and_how_to_lower_it():
    """The least ceiling of a run of calls is mostly one call held at its longest: the line says
    so, in seconds and dollars, names the option that shortens it, and says a lower ceiling is
    allowed."""
    price = with_the_ceiling({"usd_likely": 3.09855, "fee": {"usd_likely": 2.247314,
                                                             "usd_upper_bound": 12.19595},
                              "models": {"usd_likely": 0.851238, "usd_covered": 1.2},
                              "likely": {"seconds": 618, "rules_judged": 48},
                              "upper_bound": {"seconds_a_conversation": 606,
                                              "rules_judged_a_conversation": 15},
                              "conversations": 6, "assumes": "it"}, (CALL, 2.544666), 0.0)
    [line] = [one for one in price_lines(price) if "ceiling:" in one]
    assert line == (
        "  ceiling: $6.00 lets the run finish if its fee is what is likely and its models cost no "
        "more than it covers for them: the likely fee, $2.24731, the models up to $1.20, "
        "and $2.54467, which Evenwhen holds while a call is under way, enough for one "
        "call at its longest, 606 seconds. A lower --max-call-seconds lowers that. A lower "
        "ceiling is allowed: the run then stops before a call it has no room for, and --resume "
        "or evenwhen judge finishes it under a higher ceiling")


def test_the_estimate_of_a_judging_counts_what_the_run_was_charged_before_in_its_ceiling():
    price = with_the_ceiling({"usd_likely": 0.021171, "held_usd": 0.0, "conversations": 2,
                              "fee": {"usd_likely": 0.008, "usd_upper_bound": 0.008},
                              "models": {"usd_likely": 0.013171, "usd_covered": 0.02}},
                             (RULE, 0.07), CHARGED_BEFORE)
    [line] = [one for one in price_lines(price) if "ceiling:" in one]
    assert line == (
        "  ceiling: $0.41 lets the judging finish if its fee is what is likely and its models cost "
        "no more than it covers for them: the $0.31 the run was charged before, the likely "
        "fee, $0.008, the models up to $0.02, and $0.07, which Evenwhen holds while "
        "the judge reads a rule. A cheaper --judge-model lowers that. A lower ceiling is "
        "allowed: the judging then stops before a rule it has no room for, and evenwhen judge "
        "finishes it under a higher ceiling")


@pytest.mark.parametrize(("second_pass", "largest"), [((), SECOND_PASS),
                                                      (("--second-pass-model", "none"), REPLY)])
def test_a_chat_runs_estimate_holds_only_for_the_units_it_issues(tmp_path, second_pass, largest):
    sized: list[dict[str, Any]] = []
    with mock.patch.object(lab_command, "services", lambda: _holding(sized)):
        ran = _ran("run", "--package", desk.package(tmp_path), "--out-dir",
                   desk.runs_of(tmp_path) / "estimated", "--agent-version", "desk-v1",
                   "--env-file", tmp_path / "absent.env", *second_pass, "--estimate")
    assert ran["code"] in (0, None), ran["stderr"]
    [units] = sized
    assert set(units) == {REPLY, RULE, *([SECOND_PASS] if not second_pass else [])}
    assert all(one["input_tokens"] > 0 for one in units.values())
    price = json.loads(ran["stdout"].splitlines()[-1])["estimate"]["price"]
    assert "units" not in price and price["largest_hold"] == largest
    covered = price["fee"]["usd_likely"] + price["models"]["usd_covered"]
    assert price["least_ceiling_usd"] == pytest.approx(
        math.ceil(round((covered + HOLDS[largest]) * 100, 6)) / 100)
    assert "  ceiling: $" in ran["stderr"]


def test_a_resumed_runs_ceiling_counts_what_it_was_charged_and_the_larger_hold(tmp_path,
                                                                               monkeypatch):
    price_and_shorten(monkeypatch)
    sized: list[dict[str, Any]] = []
    out = desk.runs_of(tmp_path) / "resumed"
    stopped_by_its_deadline(tmp_path, out)
    with mock.patch.object(lab_command, "services", lambda: _holding(sized)):
        estimated = resume(tmp_path, out, "--estimate")

    assert desk.concluded(estimated), estimated["stderr"]
    price = json.loads(estimated["stdout"].splitlines()[-1])["estimate"]["price"]
    assert len(sized) == 2
    assert price["charged_usd"] == CHARGED_BEFORE
    largest = max(HOLDS[unit] for units in sized for unit in units)
    assert price["largest_hold_usd"] == largest
    covered = price["fee"]["usd_likely"] + price["models"]["usd_covered"]
    assert price["least_ceiling_usd"] == pytest.approx(
        math.ceil(round((CHARGED_BEFORE + covered + largest) * 100, 6)) / 100)
    assert "the $0.31 the run was charged before, the likely fee" in estimated["stderr"]


def test_a_calls_estimate_holds_for_the_call_and_for_no_simulated_user_reply(tmp_path):
    sized: list[dict[str, Any]] = []
    with mock.patch.object(lab_command, "services", lambda: _holding(sized)):
        ran = _ran("run", "--package", voice_desk.package(tmp_path), "--out-dir",
                   tmp_path / "run", "--agent-version", "desk-v1", "--max-call-seconds", "100",
                   "--env-file", tmp_path / "absent.env", "--estimate")
    assert ran["code"] in (0, None), ran["stderr"]
    [units] = sized
    assert REPLY not in units and units[CALL]["seconds"] == json.loads(
        ran["stdout"].splitlines()[-1])["estimate"]["price"]["upper_bound"]["seconds_a_conversation"]
    assert ("which Evenwhen holds while a call is under way, enough for one call at its longest"
            in ran["stderr"])
