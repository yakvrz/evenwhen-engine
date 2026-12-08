"""The estimate of a run before it starts: ``--estimate`` prints the model cost, of playing a run
or of judging one already played, and a run records its estimate in its lineage; which rules can
reach the judge; and the likely replies of a conversation. Every model scripted, nothing spent
(``order_desk_run.py``)."""
from __future__ import annotations

import contextlib
import io
import json
import re
from pathlib import Path

import pytest

import order_desk_run as desk
from conftest import write_profile
from deadline_run import command, package_of, price_and_shorten
from evenwhen.estimates import token_priors
from evenwhen.estimates.chat import likely_replies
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


def _unreasoned(tmp_path: Path) -> Path:
    """The scripted profile, its judge reasoning at none."""
    return write_profile(tmp_path / "unreasoned.toml", judge={"reasoning_effort": "none"})


def test_the_estimate_prints_the_model_cost(tmp_path):
    argv = ("run", "--package", package_of(tmp_path), "--out-dir", tmp_path / "run",
            "--agent-version", "v1", "--judge-model", "scripted-judge", "--estimate",
            "--profile", _unreasoned(tmp_path))
    ran = _ran(*argv)
    assert ran["code"] in (0, None), ran["stderr"]
    printed = ran["stdout"].splitlines()
    assert re.fullmatch(r"\d+ conversations? to play", printed[0])
    estimate = json.loads(_ran(*argv, "--json")["stdout"])["estimate"]
    total = next(line.split() for line in printed if line.strip().startswith("total"))
    assert total[1:] == [f"${estimate['cost_usd']['usd_projected']:.4f}",
                         f"${estimate['cost_usd']['usd_reserved']:.4f}"]
    assert estimate["cost_usd"]["usd_projected"] > 0


def test_json_without_estimate_is_refused(tmp_path):
    ran = _ran("run", "--package", package_of(tmp_path), "--out-dir", tmp_path / "run",
               "--agent-version", "v1", "--max-cost", "1", "--json")
    assert ran["code"] not in (0, None)
    assert "--json prints an estimate: pass it with --estimate" in str(ran["code"]) + ran["stderr"]


def test_a_run_records_its_estimate_in_its_lineage(tmp_path):
    out = desk.runs_of(tmp_path) / "estimated"
    desk.run(tmp_path, out, per_scenario=2, extra=("--max-turns", "9"))
    recorded = lineage_schema.load_lineage(out)["config"]["estimate"]
    assert recorded["conversations"] == 2 * len(load(package_of(tmp_path)).scenarios)
    assert 0 < recorded["cost_usd"]["usd_projected"] <= recorded["cost_usd"]["usd_reserved"]


def test_judging_a_played_run_estimates_the_model_cost_and_writes_no_report(tmp_path):
    out = desk.runs_of(tmp_path) / "played"
    played = desk.run(tmp_path, out, extra=("--no-judge",))
    argv = ("judge", "--package", played["package"], "--run", out, "--judge-model",
            "scripted-judge", "--profile", _unreasoned(tmp_path), "--estimate")
    ran = _ran(*argv)
    assert ran["code"] in (0, None), ran["stderr"]
    assert re.fullmatch(r"\d+ conversations? to judge", ran["stdout"].splitlines()[0])
    assert not (out / run_artifacts.REPORT).exists()
    judged = command(tmp_path, [one if isinstance(one, str) else str(one) for one in argv[:-1]],
                     the_judge=desk.judge())
    assert desk.concluded(judged), judged["stderr"]
    assert "usd" in desk.report(out)["cost"]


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
                 {"sender": "simulated_user", "status": "accepted", "text": "Hi."},
                 *([{"sender": "agent", "status": "accepted", "text": "Hello."}]
                   if replied else []))]}
            for at, count in enumerate(replies)]
    (run / run_artifacts.EPISODES).write_text("".join(json.dumps(row) + "\n" for row in rows))
    return run


def test_the_likely_replies_come_from_the_packages_recorded_conversations(tmp_path):
    surveyed = token_priors.HISTORICAL_AVG_CALLS_PER_EPISODE["simulated_user"]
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
