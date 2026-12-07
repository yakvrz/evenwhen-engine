"""The price of a run before it starts: the estimate works out a likely figure and the most the
run can price at, from its settings alone, and records it in the run's lineage; ``--estimate``
prints the model cost and no price. Every model scripted, nothing spent (``order_desk_run.py``)."""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import order_desk_run as desk
from deadline_run import command, package_of, price_and_shorten
from evenwhen.core.pricing import DEFAULT_RATES
from evenwhen.estimates import token_priors
from evenwhen.estimates.chat import likely_replies
from evenwhen.estimates.price import price_of_a_run
from evenwhen.package.loader import load
from evenwhen.package.running import can_reach_the_judge
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage_schema


@pytest.fixture(autouse=True)
def _priced(monkeypatch):
    price_and_shorten(monkeypatch)


def _ran(*argv: object) -> dict:
    """A command: its exit status, and what it printed on stdout and stderr."""
    printed, said = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
        code = desk.exited([str(one) for one in argv])
    return {"code": code, "stdout": printed.getvalue(), "stderr": said.getvalue()}


def _said(ran: dict) -> list[str]:
    return [line for line in ran["stderr"].splitlines() if not line.startswith(("note", "warning"))]


def _recorded_price(run: Path) -> dict:
    return lineage_schema.load_lineage(run)["config"]["estimate"]["price"]


def test_the_estimate_prints_the_model_cost_and_no_price(tmp_path):
    ran = _ran("run", "--package", package_of(tmp_path), "--out-dir", tmp_path / "run",
               "--agent-version", "v1", "--judge-model", "scripted-judge",
               "--judge-reasoning-effort", "none", "--brief-check-model", "none",
               "--second-pass-model", "none", "--estimate", "--env-file", tmp_path / "absent.env")
    assert ran["code"] in (0, None), ran["stderr"]
    assert _said(ran)[0].startswith("model cost: likely $")
    estimate = json.loads(ran["stdout"].splitlines()[-1])["estimate"]
    assert estimate["cost_usd"]["usd_projected"] > 0
    assert "price" not in estimate
    assert not any(line.startswith("price") for line in _said(ran))
    assert "charge" not in ran["stderr"]


def test_the_price_a_run_records_comes_from_its_settings(tmp_path):
    """Evenwhen's fee at most: conversations x (the most replies the turn limit allows x $0.019) +
    conversations x (rules that can reach the judge x $0.004), and it says what it assumes; the
    models' cost beside it, likely and reserved, with no most."""
    out = desk.runs_of(tmp_path) / "priced"
    played = desk.run(tmp_path, out, per_scenario=2, extra=("--max-turns", "9"))
    package = load(played["package"])
    rules = sum(1 for one in package.host.code.requirements if can_reach_the_judge(one))
    conversations = 2 * len(package.scenarios)
    price = _recorded_price(out)
    assert price["fee"]["usd_upper_bound"] == pytest.approx(
        conversations * 5 * 0.019 + conversations * rules * 0.004)
    assert price["usd_likely"] == pytest.approx(
        price["fee"]["usd_likely"] + price["models"]["usd_likely"])
    assert set(price["models"]) == {"usd_likely", "usd_covered"}
    assert 0 < price["models"]["usd_likely"] <= price["models"]["usd_covered"]
    assert "usd_upper_bound" not in price
    assert price["upper_bound"] == {"simulated_user_replies_a_conversation": 5,
                                    "rules_judged_a_conversation": rules}
    assert price["fee"]["usd_likely"] < price["fee"]["usd_upper_bound"]
    assert "each conversation runs to --max-turns 9, which allows 5 simulated user replies" in (
        price["assumes"])
    assert f"each of the {rules} rules that can reach it" in price["assumes"]
    assert "Code checks are free" in price["assumes"]
    assert 0 < desk.report(out)["charges"]["fee_usd"] <= price["fee"]["usd_upper_bound"]


def test_the_most_a_run_can_price_at_counts_a_long_prompt_as_one_rule(tmp_path):
    """Every rule read costs a rule judged's fee, however long its prompt: a long prompt costs
    more through the model's own charge."""
    package = load(package_of(tmp_path))
    pages = SimpleNamespace(calls=4.0, page=8_000.0, longest=70_000.0)
    price = price_of_a_run(package, pages, DEFAULT_RATES, conversations=2, spoken=False, max_turns=9,
                           max_call_seconds=300.0, replies=6.0)
    most = price["upper_bound"]
    assert price["fee"]["usd_upper_bound"] == pytest.approx(
        price["conversations"] * (most["simulated_user_replies_a_conversation"] * 0.019
                                  + most["rules_judged_a_conversation"] * 0.004))
    assert price["fee"]["usd_likely"] == price["usd_likely"]
    assert price["fee"]["usd_upper_bound"] >= price["usd_likely"]

