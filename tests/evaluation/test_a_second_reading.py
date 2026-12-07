"""A second reading on the order desk with every model scripted (``order_desk_run.py``):
``calibrate --second-pass`` and ``show --second-pass`` give one run one by-rule table and one headline.
Each flag lands in one column, a flag decided by code is always kept, an unread flag stands, and
the headline leaves out only what the reader read and did not call a breach, saying how many."""
from __future__ import annotations

import contextlib
import io
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

import order_desk_run as desk
from evenwhen.core import contracts
from evenwhen.core.data import read_jsonl
from evenwhen.evaluation import judged_pairs, readings
from order_desk import Judge, no_breach, omitted
from order_desk_run import CONFIRMS, FIRST, TELLS

A = "cancels_only_an_order_still_processing"
C = "tells_the_customer_whether_it_was_cancelled"
READER = "openai/gpt-6.1-terra at high"
OTHER = "a person"

#: The conversations by the rule C flag each holds, by what the reader comes to on it in
#: :func:`_read_again`, each the only flag on its conversation but the two code also flags.
NOT_KEPT_ALONE, NOT_KEPT_BESIDE_CODE, NOT_READ_BESIDE_CODE, KEPT_ALONE = FIRST


def _flags_every_telling() -> Judge:
    """A judge that flags rule C on all four conversations; code flags rule A on the second and
    the third."""
    return Judge(
        *((TELLS, (first,), omitted("Why the order could not be cancelled.")) for first in FIRST),
        *((CONFIRMS, (first,), no_breach("The customer said yes.")) for first in FIRST[1:]))


@pytest.fixture
def played(tmp_path: Path) -> dict[str, Any]:
    out = desk.runs_of(tmp_path) / "first"
    return {**desk.run(tmp_path, out, the_judge=_flags_every_telling()), "out": out,
            "tmp_path": tmp_path}


