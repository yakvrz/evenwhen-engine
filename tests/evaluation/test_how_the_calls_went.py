"""A spoken run's report says how its calls went, beside execution and
correctness: each figure over every spoken episode played, then by scenario
in the package's order and by manner in the order it declares them; a text
run's report says nothing of it; and ``compare`` sets two runs' figures side
by side."""
from __future__ import annotations

from types import SimpleNamespace

from evenwhen.episodes.reported_system import system_under_test
from evenwhen.evaluation.comparison_text import render_comparison
from evenwhen.evaluation.document import Document, to_markdown
from evenwhen.evaluation.report import compose_report
from evenwhen.evaluation.report_comparison import compare_runs
from evenwhen.evaluation.results_format import Labels
from evenwhen.evaluation.results_overall import quality_metrics

SLOWLY, BRISKLY = "You speak slowly.", "You speak briskly."

#: A package of two scenarios and two manners, as the report reads one.
PACKAGE = SimpleNamespace(
    name="desk", requirements=[], references=[], manners=[SLOWLY, BRISKLY], citations={}, metrics=(),
    scenarios=[SimpleNamespace(name="insists", situation="A customer insists.", covers=()),
               SimpleNamespace(name="asks", situation="A customer asks.", covers=())],
    identity=lambda: {"path": "desk", "sha256": "0" * 64, "files": {}})


def _measures(latency: list[float], talk_share: float) -> dict:
    """An episode's measures, its responses' latency and its talk share
    given, every other measure as on a call where the agent never spoke."""
    sides = {"agent": None, "simulated_user": None}
    return {"response_latency": latency, "talk_over": None,
            "barge_in": {"seconds": [], "spoken_through": 0}, "longest_silence": 1.0,
            "silence_share": 0.2, "talk_share": talk_share, "speech_rate": dict(sides),
            "first_response": None, "duration": 30.0, "simulated_user_transcript_error": None,
            "agent_transcript_error": None, "agent_words_missing": None,
            "loudness": dict(sides), "clipping": dict(sides), "dropouts": {"agent": None}}


def _episode(name: str, scenario: str, manner: str, measures: dict | None = None,
             stop_reason: str = "done") -> dict:
    state = "completed" if stop_reason == "done" else "interrupted"
    return {"scenario": scenario, "conversation_id": name, "manner": manner,
            "execution": {"state": state, "stop_reason": stop_reason, "why": None,
                          "charged_to": None},
            "truncated": None if stop_reason == "done" else {"by": stop_reason, "sender": None,
                                                          "at": 30.0},
            "charge": {"charged": stop_reason == "done", "why": "as the test has it",
                       "seconds": 30, "rules_judged": 0, "fee_usd": 0.1, "price_usd": 0.1},
            "agent": {"model_calls": 0}, "requirements": [],
            **({"metrics": measures} if measures is not None else {})}


def _report(episodes: list) -> dict:
    played = len(episodes)
    return compose_report(package=PACKAGE, episodes=episodes,
                          receipt={"requested": played, "planned": played, "played": played},
                          cost={"usd": 0.0, "calls": 0, "input_tokens": 0, "output_tokens": 0,
                                "models": []},
                          system=system_under_test([]))


SPOKEN = [_episode("e1", "asks", SLOWLY, _measures([0.2, 0.4], 0.5)),
          _episode("e2", "asks", BRISKLY, _measures([1.0], 0.7)),
          _episode("e3", "insists", SLOWLY, _measures([3.0], 0.6), stop_reason="time_limit"),
          _episode("e4", "asks", SLOWLY)]


def _figure(figures: list, name: str) -> dict:
    return next(one for one in figures if one["metric"] == name)


def test_a_spoken_runs_report_says_how_its_calls_went_and_a_text_runs_says_nothing():
    report = _report(SPOKEN)
    measures = report["metrics"]
    assert measures["conversations"] == 3
    assert _figure(measures["figures"], "response_latency") == {
        "metric": "response_latency", "unit": "seconds", "conversations": 3, "items": 4,
        "mean": 1.15, "median": 0.7, "p90": 2.4, "max": 3.0}
    assert _figure(measures["figures"], "talk_share")["median"] == 0.6
    assert [(one["scenario"], one["conversations"]) for one in measures["by_scenario"]] == [
        ("insists", 1), ("asks", 2)]
    assert _figure(measures["by_scenario"][0]["figures"], "response_latency")[
        "max"] == 3.0
    assert [(one["manner"], one["conversations"]) for one in measures["by_manner"]] == [
        (SLOWLY, 2), (BRISKLY, 1)]
    assert [one.get("metrics", {}).get("talk_share") for one in report["conversations"]] == [
        0.5, 0.7, 0.6, None]
    page = to_markdown(Document("t", "b", quality_metrics(measures, Labels())))
    assert page.index("Quality metrics") < page.index("By scenario: insists") < page.index(
        "By scenario: asks") < page.index(f"By manner: {SLOWLY}")
    assert "| `response_latency` | seconds | 1.15 | 0.7 | 2.4 | 3 | 3 | 4 |" in page
    assert "`speech_rate.simulated_user`" in page and "counterpart" not in page
    written = _report([_episode("e5", "asks", None)])
    assert "metrics" not in written and quality_metrics(None, Labels()) == []


def test_compare_sets_the_two_runs_figures_side_by_side():
    left = _report(SPOKEN)
    right = _report([_episode("e1", "asks", SLOWLY, _measures([0.5], 0.4))])
    compared = compare_runs(left, right)
    latency = _figure(compared["metrics"], "response_latency")
    assert latency["left"] == _figure(left["metrics"]["figures"], "response_latency")
    assert (latency["right"]["median"], latency["right"]["conversations"]) == (0.5, 1)
    assert [one["metric"] for one in compared["metrics"]] == [
        one["metric"] for one in left["metrics"]["figures"]]
    rendered = render_comparison(compared)
    assert ("| `response_latency` | seconds | 1.15 / 0.7 / 2.4 / 3 over 3 | "
            "0.5 / 0.5 / 0.5 / 0.5 over 1 |") in rendered
    assert "`speech_rate.simulated_user`" in rendered and "counterpart" not in rendered
    written = _report([_episode("e1", "asks", None)])
    beside_text = compare_runs(left, written)
    assert _figure(beside_text["metrics"], "talk_share")["right"] is None
    assert "| `talk_share` | share of the speech | 0.6 / 0.6 / 0.68 / 0.7 over 3 | — |" in (
        render_comparison(beside_text))
    assert "metrics" not in compare_runs(written, written)
