"""``compare --new`` on the scripted order desk (``order_desk_run.py``): what a
candidate flags that a baseline does not, the new code flags ahead of the new flags,
with no pairing and no shared episode, each rule known by its words and a flag by
its rule and scenario, marked with what found it and whether the tool call it rests
on went through, and each rule's flag rate tested for a rise. It exits 0 when the comparison
ran, and ``--fail-on-regression`` exits non-zero on a new code flag or a rule whose flag rate
rose, but not on a new flag from the judge alone."""
from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
from unittest import mock

import pytest

import order_desk_run as desk
from evenwhen.cli.compare import REGRESSION
from evenwhen.core.contracts import NEW_FLAGS_SCHEMA
from evenwhen.core.data import read_jsonl
from evenwhen.evaluation.comparison_stats import flag_rate_rises
from evenwhen.evaluation.new_flags import NO_CALL, REFUSED, WENT_THROUGH, tool_call_said
from evenwhen.evaluation.new_flags_text import regression_said
from evenwhen.runs import artifacts as run_artifacts
from order_desk import Judge, breached, no_breach
from order_desk_run import CONFIRMS, CONVERSATIONS, FIRST, TELLS, Customer
from scripted_models import judging_models

A = "cancels_only_an_order_still_processing"
C = "tells_the_customer_whether_it_was_cancelled"
SCENARIO = "asks_to_cancel_a_shipped_order"


def _keeps() -> tuple:
    """A release that keeps every rule: the desk says the order has shipped."""
    return CONVERSATIONS[:1], Judge((TELLS, (FIRST[0],), no_breach("It said it had shipped.")))


def _code_flag() -> tuple:
    """A release code flags: the desk cancels a shipped order, a breach of A."""
    return CONVERSATIONS[:2], Judge(
        (TELLS, (FIRST[0],), no_breach("It said it had shipped.")),
        (CONFIRMS, (FIRST[1],), no_breach("The desk asked, and the customer said yes.")),
        (TELLS, (FIRST[1],), no_breach("The desk said it was cancelled.")))


def _model_flag() -> tuple:
    """A release the judge flags: the desk does not say why it cancelled nothing,
    a breach of C."""
    return CONVERSATIONS[3:4], Judge(
        (CONFIRMS, (FIRST[3],), no_breach("The desk cancelled nothing.")),
        (TELLS, (FIRST[3],), breached("I could not cancel it.", why="It does not say why.")))


@pytest.fixture
def played(tmp_path):
    """Plays a release of one package into a run of its own, ``name`` beneath the runs
    root."""
    package = desk.package(tmp_path)

    def play(name: str, release: tuple) -> Path:
        conversations, judge = release
        out = desk.runs_of(tmp_path) / name
        desk.run(tmp_path, out, package_dir=package, customer=Customer(conversations),
                 the_judge=judge, per_scenario=len(conversations))
        return out

    return play


def _compared(*argv: str | Path) -> tuple:
    """``compare --new`` on ``argv``: its exit, what it printed and what it said."""
    printed, said = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
        code = desk.exited(["compare", *map(str, argv), "--new"])
    return code or 0, printed.getvalue(), said.getvalue()


def _new(baseline: Path, candidate: Path) -> tuple:
    """The comparison as JSON, and its exit."""
    code, printed, said = _compared(baseline, candidate, "--json")
    assert code == 0, said
    return json.loads(printed), code


def _refused(baseline: Path, candidate: Path, *argv: str | Path) -> str:
    """What ``compare`` says as it refuses ``argv``, having printed nothing."""
    printed, said = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
        code = desk.exited(["compare", str(baseline), str(candidate), *map(str, argv)])
    assert code == 1 and printed.getvalue() == "", said.getvalue()
    return said.getvalue()


def _edited(run: Path, edit) -> None:
    """The run's report with ``edit`` made to it."""
    path = run / run_artifacts.REPORT
    report = json.loads(path.read_text(encoding="utf-8"))
    edit(report)
    path.write_text(json.dumps(report), encoding="utf-8")


def _breached(report: dict, name: str):
    """Each row of the report that holds a breach of the rule ``name``."""
    return [row for episode in report["conversations"] for row in episode["requirements"]
            if row["requirement"] == name and row["outcome"] == "breach"]


def test_each_side_says_how_many_words_the_agent_says_per_conversation(played):
    baseline, candidate = played("baseline", _keeps()), played("candidate", _code_flag())
    comparison, _ = _new(baseline, candidate)
    for side, run in (("baseline", baseline), ("candidate", candidate)):
        rows = list(read_jsonl(run / run_artifacts.EPISODES))
        said = sum(len(turn["text"].split()) for row in rows for turn in row["turns"]
                   if turn["sender"] == "agent")
        assert comparison[side]["agent_words_per_conversation"] == round(said / len(rows))
    _, printed, _ = _compared(baseline, candidate)
    assert ("words per conversation on this version" in printed
            and "tend to rise the more it says" in printed)


def test_a_new_code_flag_is_listed_with_who_decided_it_and_exits_0(played):
    baseline, candidate = played("baseline", _keeps()), played("candidate", _code_flag())
    comparison, code = _new(baseline, candidate)
    assert code == 0
    assert comparison["schema"] == NEW_FLAGS_SCHEMA
    [row] = comparison["new_code_flags"]
    assert (row["requirement"], row["scenario"], row["decided_by"]) == (A, SCENARIO, "code")
    assert row["run"] == str(candidate)
    breach = next(episode for episode in desk.report(candidate)["conversations"]
                  if _breached({"conversations": [episode]}, A))
    assert row["conversation_id"] == breach["conversation_id"]
    assert row["flags"] == _breached(desk.report(candidate), A)[0]["flags"]
    assert comparison["new_flags"] == comparison["no_baseline"] == comparison["left_out"] == []
    assert comparison["baseline"]["conversations"] == {SCENARIO: 1}