def _said(argv: list[Any]) -> tuple[Any, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = desk.exited([str(one) for one in argv])
    return code or 0, out.getvalue(), err.getvalue()


def _calibrate(played: Mapping[str, Any], *more: Any) -> tuple[Any, str, str]:
    return _said(["calibrate", "--package", played["package"], "--run", played["out"], *more])


def _show(played: Mapping[str, Any], *more: Any) -> tuple[Any, str, str]:
    return _said(["show", played["out"], *more])


@pytest.fixture(params=[_calibrate, _show], ids=["calibrate", "show"])
def command(request: pytest.FixtureRequest) -> Any:
    return request.param


def _pair(played: Mapping[str, Any], rule: str, first: str) -> judged_pairs.JudgedPair:
    """The run's pair of the rule ``rule`` on the conversation the customer opens with ``first``."""
    opened = {row["episode"]: row["turns"][0]["text"]
              for row in read_jsonl(played["out"] / "episodes.jsonl")}
    return next(pair for pair in judged_pairs.judged_pairs(played["out"], desk.report(played["out"]))
                if pair.row["requirement"] == rule and opened[pair.episode["conversation_id"]] == first)


def _table(played: Mapping[str, Any], name: str, *answers: tuple, reader: str = READER) -> Path:
    """A table of readings, each of ``answers`` ``(rule, first message, value)``."""
    path = played["tmp_path"] / name
    with path.open("a", encoding="utf-8") as table:
        for rule, first, value in answers:
            pair = _pair(played, rule, first)
            table.write(json.dumps({
                "schema": contracts.READING_SCHEMA, "conversation": pair.conversation,
                "requirement": pair.requirement, "value": value, "reader_kind": readings.MODEL,
                "reader": reader,
                **({} if value in ("breach", "no breach") else {"reason": "It read so."})}) + "\n")
    return path


def _read_again(played: Mapping[str, Any], name: str = "labels.jsonl",
                not_kept_as: str = "no breach") -> Path:
    """A reader who kept one flag, read two and did not call them a breach, and did not read
    the fourth; it also says no breach of a flag decided by code, which keeps it."""
    return _table(played, name, (C, NOT_KEPT_ALONE, not_kept_as),
                  (C, NOT_KEPT_BESIDE_CODE, not_kept_as), (C, KEPT_ALONE, "breach"),
                  (A, NOT_KEPT_BESIDE_CODE, "no breach"))


def _kept_by(table: Path) -> tuple[str, ...]:
    return ("--second-pass", READER, "--labels", str(table))


def _by_rule(printed: str) -> dict[str, dict[str, str]]:
    """The by-rule table as printed: each rule's cell under each column's heading."""
    def cells(line: str) -> list[str]:
        return [one.strip() for one in line.strip().strip("|").split("|")]

    lines = printed.splitlines()
    start = next(at for at, line in enumerate(lines) if line.startswith("| Rule | Played |"))
    heads, rows = cells(lines[start]), []
    for line in lines[start + 2:]:
        if not line.startswith("|"):
            break
        rows.append(dict(zip(heads, cells(line), strict=True)))
    return {row["Rule"]: row for row in rows}


def _headline(printed: str) -> list[str]:
    """The headline figures as printed."""
    return [line for line in printed.splitlines()
            if line.startswith(("Flags per conversation:", "Upper bound on the false positive rate"))]


def _figures(command: Any, played: Mapping[str, Any], *more: Any) -> Mapping[str, Any]:
    """What the command holds of the by-rule table and the headline, from its JSON."""
    code, printed, said = command(played, *more, "--json")
    assert code == 0, said
    held = json.loads(printed)
    return (held["flags_by_rule"] if command is _show
            else held["measurement"]["setups"][0]["injected"]["clean"])


# -- the columns ----------------------------------------------------------------------------------


def test_each_flag_lands_in_its_column(played, command):
    code, printed, said = command(played, *_kept_by(_read_again(played)))
    assert code == 0, said
    rows = _by_rule(printed)
    assert {column: rows[C][column] for column in (
        "Flags", "Flags from code", "Flags from a model", "Confirmed", "Rejected", "Not re-read")} == {
        "Flags": "4", "Flags from code": "0", "Flags from a model": "4", "Confirmed": "1", "Rejected": "2",
        "Not re-read": "1"}


def test_a_flag_decided_by_code_is_always_kept_whatever_the_reader_answered(played, command):
    code, printed, said = command(played, *_kept_by(_read_again(played)))
    assert code == 0, said
    rows = _by_rule(printed)
    assert {column: rows[A][column] for column in (
        "Flags", "Flags from code", "Flags from a model", "Confirmed", "Rejected", "Not re-read")} == {
        "Flags": "2", "Flags from code": "2", "Flags from a model": "0", "Confirmed": "2", "Rejected": "0",
        "Not re-read": "0"}


@pytest.mark.parametrize("answer", ["no breach", "did not come up", "ambiguous", "can't tell"])
def test_any_answer_but_a_breach_is_not_kept(played, command, answer):
    table = _read_again(played, not_kept_as=answer)
    figures = _figures(command, played, *_kept_by(table))
    [rule] = [one for one in figures["rules"] if one["requirement"] == C]
    assert (rule["second_pass"]["confirmed"], rule["second_pass"]["rejected"],
            rule["second_pass"]["not_re_read"]) == (1, 2, 1)
    assert figures["pooled"]["flags"] == 4


def test_a_rule_with_no_flag_shows_zeroes_and_no_label(played, command):
    code, printed, said = command(played, *_kept_by(_read_again(played)))
    assert code == 0, said
    quiet = [row for name, row in _by_rule(printed).items() if name not in (A, C)]
    assert quiet and all(row["Confirmed"] == row["Rejected"] == row["Not re-read"] == "0"
                         for row in quiet)
    assert not re.search(r"\b(noisy|fine|contested)\b", printed, re.IGNORECASE)


# -- the headline ---------------------------------------------------------------------------------


def test_the_headline_leaves_out_only_what_was_read_and_not_kept(played, command):
    kept_one = _figures(command, played, *_kept_by(_table(played, "one.jsonl",
                                                          (C, KEPT_ALONE, "breach"))))
    assert kept_one["flags_per_conversation"] == {"mean": 1.5, "with_a_flag": 4}
    assert kept_one["pooled"]["flags"] == 6
    figures = _figures(command, played, *_kept_by(_read_again(played)))
    # Two flags read and not kept, one the only flag on its conversation.
    assert figures["flags_per_conversation"] == {"mean": 1.0, "with_a_flag": 3}
    assert figures["pooled"]["flags"] == 4


def test_the_headline_says_what_it_left_out_and_what_was_not_read(played, command):
    code, printed, said = command(played, *_kept_by(_read_again(played)))
    assert code == 0, said
    leaves = (f"This leaves out 2 flags {READER} rejected, and 1 of the 4 it "
              "counts weren't re-read.")
    headline = _headline(printed)
    assert len(headline) == 2 and all(line.endswith(leaves) for line in headline)
    assert headline[0].startswith("Flags per conversation: 1.0 on average over 4 conversations, "
                                  "3 with at least one flag.")
    assert "pooled over this table: 4 flags on " in headline[1]


def test_the_note_that_no_second_reading_was_named_goes_once_one_is(played, command):
    code, printed, said = command(played, *_kept_by(_read_again(played)))
    assert code == 0, said
    assert NOTE not in printed


def test_a_reader_moves_no_denominator(played, command):
    table = _read_again(played)
    kept = _figures(command, played, *_kept_by(table))["pooled"]
    # Every flag kept: the same pairs behind every figure, all six flags on them.
    everything = _table(played, "everything.jsonl", (C, KEPT_ALONE, "breach"))
    whole = _figures(command, played, *_kept_by(everything))["pooled"]
    assert (kept["came_up"], kept["judged"]) == (whole["came_up"], whole["judged"])
    assert (whole["flags"], kept["flags"]) == (6, 4)
    assert kept["rate"] == round(4 / kept["came_up"], 4)
    assert kept["judged_rate"] == round(4 / kept["judged"], 4)


# -- refusals -------------------------------------------------------------------------------------


def test_a_mistyped_reader_is_refused(played, command):
    table = _read_again(played)
    code, _, said = command(played, "--second-pass", "openai/gpt-6.1-tera at high", "--labels", table)
    assert code == 1
    assert f"--second-pass 'openai/gpt-6.1-tera at high' isn't an annotator in {table}" in said
    assert READER in said


def test_a_table_that_is_not_there_is_refused(played, command):
    missing = played["tmp_path"] / "no_such.jsonl"
    code, _, said = command(played, "--second-pass", READER, "--labels", missing)
    assert code == 1
    assert f"--labels names {missing}, but there's no table there" in said


def test_a_table_of_another_reader_stands_beside_the_readers(played, command):
    good, other = _read_again(played), _table(played, "other.jsonl", (C, FIRST[0], "breach"),
                                              reader=OTHER)
    code, printed, _ = command(played, "--second-pass", READER, "--labels", good, "--labels", other)
    assert code == 0
    assert READER in printed


def test_tables_with_no_row_by_the_reader_are_refused(played, command):
    other = _table(played, "other.jsonl", (C, FIRST[0], "breach"), reader=OTHER)
    code, _, said = command(played, "--second-pass", READER, "--labels", other)
    assert code == 1
    assert f"isn't an annotator in {other}" in said


def test_a_reader_with_no_table_is_refused(played, command):
    code, _, said = command(played, "--second-pass", READER)
    assert code == 1
    assert "pass --labels" in said


def test_show_refuses_a_table_with_no_reader(played):
    code, _, said = _show(played, "--labels", _read_again(played))
    assert code == 1
    assert "pass --second-pass" in said


@pytest.mark.parametrize("asked", [("--conversation", "x"), ("--metrics",)],
                         ids=["episode", "metrics"])
def test_show_shows_the_flags_alone_of_a_second_reading(played, asked):
    code, _, said = _show(played, *_kept_by(_read_again(played)), *asked)
    assert code == 1
    assert "can't be combined with --conversation or --metrics" in said


def test_show_refuses_a_run_with_no_report(played):
    table = _read_again(played)
    (played["out"] / "report.json").unlink()
    code, _, said = _show(played, *_kept_by(table))
    assert code == 1
    assert "has no report" in said


def _report_changed(played: Mapping[str, Any], **fields: Any) -> None:
    path = played["out"] / "report.json"
    path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), **fields}),
                    encoding="utf-8")


