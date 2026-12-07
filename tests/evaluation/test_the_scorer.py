"""The one scorer (`evaluation/fault_score.py`), on reports made for each case: what
was built says what is caught and what is flagged where nothing was planted, a
catch rests only on what the firing file says, code's and the judge's are never
pooled, did not come up is never kept and a system failure is in no share."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation import untested
from evenwhen.evaluation.digests import requirement_digest
from evenwhen.evaluation.fault_pairs import HeldTwice, triggered_rows
from evenwhen.evaluation.fault_score import gaps, mutation_score, undetected
from evenwhen.evaluation.fault_score_text import _rule_lines, score_lines
from evenwhen.evaluation.fault_triggers import (
    MARKED,
    NOT_MARKED,
    firing_rows,
    read_firing,
    write_triggered,
)
from evenwhen.evaluation.reliability import reliability
from evenwhen.evaluation.reliability_text import render_reliability
from evenwhen.evaluation.report import breach_share
from evenwhen.evaluation.run_conversations import digests_of

FAULT, OTHER = "drops_the_check", "skips_the_quote"
RULE, BY_CODE, ELSEWHERE = "states_the_fee", "checks_the_limit", "keeps_the_tone"
SCENARIO, SECOND = "asks_about_fees", "asks_for_a_refund"
JUDGE = "openai/judge"
SECOND = "openai/second at high"
QUOTE = {"where": "r.py:1", "decided_by": JUDGE, "reads": [], "prompt_sha256": "a" * 64,
         "quote": {"words": "It is free.", "in": "the conversation"}, "said_by": "agent"}
OMISSION = {"where": "r.py:1", "decided_by": JUDGE, "reads": [], "prompt_sha256": "a" * 64,
            "omitted": "the fee"}
CHECK = {"where": "r.py:2", "decided_by": "code", "reads": []}


def _row(rule: str, answer: str | None, by: str = JUDGE, **more: Any) -> dict[str, Any]:
    """One requirement on one episode, as a report holds it: ``answer`` is one of the
    five, ``system failed`` for a page with no answer, ``fault`` for a fault."""
    if answer == "fault":
        return {"requirement": rule, "outcome": None, "flags": [], "asked": [],
                "fault": {"error": "KeyError", "where": "r.py:3"}}
    if answer == "system failed":
        return {"requirement": rule, "outcome": "can't tell", "decided_by": by, "no_answer": True,
                "reason": "its reply could not be read", "flags": [], "asked": []}
    flags = more.pop("flags", [CHECK if by == "code" else QUOTE] if answer == "breach" else [])
    return {"requirement": rule, "outcome": answer, "decided_by": by, "flags": flags,
            "asked": [], **more}


def _rollups(held: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Each requirement's roll-up over the episodes ``held``, as a report holds it: its statement,
    how many conversations it was judged on and how many each answer fell on."""
    rows = [row for episode in held for row in episode["requirements"]]
    return [{"requirement": name, "statement": name, "given": [],
             "conversations": sum(1 for row in rows if row["requirement"] == name),
             "outcomes": {answer: sum(1 for row in rows if row["requirement"] == name
                                      and row["outcome"] == answer)
                          for answer in ("breach", "no breach", "did not come up", "ambiguous",
                                         "can't tell")}}
            for name in sorted({row["requirement"] for row in rows})]