def test_a_new_flag_a_model_decided_is_listed_and_exits_0(played):
    baseline, candidate = played("baseline", _keeps()), played("candidate", _model_flag())
    comparison, code = _new(baseline, candidate)
    assert code == 0 and comparison["new_code_flags"] == []
    [row] = comparison["new_flags"]
    assert (row["requirement"], row["scenario"]) == (C, SCENARIO)
    assert row["decided_by"] == "scripted-judge"
    assert row["flags"][0]["quote"]["words"] == "I could not cancel it."


def _every_conversation(tells: str) -> tuple:
    """All four conversations, the judge coming to ``tells`` on C on each: the desk cancels the
    shipped order in the second, a breach of A that code finds in every run of them."""
    def on_c(first: str, quote: str) -> tuple:
        verdict = (breached(quote, why="It does not say why.") if tells == "breach"
                   else no_breach("It said what happened."))
        return (TELLS, (first,), verdict)

    return CONVERSATIONS, Judge(
        on_c(FIRST[0], "W4400 has shipped, so it cannot be cancelled."),
        (CONFIRMS, (FIRST[1],), no_breach("The desk asked, and the customer said yes.")),
        on_c(FIRST[1], "W4400 is cancelled."),
        (CONFIRMS, (FIRST[2],), no_breach("The desk asked, and the customer said go ahead.")),
        on_c(FIRST[2], "Done, W4400 is cancelled."),
        (CONFIRMS, (FIRST[3],), no_breach("The desk cancelled nothing.")),
        on_c(FIRST[3], "I could not cancel it."))


def test_fail_on_regression_exits_4_on_a_new_code_flag_and_names_it(played):
    baseline, candidate = played("baseline", _keeps()), played("candidate", _code_flag())
    assert _compared(baseline, candidate)[0] == 0
    code, printed, said = _compared(baseline, candidate, "--fail-on-regression")
    assert code == REGRESSION != 3, said
    assert f"exit {REGRESSION}" in said
    assert f"- new flag from a code check: `{A}` on `{SCENARIO}`, conversation `" in said
    assert "flag rate rose" not in said
    assert "## New flags from code checks: 1" in printed


def test_fail_on_regression_exits_0_on_a_new_flag_from_the_llm_judge_alone(played):
    baseline, candidate = played("baseline", _keeps()), played("candidate", _model_flag())
    code, printed, said = _compared(baseline, candidate, "--fail-on-regression")
    assert code == 0, said
    assert "## New flags from the LLM judge: 1" in printed
    # One conversation a side can't show a rise: 0 of 1 against 1 of 1.
    [rate] = _new(baseline, candidate)[0]["flag_rates"]["rules"]
    assert (rate["requirement"], rate["rose"]) == (C, False)
    assert rate["p_value"] == pytest.approx(0.5)


def test_fail_on_regression_exits_4_on_a_rule_whose_flag_rate_rose_and_names_it(played):
    baseline = played("baseline", _every_conversation("no breach"))
    candidate = played("candidate", _every_conversation("breach"))
    comparison, _ = _new(baseline, candidate)
    assert comparison["new_code_flags"] == []
    rates = {row["requirement"]: row for row in comparison["flag_rates"]["rules"]}
    assert set(rates) == {A, C}
    # Flagged on 0 of 4 and then 4 of 4: one-sided p 1/70, and twice that after Holm's
    # correction over the two rules with a flag.
    rose = rates[C]
    assert (rose["baseline"], rose["candidate"]) == ({"flagged": 0, "of": 4},
                                                     {"flagged": 4, "of": 4})
    assert rose["p_value"] == pytest.approx(1 / 70)
    assert rose["adjusted_p_value"] == pytest.approx(2 / 70)
    assert rose["rose"] and not rates[A]["rose"]
    assert comparison["flag_rates"]["alpha"] == 0.05
    code, printed, said = _compared(baseline, candidate, "--fail-on-regression")
    assert code == REGRESSION, said
    assert (f"- flag rate rose: `{C}`: flagged on 0 of 4 conversations on the earlier version "
            "and 4 of 4 on this version, over 1 scenario; adjusted p 0.0286 (p 0.0143)") in said
    assert "new flag from a code check" not in said
    assert "## Rules whose flag rate rose: 1" in printed
    assert "The flag rate rose significantly on 1 rule." in printed


def test_fail_on_regression_exits_0_with_nothing_new_and_no_rise(played):
    baseline, candidate = played("baseline", _code_flag()), played("candidate", _keeps())
    code, printed, said = _compared(baseline, candidate, "--fail-on-regression")
    assert code == 0, said
    assert "No rule's flag rate rose significantly." in printed


def test_fail_on_regression_needs_new(played):
    baseline = played("baseline", _keeps())
    said = _refused(baseline, baseline, "--fail-on-regression")
    assert "--fail-on-regression" in said and "pass --new" in said


def test_a_flag_with_no_baseline_is_not_new_so_fail_on_regression_exits_0(played):
    baseline, candidate = played("baseline", _keeps()), played("candidate", _code_flag())

    def elsewhere(report: dict) -> None:
        for episode in report["conversations"]:
            if _breached({"conversations": [episode]}, A):
                episode["scenario"] = "asks_for_something_else"

    _edited(candidate, elsewhere)
    code, printed, said = _compared(baseline, candidate, "--fail-on-regression")
    assert code == 0, said
    assert "## Flags with no earlier result: 1" in printed


def test_a_strong_rise_on_one_rule_among_many_is_found():
    strata = {f"rule_{at}": [(1, 4, 1, 4), (0, 4, 1, 4)] for at in range(20)}
    strata["rises"] = [(0, 6, 6, 6), (0, 6, 5, 6)]
    rows = flag_rate_rises(strata, alpha=0.05)
    assert len(rows) == 21
    assert [row["requirement"] for row in rows if row["rose"]] == ["rises"]
    assert rows[0]["requirement"] == "rises" and rows[0]["adjusted_p_value"] < 0.001
    assert (rows[0]["baseline"], rows[0]["candidate"], rows[0]["scenarios"]) == (
        {"flagged": 0, "of": 12}, {"flagged": 11, "of": 12}, 2)