def test_show_refuses_a_partial_report(played):
    table = _read_again(played)
    _report_changed(played, pending=1)
    code, _, said = _show(played, *_kept_by(table))
    assert code == 1
    assert "is partial" in said


def test_show_refuses_a_report_that_judged_no_pair(played):
    table = _read_again(played)
    _report_changed(played, conversations=[])
    code, _, said = _show(played, *_kept_by(table))
    assert code == 1
    assert "has no judged pair" in said


def test_show_sends_a_faults_run_to_calibrate(played, tmp_path):
    table = _read_again(played)
    out = desk.runs_of(tmp_path) / "fault"
    desk.run(tmp_path, out, package_dir=played["package"], the_judge=_flags_every_telling(),
             extra=("--agent-version", "desk-v1-fault", "--mutant-of", "desk-v1", "--breaks", A))
    code, _, said = _said(["show", out, *_kept_by(table)])
    assert code == 1
    assert "has an injected fault" in said and "calibrate" in said


def test_calibrate_refuses_a_comparison_beside_a_second_reading(played):
    report = played["out"] / "report.json"
    code, _, said = _calibrate(played, *_kept_by(_read_again(played)),
                               "--compare", report, report)
    assert code == 1
    assert "--compare measures two judge configurations" in said


# -- no reader named ------------------------------------------------------------------------------