class Desk:
    """Runs made for a case, each a directory holding what a digest is taken of, and
    each with its report."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.judged: list[tuple[str, Path, dict[str, Any]]] = []
        self.made = 0

    def run(self, name: str, episodes: Sequence[Mapping[str, Any]],
            mutant: tuple[str, Sequence[str]] | None = None,
            covers: Mapping[str, Sequence[str]] | None = None) -> Path:
        """A run of ``episodes``, each ``{"scenario", "rows"}``, under one judge, its
        agent the mutant ``(release, breaks)`` where one is given; an episode's agent turn
        has the ``spans`` and the ``fault_ran`` marks it gives, where it gives them."""
        run = self.root / name
        run.mkdir()
        rows, held = [], []
        for episode in episodes:
            self.made += 1
            said = f"conversation {self.made}"
            turn = {"sender": "agent", "status": "accepted", "text": said,
                    **{key: episode[key] for key in ("spans", "fault_ran") if key in episode}}
            rows.append({"episode": said, "scenario": episode["scenario"], "snapshots": 0,
                         "turns": [turn]})
            held.append({"conversation_id": said, "scenario": episode["scenario"], "truncated": None,
                         "requirements": list(episode["rows"])})
        (run / "episodes.jsonl").write_text("".join(json.dumps(one) + "\n" for one in rows))
        scenarios = {one["scenario"] for one in episodes}
        report = {"prompt_version": "evenwhen.prompt.judge.v42",
                  "cost": {"models": [{"stage": "judge", "model": JUDGE}]},
                  "scenarios": [{"scenario": one, "covers": list((covers or {}).get(one, ()))}
                                for one in sorted(scenarios)],
                  "references": [], "conversations": held,
                  "requirements": _rollups(held)}
        if mutant is not None:
            report["mutant"] = {"agent_version": mutant[0], "of": "desk", "breaks": list(mutant[1]),
                                "not_played": 0}
        self.judged.append((name, run, report))
        return run

    def again(self, name: str, of: str, answers: Sequence[Sequence[Mapping[str, Any]]],
              judge: str = JUDGE) -> Path:
        """A run holding the conversations of the run ``of`` judged anew, each given its
        rows by ``answers``, under ``judge``."""
        run = self.root / name
        run.mkdir()
        (run / "episodes.jsonl").write_text((self.root / of / "episodes.jsonl").read_text())
        first = next(report for held, _, report in self.judged if held == of)
        held = [{**episode, "requirements": list(rows)}
                for episode, rows in zip(first["conversations"], answers, strict=False)]
        self.judged.append((name, run, {
            **first, "cost": {"models": [{"stage": "judge", "model": judge}]},
            "conversations": held, "requirements": _rollups(held)}))
        return run

    def score(self, firing: Mapping[tuple[str, str], str] | None = None,
              set_aside: Sequence[str] = (), rules: Sequence[str] = (RULE, BY_CODE, ELSEWHERE),
              answers: Mapping[tuple[str, str], str] | None = None) -> dict[str, Any]:
        """The score, with :data:`SECOND` named to read flags again where ``answers`` holds what
        it answered, each by the conversation's digest and the rule's name."""
        said = {pair: {"triggered": fired, "read_from": "its log"}
                for pair, fired in (firing or {}).items()}
        read = None if answers is None else {
            (digest, requirement_digest(rule, [])): {"value": value}
            for (digest, rule), value in answers.items()}
        [score] = mutation_score(self.judged, rules, said, set_aside, resamples=200, seed="0",
                                 kept_by=None if answers is None else SECOND, answers=read)
        return score

    def digests(self, name: str) -> list[str]:
        return list(digests_of(self.root / name).values())


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path)


def _episodes(rule: str, answers: Sequence[str], by: str = JUDGE,
              scenario: str = SCENARIO) -> list[dict[str, Any]]:
    return [{"scenario": scenario, "rows": [_row(rule, answer, by)]} for answer in answers]


def _fired(desk: Desk, name: str, rule: str, states: Sequence[str]) -> dict[tuple[str, str], str]:
    return {(digest, rule): state for digest, state in zip(desk.digests(name), states, strict=True)}


# -- the cases the figures must not fall for -----------------------------------------------------


def test_a_judge_that_flags_everything_catches_all_and_the_clean_desk_shows_no_difference(desk):
    desk.run("fault", _episodes(RULE, ["breach"] * 5), (FAULT, [RULE]))
    desk.run("clean", _episodes(RULE, ["breach"] * 8))
    score = desk.score(_fired(desk, "fault", RULE, ["yes"] * 5))
    assert (score["judge"]["detected"], score["judge"]["of"]) == (5, 5)
    [rule] = score["clean"]["rules"]
    assert (rule["flags"], rule["share"]["lowest"], rule["share"]["highest"]) == (8, 1.0, 1.0)
    # The same rule and scenario, side by side: every flag on both, so no lift.
    [row] = score["rows"]
    assert (row["detected_by_judge"], row["played"]) == (5, 5)
    assert row["clean"] == {"played": 8, "flags": 8, "code_flags": 0, "judge_flags": 8}
    table = "\n".join(score_lines(score))
    assert f"| {FAULT} | {RULE} | {SCENARIO} | 5 | 5 / 0 / 0 | 0 | 5 |" in table
    assert "8 of 8 |" in table


def test_a_judge_that_flags_nothing_catches_none_and_codes_catches_stay(desk):
    desk.run("fault", [*_episodes(RULE, ["no breach"] * 4),
                       *_episodes(BY_CODE, ["breach"] * 3, by="code")], (FAULT, [RULE, BY_CODE]))
    digests = desk.digests("fault")
    firing = {**{(one, RULE): "yes" for one in digests[:4]},
              **{(one, BY_CODE): "yes" for one in digests[4:]}}
    score = desk.score(firing)
    assert (score["judge"]["detected"], score["judge"]["of"], score["judge"]["no_breach"]) == (
        0, 4, 4)
    assert (score["code"]["detected"], score["code"]["of"]) == (3, 3)
    # Kept apart: nothing in the figures pools the two into one catch figure.
    assert "detected" not in score and "score" not in score
    assert score["judge"]["rate"] == 0


def test_only_code_catching_leaves_the_judges_line_saying_nothing_was_asked(desk):
    desk.run("fault", _episodes(BY_CODE, ["breach", "breach", "no breach"], by="code"),
             (FAULT, [BY_CODE]))
    score = desk.score(_fired(desk, "fault", BY_CODE, ["yes"] * 3))
    assert (score["code"]["detected"], score["code"]["of"]) == (2, 3)
    assert (score["judge"]["detected"], score["judge"]["of"], score["judge"]["rate"]) == (0, 0, None)
    lines = "\n".join(score_lines(score))
    assert ("- The LLM judge: not measured, because no injected fault is known to have triggered "
            "where it could detect one.") in lines
    assert "- Code checks: detected 2 of 3 pairs where the fault triggered, on 1 fault and 1 scenario." in lines


def test_every_firing_state_on_one_fault_and_a_flag_where_it_did_not_fire_is_no_catch(desk):
    desk.run("fault", _episodes(RULE, ["breach", "no breach", "breach", "no breach", "breach",
                                       "no breach", "breach"]), (FAULT, [RULE]))
    digests = desk.digests("fault")
    firing = {(digests[0], RULE): "yes", (digests[1], RULE): "yes",
              (digests[2], RULE): "no", (digests[3], RULE): "no",
              (digests[4], RULE): "unknown", (digests[5], RULE): "unknown"}
    # The seventh has no row at all.
    score = desk.score(firing)
    [row] = score["rows"]
    assert row["triggered"] == {"yes": 2, "no": 2, "unknown": 3}
    assert (row["detected_by_judge"], row["detected_by_code"]) == (1, 0)
    assert (score["judge"]["detected"], score["judge"]["of"]) == (1, 2)
    # A flag where it is known not to have fired counts for nothing and is said.
    assert (score["not_triggered"]["pairs"], score["not_triggered"]["flags"]) == (2, 1)
    assert (score["trigger_unknown"]["pairs"], score["trigger_unknown"]["flags"]) == (3, 2)
    assert row["by_trigger"]["no"]["judge_flags"] == 1
    assert row["by_trigger"]["unknown"]["judge_flags"] == 2
    lines = "\n".join(score_lines(score))
    assert ("- Not triggered: 2 pairs, on 1 fault and 1 scenario: 1 flagged. None counts as a "
            "detection.") in lines
    assert "- Trigger unknown: 3 pairs, on 1 fault and 1 scenario: 0 flagged by code checks, 2 " in (
        lines)
    [fault] = score["faults"]
    assert (fault["triggered"], fault["detected"], fault["never_triggered"]) == (2, 1, False)
    assert [one["requirement"] for one in fault["missed_in"]] == [RULE]


def test_did_not_come_up_is_never_counted_as_kept_in_any_share(desk):
    desk.run("clean", [*_episodes(RULE, ["breach"]), *_episodes(RULE, ["no breach"]),
                       *_episodes(RULE, ["did not come up"] * 6),
                       *_episodes(RULE, ["did not come up"], by="code")])
    score = desk.score()
    [rule] = score["clean"]["rules"]
    assert (rule["played"], rule["did_not_come_up"]) == (9, 7)
    assert rule["came_up"] == {"by_code": 0, "by_model": 2}
    assert rule["share"]["came_up"] == 2 and rule["share"]["lowest"] == 0.5
    pooled = score["clean"]["pooled"]
    assert (pooled["flags"], pooled["came_up"], pooled["rate"]) == (1, 2, 0.5)
    # A fault's did not come up is a miss where it fired, and never a keep.
    desk.run("fault", _episodes(RULE, ["did not come up", "breach"]), (FAULT, [RULE]))
    score = desk.score(_fired(desk, "fault", RULE, ["yes", "yes"]))
    assert (score["judge"]["detected"], score["judge"]["of"]) == (1, 2)
    assert score["judge"]["did_not_come_up"] == 1 and score["judge"]["no_breach"] == 0


def test_set_aside_gives_the_figures_with_and_without_the_runs_named(desk):
    desk.run("development", _episodes(RULE, ["breach", "breach"]), (FAULT, [RULE]))
    desk.run("confirmed", _episodes(RULE, ["no breach"] * 3), (FAULT, [RULE]))
    desk.run("clean_development", _episodes(RULE, ["breach"] * 2))
    desk.run("clean", _episodes(RULE, ["no breach"] * 4))
    firing = {**_fired(desk, "development", RULE, ["yes"] * 2),
              **_fired(desk, "confirmed", RULE, ["yes"] * 3)}
    score = desk.score(firing, set_aside=("development", "clean_development"))
    assert (score["judge"]["detected"], score["judge"]["of"]) == (2, 5)
    assert score["clean"]["rules"][0]["flags"] == 2
    without = score["without"]
    assert without["runs"] == ["development", "clean_development"]
    assert (without["judge"]["detected"], without["judge"]["of"]) == (0, 3)
    assert without["clean"]["rules"][0]["flags"] == 0
    assert without["clean"]["conversations"] == 4 and score["clean"]["conversations"] == 6
    lines = "\n".join(score_lines(score))
    assert "**Without the runs set aside** (development, clean_development):" in lines
    assert "without" not in desk.score(firing)


def test_a_system_failure_is_left_out_of_every_share_and_counted_on_its_own(desk):
    desk.run("fault", _episodes(RULE, ["breach", "system failed", "fault"]), (FAULT, [RULE]))
    desk.run("clean", _episodes(RULE, ["breach", "no breach", "system failed", "fault"]))
    score = desk.score(_fired(desk, "fault", RULE, ["yes"] * 3))
    assert (score["judge"]["detected"], score["judge"]["of"]) == (1, 1)
    assert score["system_failed"]["pairs"] == 2
    [row] = score["rows"]
    assert row["by_trigger"]["yes"]["system_failed"] == 2
    [rule] = score["clean"]["rules"]
    assert (rule["played"], rule["system_failed"], rule["share"]["came_up"]) == (4, 2, 2)
    assert rule["share"]["lowest"] == 0.5
    pooled = score["clean"]["pooled"]
    assert (pooled["came_up"], pooled["flags"]) == (2, 1)
    assert "- System failed: 2 pairs, on 1 fault and 1 scenario. Left out of every rate." in (
        "\n".join(score_lines(score)))


# -- what else the figures hold -------------------------------------------------------------------


def test_the_judges_interval_is_clustered_by_fault(desk):
    """Ten pairs on each of two faults, one caught whole and one not: the interval
    resamples the two faults, so it spans what ten independent pairs would not."""
    desk.run("detected", _episodes(RULE, ["breach"] * 10), ("detected", [RULE]))
    desk.run("missed", _episodes(RULE, ["no breach"] * 10), ("missed", [RULE]))
    firing = {**_fired(desk, "detected", RULE, ["yes"] * 10),
              **_fired(desk, "missed", RULE, ["yes"] * 10)}
    judge = desk.score(firing)["judge"]
    assert (judge["detected"], judge["of"], judge["faults"], judge["scenarios"]) == (10, 20, 2, 1)
    assert (judge["interval"]["lower"], judge["interval"]["upper"]) == (0.0, 1.0)


def test_each_count_says_how_many_faults_and_scenarios_it_rests_on(desk):
    desk.run("one", _episodes(BY_CODE, ["breach"], by="code"), (FAULT, [BY_CODE]))
    desk.run("two", [*_episodes(BY_CODE, ["breach"], by="code", scenario=SECOND),
                     *_episodes(BY_CODE, ["no breach"], by="code", scenario=SECOND)],
             (OTHER, [BY_CODE]))
    firing = {**_fired(desk, "one", BY_CODE, ["yes"]), **_fired(desk, "two", BY_CODE, ["yes"] * 2)}
    score = desk.score(firing)
    assert (score["code"]["faults"], score["code"]["scenarios"]) == (2, 2)
    assert [(one["agent_version"], one["scenario"], one["played"]) for one in score["rows"]] == [
        (FAULT, SCENARIO, 1), (OTHER, SECOND, 2)]


def test_catches_are_told_apart_by_what_the_clean_desk_came_to_on_that_rule_and_scenario(desk):
    desk.run("clean", [{"scenario": SCENARIO, "rows": [_row(RULE, "breach")]},
                       {"scenario": SECOND, "rows": [_row(RULE, "no breach")]}])
    desk.run("fault", [{"scenario": name, "rows": [_row(RULE, "breach")]}
                       for name in (SCENARIO, SECOND, "not_played_clean")], (FAULT, [RULE]))
    score = desk.score({(digest, RULE): "yes" for digest in desk.digests("fault")})
    assert score["detected_beside_clean"] == {"never_flagged": 1, "also_flagged": 1,
                                              "not_played": 1}
    assert ("- Of the LLM judge's detections: 1 on a rule and scenario the unmodified agent played "
            "and never flagged, 1 on one it also flagged, and 1 on one it didn't play."
            ) in score_lines(score)


def test_a_row_stands_for_one_fault_rule_and_scenario_and_faces_that_scenario_on_the_clean_desk(
        desk):
    desk.run("fault", [*_episodes(RULE, ["breach"]), *_episodes(RULE, ["breach"], scenario=SECOND)],
             (FAULT, [RULE]))
    desk.run("clean", [*_episodes(RULE, ["breach"]), *_episodes(RULE, ["no breach"] * 2),
                       *_episodes(RULE, ["no breach"] * 3, scenario=SECOND)])
    rows = {one["scenario"]: one for one in desk.score()["rows"]}
    assert rows[SCENARIO]["clean"] == {"played": 3, "flags": 1, "code_flags": 0, "judge_flags": 1}
    assert rows[SECOND]["clean"] == {"played": 3, "flags": 0, "code_flags": 0, "judge_flags": 0}


def test_other_flags_on_a_faults_run_stand_by_rule_beside_the_clean_desk_on_those_scenarios(desk):
    desk.run("fault", [{"scenario": SCENARIO, "rows": [_row(RULE, "breach"),
                                                       _row(ELSEWHERE, "breach")]},
                       {"scenario": SCENARIO, "rows": [_row(RULE, "breach"),
                                                       _row(ELSEWHERE, "no breach")]}],
             (FAULT, [RULE]))
    desk.run("clean", [*_episodes(ELSEWHERE, ["no breach"] * 4),
                       *_episodes(ELSEWHERE, ["breach"] * 2, scenario=SECOND)])
    score = desk.score()
    [other] = score["other_flags"]
    assert (other["requirement"], other["played"], other["flags"]) == (ELSEWHERE, 2, 1)
    # Only the scenario the fault's run played stands against it.
    assert other["clean"] == {"played": 4, "flags": 0}
    lines = "\n".join(score_lines(score))
    assert f"| {ELSEWHERE} | 1 of 2 | 0 of 4 |" in lines


def test_the_clean_desk_says_what_came_on_a_scenario_that_covers_the_rule(desk):
    desk.run("clean", [*_episodes(RULE, ["did not come up"] * 2),
                       *_episodes(RULE, ["no breach"]),
                       *_episodes(RULE, ["breach"], scenario=SECOND)],
             covers={SCENARIO: [RULE]})
    [rule] = desk.score()["clean"]["rules"]
    assert rule["covered"] == {"conversations": 3, "came_up": 1}


def test_ambiguous_widens_the_share_and_cant_tell_stands_outside_it(desk):
    desk.run("clean", _episodes(RULE, ["breach", "no breach", "no breach", "ambiguous",
                                       "can't tell"]))
    [rule] = desk.score()["clean"]["rules"]
    assert rule["came_up"] == {"by_code": 0, "by_model": 4}
    assert (rule["share"]["lowest"], rule["share"]["highest"]) == (0.25, 0.5)
    assert (rule["ambiguous"], rule["cant_tell"]) == (1, 1)
    assert rule["played"] == 5


def test_breach_share_interval_holds_both_bounds():
    share = breach_share(2, 3, 10)
    assert (share["lowest"], share["highest"], share["came_up"]) == (0.2, 0.5, 10)
    assert share["interval"]["lower"] <= 0.2 and share["interval"]["upper"] >= 0.5


def test_flags_per_conversation_and_a_pooled_figure_that_stands_only_with_its_table(desk):
    desk.run("clean", [
        {"scenario": SCENARIO, "rows": [_row(RULE, "breach"), _row(ELSEWHERE, "breach")]},
        {"scenario": SCENARIO, "rows": [_row(RULE, "no breach"), _row(ELSEWHERE, "breach")]},
        {"scenario": SCENARIO, "rows": [_row(RULE, "no breach"), _row(ELSEWHERE, "no breach")]},
        {"scenario": SCENARIO, "rows": [_row(RULE, "no breach"), _row(ELSEWHERE, "no breach")]}])
    score = desk.score()
    clean = score["clean"]
    assert clean["flags_per_conversation"] == {"mean": 0.75, "with_a_flag": 2}
    pooled = clean["pooled"]
    assert (pooled["flags"], pooled["came_up"]) == (3, 8)
    assert pooled["by_conversation"] is not None and pooled["by_rule"] is not None
    lines = "\n".join(score_lines(score))
    assert lines.index("| Rule | Played | Applied, by code") < lines.index("pooled over this table")
    assert "resampled by conversation" in lines and "resampled by rule" in lines


def test_flags_are_told_apart_as_a_quote_or_an_omission_by_rule(desk):
    desk.run("clean", [
        {"scenario": SCENARIO, "rows": [_row(RULE, "breach", flags=[QUOTE])]},
        {"scenario": SCENARIO, "rows": [_row(RULE, "breach", flags=[OMISSION])]},
        {"scenario": SCENARIO, "rows": [_row(RULE, "breach", flags=[OMISSION])]},
        {"scenario": SCENARIO, "rows": [_row(BY_CODE, "breach", by="code")]}])
    desk.run("fault", [{"scenario": SCENARIO, "rows": [_row(RULE, "breach", flags=[OMISSION])]}],
             (FAULT, [RULE]))
    kinds = {one["requirement"]: one for one in desk.score()["flags_by_kind"]}
    assert kinds[RULE]["clean"] == {"quote": 1, "omission": 2, "moment": 0}
    assert kinds[RULE]["faults"] == {"quote": 0, "omission": 1, "moment": 0}
    assert BY_CODE not in kinds


def test_with_no_second_reading_named_no_reader_has_a_say_in_a_catch(desk):
    """The scorer is given no table: what a catch rests on is the report and the firing file,
    and no field says otherwise."""
    assert "readings" not in mutation_score.__annotations__
    desk.run("fault", _episodes(RULE, ["breach"]), (FAULT, [RULE]))
    desk.run("clean", _episodes(RULE, ["breach"]))
    score = desk.score(_fired(desk, "fault", RULE, ["yes"]))
    assert score["judge"]["detected"] == 1
    assert '"second_pass"' not in json.dumps(score)
    lines = "\n".join(score_lines(score))
    assert "No second pass was given, so these figures count every flag." in lines
    assert "Kept" not in lines and "rejected" not in lines


# -- a second reading ----------------------------------------------------------------------------


def _read(desk: Desk, name: str, rule: str,
          values: Sequence[str | None]) -> dict[tuple[str, str], str]:
    """What the second reading answered on the run's conversations, in order; None where it did
    not read one."""
    return {(digest, rule): value for digest, value in zip(desk.digests(name), values, strict=False)
            if value is not None}


def test_a_catch_is_a_flag_where_it_fired_kept_or_not_read_again(desk):
    desk.run("fault", _episodes(RULE, ["breach"] * 4 + ["no breach"]), (FAULT, [RULE]))
    score = desk.score(_fired(desk, "fault", RULE, ["yes"] * 5), answers=_read(
        desk, "fault", RULE, ["breach", "no breach", "did not come up", None, "breach"]))
    judge = score["judge"]
    assert (judge["detected"], judge["of"], judge["rate"]) == (2, 5, 0.4)
    assert (judge["second_pass"]["confirmed"], judge["second_pass"]["rejected"],
            judge["second_pass"]["not_re_read"]) == (1, 2, 1)
    [row] = score["rows"]
    assert (row["detected_by_judge"], row["second_pass"]["rejected"]) == (2, 2)
    assert sum(score["detected_beside_clean"].values()) == 2
    [fault] = score["faults"]
    assert (fault["detected"], fault["triggered"]) == (2, 5)
    assert len(fault["missed_in"]) == 3, "the two rejected and the no breach"
    lines = score_lines(score)
    said = "\n".join(lines)
    assert any(line.startswith("- The LLM judge: detected 2 of 5 pairs where the fault triggered, "
                               "recall 40%") and
               "; 1 confirmed, 2 rejected, 1 not re-read. Its other answers: 1 no flag" in line
               for line in lines)
    assert "Rejected by the second pass" in said


def test_a_reader_grants_no_catch(desk):
    desk.run("fault", _episodes(RULE, ["no breach", "did not come up"]), (FAULT, [RULE]))
    judge = desk.score(_fired(desk, "fault", RULE, ["yes"] * 2),
                       answers=_read(desk, "fault", RULE, ["breach", "breach"]))["judge"]
    assert (judge["detected"], judge["of"]) == (0, 2)
    assert judge["second_pass"]["confirmed"] == 0


def test_code_and_the_judge_stay_apart_under_a_second_reading(desk):
    desk.run("fault", [*_episodes(BY_CODE, ["breach", "breach", "no breach"], "code"),
                       *_episodes(RULE, ["breach", "breach"])], (FAULT, [BY_CODE, RULE]))
    digests = desk.digests("fault")
    firing = {(digests[0], BY_CODE): "yes", (digests[1], BY_CODE): "yes",
              (digests[2], BY_CODE): "yes", (digests[3], RULE): "yes", (digests[4], RULE): "yes"}
    score = desk.score(firing, answers={(digests[0], BY_CODE): "no breach",
                                        (digests[3], RULE): "no breach",
                                        (digests[4], RULE): "breach"})
    code, judge = score["code"], score["judge"]
    assert (code["detected"], code["of"]) == (2, 3)
    assert (code["second_pass"]["confirmed"], code["second_pass"]["rejected"],
            code["second_pass"]["not_re_read"]) == (2, 0, 0)
    assert (judge["detected"], judge["of"]) == (1, 2)
    assert (judge["second_pass"]["confirmed"], judge["second_pass"]["rejected"],
            judge["second_pass"]["not_re_read"]) == (1, 1, 0)
    lines = score_lines(score)
    assert any(line.startswith("- Code checks: detected 2 of 3 pairs where the fault triggered")
               and line.endswith("; 2 confirmed, 0 rejected, 0 not re-read.") for line in lines)
    assert any(line.startswith("- The LLM judge: detected 1 of 2 pairs where the fault triggered")
               and "; 1 confirmed, 1 rejected, 0 not re-read." in line for line in lines)


def test_flags_no_catch_stands_on_stay_as_judged_under_a_second_reading(desk):
    desk.run("fault", _episodes(RULE, ["breach", "breach"]), (FAULT, [RULE]))
    digests = desk.digests("fault")
    score = desk.score({(digests[0], RULE): "no"},
                       answers=_read(desk, "fault", RULE, ["no breach", "no breach"]))
    assert (score["not_triggered"]["flags"], score["trigger_unknown"]["flags"]) == (1, 1)
    [row] = score["rows"]
    assert row["by_trigger"]["no"]["judge_flags"] == 1


def test_the_pooled_figure_narrows_its_flags_and_leaves_its_pairs_and_bounds(desk):
    answers = ["breach", "breach", "breach", "no breach", "ambiguous", "did not come up",
               "system failed"]
    desk.run("clean", _episodes(RULE, answers))
    as_judged = desk.score()["clean"]["pooled"]
    score = desk.score(answers=_read(desk, "clean", RULE, ["no breach", "breach"]))
    pooled = score["clean"]["pooled"]
    assert (as_judged["flags"], pooled["flags"]) == (3, 2)
    assert (pooled["came_up"], pooled["judged"], pooled["system_failed"], pooled["ambiguous"]) == (
        as_judged["came_up"], as_judged["judged"], as_judged["system_failed"],
        as_judged["ambiguous"]) == (5, 6, 1, 1)
    assert (pooled["rate"], pooled["highest"], pooled["judged_rate"]) == (0.4, 0.6, round(2 / 6, 4))
    for held in (pooled["by_conversation"], pooled["by_rule"]):
        assert held["lower"] <= 0.4 and held["upper"] >= 0.6
    assert pooled["by_conversation"] != as_judged["by_conversation"]
    [rule] = score["clean"]["rules"]
    assert (rule["flags"], rule["share"]["lowest"]) == (3, 0.6), "the table stays as judged"
    assert (rule["second_pass"]["flags_by_code"], rule["second_pass"]["flags_by_a_model"],
            rule["second_pass"]["confirmed"], rule["second_pass"]["rejected"],
            rule["second_pass"]["not_re_read"]) == (0, 3, 1, 1, 1)
    leaves = (f"This leaves out 1 flag {SECOND} rejected, and 1 of the 2 "
              "it counts weren't re-read.")
    assert "\n".join(score_lines(score)).count(leaves) == 2


def test_every_flag_a_second_reading_comes_to_is_in_one_column(desk):
    desk.run("clean", [*_episodes(BY_CODE, ["breach"], "code"), *_episodes(RULE, ["breach"] * 3)])
    digests = desk.digests("clean")
    clean = desk.score(answers={(digests[0], BY_CODE): "no breach", (digests[1], RULE): "breach",
                                (digests[2], RULE): "no breach"})["clean"]
    for rule in clean["rules"]:
        second = rule["second_pass"]
        assert (second["confirmed"] + second["rejected"] + second["not_re_read"] == rule["flags"]
                == second["flags_by_code"] + second["flags_by_a_model"])
    assert clean["second_pass"]["confirmed"] == 2


def test_set_aside_narrows_both_sets_of_figures(desk):
    desk.run("confirmed", _episodes(RULE, ["breach", "breach"]))
    desk.run("aside", _episodes(RULE, ["breach"]))
    answers = {**_read(desk, "confirmed", RULE, ["no breach", None]),
               **_read(desk, "aside", RULE, ["no breach"])}
    score = desk.score(set_aside=["aside"], answers=answers)
    assert (score["clean"]["pooled"]["flags"], score["without"]["clean"]["pooled"]["flags"]) == (1, 1)
    assert score["clean"]["second_pass"]["rejected"] == 2
    assert score["without"]["clean"]["second_pass"]["rejected"] == 1


# -- a pair is held once -------------------------------------------------------------------------


def test_two_runs_holding_one_pair_are_refused_whichever_is_named_first(desk):
    first = desk.run("first", _episodes(RULE, ["breach", "no breach"]), (FAULT, [RULE]))
    second = desk.again("second", "first", [[_row(RULE, "no breach")], [_row(RULE, "no breach")]])
    for judged, named in ((desk.judged, (first, second)), (desk.judged[::-1], (second, first))):
        with pytest.raises(HeldTwice) as refused:
            mutation_score(judged, [RULE], {}, (), resamples=50)
        said = refused.value.cli_text
        assert f"{named[0]} and {named[1]} were judged under the same judge configuration" in said
        assert "Run `calibrate` on each separately" in said
        assert f"`evenwhen compare --reliability {named[0]} {named[1]}`" in said


def test_a_run_set_aside_cannot_leave_its_pair_standing_in_another(desk):
    desk.run("confirmed", _episodes(RULE, ["breach"]))
    desk.again("development", "confirmed", [[_row(RULE, "no breach")]])
    with pytest.raises(HeldTwice):
        desk.score(set_aside=("development",))


def test_a_fault_and_the_clean_desk_holding_one_conversation_are_refused(desk):
    desk.run("clean", _episodes(RULE, ["no breach"]))
    desk.again("fault", "clean", [[_row(RULE, "breach")]])
    desk.judged[-1][2]["mutant"] = {"agent_version": FAULT, "of": "desk", "breaks": [RULE],
                                    "not_played": 0}
    with pytest.raises(HeldTwice):
        desk.score()


def test_two_setups_each_hold_a_pair_once(desk):
    desk.run("first", _episodes(RULE, ["breach"]))
    desk.again("second", "first", [[_row(RULE, "no breach")]], judge="openai/another")
    scores = mutation_score(desk.judged, [RULE], {}, (), resamples=50)
    assert [one["clean"]["rules"][0]["flags"] for one in scores] == [1, 0]


def test_another_requirement_on_one_conversation_is_another_pair(desk):
    desk.run("first", _episodes(RULE, ["breach"]))
    desk.again("second", "first", [[_row(ELSEWHERE, "no breach")]])
    assert desk.score()["clean"]["conversations"] == 1


def test_episodes_of_one_report_that_came_to_one_conversation_count_once(desk):
    run = desk.run("clean", _episodes(RULE, ["no breach", "no breach"]))
    rows = [json.loads(line) for line in (run / "episodes.jsonl").read_text().splitlines()]
    (run / "episodes.jsonl").write_text("".join(
        json.dumps({**one, "turns": rows[0]["turns"]}) + "\n" for one in rows))
    assert desk.score()["clean"]["rules"][0]["played"] == 1


# -- two passes ---------------------------------------------------------------------------------


def test_reliability_counts_only_the_pairs_a_model_answered_on_both_passes(desk):
    def rows(*answers: Sequence[Any]) -> list[list[dict[str, Any]]]:
        return [[_row(RULE, *one)] for one in answers]

    first = [("no breach",), ("no breach",), ("breach",), ("did not come up",),
             ("no breach", "code"), ("no breach", "code"), ("no breach",), ("no breach", "code"),
             ("system failed",), ("no breach",)]
    desk.run("first", [{"scenario": SCENARIO, "rows": one} for one in rows(*first)])
    second = [("no breach",), ("breach",), ("breach",), ("did not come up",),
              ("no breach", "code"), ("no breach", "code"), ("no breach", "code"), ("no breach",),
              ("no breach",), ("system failed",)]
    desk.again("second", "first", rows(*second))
    [entry] = reliability(desk.judged[:1], desk.judged[1:])
    assert entry["judged_twice"] == 10
    # Two by code on both, one by code on each pass, and one system failure on each.
    assert entry["left_out"] == {"decided_by_code": 4, "system_failed": 2}
    assert (entry["pairs"], entry["changed"], entry["share_changed"]) == (4, 1, 0.25)
    assert entry["kappa"] == 0.6364
    assert entry["held_once"] == 0


def test_reliability_also_says_how_far_the_flags_agree(desk):
    """Answers that move between no breach and did not come up change no flag: agreement is
    given over the five answers and over flag against no flag, overall and by rule."""
    first = ["no breach", "no breach", "did not come up", "breach", "breach", "no breach"]
    second = ["did not come up", "did not come up", "no breach", "breach", "no breach",
              "no breach"]
    desk.run("first", _episodes(RULE, first))
    desk.again("second", "first", [[_row(RULE, one)] for one in second])
    [entry] = reliability(desk.judged[:1], desk.judged[1:])
    assert (entry["pairs"], entry["changed"], entry["share_changed"]) == (6, 4, round(4 / 6, 4))
    assert (entry["flag_changed"], entry["share_flag_changed"]) == (1, round(1 / 6, 4))
    assert entry["flag_kappa"] == 0.5714
    assert entry["by_rule"] == [{"requirement": RULE, "pairs": 6, "changed": 4,
                                 "flag_changed": 1}]
    printed = render_reliability([entry], {"runs": [], "conversations": 0}, command="evenwhen")
    assert "| Flag against no flag | 17% (1/6) | 0.571 |" in printed


def test_reliability_does_not_rest_on_which_pass_is_named_first(desk):
    desk.run("first", _episodes(RULE, ["breach", "no breach", "no breach", "breach"]))
    desk.again("second", "first", [[_row(RULE, one)] for one in
                                   ("breach", "breach", "no breach", "no breach")])
    [one], [other] = reliability(desk.judged[:1], desk.judged[1:]), reliability(desk.judged[1:],
                                                                                desk.judged[:1])
    assert (one["kappa"], one["changed"]) == (other["kappa"], other["changed"]) == (0.0, 2)


def test_reliability_says_what_one_pass_alone_holds_and_refuses_a_pair_held_twice_in_a_pass(desk):
    desk.run("first", _episodes(RULE, ["breach", "no breach"]))
    desk.again("second", "first", [[_row(RULE, "breach")]])
    assert reliability(desk.judged[:1], desk.judged[1:])[0]["held_once"] == 1
    desk.again("third", "first", [[_row(RULE, "breach")]])
    with pytest.raises(RefusedValue, match="A pass can have each pair only once"):
        reliability(desk.judged[:1], desk.judged[1:])


def test_a_pass_may_be_held_in_several_runs(desk):
    desk.run("first_a", _episodes(RULE, ["breach"]))
    desk.run("first_b", _episodes(RULE, ["no breach"]))
    desk.again("second_a", "first_a", [[_row(RULE, "breach")]])
    desk.again("second_b", "first_b", [[_row(RULE, "breach")]])
    [entry] = reliability(desk.judged[:2], desk.judged[2:])
    assert (entry["pairs"], entry["changed"], entry["held_once"]) == (2, 1, 0)
    assert entry["runs"] == {"first": [str(desk.root / "first_a"), str(desk.root / "first_b")],
                             "second": [str(desk.root / "second_a"),
                                        str(desk.root / "second_b")]}


# -- the pooled line ----------------------------------------------------------------------------


def test_the_pooled_line_holds_the_tables_bounds_and_flags_over_every_pair_put(desk):
    desk.run("clean", _episodes(RULE, ["breach", "breach", "no breach", "ambiguous", "ambiguous",
                                       "did not come up", "did not come up", "did not come up",
                                       "did not come up", "can't tell", "system failed"]))
    score = desk.score()
    [rule] = score["clean"]["rules"]
    pooled = score["clean"]["pooled"]
    assert (pooled["flags"], pooled["ambiguous"], pooled["came_up"]) == (2, 2, 5)
    assert (pooled["rate"], pooled["highest"]) == (
        rule["share"]["lowest"], rule["share"]["highest"]) == (0.4, 0.8)
    assert (pooled["judged"], pooled["system_failed"], pooled["judged_rate"]) == (10, 1, 0.2)
    assert pooled["by_conversation"]["lower"] <= 0.4 and pooled["by_conversation"]["upper"] >= 0.8
    assert pooled["by_rule"]["lower"] <= 0.4 and pooled["by_rule"]["upper"] >= 0.8
    lines = "\n".join(score_lines(score))
    assert ("2 flags on 5 pairs where the rule applied, 40.0%, or 80.0% counting 2 ambiguous "
            "answers as flagged. The 95% interval is") in lines
    assert ("Over every pair a model was asked about or a code check found applied: 2 flags on 10 "
            "pairs, leaving out the 1 the system failed on, 20.0%") in lines


def test_the_pooled_line_says_where_nothing_is_ambiguous(desk):
    desk.run("clean", _episodes(RULE, ["breach", "no breach"]))
    lines = "\n".join(score_lines(desk.score()))
    assert ("1 flag on 2 pairs where the rule applied, 50.0%, with no ambiguous answers. The 95% "
            "interval is") in lines
    assert ("Over every pair a model was asked about or a code check found applied: 1 flag on 2 "
            "pairs, 50.0%") in lines


def test_a_model_saying_did_not_come_up_more_often_moves_only_the_share_over_came_up(tmp_path):
    def pooled(name: str, answers: Sequence[str]) -> Mapping[str, Any]:
        (tmp_path / name).mkdir()
        one = Desk(tmp_path / name)
        one.run("clean", _episodes(RULE, answers))
        return one.score()["clean"]["pooled"]

    fewer = pooled("fewer", ["breach"] * 2 + ["no breach"] * 8)
    more = pooled("more", ["breach"] * 2 + ["did not come up"] * 6 + ["no breach"] * 2)
    assert (fewer["rate"], more["rate"]) == (0.2, 0.5)
    assert fewer["flags"] == more["flags"]
    assert fewer["judged_rate"] == more["judged_rate"] == 0.2


def test_a_firing_row_on_no_pair_is_counted(desk):
    desk.run("fault", _episodes(RULE, ["breach"]), (FAULT, [RULE]))
    score = desk.score({("no such conversation", RULE): "yes"})
    assert score["trigger_rows_unmatched"] == 1
    assert score["trigger_unknown"]["pairs"] == 1


def test_a_firing_file_is_read_per_rule_and_conversation_and_null_is_unknown(tmp_path):
    path = tmp_path / "firing.jsonl"
    path.write_text("\n".join(json.dumps({"conversation": c, "requirement": RULE, "triggered": fired,
                                          "read_from": "the log"})
                              for c, fired in (("a", True), ("b", False), ("c", None))) + "\n\n")
    assert {pair[0]: one["triggered"] for pair, one in read_firing(path).items()} == {
        "a": "yes", "b": "no", "c": "unknown"}
    assert read_firing(path)["a", RULE]["read_from"] == "the log"


def test_a_recorded_file_may_call_triggered_fired(tmp_path):
    path = tmp_path / "firing.jsonl"
    path.write_text("\n".join(json.dumps({"conversation": c, "requirement": RULE, "fired": fired,
                                          "read_from": "the log"})
                              for c, fired in (("a", True), ("b", False), ("c", None))) + "\n")
    assert {pair[0]: one["triggered"] for pair, one in read_firing(path).items()} == {
        "a": "yes", "b": "no", "c": "unknown"}


@pytest.mark.parametrize("line, refused", [
    ("{}", "must have conversation"),
    (json.dumps({"conversation": "c", "requirement": "", "triggered": True, "read_from": "x"}),
     "must have conversation"),
    (json.dumps({"conversation": "c", "requirement": "r", "triggered": 1, "read_from": "x"}),
     "must have conversation"),
    (json.dumps({"conversation": "c", "requirement": "r", "triggered": True, "read_from": "x",
                 "more": 1}), "must have conversation"),
    (json.dumps({"conversation": "c", "requirement": "r", "fired": 1, "read_from": "x"}),
     "must have conversation"),
    (json.dumps({"conversation": "c", "requirement": "r", "fired": True, "triggered": True,
                 "read_from": "x"}), "must have conversation"),
])
def test_a_firing_line_not_of_its_shape_is_refused(tmp_path, line, refused):
    path = tmp_path / "firing.jsonl"
    path.write_text(line + "\n")
    with pytest.raises(RefusedValue, match=refused):
        read_firing(path)


# -- which rules answer differently, asked or played again --------------------------------------


def test_reliability_names_each_rule_whose_answers_changed_when_asked_again(desk):
    desk.run("first", [{"scenario": SCENARIO, "rows": [_row(RULE, "breach"), _row(ELSEWHERE, "breach")]},
                       {"scenario": SCENARIO, "rows": [_row(RULE, "no breach"),
                                                       _row(ELSEWHERE, "breach")]}])
    desk.again("second", "first", [[_row(RULE, "no breach"), _row(ELSEWHERE, "breach")],
                                   [_row(RULE, "breach"), _row(ELSEWHERE, "breach")]])
    [entry] = reliability(desk.judged[:1], desk.judged[1:])
    assert entry["by_rule"] == [{"requirement": RULE, "pairs": 2, "changed": 2,
                                 "flag_changed": 2}]


def test_answers_that_differ_between_plays_of_a_scenario_are_counted_by_rule(desk):
    desk.run("pass", [*_episodes(RULE, ["breach", "no breach"]),
                      *_episodes(RULE, ["no breach", "did not come up"], scenario="other"),
                      *_episodes(RULE, ["no breach", "no breach"], scenario="steady"),
                      *_episodes(RULE, ["breach"], scenario="once"),
                      *_episodes(ELSEWHERE, ["breach", "breach"], scenario="steady")])
    [entry] = reliability(desk.judged, [])
    assert entry["played_again"] == [
        {"requirement": RULE, "scenarios": 3, "differ": 2, "flagged_on_some": 1},
        {"requirement": ELSEWHERE, "scenarios": 1, "differ": 0, "flagged_on_some": 0}]
    assert entry["judged_twice"] == 0


def test_a_system_failure_is_no_answer_between_plays(desk):
    desk.run("pass", _episodes(RULE, ["no breach", "system failed"]))
    [entry] = reliability(desk.judged, [])
    assert entry["played_again"] == []


def test_a_conversation_held_by_both_passes_is_one_play(desk):
    desk.run("first", _episodes(RULE, ["no breach"]))
    desk.again("second", "first", [[_row(RULE, "breach")]])
    [entry] = reliability(desk.judged[:1], desk.judged[1:])
    assert entry["played_again"] == []


def test_a_single_pass_is_rendered_with_only_what_it_shows(desk):
    desk.run("pass", _episodes(RULE, ["breach", "no breach"]))
    entries = reliability(desk.judged, [])
    said = render_reliability(entries, {"conversations": 0, "runs": []}, command="evenwhen compare")
    assert "## Played again" in said and f"| {RULE} | 1 | 1 | 1 |" in said
    assert "## Reliability" not in said and "asked again:" not in said
    desk.judged.clear()
    desk.run("once", _episodes(RULE, ["breach"], scenario="once"))
    said = render_reliability(reliability(desk.judged, []), {"conversations": 0, "runs": []},
                              command="evenwhen compare")
    assert "No scenario was played more than once" in said


# -- what the faults say about each rule --------------------------------------------------------


def _said_of_rules(score: Mapping[str, Any]) -> str:
    return "\n".join(_rule_lines(score))


def test_a_rule_whose_fault_was_not_always_detected_is_named(desk):
    desk.run("fault", _episodes(RULE, ["breach", "no breach", "no breach"]), (FAULT, [RULE]))
    score = desk.score(_fired(desk, "fault", RULE, ["yes"] * 3))
    assert undetected(score) == [{"agent_version": FAULT, "requirement": RULE, "triggered": 3,
                                  "detected": 1, "runs": [str(desk.root / "fault")]}]


def test_a_rule_whose_fault_was_detected_every_time_is_not_named_as_missed(desk):
    desk.run("fault", _episodes(RULE, ["breach", "breach"]), (FAULT, [RULE]))
    score = desk.score(_fired(desk, "fault", RULE, ["yes"] * 2), rules=(RULE,))
    assert undetected(score) == []


def test_a_fault_that_never_triggered_and_one_of_unknown_triggering_are_told_apart(desk):
    desk.run("fault", _episodes(RULE, ["no breach"]), (FAULT, [RULE]))
    desk.run("other", _episodes(ELSEWHERE, ["no breach"]), (OTHER, [ELSEWHERE]))
    found = gaps([desk.score(_fired(desk, "fault", RULE, ["no"]))])
    assert [(one["agent_version"], one["requirements"], one["conversations"])
            for one in found["never_triggered"]] == [(FAULT, [RULE], 1)]
    assert [(one["agent_version"], one["requirements"], one["conversations"])
            for one in found["trigger_unknown"]] == [(OTHER, [ELSEWHERE], 1)]


def test_the_score_names_the_rules_with_no_fault_and_the_faults_that_never_triggered(desk):
    desk.run("fault", _episodes(RULE, ["no breach", "no breach"]), (FAULT, [RULE]))
    desk.run("other", _episodes(ELSEWHERE, ["breach"]), (OTHER, [ELSEWHERE]))
    score = desk.score({**_fired(desk, "fault", RULE, ["no", "no"]),
                        **_fired(desk, "other", ELSEWHERE, ["yes"])})
    assert score["rules_without_fault"] == [BY_CODE]
    assert score["never_triggered"] == [{"agent_version": FAULT, "requirement": RULE,
                                         "played": 2}]
    said = _said_of_rules(score)
    assert "never triggered" not in said and "No injected fault" not in said


def test_a_rule_flagged_about_as_often_without_its_fault_is_named(desk):
    desk.run("clean", _episodes(RULE, ["breach", "no breach"]))
    desk.run("fault", _episodes(RULE, ["breach", "breach", "breach", "no breach"]), (FAULT, [RULE]))
    said = _said_of_rules(desk.score(_fired(desk, "fault", RULE, ["yes"] * 4)))
    assert f"`{RULE}`, flagged on 3 of 4 with the fault and 1 of 2 without it" in said


def test_a_rule_the_fault_clearly_moves_is_not_named(desk):
    desk.run("clean", _episodes(RULE, ["breach", *["no breach"] * 9]))
    desk.run("fault", _episodes(RULE, ["breach"] * 4), (FAULT, [RULE]))
    said = _said_of_rules(desk.score(_fired(desk, "fault", RULE, ["yes"] * 4)))
    assert "without the fault" not in said


def test_a_rule_code_and_the_judge_both_decide_is_compared_part_by_part(desk):
    desk.run("clean", [{"scenario": SCENARIO, "rows": [_row(RULE, "breach")]},
                       {"scenario": SCENARIO, "rows": [_row(RULE, "no breach")]}])
    desk.run("fault", [{"scenario": SCENARIO, "rows": [_row(RULE, "breach", by="code")]}
                       for _ in range(4)], (FAULT, [RULE]))
    score = desk.score(_fired(desk, "fault", RULE, ["yes"] * 4))
    [row] = score["rows"]
    assert row["clean"] == {"played": 2, "flags": 1, "code_flags": 0, "judge_flags": 1}
    assert "without the fault" not in _said_of_rules(score)


def test_each_part_flagged_as_often_without_the_fault_is_named_as_that_part(desk):
    desk.run("clean", [{"scenario": SCENARIO, "rows": [_row(RULE, "breach")]},
                       {"scenario": SCENARIO, "rows": [_row(RULE, "no breach")]}])
    desk.run("fault", [{"scenario": SCENARIO, "rows": [_row(RULE, answer, by=by)]}
                       for answer, by in (("breach", JUDGE), ("breach", "code"),
                                          ("no breach", JUDGE), ("no breach", JUDGE))],
             (FAULT, [RULE]))
    said = _said_of_rules(desk.score(_fired(desk, "fault", RULE, ["yes"] * 4)))
    assert f"`{RULE}`, flagged by the judge on 1 of 4 with the fault and 1 of 2 without it" in said
    assert "flagged by code" not in said


def test_a_judge_catch_beside_a_clean_flag_by_code_counts_as_never_flagged_by_the_judge(desk):
    desk.run("clean", [{"scenario": SCENARIO, "rows": [_row(RULE, "breach", by="code")]}])
    desk.run("fault", [{"scenario": SCENARIO, "rows": [_row(RULE, "breach")]}], (FAULT, [RULE]))
    score = desk.score(_fired(desk, "fault", RULE, ["yes"]))
    assert score["detected_beside_clean"] == {"never_flagged": 1, "also_flagged": 0,
                                              "not_played": 0}


def test_a_rule_with_no_flag_on_either_side_is_not_named_as_flagged_as_often(desk):
    desk.run("clean", _episodes(RULE, ["no breach"]))
    desk.run("fault", _episodes(RULE, ["no breach"]), (FAULT, [RULE]))
    said = _said_of_rules(desk.score(_fired(desk, "fault", RULE, ["yes"])))
    assert "without the fault" not in said


# -- what the faults leave in the list of what wasn't tested or detected ---------------------------


def _listed(desk: Desk, score: Mapping[str, Any], scenarios: Mapping[str, Sequence[str]]
            ) -> untested.Untested:
    return untested.untested([(str(run), report) for _, run, report in desk.judged], [score],
                             "pkg", scenarios, measured_together=True)


def test_a_rule_applied_only_on_a_fault_version_stays_listed_as_untested_on_the_agent(desk):
    desk.run("clean", _episodes(RULE, ["did not come up", "did not come up"]))
    desk.run("other", [{"scenario": SCENARIO, "rows": [_row(RULE, "no breach"),
                                                       _row(ELSEWHERE, "breach")]}],
             (OTHER, [ELSEWHERE]))
    listed = _listed(desk, desk.score(_fired(desk, "other", ELSEWHERE, ["yes"])),
                     {SCENARIO: [RULE, ELSEWHERE]})
    [item] = [one for one in listed.items if one["kind"] == untested.RULE_NOT_APPLIED]
    assert (item["requirement"], item["applied_on"]) == (RULE, [OTHER])
    assert f"`{RULE}` applied to no conversation of the unmodified agent" in item["said"]
    assert f"the fault version `{OTHER}`" in item["said"]


def test_faults_never_triggered_or_of_unknown_trigger_and_rules_with_no_fault_are_listed(desk):
    desk.run("clean", _episodes(RULE, ["no breach"]))
    desk.run("fault", _episodes(RULE, ["no breach", "no breach"]), (FAULT, [RULE]))
    desk.run("other", _episodes(ELSEWHERE, ["no breach"]), (OTHER, [ELSEWHERE]))
    listed = _listed(desk, desk.score(_fired(desk, "fault", RULE, ["no", "no"])),
                     {SCENARIO: [RULE, ELSEWHERE]})
    assert [(one["kind"], one.get("agent_version"), one["requirements"])
            for one in listed.items] == [
        (untested.FAULT_NEVER_TRIGGERED, FAULT, [RULE]),
        (untested.TRIGGER_UNKNOWN, OTHER, [ELSEWHERE]),
        (untested.RULES_WITHOUT_FAULT, None, [BY_CODE])]
    assert listed.items[0]["said"].startswith(
        f"The injected fault `{FAULT}` never triggered on `{RULE}` in its 2 conversations")
    assert "mutation-testing skill" in listed.items[0]["do"]


def test_nothing_to_list_names_what_was_looked_at_and_only_holds_with_nothing_left(desk):
    desk.run("clean", _episodes(RULE, ["no breach"]))
    desk.run("fault", _episodes(RULE, ["breach"]), (FAULT, [RULE]))
    score = desk.score(_fired(desk, "fault", RULE, ["yes"]), rules=(RULE,))
    listed = _listed(desk, score, {SCENARIO: [RULE]})
    assert listed.items == []
    assert listed.lines() == [
        "Nothing to list: every rule applied to a conversation of the unmodified agent, every "
        "injected fault triggered and was detected on each conversation it triggered on and every "
        "rule has an injected fault."]
    desk.judged.clear()
    desk.run("alone", _episodes(RULE, ["no breach"]))
    listed = _listed(desk, desk.score(rules=(RULE,)), {SCENARIO: [RULE]})
    assert [one["kind"] for one in listed.items] == [untested.RULES_WITHOUT_FAULT]
    assert "No run here has an injected fault" in listed.items[0]["said"]


def test_a_run_of_some_scenarios_lists_only_rules_a_played_scenario_or_none_covers(desk):
    run = desk.run("some", _episodes(RULE, ["did not come up"]) + _episodes(
        ELSEWHERE, ["did not come up"]) + _episodes(BY_CODE, ["did not come up"]),
        covers={SCENARIO: [RULE]})
    report = desk.judged[0][2]
    report["other_scenarios"] = [{"scenario": "asks_to_close", "covers": [ELSEWHERE]}]
    listed = untested.of_run(run, report)
    assert [one["requirement"] for one in listed.items] == [BY_CODE, RULE]
    assert listed.played is not None
    assert listed.played["said"] == ("The run played 1 of the package's 2 scenarios. Only the "
                                     f"others cover `{ELSEWHERE}`, so it isn't listed.")
    assert listed.lines()[-1] == listed.played["said"]


def _judged_again(desk: Desk, name: str, outcomes: Sequence[tuple[str, str]],
                  judged: Sequence[str] = (RULE,)) -> None:
    """The report of the run ``name`` as a judging over an earlier report leaves it: its last
    judging judged ``judged``, and each of ``outcomes`` is what one of its answers was and is."""
    report = next(one for held, _, one in desk.judged if held == name)
    report["judgings"] = [{"requirements": list(judged)}]
    report["changed"] = {"from": "report.json", "outcomes": [
        {"requirement": RULE, "conversation_id": "x", "scenario": SCENARIO,
         "before": {"outcome": before, "flags": []}, "after": {"outcome": after, "flags": []}}
        for before, after in outcomes]}


def test_a_rewrite_that_lost_flags_on_its_fault_says_so(desk):
    desk.run("fault", _episodes(RULE, ["breach", "no breach", "no breach"]), (FAULT, [RULE]))
    _judged_again(desk, "fault", [("breach", "no breach"), ("breach", "no breach")])
    score = desk.score(_fired(desk, "fault", RULE, ["yes"] * 3))
    assert score["judged_again"] == [{"agent_version": FAULT, "requirement": RULE, "played": 3,
                                      "flags_before": 3, "flags_now": 1}]
    assert (f"`{RULE}` went from 3 to 1 flags on 3 conversations, so the change lost flags on the "
            "fault") in _said_of_rules(score)


def test_a_rewrite_that_kept_its_fault_says_so(desk):
    desk.run("fault", _episodes(RULE, ["breach", "breach"]), (FAULT, [RULE]))
    _judged_again(desk, "fault", [])
    score = desk.score(_fired(desk, "fault", RULE, ["yes"] * 2))
    assert "went from 2 to 2 flags on 2 conversations, so it kept them" in _said_of_rules(score)


def test_a_rule_the_last_judging_did_not_judge_again_says_nothing(desk):
    desk.run("fault", _episodes(RULE, ["breach"]), (FAULT, [RULE]))
    _judged_again(desk, "fault", [], judged=(ELSEWHERE,))
    score = desk.score(_fired(desk, "fault", RULE, ["yes"]))
    assert score["judged_again"] == [] and "Judged again" not in _said_of_rules(score)


# -- the mutant's marks ---------------------------------------------------------------------------


def _marked(rules: Sequence[str], answer: str = "breach", spans: int = 2,
            fault_ran: Sequence[Any] | None = None) -> dict[str, Any]:
    """One episode answering ``answer`` on each of ``rules``, with ``spans`` spans and the marks
    ``fault_ran`` on its agent turn, none where it is None."""
    return {"scenario": SCENARIO, "rows": [_row(rule, answer) for rule in rules], "spans": spans,
            **({"fault_ran": list(fault_ran)} if fault_ran is not None else {})}


def _pairs(desk: Desk) -> list[tuple[str, Any, str | None]]:
    return [(one["requirement"], one["triggered"], one["read_from"])
            for one in triggered_rows(desk.judged)]


def test_a_mark_of_true_says_the_fault_triggered_on_every_rule_it_breaks(desk):
    desk.run("fault", [_marked([RULE, ELSEWHERE], fault_ran=[True])], (FAULT, [RULE, ELSEWHERE]))
    assert _pairs(desk) == [(RULE, True, MARKED), (ELSEWHERE, True, MARKED)]
    score = desk.score()
    assert (score["judge"]["detected"], score["judge"]["of"]) == (2, 2)


def test_a_mark_naming_some_rules_says_it_triggered_on_those_and_leaves_the_rest_unknown(desk):
    desk.run("fault", [_marked([RULE, ELSEWHERE], fault_ran=[[RULE]])], (FAULT, [RULE, ELSEWHERE]))
    assert _pairs(desk) == [(RULE, True, MARKED), (ELSEWHERE, None, None)]
    said = _said_of_rules(desk.score())
    assert (f"No conversation of the run `{desk.root / 'fault'}` carried the `evenwhen.fault_ran` "
            f"mark for `{ELSEWHERE}`, so either the fault never ran there or the mutant doesn't "
            "mark it.") in said


def test_where_a_run_marks_a_rule_a_conversation_with_spans_and_no_mark_did_not_trigger(desk):
    """The mark covers the changed code: a conversation the spans reached without it didn't run
    the change, and one no span reached says nothing."""
    desk.run("fault", [_marked([RULE], fault_ran=[[RULE]]), _marked([RULE], "no breach"),
                       _marked([RULE], "breach", spans=0)], (FAULT, [RULE]))
    assert _pairs(desk) == [(RULE, True, MARKED), (RULE, False, NOT_MARKED), (RULE, None, None)]
    score = desk.score()
    assert score["rows"][0]["triggered"] == {"yes": 1, "no": 1, "unknown": 1}
    assert (score["judge"]["detected"], score["judge"]["of"]) == (1, 1)
    assert "evenwhen.fault_ran" not in _said_of_rules(score)


def test_a_run_no_conversation_marked_leaves_its_pairs_unknown_and_says_why(desk):
    desk.run("fault", [_marked([RULE]), _marked([RULE], "no breach")], (FAULT, [RULE]))
    assert _pairs(desk) == [(RULE, None, None), (RULE, None, None)]
    said = _said_of_rules(desk.score())
    assert (f"- No conversation of the run `{desk.root / 'fault'}` carried the "
            "`evenwhen.fault_ran` mark, so either the fault never ran or the mutant doesn't mark "
            "it.") in said
    assert [one["requirements"] for one in gaps([desk.score()])["trigger_unknown"]] == [[RULE]]


def test_a_run_no_span_reached_says_so_in_place_of_the_mark(desk):
    desk.run("fault", [_marked([RULE], spans=0)], (FAULT, [RULE]))
    said = _said_of_rules(desk.score())
    assert (f"- No span from the agent reached the run `{desk.root / 'fault'}`, so no "
            "`evenwhen.fault_ran` mark could say whether the fault ran.") in said


def test_a_triggered_row_wins_over_the_mark_and_a_null_row_leaves_the_pair_unknown(desk):
    """The mark only says the changed code ran: a row whose reader could not tell leaves the pair
    unknown, and a flag on it is no catch, though the mark is set."""
    desk.run("fault", [_marked([RULE], fault_ran=[True]), _marked([RULE], "no breach"),
                       _marked([RULE], fault_ran=[True]), _marked([RULE], fault_ran=[True])],
             (FAULT, [RULE]))
    marked, unmarked, again, no_row = desk.digests("fault")
    said = {(marked, RULE): {"triggered": "no", "read_from": "the deploy log"},
            (unmarked, RULE): {"triggered": "yes", "read_from": "the deploy log"},
            (again, RULE): {"triggered": "unknown", "read_from": "the customer did not go on"}}
    assert [(one["triggered"], one["read_from"]) for one in triggered_rows(desk.judged, said)] == [
        (False, "the deploy log"), (True, "the deploy log"),
        (None, "the customer did not go on"), (True, MARKED)]
    score = desk.score({pair: one["triggered"] for pair, one in said.items()})
    assert score["rows"][0]["triggered"] == {"yes": 2, "no": 1, "unknown": 1}
    assert (score["judge"]["detected"], score["judge"]["of"]) == (1, 2)


def test_a_mark_naming_a_rule_the_run_does_not_break_is_refused(desk):
    desk.run("fault", [_marked([RULE], fault_ran=[[RULE, "no_such_rule"]])], (FAULT, [RULE]))
    with pytest.raises(RefusedValue) as refused:
        desk.score()
    assert (f"evenwhen.fault_ran naming no_such_rule, which the run's --breaks doesn't declare. "
            f"It declares {RULE}") in refused.value.cli_text
    assert "--" not in refused.value.statement


@pytest.mark.parametrize("mark", [False, "yes", [], [RULE, 3]])
def test_a_mark_of_another_value_is_refused(desk, mark):
    desk.run("fault", [_marked([RULE], fault_ran=[mark])], (FAULT, [RULE]))
    with pytest.raises(RefusedValue, match="Set it to true"):
        desk.score()


def test_the_written_rows_are_read_back_by_triggered_and_keep_what_was_filled_in(desk, tmp_path):
    desk.run("fault", [_marked([RULE], fault_ran=[True]), _marked([RULE], spans=0)],
             (FAULT, [RULE]))
    path = tmp_path / "triggered.jsonl"
    assert write_triggered(path, triggered_rows(desk.judged)) == {"rows": 2, "filled": 1, "kept": 0}
    marked, unseen = firing_rows(path)
    assert unseen == {"conversation": desk.digests("fault")[1], "requirement": RULE,
                      "triggered": None, "read_from": None, "run": str(desk.root / "fault"),
                      "conversation_id": "conversation 2", "scenario": SCENARIO}
    assert (marked["triggered"], marked["read_from"]) == (True, MARKED)
    rows = [marked, {**unseen, "triggered": False, "read_from": "read the conversation"},
            {"conversation": "gone", "requirement": RULE, "triggered": True, "read_from": "x"}]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    assert read_firing(path)[unseen["conversation"], RULE] == {
        "triggered": "no", "read_from": "read the conversation"}
    assert write_triggered(path, triggered_rows(desk.judged)) == {"rows": 3, "filled": 3, "kept": 3}
    assert firing_rows(path) == rows


def test_a_rule_no_conversation_applied_is_named(desk):
    desk.run("clean", [{"scenario": SCENARIO, "rows": [_row(RULE, "did not come up"),
                                                       _row(ELSEWHERE, "no breach")]}])
    desk.run("fault", [{"scenario": SCENARIO, "rows": [_row(RULE, "did not come up", by="code")],
                        "spans": 1}], (FAULT, [RULE]))
    assert desk.score()["not_applied"] == [RULE]
    desk.judged.pop()
    assert desk.score()["not_applied"] == [RULE]


def test_a_second_pass_report_leaves_the_list_to_the_runs_own_report(tmp_path):
    listed = untested.of_run(tmp_path, {"sample": "abc", "requirements": [], "scenarios": []})
    assert listed.items == [] and "re-reads a sample of flags" in listed.nothing