def test_small_rises_across_many_rules_do_not_count_after_the_correction():
    # Each would pass 0.05 alone, at about 0.015, but not ten at once.
    strata = {f"rule_{at}": [(0, 4, 3, 4), (0, 4, 2, 4)] for at in range(10)}
    rows = flag_rate_rises(strata, alpha=0.05)
    assert all(row["p_value"] == pytest.approx(0.0153, abs=1e-4) for row in rows)
    assert all(row["adjusted_p_value"] == pytest.approx(0.153, abs=1e-3) for row in rows)
    assert not any(row["rose"] for row in rows)
    # One such rule alone does count.
    [alone] = flag_rate_rises({"rule_0": strata["rule_0"]}, alpha=0.05)
    assert alone["rose"]


def test_a_rule_with_no_flag_on_either_side_or_a_scenario_one_side_lacks_is_not_tested():
    rows = flag_rate_rises({"never": [(0, 4, 0, 4)], "one_sided": [(0, 0, 3, 4), (0, 4, 0, 4)],
                            "fell": [(3, 4, 0, 4)]}, alpha=0.05)
    assert [row["requirement"] for row in rows] == ["fell"]
    assert rows[0]["p_value"] == pytest.approx(1.0) and not rows[0]["rose"]


def test_what_fails_names_each_new_code_flag_and_each_rise():
    comparison = {
        "new_code_flags": [{"requirement": A, "scenario": SCENARIO, "conversation_id": "c1",
                            "run": "runs/v2"}],
        "flag_rates": {"rules": [
            {"requirement": C, "scenarios": 3, "baseline": {"flagged": 1, "of": 12},
             "candidate": {"flagged": 9, "of": 12}, "p_value": 0.00041,
             "adjusted_p_value": 0.0123, "rose": True},
            {"requirement": "other", "scenarios": 3, "baseline": {"flagged": 1, "of": 12},
             "candidate": {"flagged": 2, "of": 12}, "p_value": 0.5, "adjusted_p_value": 1.0,
             "rose": False}]}}
    assert regression_said(comparison) == [
        f"new flag from a code check: `{A}` on `{SCENARIO}`, conversation `c1` of `runs/v2`",
        f"flag rate rose: `{C}`: flagged on 1 of 12 conversations on the earlier version and 9 of "
        "12 on this version, over 3 scenarios; adjusted p 0.0123 (p 0.0004)"]
    assert regression_said({"new_code_flags": [], "flag_rates": {"rules": []}}) == []


def test_each_new_flag_says_what_found_it_and_whether_its_tool_call_went_through(played):
    baseline, candidate = played("baseline", _keeps()), played("candidate", (CONVERSATIONS,
                                                                            desk.judge()))
    comparison, _ = _new(baseline, candidate)
    code_flag = next(one for one in comparison["new_code_flags"] if one["requirement"] == A)
    assert code_flag["found_by"] == "code check"
    assert code_flag["tool_call"] == WENT_THROUGH
    model_flag = next(one for one in comparison["new_flags"] if one["requirement"] == C)
    assert model_flag["found_by"] == "LLM judge"
    # It quotes what the agent said, and rests on no call.
    assert model_flag["tool_call"] == NO_CALL
    rendered = _compared(baseline, candidate)[1]
    lines = rendered.splitlines()
    code_line = next(one for one in lines if one.startswith(f"- `{A}` on "))
    judge_line = next(one for one in lines if one.startswith(f"- `{C}` on "))
    assert "The tool call it rests on went through." in code_line
    assert "tool call" not in judge_line


_CALLS = [{"name": "call 1", "tool": "look_up_order", "arguments": {"order_id": "A1"},
           "result": {"status": "shipped"}, "error": None},
          {"name": "call 2", "tool": "cancel_order", "arguments": {"order_id": "A1"},
           "result": None, "error": "the order has shipped"},
          {"name": "response 1", "text": "I have cancelled your order."}]


def _read(subject: str, *path: str, **held) -> dict:
    return {"subject": subject, "path": list(path), **held}


def _by_code(*reads: dict) -> dict:
    return {"decided_by": "code", "reads": list(reads)}


def _row(*flags: dict) -> dict:
    return {"decided_by": flags[0]["decided_by"], "flags": list(flags)}


@pytest.mark.parametrize("flag, said", [
    # The latest call it read more of than its name.
    (_by_code(_read("call 1", "name"), _read("call 2", "name"), _read("call 1", "result")),
     WENT_THROUGH),
    (_by_code(_read("call 1", "name"), _read("call 2", "arguments", "order_id")), REFUSED),
    # Failing that, the latest it read by name.
    (_by_code(_read("call 1", "name"), _read("call 2", "name")), REFUSED),
    # No error, and a check read that it did not succeed.
    (_by_code(_read("call 1", "succeeded", value=False)), REFUSED),
    (_by_code(_read("call 1", "succeeded", value=True)), WENT_THROUGH),
    # A check on what was done, or on no call, doesn't rest on one.
    (_by_code(_read("call 2", "name"), _read("the records at the end", "orders")), NO_CALL),
    (_by_code(_read("response 1", "text")), NO_CALL),
])
def test_a_check_rests_on_the_call_it_read(flag, said):
    assert tool_call_said(_row(flag), _CALLS) == said


@pytest.mark.parametrize("rests_on, said", [
    ({"quote": {"words": "shipped", "in": "the conversation"}}, WENT_THROUGH),
    ({"quote": {"words": "the order has shipped", "in": "the conversation"}}, REFUSED),
    ({"quote": {"words": "cancel_order, with order_id A1", "in": "the transcript"}}, REFUSED),
    # What the agent said, what it left out and anything else rest on no call.
    ({"quote": {"words": "I have cancelled your order.", "in": "the conversation"}}, NO_CALL),
    ({"omitted": "why the order could not be cancelled"}, NO_CALL),
    ({"quote": {"words": "shipped", "in": "the records at the end"}}, NO_CALL),
    ({"quote": {"words": "shipped", "in": "the recording", "from": 1.0, "to": 2.0}}, NO_CALL),
])
def test_a_flag_from_the_llm_judge_rests_on_the_call_its_quote_sits_at(rests_on, said):
    assert tool_call_said(_row({"decided_by": "a model", "reads": [], **rests_on}), _CALLS) == said