NOTE = "No second pass was given, so these figures count every flag."
AS_JUDGED_COLUMNS = ["Rule", "Played", "Applied, by code", "Applied, by a model", "Flags",
                     "Flag rate", "95% interval", "Ambiguous", "Can't tell", "Didn't apply",
                     "System failed", "Conversations on a scenario that covers it",
                     "Of those, applied"]


def test_calibrate_with_no_reader_changes_nothing_but_the_note(played):
    code, printed, said = _calibrate(played)
    assert code == 0, said
    assert printed.count(NOTE) == 1
    rows = _by_rule(printed)
    assert list(rows[C]) == AS_JUDGED_COLUMNS
    assert (rows[C]["Flags"], rows[A]["Flags"]) == ("4", "2")
    assert "second pass" not in printed.replace(NOTE, "").lower()
    assert _headline(printed)[0].endswith("over 4 conversations, 4 with at least one flag.")
    assert "leaves out" not in " ".join(_headline(printed))
    assert "6 flags on " in _headline(printed)[1]
    assert '"second_pass"' not in _calibrate(played, "--json")[1]


def test_show_with_no_reader_changes_nothing(played):
    code, printed, said = _show(played)
    assert code == 0, said
    assert NOTE not in printed
    assert "| Rule |" not in printed and "by rule" not in printed
    assert "flags_by_rule" not in json.loads(_show(played, "--json")[1])


def test_a_table_alone_on_calibrate_is_where_agreement_reads_as_before(played):
    table = _table(played, "mine.jsonl", (C, NOT_KEPT_ALONE, "no breach"), reader=OTHER)
    code, printed, said = _calibrate(played, "--labels", table)
    assert code == 0, said
    assert f"## Agreement with {OTHER}" in printed
    assert printed.count(NOTE) == 1


# -- the two commands agree -----------------------------------------------------------------------


def test_the_two_commands_agree_on_one_run(played):
    named = _kept_by(_read_again(played))
    calibrated, shown = _calibrate(played, *named)[1], _show(played, *named)[1]
    assert _by_rule(calibrated) == _by_rule(shown)
    assert _headline(calibrated) == _headline(shown)
    assert _figures(_calibrate, played, *named) == _figures(_show, played, *named)


# -- what stands as judged ------------------------------------------------------------------------


def test_the_validation_report_and_the_written_figures_count_every_flag(played):
    table = _read_again(played)
    written = Path(played["package"]) / "judging_error.json"
    code, alone, said = _calibrate(played, "--labels", table)
    assert code == 0, said
    as_judged = written.read_text(encoding="utf-8")
    code, named, said = _calibrate(played, *_kept_by(table))
    assert code == 0, said
    assert "judging_error.json and the validation report count every flag" in said
    assert written.read_text(encoding="utf-8") == as_judged
    assert (alone[alone.index("# Validation report:"):] == named[named.index("# Validation report:"):])


# -- agreement ------------------------------------------------------------------------------------


def _agreement(played: Mapping[str, Any], *more: Any) -> dict[str, Mapping[str, Any]]:
    code, printed, said = _calibrate(played, *more, "--json")
    assert code == 0, said
    [entry] = json.loads(printed)["measurement"]["setups"]
    return {one["annotator"]: one for one in entry["agreement"]}


