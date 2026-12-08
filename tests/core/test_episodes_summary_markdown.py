"""The episodes summary's markdown: what a reader is told about the episodes a
run played."""
from __future__ import annotations

from evenwhen.core.stage_markdown import write_episodes_summary_markdown


def _turns(turns: int, failed: int = 0, **figures) -> dict:
    """One sender's turns over a run, as the runner's summary counts them."""
    return {"turns": turns, "messages": turns, "done": 0, "failed": failed,
            "episodes_ended_by_its_failure": failed, "failure_reasons": {}, **figures}


SUMMARY = {
    "package_name": "demo", "episodes": 2, "failed_to_run": 0, "faulted": [],
    "agent": {"agent_version": "desk-v1", **_turns(4)},
    "simulated_user": {"model": "fake-model", "provider": {"reasoning_effort": "low"},
                    **_turns(4)},
}


def _rendered(tmp_path, summary) -> str:
    path = tmp_path / "episodes_summary.md"
    write_episodes_summary_markdown(path, summary)
    return path.read_text(encoding="utf-8")


def _with_calls(**calls) -> dict:
    return {**SUMMARY, "agent": {**SUMMARY["agent"], "calls": calls}}


def test_the_page_opens_on_the_counts_and_says_what_played_each_side(tmp_path):
    faulted = {"episode": "episode_002", "scenario": "asks", "error": "KeyError: 'orders'",
               "where": "scenarios.py:9", "failed_attempts": []}
    text = _rendered(tmp_path, {**SUMMARY, "failed_to_run": 1, "faulted": [faulted]})
    assert text.startswith(
        "# Conversations\n\n- package: demo\n- conversations: 2\n- failed to run: 1\n"
        "- not played, their scenario faulted: 1\n"
        "- the agent, version desk-v1: 4 turns, 0 failed\n"
        "- the simulated user, played by the model fake-model, reasoning at low: 4 turns, "
        "0 failed\n")
    assert "## Failed turns" not in text


def test_a_counterpart_whose_provider_records_no_effort_played_without_reasoning(tmp_path):
    text = _rendered(tmp_path, {**SUMMARY, "simulated_user": {"model": "fake-model", **_turns(4)}})
    assert "- the simulated user, played by the model fake-model, without reasoning: " in text


def test_an_unnamed_version_is_said_as_one(tmp_path):
    text = _rendered(tmp_path, {**SUMMARY, "agent": {"agent_version": None, **_turns(2)}})
    assert "- the agent, version (unnamed): 2 turns, 0 failed\n" in text


def test_a_sides_failed_turns_are_counted_by_reason(tmp_path):
    reason = "RuntimeError: the desk answered 500"
    agent = {**SUMMARY["agent"], **_turns(
        3, 2, failure_reasons={reason: 1, "TimeoutError: too slow": 1})}
    text = _rendered(tmp_path, {**SUMMARY, "agent": agent})
    assert "- the agent, version desk-v1: 3 turns, 2 failed" in text
    failed = text[text.index("## Failed turns of the agent"):]
    assert f"- 1 x {reason}" in failed and "- 1 x TimeoutError: too slow" in failed
    assert "## Failed turns of the simulated user" not in text


def test_a_declared_tool_no_episode_called_is_named(tmp_path):
    """A capability the agent never exercised reads exactly like one it
    declined to use in every other figure the run produces, so the page says it
    outright."""
    text = _rendered(tmp_path, _with_calls(
        declared_tools=["book_call", "hand_over"], reported=3, naming_no_declared_tool=1,
        declared_tools_never_called=["book_call"]))
    assert "- the agent's calls: 3, 1 naming no tool agent.py declares" in text
    assert "## Declared tools the agent never called" in text
    assert "- book_call" in text
    assert "- hand_over" not in text
    # and the reader is told both explanations, since the run cannot distinguish them
    assert "no conversation reached the occasion" in text
    assert "the agent cannot perform it" in text


def test_a_run_everything_came_up_in_says_nothing(tmp_path):
    text = _rendered(tmp_path, _with_calls(
        declared_tools=["book_call"], reported=1, naming_no_declared_tool=0,
        declared_tools_never_called=[]))
    assert "never called" not in text


def test_an_agent_that_declares_no_tools_renders_no_calls(tmp_path):
    text = _rendered(tmp_path, SUMMARY)
    assert "never called" not in text and "calls" not in text