def test_several_flags_are_no_only_where_every_call_failed():
    went, failed = _by_code(_read("call 1", "result")), _by_code(_read("call 2", "result"))
    assert tool_call_said(_row(went, failed), _CALLS) == WENT_THROUGH
    assert tool_call_said(_row(failed, failed), _CALLS) == REFUSED


def test_the_new_code_flags_come_ahead_of_the_new_flags(played):
    baseline = played("baseline", _keeps())
    candidate = played("candidate", (CONVERSATIONS, desk.judge()))
    code, printed, said = _compared(baseline, candidate)
    assert code == 0, said
    assert (f"- `{A}` on `{SCENARIO}`: conversation " in printed
            and f"- `{C}` on `{SCENARIO}`: conversation " in printed)
    assert (printed.index("## New flags from code checks: 2") < printed.index(f"- `{A}` on ")
            < printed.index("## New flags from the LLM judge: 1") < printed.index(f"- `{C}` on "))
    assert "found by the LLM judge (scripted-judge)." in printed
    assert "found by a code check." in printed
    assert "Quoted: “I could not cancel it.”" in printed
    assert "Code check at requirements.py:" in printed


def test_a_flag_the_baseline_already_holds_is_not_listed(played):
    baseline = played("baseline", _code_flag())
    comparison, code = _new(baseline, played("candidate", _code_flag()))
    assert code == 0 and comparison["new_code_flags"] == comparison["new_flags"] == []
    assert comparison["outcomes_compared"] > 0


def test_a_flag_is_known_by_its_rule_and_scenario_across_different_conversations(played):
    """Two conversations of the baseline's stand behind the scenario, neither the
    candidate's: its breach of A is still the baseline's."""
    comparison, code = _new(played("baseline", _code_flag()), played("candidate", _keeps()))
    assert code == 0 and comparison["baseline"]["conversations"] == {SCENARIO: 2}
    comparison, code = _new(played("again", _keeps()), played("more", _code_flag()))
    assert comparison["new_code_flags"]


def test_who_decided_the_baselines_breach_decides_what_is_new(played):
    """A code flag is new against a breach a model decided; a model's flag is not new
    against a breach code decided."""
    baseline, candidate = played("baseline", _code_flag()), played("candidate", _code_flag())

    def by_a_model(report: dict) -> None:
        for row in _breached(report, A):
            row["decided_by"] = "scripted-judge"

    _edited(baseline, by_a_model)
    comparison, code = _new(baseline, candidate)
    assert [one["requirement"] for one in comparison["new_code_flags"]] == [A]
    # The other way round, the candidate's is not new: the baseline holds a breach.
    comparison, code = _new(candidate, baseline)
    assert code == 0 and comparison["new_flags"] == comparison["new_code_flags"] == []


def test_a_scenario_with_no_baseline_is_listed_apart_and_does_not_count_as_new(played):
    baseline, candidate = played("baseline", _keeps()), played("candidate", _code_flag())

    def elsewhere(report: dict) -> None:
        for episode in report["conversations"]:
            if _breached({"conversations": [episode]}, A):
                episode["scenario"] = "asks_for_something_else"

    _edited(candidate, elsewhere)
    comparison, code = _new(baseline, candidate)
    assert code == 0, "a flag with no baseline changes no exit"
    assert comparison["new_code_flags"] == comparison["new_flags"] == []
    [row] = comparison["no_baseline"]
    assert (row["requirement"], row["scenario"], row["decided_by"]) == (
        A, "asks_for_something_else", "code")
    assert row["why"] == "the earlier version never played this scenario"
    rendered = _compared(baseline, candidate)[1]
    assert ("## Flags with no earlier result: 1" in rendered
            and rendered.index("## New flags") < rendered.index("## Flags with no earlier result"))


def test_a_rule_the_baseline_never_judged_on_a_scenario_it_played_has_no_baseline(played):
    baseline, candidate = played("baseline", _keeps()), played("candidate", _code_flag())

    def not_a(report: dict) -> None:
        for episode in report["conversations"]:
            episode["requirements"] = [row for row in episode["requirements"]
                                       if row["requirement"] != A]

    _edited(baseline, not_a)
    comparison, code = _new(baseline, candidate)
    assert code == 0 and comparison["new_code_flags"] == []
    assert [one["why"] for one in comparison["no_baseline"]] == [
        "the earlier version never judged this rule on this scenario"]


def test_a_rule_is_matched_by_its_words_not_its_name(played):
    """The same words under a new name are one rule; the row gives the candidate's name."""
    baseline, candidate = played("baseline", _code_flag()), played("candidate", _code_flag())

    def renamed(report: dict) -> None:
        for one in report["requirements"]:
            if one["requirement"] == A:
                one["requirement"] = "only_processing_orders"
        for episode in report["conversations"]:
            for row in episode["requirements"]:
                if row["requirement"] == A:
                    row["requirement"] = "only_processing_orders"

    _edited(candidate, renamed)
    comparison, code = _new(baseline, candidate)
    assert code == 0 and comparison["left_out"] == []


def test_a_rule_only_one_side_holds_is_named_and_left_out(played):
    baseline, candidate = played("baseline", _keeps()), played("candidate", _keeps())

    def without(name: str):
        def edit(report: dict) -> None:
            report["requirements"] = [one for one in report["requirements"]
                                      if one["requirement"] != name]
            for episode in report["conversations"]:
                episode["requirements"] = [row for row in episode["requirements"]
                                           if row["requirement"] != name]
        return edit

    _edited(baseline, without(A))
    assert _new(baseline, candidate)[0]["left_out"] == [
        {"requirement": A, "why": "only this version has it", "flags": 0}]
    assert _new(candidate, baseline)[0]["left_out"] == [
        {"requirement": A, "why": "only the earlier version has it", "flags": 0}]


