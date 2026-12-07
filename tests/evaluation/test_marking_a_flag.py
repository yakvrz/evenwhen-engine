"""A person marks a flag confirmed or false from the command line, ``label --mark``: it is recorded
as that person's label in the table ``calibrate`` reads, and no result changes."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

import order_desk_run as desk
from evenwhen.core.contracts import BREACH, NO_BREACH, READINGS_FILE
from evenwhen.evaluation import judged_pairs, readings
from evenwhen.runs import verification
from test_export import _ran

A = "cancels_only_an_order_still_processing"
C = "tells_the_customer_whether_it_was_cancelled"
PERSON = "Ana Silva"


@pytest.fixture
def played(tmp_path) -> dict:
    """The order desk's run: code flags rule A, and the judge flags rule C."""
    out = desk.runs_of(tmp_path) / "played"
    package = desk.run(tmp_path, out)["package"]
    return {"out": out, "package": package, "table": package / READINGS_FILE}


def _flag(played: dict, rule: str) -> judged_pairs.JudgedPair:
    """The first flag of ``rule`` in the run."""
    return next(pair for pair in judged_pairs.judged_pairs(played["out"], desk.report(played["out"]))
                if pair.row["requirement"] == rule and pair.row["outcome"] == BREACH)


def _mark(played: dict, rule: str, mark: str, *extra: str, by: str = PERSON,
          conversation: str | None = None) -> dict:
    return _ran(["label", "--package", str(played["package"]), "--run", str(played["out"]),
                 "--conversation", conversation or str(_flag(played, rule).episode["conversation_id"]),
                 "--rule", rule, "--mark", mark, "--by", by, *extra])


def _person_said(table: Path) -> list[dict]:
    return [row for row in readings.read_table(table) if row["reader"] == PERSON]


def _held_in(run: Path) -> dict[str, str]:
    return {path.relative_to(run).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(run.rglob("*")) if path.is_file()}


@pytest.mark.parametrize("mark, value", [("confirmed", BREACH), ("false", NO_BREACH)])
def test_a_mark_is_that_persons_label_in_the_table(played, mark, value):
    ran = _mark(played, C, mark)
    assert ran["code"] in (0, None), ran["stderr"]
    [row] = _person_said(played["table"])
    flag = _flag(played, C)
    assert (row["value"], row["reader_kind"]) == (value, "person")
    assert (row["conversation"], row["requirement"]) == (flag.conversation, flag.requirement)
    said = json.loads(ran["stdout"])
    assert (said["mark"], said["by"], said["rule"]) == (mark, PERSON, C)
    assert said["table"] == str(played["table"])
    assert "No result changes" in ran["stderr"]


def test_calibrate_reads_the_mark_as_that_persons_labels(played):
    assert _mark(played, C, "false")["code"] in (0, None)
    alone = _ran(["calibrate", "--package", str(played["package"]), "--run", str(played["out"]),
                  "--reference", PERSON])
    assert alone["code"] in (0, None), alone["stderr"]
    assert PERSON in alone["stdout"]


def test_a_mark_changes_no_result(played):
    out = played["out"]
    before = (_held_in(out), _ran(["show", str(out), "--json"])["stdout"])
    assert _mark(played, C, "false")["code"] in (0, None)
    assert _mark(played, A, "false")["code"] in (0, None)
    assert (_held_in(out), _ran(["show", str(out), "--json"])["stdout"]) == before
    assert verification.verify_run(out)["lineage"] == verification.VERIFIED
    report = desk.report(out)
    assert any(row["outcome"] == BREACH for episode in report["conversations"]
               for row in episode["requirements"] if row["requirement"] == C)


def test_a_mark_changes_nothing_compare_new_lists(played, tmp_path):
    baseline = desk.runs_of(tmp_path) / "baseline"
    desk.run(tmp_path, baseline, package_dir=played["package"], per_scenario=1)
    listed = ["compare", str(baseline), str(played["out"]), "--new", "--json"]
    before = json.loads(_ran(listed)["stdout"])
    assert _mark(played, C, "false")["code"] in (0, None)
    assert json.loads(_ran(listed)["stdout"]) == before