def test_judging_a_played_run_prints_no_price_and_its_report_records_one(tmp_path):
    """The estimate of judging a played run prints no price, and the report records the price."""
    out = desk.runs_of(tmp_path) / "played"
    played = desk.run(tmp_path, out, extra=("--no-judge",))
    assert _recorded_price(out)["fee"]["usd_upper_bound"] > 0
    argv = ("judge", "--package", played["package"], "--run", out, "--judge-model",
            "scripted-judge", "--judge-reasoning-effort", "none", "--brief-check-model", "none",
            "--second-pass-model", "none", "--env-file", tmp_path / "absent.env", "--estimate")
    ran = _ran(*argv)
    assert ran["code"] in (0, None), ran["stderr"]
    assert _said(ran)[0].startswith("model cost: likely $")
    assert "price" not in json.loads(ran["stdout"].splitlines()[-1])["estimate"]
    assert not (out / run_artifacts.REPORT).exists()
    judged = command(tmp_path, [one if isinstance(one, str) else str(one) for one in argv[:-1]],
                     the_judge=desk.judge())
    assert desk.concluded(judged), judged["stderr"]
    assert desk.report(out)["charges"]["price_usd"] > 0


# -- which rules can reach the judge --------------------------------------------------------


def _rule(body: str, *, beside: str = "") -> object:
    """One rule of a package of its own, by the source of its body."""
    source = f"""
from evenwhen.authoring import check, conversation, judge
{beside}
"""
    held: dict = {}
    exec(compile(source, "<rule>", "exec"), held)  # noqa: S102
    exec(compile(f"def rule():\n{body}", "<rule>", "exec"), held)  # noqa: S102
    return type("Rule", (), {"function": staticmethod(held["rule"])})()


def test_a_body_that_names_judge_can_reach_it_on_some_conversation():
    assert can_reach_the_judge(_rule("    if conversation.calls:\n        judge()\n"))


def test_a_body_of_code_checks_alone_cannot_reach_it():
    assert not can_reach_the_judge(_rule("    check(True)\n"))


def test_a_function_the_body_calls_can_reach_it():
    assert can_reach_the_judge(_rule("    helper()\n", beside="def helper():\n    judge()\n"))
    assert not can_reach_the_judge(_rule("    helper()\n", beside="def helper():\n    check(True)\n"))


def test_a_rule_of_an_adopted_standard_holds_its_body_in_a_closure():
    """A standard's rule is wrapped to pass its parameters, and its body can still reach it."""
    def wrap(body):
        def run():
            body()
        return run

    def reaches():
        from evenwhen.authoring import judge
        judge()

    def checks():
        from evenwhen.authoring import check
        check(True)

    held = type("Requirement", (), {})
    held.function = staticmethod(wrap(reaches))
    assert can_reach_the_judge(held)
    held.function = staticmethod(wrap(checks))
    assert not can_reach_the_judge(held)


def test_a_rule_only_a_real_conversation_reaches_the_judge_on_counts():
    """The dry run's synthetic conversations don't reach it, and a real one can, so the upper bound
    is read from the code."""
    assert can_reach_the_judge(_rule(
        "    if conversation.calls and conversation.calls[0].name == 'a name no tool has':\n"
        "        judge()\n"))


def _conversations(run: Path, replies: list[int], replied: bool = True) -> Path:
    """A run holding written conversations, each with the simulated user's replies given and,
    where ``replied``, an answer of the agent's to each."""
    run.mkdir(parents=True)
    rows = [{"episode": f"{run.name}-{at}", "session_id": f"{run.name}-{at}",
             "turns": [turn for _ in range(count) for turn in (
                 {"sender": "counterpart", "status": "accepted", "text": "Hi."},
                 *([{"sender": "agent", "status": "accepted", "text": "Hello."}]
                   if replied else []))]}
            for at, count in enumerate(replies)]
    (run / run_artifacts.EPISODES).write_text("".join(json.dumps(row) + "\n" for row in rows))
    return run


def test_the_likely_replies_come_from_the_packages_recorded_conversations(tmp_path):
    surveyed = token_priors.HISTORICAL_AVG_CALLS_PER_EPISODE["counterpart"]
    assert likely_replies([], 16)[0] == pytest.approx(min(surveyed, 8))
    assert likely_replies([], 4)[0] == 2
    runs = [_conversations(tmp_path / "one", [4] * 10),
            _conversations(tmp_path / "two", [5] * 10),
            _conversations(tmp_path / "unanswered", [1] * 5, replied=False)]
    likely, said = likely_replies(runs, 16)
    assert likely == pytest.approx((20 * 4.5 + token_priors.PRIOR_WEIGHT_CALLS * surveyed)
                                   / (20 + token_priors.PRIOR_WEIGHT_CALLS))
    assert "the mean of this package's 20 recorded conversations" in said
    assert likely_replies(runs, 6)[0] == pytest.approx(3)