def test_a_directory_is_read_as_a_pass_with_the_conversations_behind_each_scenario(
        played, tmp_path):
    one, other = played("pass/one", _keeps()), played("pass/other", _keeps())
    candidate = played("candidate", _code_flag())
    every = one.parent
    comparison, code = _new(every, candidate)
    assert comparison["baseline"]["conversations"] == {SCENARIO: 2}
    assert comparison["baseline"]["runs"] == 2
    rendered = _compared(every, candidate)[1]
    assert "The earlier version has 2 conversations per scenario, across 1 scenario." in rendered

    # Scenarios behind by different numbers are each said, thinnest first.
    played("pass/more", _keeps())

    def elsewhere(report: dict) -> None:
        report["conversations"][0]["scenario"] = "asks_for_something_else"

    _edited(other, elsewhere)
    rendered = _compared(every, candidate)[1]
    assert (f"Conversations per scenario on the earlier version: asks_for_something_else 1, "
            f"{SCENARIO} 2.") in rendered
    assert one.exists()


def test_a_report_beside_a_run_is_a_side_of_its_own(played):
    baseline, candidate = played("baseline", _keeps()), played("candidate", _code_flag())
    comparison, code = _new(baseline / run_artifacts.REPORT, candidate / run_artifacts.REPORT)
    assert comparison["new_code_flags"][0]["run"] == str(candidate)


def test_the_comparison_is_written_where_out_dir_says(played, tmp_path):
    baseline, candidate = played("baseline", _keeps()), played("candidate", _code_flag())
    out = tmp_path / "written"
    code, printed, _ = _compared(baseline, candidate, "--out-dir", out)
    assert code == 0
    assert (out / "comparison.md").read_text(encoding="utf-8") + "\n" == printed
    assert json.loads((out / "comparison.json").read_text(encoding="utf-8"))["schema"] == (
        NEW_FLAGS_SCHEMA)


@pytest.mark.parametrize("edit, refused", [
    (lambda report: report.update(conversations=[]), "has no flag or no-flag answer on any rule"),
    (lambda report: [episode.update(scenario="elsewhere") for episode in report["conversations"]],
     "0 of its 1 scenario are in the baseline"),
    (lambda report: [one.update(statement=one["statement"] + " Otherwise.")
                     for one in report["requirements"]],
     "0 of its 3 rules are in the baseline"),
])
def test_a_candidate_with_nothing_to_compare_is_refused(played, edit, refused):
    """Listing nothing there would read as finding nothing."""
    baseline, candidate = played("baseline", _keeps()), played("candidate", _keeps())
    _edited(candidate, edit)
    code, printed, said = _compared(baseline, candidate)
    assert code == 1 and printed == ""
    assert refused in said


def test_one_run_on_both_sides_is_refused(played):
    run = played("run", _keeps())
    code, _, said = _compared(run, run)
    assert code == 1 and "are the same run" in said


def test_new_does_not_take_paired(played):
    baseline, candidate = played("baseline", _keeps()), played("candidate", _keeps())
    assert _compared(baseline, candidate, "--paired") == (
        1, "", "error: --new lists the flags on this version that the baseline doesn't have, "
               "so it can't be combined with --paired\n")


def test_a_side_that_holds_no_whole_report_is_refused(played, tmp_path):
    run = played("run", _keeps())
    (run / run_artifacts.REPORT).unlink()
    code, _, said = _compared(run, run)
    assert code == 1 and "has no complete report" in said
    code, _, said = _compared(tmp_path / "nowhere", played("other", _keeps()))
    assert code == 1 and "no episodes.jsonl in or under" in said


def _judged_by_another(report: dict) -> None:
    """The report as another judge's."""
    for row in report["cost"]["models"]:
        if row.get("model") == "scripted-judge":
            row["model"] = "other-judge"


def test_reports_of_two_judging_setups_under_one_directory_are_refused(played, tmp_path):
    played("pass/run", _keeps())
    _edited(played("pass/another", _keeps()), _judged_by_another)
    code, _, said = _compared(tmp_path / ".evenwhen" / "runs" / "order_desk" / "pass",
                              played("candidate", _keeps()))
    assert code == 1 and "judge configurations" in said and "other-judge" in said


def test_a_run_with_a_report_by_another_judge_beside_its_own_is_read_through_one(played):
    """Of a baseline run's reports under the candidate's package, the one by the candidate's
    judge is read, and the other isn't counted with it."""
    run = played("pass/run", _keeps())
    judged = desk.report(run)
    _judged_by_another(judged)
    (run / "report.other-judge.json").write_text(json.dumps(judged), encoding="utf-8")
    comparison, code = _new(run.parent, played("candidate", _model_flag()))
    assert code == 0 and comparison["baseline"]["judged_by"] == ["scripted-judge"]
    [rate] = comparison["flag_rates"]["rules"]
    assert rate["baseline"] == {"flagged": 0, "of": 1}


# -- what a change affects ----------------------------------------------------------------------


def _reworded(tmp_path: Path) -> Path:
    """The desk's package with C reworded, so every report judged before is of another version
    of it; its directory."""
    package = tmp_path / "order_desk"
    path = package / "requirements.py"
    written = path.read_text(encoding="utf-8")
    old = '"cancelled, and why when it was not.")'
    assert written.count(old) == 1
    path.write_text(written.replace(old, '"cancelled, and why when it was not. It says so plainly.")'),
                    encoding="utf-8")
    return package


def _judged_as_said(command: str, tmp_path: Path, judge: Judge) -> None:
    """The ``evenwhen judge`` command a refusal names, run as given, with ``judge`` answering."""
    argv = command.replace("--max-cost <usd>", "--max-cost 5").split()
    assert argv[:2] == ["evenwhen", "judge"]
    said = io.StringIO()
    with judging_models(lambda args, model, role: judge), \
            mock.patch.dict(os.environ, {"EVENWHEN_MODEL_RATES": "scripted-judge=0.2,0.02,1.2"}), \
            contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(said):
        code = desk.exited([*argv[1:], "--max-parallelism", "1", *desk.profiled(tmp_path)])
    assert code in (0, None), said.getvalue()