def test_a_later_mark_by_that_person_stands(played):
    assert _mark(played, C, "false")["code"] in (0, None)
    assert _mark(played, C, "confirmed")["code"] in (0, None)
    answers = readings.answers_of(PERSON, [played["table"]])
    flag = _flag(played, C)
    assert answers[flag.conversation, flag.requirement]["value"] == BREACH


def test_a_flag_a_code_check_found_can_be_marked_too(played):
    ran = _mark(played, A, "false")
    assert ran["code"] in (0, None), ran["stderr"]
    assert _person_said(played["table"])[0]["value"] == NO_BREACH


def test_the_conversation_is_named_by_the_start_of_its_id(played):
    whole = str(_flag(played, C).episode["conversation_id"])
    ran = _mark(played, C, "confirmed", conversation=whole[:-1])
    assert ran["code"] in (0, None), ran["stderr"]
    assert json.loads(ran["stdout"])["conversation"] == whole


@pytest.mark.parametrize("argv, said", [
    (["--rule", C, "--mark", "confirmed", "--by", PERSON], "--conversation"),
    (["--conversation", "x", "--mark", "confirmed", "--by", PERSON], "--rule"),
    (["--conversation", "x", "--rule", C, "--mark", "confirmed"], "--by"),
    (["--conversation", "x", "--rule", C, "--mark", "confirmed", "--by", " "], "--by"),
    (["--conversation", "no-such-conversation", "--rule", C, "--mark", "false", "--by", PERSON],
     "has no conversation"),
])
def test_what_a_mark_needs_is_refused_where_it_is_missing(played, argv, said):
    ran = _ran(["label", "--package", str(played["package"]), "--run", str(played["out"]), *argv])
    assert ran["code"] not in (0, None)
    assert said in ran["stderr"]
    assert _person_said(played["table"]) == []


def test_a_rule_the_run_did_not_flag_on_that_conversation_is_refused(played):
    flagged = _flag(played, C)
    unflagged = next(pair for pair in judged_pairs.judged_pairs(played["out"],
                                                            desk.report(played["out"]))
                     if pair.row["requirement"] == C and pair.row["outcome"] != BREACH)
    ran = _ran(["label", "--package", str(played["package"]), "--run", str(played["out"]),
                "--conversation", str(unflagged.episode["conversation_id"]), "--rule", C,
                "--mark", "false", "--by", PERSON])
    assert unflagged.conversation != flagged.conversation
    assert ran["code"] not in (0, None)
    assert "isn't a flag" in ran["stderr"]


def test_conversation_and_rule_are_only_for_a_mark(played):
    ran = _ran(["label", "--package", str(played["package"]), "--run", str(played["out"]),
                "--all", "--conversation", "x"])
    assert ran["code"] not in (0, None)
    assert "--mark" in ran["stderr"]


def test_a_mark_takes_its_package_from_the_run_where_none_is_named(played):
    ran = _ran(["label", "--run", str(played["out"]),
                "--conversation", str(_flag(played, C).episode["conversation_id"]), "--rule", C,
                "--mark", "false", "--by", PERSON])
    assert ran["code"] in (0, None), ran["stderr"]
    assert _person_said(played["table"])[0]["value"] == NO_BREACH


def test_a_mark_whose_package_has_moved_says_what_to_pass(played, tmp_path):
    conversation = str(_flag(played, C).episode["conversation_id"])
    played["package"].rename(tmp_path / "moved")
    ran = _ran(["label", "--run", str(played["out"]), "--conversation", conversation, "--rule", C,
                "--mark", "false", "--by", PERSON])
    assert ran["code"] not in (0, None)
    assert "pass --package <dir> for the table beside the package, or --labels <path>" in (
        ran["stderr"])


def test_a_mark_accepts_the_digest_a_batch_gives_the_conversation(played):
    flag = _flag(played, C)
    ran = _mark(played, C, "confirmed", conversation=flag.conversation)
    assert ran["code"] in (0, None), ran["stderr"]
    assert json.loads(ran["stdout"])["conversation"] == flag.episode["conversation_id"]


def test_a_mark_on_a_conversation_the_run_does_not_hold_says_how_to_record_a_batch(played):
    ran = _mark(played, C, "false", conversation="0" * 64)
    assert ran["code"] not in (0, None)
    assert "has no conversation with the ID or digest" in ran["stderr"]
    assert "`evenwhen label --record <file> --by <name>" in ran["stderr"]