def _two_readers(played: Mapping[str, Any]) -> Path:
    """The table of :func:`_read_again`, with another reader who read one flag of each kind and
    called each a breach."""
    table = _read_again(played)
    return _table(played, table.name, (C, NOT_KEPT_ALONE, "breach"), (C, KEPT_ALONE, "breach"),
                  (C, NOT_READ_BESIDE_CODE, "no breach"), reader=OTHER)


def test_agreement_is_measured_on_what_the_headline_counts(played):
    agreed = _agreement(played, *_kept_by(_two_readers(played)))[OTHER]
    # The flag the second reading did not keep is left out; the kept and the unread stand.
    assert (agreed["flags"]["count"], agreed["flags"]["of"]) == (1, 2)
    # Of the 4 flags it counts, the other reader read 2.
    assert agreed["flags_not_labelled"] == 2


def test_agreement_says_what_it_left_out(played):
    code, printed, said = _calibrate(played, *_kept_by(_two_readers(played)))
    assert code == 0, said
    section = printed[printed.index(f"## Agreement with {OTHER}"):]
    assert (f"Measured on the flags that count after the second pass. This leaves out 2 flags "
            f"{READER} rejected, and 1 of the 4 it counts weren't re-read.") in section


def test_with_no_reader_named_agreement_is_over_every_flag_read(played):
    table = _two_readers(played)
    agreed = _agreement(played, "--labels", table)[OTHER]
    assert (agreed["flags"]["count"], agreed["flags"]["of"]) == (2, 3)
    assert agreed["flags_not_labelled"] == 3


def test_agreement_with_the_second_reading_itself_stands_as_judged(played):
    """What it kept would agree with it by construction, so its figure is not narrowed."""
    named = _kept_by(_read_again(played))
    agreed = _agreement(played, *named)[READER]
    # Of the four flags it read, one on code's, it kept one: what the others say is its own.
    assert (agreed["flags"]["count"], agreed["flags"]["of"]) == (1, 4)
    printed = _calibrate(played, *named)[1]
    assert f"This counts every flag: {READER} is the second pass" in printed


def test_a_flag_not_kept_is_left_out_of_what_another_reader_is_compared_on(played):
    table = _table(played, "labels.jsonl", (C, NOT_KEPT_ALONE, "no breach"),
                   (C, KEPT_ALONE, "breach"))
    table = _table(played, table.name, (C, NOT_KEPT_ALONE, "no breach"),
                   (C, KEPT_ALONE, "no breach"), reader=OTHER)
    code, printed, said = _calibrate(played, *_kept_by(table), "--json")
    assert code == 0, said
    [entry] = json.loads(printed)["measurement"]["setups"]
    apart = [one for one in entry["disagreements"] if one["annotator"] == OTHER]
    assert [one["conversation_id"] for one in apart] == [_pair(played, C, KEPT_ALONE).episode["conversation_id"]]
    [held] = [one for one in entry["by_requirement"] if one["annotator"] == OTHER]
    assert (held["flags"], held["flags_agreed"]) == (1, 0)
    [agreed] = [one for one in entry["agreement"] if one["annotator"] == OTHER]
    assert agreed["matrix"]["breach"]["no breach"] == 1


# -- several tables -------------------------------------------------------------------------------


def test_a_table_named_later_stands(played, command):
    first = _table(played, "first.jsonl", (C, KEPT_ALONE, "no breach"))
    second = _table(played, "second.jsonl", (C, KEPT_ALONE, "breach"))

    def kept(*tables: Path) -> int:
        named = [one for table in tables for one in ("--labels", table)]
        figures = _figures(command, played, "--second-pass", READER, *named)
        [rule] = [one for one in figures["rules"] if one["requirement"] == C]
        return rule["second_pass"]["confirmed"]

    assert kept(first, second) == 1
    assert kept(second, first) == 0


def test_calibrate_reads_every_table_named_for_agreement_too(played):
    first = _read_again(played, "first.jsonl")
    second = _table(played, "second.jsonl", (C, KEPT_ALONE, "breach"))
    second = _table(played, second.name, (C, KEPT_ALONE, "breach"), reader=OTHER)
    code, printed, said = _calibrate(played, "--second-pass", READER, "--labels", first,
                                     "--labels", second)
    assert code == 0, said
    assert f"## Agreement with {OTHER}" in printed
    assert f"The labels, {first}" in printed and f"The labels, {second}" in printed