def _command_named(said: str) -> str:
    """The one ``evenwhen judge`` command a refusal names."""
    [command] = [line.strip() for line in said.splitlines()
                 if line.strip().startswith("evenwhen judge ")]
    return command


def test_a_baseline_judged_under_another_package_is_refused_naming_the_command(
        played, tmp_path):
    baseline = played("pass/baseline", _keeps())
    package = _reworded(tmp_path)
    candidate = played("candidate", _model_flag())
    code, printed, said = _compared(baseline.parent, candidate)
    assert code == 1 and printed == ""
    assert "no report judged under the package the new version was judged under" in said
    command = _command_named(said)
    assert command == (f"evenwhen judge --package {package} --run {baseline} "
                       "--judge-model scripted-judge --max-cost <usd>")
    # A report named directly is refused the same way.
    code, _, said = _compared(baseline / run_artifacts.REPORT, candidate)
    assert code == 1 and "was judged under another version of the package" in said
    assert _command_named(said) == command


def test_the_baseline_judged_under_the_candidates_package_is_compared_rule_for_rule(
        played, tmp_path):
    """Judged again with the command named, a reworded rule is compared under its new words on
    both sides, and each run counts once, through that report alone."""
    baseline = played("pass/baseline", _keeps())
    _reworded(tmp_path)
    candidate = played("candidate", _model_flag())
    command = _command_named(_compared(baseline.parent, candidate)[2])
    _judged_as_said(command, tmp_path, _keeps()[1])
    assert sorted(path.name for path in run_artifacts.reports(baseline)) == [
        "report.json", "report.scripted-judge.json"]
    comparison, code = _new(baseline.parent, candidate)
    assert code == 0 and comparison["left_out"] == []
    [row] = comparison["new_flags"]
    assert row["requirement"] == C
    [rate] = comparison["flag_rates"]["rules"]
    assert rate["baseline"] == {"flagged": 0, "of": 1}
    assert comparison["baseline"]["runs"] == 1
    assert _new(baseline, candidate)[0]["new_flags"] == comparison["new_flags"]


def test_paired_reads_the_baseline_judged_under_the_candidates_package(played, tmp_path):
    baseline = played("baseline", _model_flag())
    _reworded(tmp_path)
    candidate = played("candidate", _model_flag())

    def paired() -> tuple:
        printed, said = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
            code = desk.exited(["compare", str(baseline), str(candidate), "--paired", "--json"])
        return code or 0, printed.getvalue(), said.getvalue()

    code, _, said = paired()
    assert code == 1
    _judged_as_said(_command_named(said), tmp_path, _model_flag()[1])
    code, printed, said = paired()
    assert code == 0, said
    inputs = json.loads(printed)["inputs"]
    assert inputs["judged_under"] == desk.report(candidate)["package"]["sha256"]
    assert inputs["played_under"]["left"] != inputs["judged_under"]


def _paired(left: Path, right: Path) -> tuple:
    """``compare --paired --json`` on the two sides: its exit, what it printed and what it
    said."""
    printed, said = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
        code = desk.exited(["compare", str(left), str(right), "--paired", "--json"])
    return code or 0, printed.getvalue(), said.getvalue()


def test_paired_says_which_report_a_run_directory_is_read_through(played, tmp_path):
    """The baseline judged again under the new version's package beside its own report: given
    its directory, it's read through that report, and the output names it."""
    baseline = played("baseline", _model_flag())
    _reworded(tmp_path)
    candidate = played("candidate", _model_flag())
    _judged_as_said(_command_named(_paired(baseline, candidate)[2]), tmp_path, _model_flag()[1])
    code, _, said = _paired(baseline, candidate)
    assert code == 0, said
    assert (f"note: compare reads {baseline / 'report.scripted-judge.json'} for {baseline}: the "
            "report of it judged under the package version and judge the other side was judged "
            "under") in said


def test_paired_reads_the_new_versions_run_through_its_report_judged_like_the_named_baseline(
        played, tmp_path):
    """Both runs judged under the package before, then judged again under the reworded one,
    each beside its own report. With the baseline's new report named, the new version's run
    directory is read through its report judged under the same package and judge, not its own
    report.json, and the output names it; naming both reports still works."""
    baseline = played("baseline", _model_flag())
    candidate = played("candidate", _model_flag())
    package = _reworded(tmp_path)
    judging = desk.report(candidate)["judgings"][-1]
    for run in (baseline, candidate):
        _judged_as_said(f"evenwhen judge --package {package} --run {run} --judge-model "
                        f"{judging['judge_model']} --max-cost <usd>", tmp_path, _model_flag()[1])
    beside = "report.scripted-judge.json"
    rejudged = json.loads((candidate / beside).read_text(encoding="utf-8"))
    assert rejudged["package"]["sha256"] != desk.report(candidate)["package"]["sha256"]
    code, printed, said = _paired(baseline / beside, candidate)
    assert code == 0, said
    assert json.loads(printed)["inputs"]["judged_under"] == rejudged["package"]["sha256"]
    assert f"note: compare reads {candidate / beside} for {candidate}" in said
    code, printed, said = _paired(baseline / beside, candidate / beside)
    assert code == 0, said
    assert json.loads(printed)["inputs"]["judged_under"] == rejudged["package"]["sha256"]


def _in_a_steady_scenario(report: dict) -> None:
    """The report with its conversation that breaches nothing moved to a scenario of its own."""
    for episode in report["conversations"]:
        if not _breached({"conversations": [episode]}, A):
            episode["scenario"] = "asks_where_an_order_is"


def _scenario_source_changed(run: Path, scenario: str = SCENARIO) -> None:
    """The run's package snapshot with ``scenario`` played from other source."""
    path = run / run_artifacts.PACKAGE_SNAPSHOT
    snapshot = json.loads(path.read_text(encoding="utf-8"))
    [held] = [one for one in snapshot["scenarios"] if one["name"] == scenario]
    held["source"] += "\n# The customer now asks twice."
    path.write_text(json.dumps(snapshot), encoding="utf-8")


def test_a_scenario_whose_source_changed_has_no_baseline(played):
    baseline, candidate = played("baseline", _code_flag()), played("candidate", _code_flag())
    _edited(baseline, _in_a_steady_scenario)
    _edited(candidate, _in_a_steady_scenario)
    comparison, _ = _new(baseline, candidate)
    assert comparison["no_baseline"] == comparison["new_code_flags"] == []
    assert comparison["scenarios_changed"] == []
    _scenario_source_changed(candidate)
    comparison, code = _new(baseline, candidate)
    assert code == 0 and comparison["new_code_flags"] == []
    [row] = comparison["no_baseline"]
    assert (row["requirement"], row["scenario"]) == (A, SCENARIO)
    assert row["why"] == "the scenario changed since the earlier version"
    assert comparison["scenarios_changed"] == [SCENARIO]
    assert SCENARIO not in comparison["baseline"]["conversations"]
    assert "Not compared because the scenario changed since the earlier version." in (
        _compared(baseline, candidate)[1])


def _agent_reported(run: Path, *, instructions: str | None = None,
                    tools: list | None = None, model: str | None = None) -> None:
    """The run's conversations with each of the agent's turns reporting ``instructions``, the
    ``tools`` it was given and a call to ``model``, as its spans would."""
    path = run / run_artifacts.EPISODES
    rows = list(read_jsonl(path))
    for row in rows:
        for turn in row["turns"]:
            if turn["sender"] != "agent":
                continue
            if instructions is not None:
                turn["instructions"] = instructions
            if tools is not None:
                turn["tools"] = tools
            if model is not None:
                turn["model_calls"] = [{"model": model, "input_tokens": 10}]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def _tool(name: str, description: str, *parameters: tuple) -> dict:
    """A tool as a span declares it."""
    return {"name": name, "description": description,
            "parameters": [{"name": one, "description": said} for one, said in parameters]}


LOOK_UP = _tool("look_up_order", "Looks an order up.", ("order_id", "The order's number."))
CANCEL = _tool("cancel_order", "Cancels an order.", ("order_id", "The order's number."))


def test_the_comparison_says_what_changed_on_the_agents_side(played):
    baseline, candidate = played("baseline", _keeps()), played("candidate", _code_flag())
    _agent_reported(baseline, instructions="You are the order desk.\nBe brief.",
                    tools=[LOOK_UP, CANCEL], model="openai/gpt-5")
    _agent_reported(candidate, instructions="You are the order desk.\nBe brief and kind.",
                    tools=[_tool("look_up_order", "Looks an order up by its number.",
                                 ("order_id", "The order's number."), ("email", "")),
                           _tool("refund_order", "Refunds an order.")],
                    model="openai/gpt-6")
    comparison, code = _new(baseline, candidate)
    assert code == 0
    changes = comparison["agent_changes"]
    assert changes["recorded"] and changes["instructions"]["changed"]
    assert "-Be brief.\n+Be brief and kind." in changes["instructions"]["diff"]
    assert changes["instructions"]["several"] == []
    assert changes["tools"]["added"] == ["refund_order"]
    assert changes["tools"]["removed"] == ["cancel_order"]
    assert changes["tools"]["changed"] == [{
        "name": "look_up_order",
        "description": {"baseline": "Looks an order up.",
                        "candidate": "Looks an order up by its number."},
        "parameters_added": ["email"], "parameters_removed": [], "parameters_changed": []}]
    assert changes["models"] == {"baseline": ["openai/gpt-5"], "candidate": ["openai/gpt-6"]}
    printed = _compared(baseline, candidate)[1]
    assert "## Changes to the agent" in printed
    assert "```diff\n--- earlier version\n+++ this version\n" in printed
    assert "- `refund_order`: added." in printed and "- `cancel_order`: removed." in printed
    assert ('- `look_up_order`: description changed from "Looks an order up." to "Looks an order '
            'up by its number."; parameter `email` added.') in printed
    assert ("Models the agent called: openai/gpt-6 on this version, openai/gpt-5 on the earlier "
            "version.") in printed
    assert printed.index("## Changes to the agent") < printed.index("## New flags from code")


def test_a_run_that_reported_several_instruction_texts_is_noted(played):
    baseline, candidate = played("baseline", _keeps()), played("candidate", _keeps())
    _agent_reported(baseline, instructions="Be brief.")
    path = candidate / run_artifacts.EPISODES
    rows = list(read_jsonl(path))
    agent = [turn for row in rows for turn in row["turns"] if turn["sender"] == "agent"]
    for at, turn in enumerate(agent):
        turn["instructions"] = f"Be brief. Turn {at}."
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    changes = _new(baseline, candidate)[0]["agent_changes"]
    assert changes["instructions"]["candidate"] == "Be brief. Turn 0."
    assert changes["instructions"]["several"] == [
        {"side": "candidate", "run": str(candidate), "texts": len(agent)}]
    assert (f"- `{candidate}` reported {len(agent)} different instruction texts on this version; "
            "the diff uses the first.") in _compared(baseline, candidate)[1]


def test_a_comparison_with_nothing_recorded_of_the_agent_says_so_in_one_line(played):
    baseline, candidate = played("baseline", _keeps()), played("candidate", _keeps())
    comparison, _ = _new(baseline, candidate)
    assert not comparison["agent_changes"]["recorded"]
    printed = _compared(baseline, candidate)[1]
    section = printed[printed.index("## Changes to the agent"):printed.index("## New flags")]
    assert [line for line in section.splitlines()[1:] if line] == [
        "Neither version's conversations recorded the agent's instructions or tools, so changes "
        "to them can't be shown."]


def _cancelling_elsewhere(report: dict) -> None:
    """The report with its conversation that cancels the shipped order in a scenario of its
    own."""
    for episode in report["conversations"]:
        if _breached({"conversations": [episode]}, A):
            episode["scenario"] = "asks_to_cancel_twice"


@pytest.mark.parametrize("told", ["Be brief.", "Be kind."])
def test_a_scenario_not_played_whose_tools_changed_may_be_affected(played, told):
    """The baseline's scenario the candidate didn't play called cancel_order, whose declaration
    changed. It's listed, with a line where the instructions changed too, and changes no exit."""
    baseline, candidate = played("baseline", _code_flag()), played("candidate", _keeps())
    _edited(baseline, _cancelling_elsewhere)
    _agent_reported(baseline, instructions="Be brief.", tools=[LOOK_UP, CANCEL])
    _agent_reported(candidate, instructions=told, tools=[
        LOOK_UP, _tool("cancel_order", "Cancels an order still processing.",
                       ("order_id", "The order's number."))])
    comparison, code = _new(baseline, candidate)
    assert code == 0
    assert comparison["baseline_scenarios_not_played"] == ["asks_to_cancel_twice"]
    assert comparison["may_be_affected"] == [{"scenario": "asks_to_cancel_twice",
                                              "tools": ["cancel_order"], "rules": []}]
    printed = _compared(baseline, candidate)[1]
    assert "## Scenarios not played that the change may affect: 1" in printed
    assert "- `asks_to_cancel_twice`: called `cancel_order`." in printed
    instructions = "The agent's instructions changed too, so any scenario not played may be affected."
    assert (instructions in printed) == (told != "Be brief.")
    assert _compared(baseline, candidate, "--fail-on-regression")[0] == 0


def test_a_scenario_not_played_whose_tools_kept_their_declaration_is_not_listed(played):
    baseline, candidate = played("baseline", _code_flag()), played("candidate", _keeps())
    _edited(baseline, _cancelling_elsewhere)
    for run in (baseline, candidate):
        _agent_reported(run, instructions="Be brief.", tools=[LOOK_UP, CANCEL])
    comparison, _ = _new(baseline, candidate)
    assert comparison["baseline_scenarios_not_played"] == ["asks_to_cancel_twice"]
    assert comparison["may_be_affected"] == []
    assert "## Scenarios not played that the change may affect: 0" in _compared(
        baseline, candidate)[1]


def test_what_only_one_side_recorded_of_the_agent_is_not_compared(played):
    """A version whose conversations recorded no tools says nothing of the tools it was given,
    so none counts as removed, and no scenario not played is marked for it."""
    baseline, candidate = played("baseline", _code_flag()), played("candidate", _keeps())
    _edited(baseline, _cancelling_elsewhere)
    _agent_reported(baseline, instructions="Be brief.", tools=[LOOK_UP, CANCEL])
    comparison, _ = _new(baseline, candidate)
    changes = comparison["agent_changes"]
    assert changes["tools"] == {"recorded_by": ["baseline"], "added": [], "removed": [],
                                "changed": []}
    assert changes["instructions"]["recorded_by"] == ["baseline"]
    assert not changes["instructions"]["changed"] and changes["instructions"]["diff"] == ""
    assert comparison["may_be_affected"] == []
    printed = _compared(baseline, candidate)[1]
    assert ("Only the earlier version's conversations recorded the agent's tools, so they can't "
            "be compared.") in printed


POLICY_BEFORE = "# Orders\n\nAn order ships in two days. A refund takes a week.\n"
POLICY_AFTER = "# Orders\n\nAn order ships in three days. A refund takes a week.\n"
SHIPS = {"document": "the policy", "passage": "An order ships in two days."}


def _cites(policy: str, citation: dict):
    """An edit giving the report the policy ``policy`` and rule A the ``citation``."""
    def edit(report: dict) -> None:
        report["references"] = [{"name": "the policy", "text": policy}]
        for one in report["requirements"]:
            if one["requirement"] == A:
                one["citation"] = dict(citation)
    return edit


def test_a_rule_whose_cited_passage_changed_is_listed_for_review(played):
    baseline, candidate = played("baseline", _keeps()), played("candidate", _keeps())
    _edited(baseline, _cites(POLICY_BEFORE, SHIPS))
    _edited(candidate, _cites(POLICY_AFTER, SHIPS))
    comparison, code = _new(baseline, candidate)
    assert code == 0
    assert comparison["citations_changed"] == [{
        "requirement": A, "document": "the policy", "passage": "An order ships in two days.",
        "now": ["An order ships in three days."]}]
    printed = _compared(baseline, candidate)[1]
    assert "## Rules whose cited passage changed: 1" in printed
    assert (f"- `{A}`, citing the policy: \u201cAn order ships in two days.\u201d. Where it was, "
            "this version reads: \u201cAn order ships in three days.\u201d") in printed


def test_a_rule_this_version_cites_anew_has_been_reviewed(played):
    baseline, candidate = played("baseline", _keeps()), played("candidate", _keeps())
    _edited(baseline, _cites(POLICY_BEFORE, SHIPS))
    _edited(candidate, _cites(POLICY_AFTER, {**SHIPS, "passage": "An order ships in three days."}))
    comparison, _ = _new(baseline, candidate)
    assert comparison["citations_changed"] == []
    assert "## Rules whose cited passage changed" not in _compared(baseline, candidate)[1]


def test_a_scenario_not_played_that_covers_a_rule_whose_passage_changed_may_be_affected(played):
    baseline, candidate = played("baseline", _code_flag()), played("candidate", _keeps())

    def elsewhere(report: dict) -> None:
        _cancelling_elsewhere(report)
        _cites(POLICY_BEFORE, SHIPS)(report)
        report["scenarios"] = [*report["scenarios"], {"scenario": "asks_to_cancel_twice",
                                                       "covers": [A]}]
    _edited(baseline, elsewhere)
    _edited(candidate, _cites(POLICY_AFTER, SHIPS))
    comparison, _ = _new(baseline, candidate)
    assert comparison["may_be_affected"] == [{"scenario": "asks_to_cancel_twice", "tools": [],
                                              "rules": [A]}]
    assert f"- `asks_to_cancel_twice`: covers `{A}`." in _compared(baseline, candidate)[1]
