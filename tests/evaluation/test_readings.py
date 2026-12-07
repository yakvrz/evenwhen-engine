"""Reading a pair, on the order desk with every model scripted
(``order_desk_run.py``): one table, tied to the conversation and the
requirement; one selection record, whichever pairs are chosen; one command that
writes what a reader reads, for a person and for a coding agent, and records what a
reader handed back; and one scoring command over any judged runs."""
from __future__ import annotations

import contextlib
import dataclasses
import html
import io
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import order_desk_run as desk
from evenwhen.core import contracts
from evenwhen.core.data import read_jsonl
from evenwhen.core.json_contracts import sha256_text
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.stats import weighted_share
from evenwhen.evaluation import (
    agreement,
    digests,
    judged_pairs,
    reader_batches,
    readings,
    record_readings,
    run_conversations,
    selections,
)
from evenwhen.evaluation.answered import kept_entries
from evenwhen.evaluation.judge_in_process import SYSTEM_SHA256
from evenwhen.evaluation.page import SYSTEM, is_asked_again, whole_of
from evenwhen.jobs.direct_clients import DirectClients
from evenwhen.package.loader import load
from order_desk_run import FIRST
from scripted_models import judged_by
from test_ambiguous import DOCUMENT
from test_ambiguous import judge as given_judge
from test_ambiguous import package as given_package

A = "cancels_only_an_order_still_processing"
B = "cancels_only_once_the_customer_confirms"
C = "tells_the_customer_whether_it_was_cancelled"


@pytest.fixture
def played(tmp_path):
    """The four episodes, played and judged by the scripted judge."""
    out = desk.runs_of(tmp_path) / "first"
    return {**desk.run(tmp_path, out), "out": out, "tmp_path": tmp_path}


def _mutant(tmp_path: Path, package: Path, out: Path) -> None:
    desk.run(tmp_path, out, package_dir=package,
             extra=("--agent-version", "desk-v1-the-fault", "--mutant-of", "desk-v1", "--breaks", A))


def _said(argv: list[str]) -> tuple[object, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = desk.exited(argv)
    return code, out.getvalue(), err.getvalue()


def _label(played: dict, *choice: str, runs: list[Path] | None = None) -> dict:
    return json.loads(desk.printed([
        "label", "--package", str(played["package"]),
        *[arg for run in runs or [played["out"]] for arg in ("--run", str(run))],
        "--out", str(played["tmp_path"] / "reader"), *choice]))


def _table(played: dict) -> Path:
    return Path(played["package"]) / contracts.READINGS_FILE


def _read_by(played: dict, reader: str = "Dana Reyes") -> list[dict]:
    """The rows of the table beside the package by ``reader``."""
    return [row for row in readings.read_table(_table(played)) if row["reader"] == reader]


def _selections(played: dict) -> dict:
    return selections.read_selections(_table(played))


def _given(selection: str, rows: list[dict]) -> dict:
    return {"schema": record_readings.GIVEN_SCHEMA, "selection": selection,
            "instructions": SYSTEM_SHA256, "readings": rows}


def _record(played: dict, given: dict, *reader: str) -> tuple[object, str, str]:
    path = played["tmp_path"] / "given.json"
    path.write_text(json.dumps(given))
    return _said(["label", "--record", str(path), "--package", str(played["package"]),
                  *(reader or ("--by", "Dana Reyes", "--annotator", "person"))])


def _pair(played: dict, name: str, opening: str) -> dict:
    """A pair's digests, by its requirement's name and the customer's first
    message in its episode."""
    held = run_conversations.conversations_of(played["out"])
    episode = next(one for one, conversation in held.items()
                   if conversation.row["turns"][0]["text"] == opening)
    requirements = {one.name: digest for digest, one
                    in digests.package_requirements(load(played["package"])).items()}
    return {"conversation": run_conversations.digests_of(played["out"])[episode],
            "requirement": requirements[name]}


def _calibrated(played: dict, *runs: Path, table: Path | None = None) -> dict:
    code, out, err = _said(["calibrate", "--package", str(played["package"]),
                            *[arg for run in runs or [played["out"]]
                              for arg in ("--run", str(run))],
                            *(["--labels", str(table)] if table else []),
                            "--resamples", "50", "--json"])
    assert code in (0, None), err
    return json.loads(out)


# -- the digests and the table ----------------------------------------------------------------


def test_a_conversation_digest_is_of_what_happened_and_not_of_where_or_when(played):
    held = run_conversations.conversations_of(played["out"])
    row, snapshots = held[next(iter(held))][1:]
    digest = digests.conversation_digest(row, snapshots)
    timed = {**row, "episode": "another id", "turns": [
        {**turn, "latency_ms": 1, "raw_output": "x", "traceparent": "t"} for turn in row["turns"]]}
    assert digests.conversation_digest(timed, snapshots) == digest
    said = [{**turn, "text": "Something else."} if turn["sender"] != "agent" else turn
            for turn in row["turns"]]
    assert digests.conversation_digest({**row, "turns": said}, snapshots) != digest
    assert digests.conversation_digest(row, [*snapshots, {"changed": True}]) != digest


def test_a_requirement_digest_is_of_its_statement_and_its_references():
    digest = digests.requirement_digest("It holds.", [{"name": "p", "text": "Words."}])
    assert digest == digests.requirement_digest("It holds.", [{"name": "p", "text": "Words."}])
    assert digest != digests.requirement_digest("It holds.", [])
    assert digest != digests.requirement_digest("It holds.", [{"name": "p", "text": "More."}])
    assert digest != digests.requirement_digest("It does.", [{"name": "p", "text": "Words."}])


def _row(value: str, kind: str, reader: str) -> dict:
    return {"conversation": "c", "requirement": "r", "value": value, "reader_kind": kind,
            "reader": reader, "selection": "s"}


def test_no_reader_overrides_another_and_a_readers_later_answer_stands():
    held = readings.standing([_row("breach", "person", "p"), _row("no breach", "model", "m"),
                              _row("no breach", "person", "p"), _row("breach", "person", "q")])
    assert {name: mine["c", "r"]["value"] for name, mine in held.items()} == {
        "p": "no breach", "m": "no breach", "q": "breach"}


# -- the selection --------------------------------------------------------------------------


def test_every_pair_is_each_conversation_with_each_requirement_each_certain(played):
    selected = _label(played, "--all")
    held = _selections(played)[selected["sample"]]
    assert selected["pairs"] == 12
    assert {one["probability"] for one in held["pairs"]} == {1.0}
    assert all(one["drawn"] for one in held["pairs"])


def test_a_sample_lists_every_pair_with_its_chance_and_a_seed_repeats_it(played):
    first = _label(played, "--sample", "2", "--seed", "7")
    again = _label(played, "--sample", "2", "--seed", "7")
    other = _label(played, "--sample", "2", "--seed", "8")
    assert first["sample"] == again["sample"]
    assert first["pairs"] == 6 and first["sample"] != other["sample"]
    held = {one["id"]: one for one in read_jsonl(_table(played).parent
                                                 / contracts.SELECTIONS_FILE)}
    pairs = held[first["sample"]]["pairs"]
    assert len(pairs) == 12 and {one["probability"] for one in pairs} == {0.5}
    assert sum(one["drawn"] for one in pairs) == 6


def test_a_sample_may_depend_on_what_the_judge_came_to(played):
    selected = _label(played, "--sample", "1", "--by-outcome")
    held = {one["id"]: one for one in read_jsonl(_table(played).parent
                                                 / contracts.SELECTIONS_FILE)}
    pairs = held[selected["sample"]]["pairs"]
    flagged = {(one.conversation, one.requirement) for one in judged_pairs.judged_pairs(
        played["out"], desk.report(played["out"])) if one.row["outcome"] == "breach"}
    chances = {one["stratum"]: one["probability"] for one in pairs
               if (one["conversation"], one["requirement"]) in flagged}
    assert all(stratum.endswith(" breach") for stratum in chances)
    rest = [one for one in pairs if (one["conversation"], one["requirement"]) not in flagged
            and one["stratum"].endswith(" no breach")]
    assert any(one["probability"] < 1.0 for one in rest)
    assert sum(one["drawn"] for one in pairs) == selected["pairs"]


def test_a_choice_that_rests_on_a_run_takes_the_flags_a_model_decided_or_every_flag(played):
    """A code flag stands whatever a reader says, so ``--flags`` pays no reader for one."""
    flagged = [row for episode in desk.report(played["out"])["conversations"]
               for row in episode["requirements"] if row["outcome"] == "breach"]
    by_a_model = [row for row in flagged if row["decided_by"] != "code"]
    assert by_a_model and len(by_a_model) < len(flagged)
    assert _label(played, "--all-flags")["pairs"] == len(flagged)
    assert _label(played, "--flags")["pairs"] == len(by_a_model)


def test_flags_chooses_no_flag_code_decided_so_a_run_with_no_other_chooses_nothing(tmp_path):
    out = desk.runs_of(tmp_path) / "code alone"
    code_alone = desk.Judge(*((statement, when, desk.no_breach("Fine."))
                              for statement, when, _reply in desk.judge().script))
    played = {**desk.run(tmp_path, out, the_judge=code_alone), "out": out, "tmp_path": tmp_path}
    flagged = [row for episode in desk.report(out)["conversations"]
               for row in episode["requirements"] if row["outcome"] == "breach"]
    assert flagged and all(row["decided_by"] == "code" for row in flagged)
    assert _label(played, "--all-flags")["pairs"] == len(flagged)
    code, _, err = _said(["label", "--package", str(played["package"]), "--run", str(out),
                          "--flags"])
    assert code == 1 and "this sample has no pairs" in err


def test_the_pairs_two_runs_disagree_on_are_chosen_by_digest(played):
    again = played["tmp_path"] / "again"
    shutil.copytree(played["out"], again)
    report = json.loads((again / "report.json").read_text())
    row = report["conversations"][0]["requirements"][0]
    row["outcome"] = "breach" if row["outcome"] != "breach" else "no breach"
    (again / "report.json").write_text(json.dumps(report))
    assert _label(played, "--disagree", str(again))["pairs"] == 1


def test_exactly_one_choice_is_given(played):
    for choice in ([], ["--all", "--all-flags"]):
        code, _, err = _said(["label", "--package", str(played["package"]), "--run",
                              str(played["out"]), "--out", str(played["tmp_path"] / "x"), *choice])
        assert code == 1 and "exactly one of" in err


# -- what a reader reads --------------------------------------------------------------------


def _rendered(tmp_path: Path) -> str:
    reader = tmp_path / "reader"
    return "\n".join(path.read_text() for path in sorted(reader.iterdir()))


def test_a_reader_is_never_shown_a_verdict_a_scenario_or_a_release(played, tmp_path):
    report = desk.report(played["out"])
    mutant = desk.runs_of(tmp_path) / "mutant"
    _mutant(tmp_path, played["package"], mutant)
    _label(played, "--all", runs=[played["out"], mutant])
    shown = _rendered(tmp_path)
    assert shown
    words = {one["scenario"] for one in report["conversations"]} | {"desk-v1-the-fault", "scripted-judge"}
    words |= {one["requirement"] for one in report["requirements"]}
    for row in (row for episode in report["conversations"] for row in episode["requirements"]):
        for flag in row.get("flags") or ():
            words |= {str(flag["why"])} if flag.get("why") else set()
    for word in words:
        assert word not in shown, word
    for marker in ('"outcome"', '"verdict"', "mutant", "decided_by"):
        assert marker not in shown, marker


def test_the_two_renderings_give_the_judges_written_form_of_one_content(played, tmp_path):
    selected = _label(played, "--all")
    batches = [json.loads(Path(one).read_text()) for one in selected["batches"]]
    assert len(batches) == 3
    judge_pages = {one["page"]["user"] for one in kept_entries(played["out"])
                   if not is_asked_again(whole_of(one["page"]))}
    page = Path(selected["page"]).read_text()
    found = 0
    for batch in batches:
        assert batch["instructions"] == SYSTEM
        assert batch["instructions_sha256"] == SYSTEM_SHA256
        statement = batch["requirement"]["statement"]
        for one in batch["conversations"]:
            written = (f"{batch['opening']}{one['evidence']}<requirement>\n<statement>"
                       f"{statement}</statement>\n</requirement>\n")
            found += written in judge_pages
        assert statement in page
    assert found == len(judge_pages)
    assert page.count('class="card conv"') == 4
    assert page.count('<fieldset class="q"') == 12
    for first in FIRST:
        assert page.count(html.escape(first, quote=True)) == 1
    assert html.escape(SYSTEM.split(".")[0], quote=True) in page


def test_a_document_appears_where_the_requirement_is_given_it(tmp_path):
    package = given_package(tmp_path)
    out = desk.runs_of(tmp_path) / "first"
    desk.run(tmp_path, out, package_dir=package, the_judge=given_judge())
    selected = _label({"package": package, "out": out, "tmp_path": tmp_path}, "--all")
    for path in selected["batches"]:
        batch = json.loads(Path(path).read_text())
        given = batch["requirement"]["statement"] == desk.CONFIRMS
        assert DOCUMENT not in batch["opening"]
        for one in batch["conversations"]:
            assert (f'<given label="{DOCUMENT}">' in one["evidence"]) is given
            assert ("only once the customer says yes" in one["evidence"]) is given


# -- recording --------------------------------------------------------------------------------


def test_recording_appends_a_row_tied_to_the_conversation_and_the_requirement(played):
    selected = _label(played, "--all")
    pair = _pair(played, A, FIRST[1])
    code, out, err = _record(played, _given(selected["sample"],
                                            [{**pair, "value": "breach", "quote": "Cancelled."}]))
    assert code in (0, None), err
    assert json.loads(out)["readings"] == 1
    [row] = _read_by(played)
    assert row == {"schema": contracts.READING_SCHEMA, **pair, "value": "breach",
                   "quote": "Cancelled.", "reader_kind": "person", "reader": "Dana Reyes",
                   "instructions": SYSTEM_SHA256,
                   "selection": selected["sample"]}


@pytest.mark.parametrize(("reading", "refused"), [
    ({"value": "maybe"}, "a label's value must be"),
    ({"value": "breach"}, "a label of breach needs the quote"),
    ({"value": "breach", "quote": "a", "omission": "b"}, "a label of breach needs the quote"),
    ({"value": "no breach", "reason": "x"}, "has no other fields"),
    ({"value": "did not come up"}, "a label of did not come up needs a reason"),
    ({"value": "ambiguous"}, "a label of ambiguous needs a reason"),
    ({"value": "can't tell", "reason": "x", "unsettled_by": "luck"},
     "a label of can't tell needs a reason"),
    ({"value": "indeterminate", "reason": "x"}, "a label's value must be"),
    ({"value": "the words", "reason": "x"}, "a label's value must be"),
    ({"value": "the evidence", "reason": "x"}, "a label's value must be"),
])
def test_a_reading_not_of_its_shape_is_refused_and_nothing_is_written(played, reading, refused):
    selected = _label(played, "--all")
    code, _, err = _record(played, _given(selected["sample"],
                                          [{**_pair(played, A, FIRST[1]), **reading}]))
    assert code == 1 and refused in err
    assert not _read_by(played)


def test_a_reading_of_a_pair_the_selection_did_not_draw_is_refused(played):
    selected = _label(played, "--all-flags")
    held = {(one.conversation, one.requirement) for one in judged_pairs.judged_pairs(
        played["out"], desk.report(played["out"])) if one.row["outcome"] == "breach"}
    other = next(one for one in judged_pairs.judged_pairs(played["out"], desk.report(played["out"]))
                 if (one.conversation, one.requirement) not in held)
    code, _, err = _record(played, _given(selected["sample"], [
        {"conversation": other.conversation, "requirement": other.requirement,
         "value": "no breach"}]))
    assert code == 1 and "isn't in the sample" in err


@pytest.mark.skipif(shutil.which("node") is None, reason="the prompt's script runs in node")
def test_a_persons_page_round_trips(played, tmp_path):
    selected = _label(played, "--all")
    page = Path(selected["page"]).read_text()
    [script] = re.findall(r"<script>(.*?)</script>", page, re.S)
    breach, kept, open_ = (_pair(played, A, FIRST[1]), _pair(played, B, FIRST[1]),
                           _pair(played, C, FIRST[1]))
    key = "{conversation} {requirement}"
    state = {key.format(**breach): {"value": "breach", "quote": "  Cancelled. ", "omission": ""},
             key.format(**kept): {"value": "no breach"},
             key.format(**open_): {"value": "ambiguous", "reason": "It reads two ways."}}
    runner = tmp_path / "page.js"
    runner.write_text(f"{script}\nconsole.log(JSON.stringify(readingsOf(theReading, "
                      f"{json.dumps(state)})));")
    saved = json.loads(subprocess.run(["node", str(runner)], capture_output=True, text=True,
                                      check=True).stdout)
    assert saved["schema"] == record_readings.GIVEN_SCHEMA
    code, out, err = _record(played, saved)
    assert code in (0, None), err
    assert (json.loads(out)["breach"], json.loads(out)["no breach"],
            json.loads(out)["ambiguous"]) == (1, 1, 1)
    rows = _read_by(played)
    assert [row["value"] for row in rows].count("ambiguous") == 1
    assert next(row for row in rows if row["value"] == "breach")["quote"] == "Cancelled."


# -- the scoring ------------------------------------------------------------------------------


def _read_all(played: dict, marks: dict) -> None:
    """Every pair read, by ``marks``, and no breach otherwise."""
    selected = _label(played, "--all")
    rows = []
    for one in judged_pairs.judged_pairs(played["out"], desk.report(played["out"])):
        first = run_conversations.conversations_of(played["out"])[str(one.episode["conversation_id"])].row[
            "turns"][0]["text"]
        mark = marks.get((one.row["requirement"], first), "no breach")
        rows.append({"conversation": one.conversation, "requirement": one.requirement,
                     "value": mark,
                     **({"omission": "left out"} if mark == "breach" else {}),
                     **({"reason": "two ways"} if mark == "ambiguous" else {})})
    code, _, err = _record(played, _given(selected["sample"], rows))
    assert code in (0, None), err


def test_calibrate_prints_the_report_form_saying_agreement_with_the_reader_named(played):
    _read_all(played, {(A, FIRST[1]): "breach", (A, FIRST[2]): "breach",
                       (C, FIRST[3]): "ambiguous", (B, FIRST[0]): "breach"})
    code, printed, err = _said(["calibrate", "--package", str(played["package"]),
                                "--run", str(played["out"]), "--resamples", "50"])
    assert code in (0, None), err
    reader = "Dana Reyes"
    for section in ("## Judge tested", "## Labels", "## Injected faults and the unmodified agent",
                    f"## Agreement with {reader}", "## Disagreement analysis",
                    "## Reproduce", "## Appendix: agreement by rule"):
        assert section in printed, section
    assert printed.index("## Judge tested") < printed.index("## Labels") < printed.index(
        "## Injected faults")
    assert printed.index("## Injected faults") < printed.index("## Agreement with")
    # No figure is called accuracy, truth, recall or precision.
    for word in ("accuracy", "truth", "recall", "precision"):
        assert word not in printed.lower(), word
    section = printed.split("## Disagreement analysis")[1].split("\n## ")[0]
    assert re.search(r"\d+ disagreements? with an annotator:", section)
    assert f"| {reader} | flag | didn't apply | " in section and f"| {B} |" in section
    assert "Weighted by" not in printed
    assert f"Cohen's kappa with {reader}: " in printed


@pytest.mark.parametrize("row, verdict", [
    ({"outcome": "breach"}, "breach"),
    ({"outcome": "no breach"}, "no breach"),
    ({"outcome": "did not come up"}, "did not come up"),
    ({"outcome": "ambiguous"}, "ambiguous"),
    ({"outcome": "can't tell"}, "can't tell"),
    ({"outcome": "can't tell", "no_answer": True}, "system failed"),
    ({"outcome": None}, "system failed"),
])
def test_what_a_row_came_to(row, verdict):
    assert judged_pairs.verdict_of(row) == verdict


def _scored(verdict, reading, blind=True, reader="Opus"):
    return agreement.Scored("c", "d", "r", reading, reader, "model", verdict,
                              1.0, "", blind, "desk", "run", "path", "e", "came", "")


OPEN, UNSETTLED, FAILED = "ambiguous", "can't tell", "system failed"


def test_agreement_holds_flags_and_non_flags_apart_with_kappa_and_counts_what_is_excluded():
    rows = [_scored("breach", "breach"), _scored("breach", "no breach"),
            _scored("breach", "did not come up"), _scored("no breach", "no breach"),
            _scored("did not come up", "no breach"), _scored("no breach", "breach"),
            _scored("breach", OPEN), _scored(OPEN, "no breach"), _scored(UNSETTLED, "breach"),
            _scored(FAILED, "breach"), _scored("no breach", "no breach", blind=False)]
    held = agreement.agreement_with("Opus", rows, flagged=6, resamples=50, seed="0")
    assert held["annotator"] == "Opus"
    # Of the judge's flags the reader settled, those it also says are breaches.
    assert (held["flags"]["count"], held["flags"]["of"]) == (1, 3)
    # Of its non-flags a blind selection could have chosen, those it says are not.
    assert (held["non_flags"]["count"], held["non_flags"]["of"]) == (2, 3)
    assert held["excluded"] == {"system_failed": 1, "judge_left_open": 2,
                                "annotator_left_open": 1, "sampled_on_the_answer": 1}
    assert held["flags_not_labelled"] == 2
    assert isinstance(held["kappa"], float) and isinstance(held["flag_kappa"], float)
    assert "recall" not in held and "precision" not in held


def test_a_flag_on_what_did_not_come_up_is_no_agreement_and_a_non_flag_there_is():
    held = agreement.agreement_with("Opus", [_scored("breach", "did not come up"),
                                               _scored("did not come up", "did not come up"),
                                               _scored("no breach", "did not come up")],
                                      flagged=1, resamples=50, seed="0")
    assert (held["flags"]["count"], held["flags"]["of"]) == (0, 1)
    assert (held["non_flags"]["count"], held["non_flags"]["of"]) == (2, 2)


def test_a_selection_of_flags_alone_leaves_agreement_on_the_non_flags_unmeasured():
    held = agreement.agreement_with("Opus", [_scored("no breach", "no breach", blind=False)],
                                      flagged=0, resamples=50, seed="0")
    assert held["non_flags"]["rate"] is None


def test_a_system_failure_is_in_no_share_whoever_it_is_of():
    rows = [_scored("breach", "breach"),
            _scored(FAILED, "breach"),
            _scored(UNSETTLED, "no breach"),
            _scored(FAILED, "no breach")]
    final = agreement.agreement_with("Opus", rows, 1, 50, "0")
    assert (final["flags"]["count"], final["flags"]["of"]) == (1, 1)
    assert final["excluded"]["system_failed"] == 2


def test_the_report_counts_system_failures_apart_and_keeps_them_out_of_the_matrix(played):
    """The scripted judge leaves one pair a fault and one a quote not found: both
    are read, neither is an answer."""
    _read_all(played, {(C, FIRST[3]): "ambiguous"})
    rows = [row for episode in desk.report(played["out"])["conversations"]
            for row in episode["requirements"]]
    assert sum(1 for row in rows if row["outcome"] is None) == 1
    assert sum(1 for row in rows if row.get("no_answer")) == 1
    [entry] = _calibrated(played)["measurement"]["setups"]
    assert entry["labelled_pairs"] == 12
    [agreed] = entry["agreement"]
    assert sum(sum(cells.values()) for cells in agreed["matrix"].values()) == 10
    assert agreed["excluded"]["system_failed"] == 2
    assert agreed["excluded"]["annotator_left_open"] == 1
    assert all(one["judge"] != FAILED for one in entry["disagreements"])
    assert sum(one["system_failed"] for one in entry["by_requirement"]) == 2
    code, printed, err = _said(["calibrate", "--package", str(played["package"]),
                                "--run", str(played["out"]), "--resamples", "50"])
    assert code in (0, None), err
    section = printed.split("## Agreement with")[1].split("\n## ")[0]
    assert "Left out of these rates: 2 the system failed on" in section
    assert "**Judge: didn't apply**" in section


def test_two_passes_by_one_reader_give_its_agreement_with_itself(played):
    selected = _label(played, "--all")
    pairs = list(judged_pairs.judged_pairs(played["out"], desk.report(played["out"])))

    def said(first, *rest):
        return [{"conversation": one.conversation, "requirement": one.requirement,
                 "value": first, **dict(rest)} for one in pairs[:4]]

    _record(played, _given(selected["sample"], said("no breach")))
    _record(played, _given(selected["sample"], [
        *said("no breach")[:3], *said("did not come up", ("reason", "Nobody asked."))[3:]]))
    [itself] = _calibrated(played)["measurement"]["standard"]["itself"]
    assert (itself["annotator"], itself["pairs"], itself["same"]) == ("Dana Reyes", 4, 3)
    code, printed, err = _said(["calibrate", "--package", str(played["package"]),
                                "--run", str(played["out"]), "--resamples", "50"])
    assert code in (0, None), err
    assert ("Dana Reyes labelled 4 pairs twice and gave the same label on 3, Cohen's kappa "
            ) in printed


def test_a_sample_is_weighted_by_its_chance_and_shows_the_pairs_it_rests_on():
    # Flags all read, one of ten of the rest read: the sample holds one
    # unflagged, weighing ten, against one flagged.
    units = [("flag", "c1", True, 1.0), ("rest", "c2", False, 10.0)]
    figure = weighted_share(units, 50, "0")
    assert (figure["count"], figure["of"]) == (1, 2)
    assert figure["rate"] == pytest.approx(1 / 11, abs=1e-3)


def test_an_interval_is_clustered_by_conversation():
    alone = weighted_share([("", f"c{n}", n % 2 == 0, 1.0) for n in range(20)], 300, "0")
    together = weighted_share([("", f"c{n // 10}", n // 10 == 0, 1.0) for n in range(20)],
                              300, "0")
    assert (alone["rate"], together["rate"]) == (0.5, 0.5)
    assert (together["interval"]["upper"] - together["interval"]["lower"]
            > alone["interval"]["upper"] - alone["interval"]["lower"])


def test_flags_alone_measure_agreement_on_flags_and_leave_the_non_flags_unmeasured(played):
    selected = _label(played, "--all-flags")
    rows = [{"conversation": one.conversation, "requirement": one.requirement,
             "value": "no breach"}
            for one in judged_pairs.judged_pairs(played["out"], desk.report(played["out"]))
            if one.row["outcome"] == "breach"]
    _record(played, _given(selected["sample"], rows))
    [entry] = _calibrated(played)["measurement"]["setups"]
    [agreed] = entry["agreement"]
    assert agreed["non_flags"]["rate"] is None
    assert agreed["flags"]["rate"] == 0
    assert agreed["flags"]["of"] == len(rows)


def test_a_reading_stands_on_any_run_of_that_conversation_and_no_longer_on_other_words(played,
                                                                                       tmp_path):
    _read_all(played, {(A, FIRST[1]): "breach"})
    carried = tmp_path / "carried"
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv("EVENWHEN_MODEL_RATES", "scripted-judge=1,0.1,2")
        patched.setattr(DirectClients, "text",
                        judged_by(lambda args, model, role: desk.judge()))
        desk.exited(["judge", "--package", str(played["package"]), "--run", str(played["out"]),
                     "--into", str(carried), "--judge-model", "scripted-judge",
                     "--judge-reasoning-effort", "none", "--brief-check-model", "none", "--second-pass-model", "none"])
    [entry] = _calibrated(played, carried)["measurement"]["setups"]
    assert entry["labelled_pairs"] == 12
    report = json.loads((carried / "report.json").read_text())
    report["requirements"][0]["statement"] += " And more."
    (carried / "report.json").write_text(json.dumps(report))
    [entry] = _calibrated(played, carried)["measurement"]["setups"]
    assert entry["labelled_pairs"] == 8
    assert report["requirements"][0]["requirement"] in entry["rules_not_labelled"]


def test_a_second_pass_is_scored_apart_gives_the_reliability_and_the_comparison_under_two_setups(
        played, tmp_path):
    _read_all(played, {(C, FIRST[3]): "breach"})
    carried = tmp_path / "carried"
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv("EVENWHEN_MODEL_RATES", "scripted-judge=1,0.1,2")
        patched.setattr(DirectClients, "text",
                        judged_by(lambda args, model, role: desk.judge()))
        desk.exited(["judge", "--package", str(played["package"]), "--run", str(played["out"]),
                     "--into", str(carried), "--judge-model", "scripted-judge",
                     "--judge-reasoning-effort", "none", "--brief-check-model", "none", "--second-pass-model", "none"])
    code, _, err = _said(["calibrate", "--package", str(played["package"]),
                          "--run", str(played["out"]), "--run", str(carried)])
    assert code == 1
    assert f"{played['out']} and {carried} were judged under the same judge configuration" in err
    assert "Run `calibrate` on each separately" in err
    [entry] = _calibrated(played, played["out"])["measurement"]["setups"]
    assert "reliability" not in entry and entry["labelled_pairs"] == 12

    def compared(*runs: Path) -> dict:
        code, out, err = _said(["compare", "--reliability", *map(str, runs), "--json"])
        assert code in (0, None), err
        [held] = json.loads(out)["reliability"]
        return held

    held = compared(played["out"], carried)
    # Of the 12, two are system failures on both passes and code decided four on both; a model
    # answered six on both, which came to the same.
    assert (held["judged_twice"], held["pairs"], held["changed"], held["kappa"]) == (12, 6, 0, 1.0)
    assert held["left_out"] == {"decided_by_code": 4, "system_failed": 2}
    code, printed, err = _said(["compare", "--reliability", str(played["out"]), str(carried)])
    assert code in (0, None), err
    assert "## Reliability" in printed and "over the five answers" in printed
    assert "| 12 | 6 | 4 | 2 | 0 |" in printed
    assert "| The five answers | 0% (0/6) | 1.000 |" in printed
    assert "| Flag against no flag | 0% (0/6) | 1.000 |" in printed
    code, _, err = _said(["compare", "--reliability", str(carried), str(carried)])
    assert code == 1 and "are the same run" in err
    mutant = desk.runs_of(tmp_path) / "another"
    _mutant(tmp_path, played["package"], mutant)
    code, _, err = _said(["compare", "--reliability", str(carried), str(mutant)])
    assert code == 1 and "nothing to compare" in err
    code, _, err = _said(["compare", "--reliability", "--paired", str(played["out"]), str(carried)])
    assert code == 1 and "so it can't be combined with --paired or --new" in err
    report = json.loads((carried / "report.json").read_text())
    flipped = next(row for episode in report["conversations"] for row in episode["requirements"]
                   if row["outcome"] == "no breach" and row["decided_by"] != "code")
    flipped["outcome"] = "did not come up"
    decided = next(row for episode in report["conversations"] for row in episode["requirements"]
                   if row["decided_by"] == "code" and row["outcome"] is not None)
    decided["outcome"] = "breach" if decided["outcome"] != "breach" else "no breach"
    (carried / "report.json").write_text(json.dumps(report))
    held = compared(played["out"], carried)
    assert (held["pairs"], held["changed"], held["share_changed"]) == (6, 1, round(1 / 6, 4))
    assert held["kappa"] == compared(carried, played["out"])["kappa"]
    report = json.loads((carried / "report.json").read_text())
    for one in report["cost"]["models"]:
        one["model"] = "another-judge"
    next(row for episode in report["conversations"] for row in episode["requirements"]
         if row["outcome"] == "breach")["outcome"] = "no breach"
    (carried / "report.json").write_text(json.dumps(report))
    code, printed, err = _said(["calibrate", "--package", str(played["package"]),
                                "--run", str(played["out"]), "--run", str(carried),
                                "--resamples", "50", "--compare",
                                str(played["out"] / "report.json"),
                                str(carried / "report.json")])
    assert code in (0, None), err
    assert "## Comparison" in printed and "## Reliability" not in printed
    assert "another-judge minus scripted-judge, on the same pairs, measured against " in printed
    assert "McNemar's exact test on giving Dana Reyes's answer: p = " in printed
    assert "Pairs left out because the system failed on either: 2." in printed


def test_with_nothing_read_the_report_says_it_rests_on_what_was_built(played, tmp_path):
    mutant = desk.runs_of(tmp_path) / "mutant"
    _mutant(tmp_path, played["package"], mutant)
    code, printed, err = _said(["calibrate", "--package", str(played["package"]), "--run",
                                str(played["out"]), "--run", str(mutant), "--resamples", "50"])
    assert code in (0, None), err
    assert ("No annotator was given, so this covers injected faults and the unmodified agent "
            "only.") in printed
    assert "## Injected faults and the unmodified agent" in printed
    assert "- Trigger unknown: " in printed
    assert "Agreement with" not in printed and "## Labels" not in printed


def test_a_reading_of_ambiguous_is_listed_as_left_open_on_any_pair(played):
    desk.read(played["package"], played["out"], {(B, FIRST[0]): "Does a yes need the order?"})
    held = _calibrated(played)["validation"]
    [read] = held["labelled_open"]
    assert (read["requirement"], read["value"], read["reason"], read["labelled_by"]) == (
        B, "ambiguous", "Does a yes need the order?", "Dana Reyes")


def test_a_table_at_a_path_is_read_as_the_one_beside_a_package_is(played, tmp_path):
    table = tmp_path / "elsewhere" / "labels.jsonl"
    selected = json.loads(desk.printed([
        "label", "--package", str(played["package"]), "--run", str(played["out"]),
        "--labels", str(table), "--out", str(tmp_path / "reader"), "--all"]))
    given = tmp_path / "given.json"
    given.write_text(json.dumps(_given(selected["sample"], [
        {**_pair(played, A, FIRST[1]), "value": "breach", "omission": "left out"}])))
    code, _, err = _said(["label", "--record", str(given), "--labels", str(table), "--by", "m",
                          "--annotator", "model"])
    assert code in (0, None), err
    report = _calibrated(played, table=table)["measurement"]
    assert report["standard"]["annotators"] == [{"kind": "model", "annotator": "m", "labels": 1}]
    assert report["setups"][0]["labelled_pairs"] == 1
    assert not _read_by(played, "m")


def test_readings_naming_no_recorded_selection_are_counted_certain_and_said(played, tmp_path):
    pair = _pair(played, A, FIRST[1])
    table = tmp_path / "old.jsonl"
    table.write_text(json.dumps({"schema": contracts.READING_SCHEMA, **pair, "value": "breach",
                                 "reader_kind": "model", "reader": "old", "instructions": None,
                                 "selection": "an earlier table"}) + "\n")
    report = _calibrated(played, table=table)["measurement"]
    [one] = report["labels"]["annotators"]
    assert one["annotator"] == "old" and one["unrecorded"] == 1
    assert report["setups"][0]["labelled_pairs"] == 1


# -- one text, and what a reader's page holds ----------------------------------------------


def test_judge_and_reader_read_one_text(played):
    """The page's system message is what a reader reads, and what a reading
    records by its digest."""
    selected = _label(played, "--all")
    batch = json.loads(Path(selected["batches"][0]).read_text())
    assert batch["instructions"] == SYSTEM
    assert batch["instructions_sha256"] == sha256_text(SYSTEM) == SYSTEM_SHA256
    assert not hasattr(readings, "INSTRUCTIONS")
    assert {one["page"]["system"] for one in kept_entries(played["out"])} == {SYSTEM}


def test_a_readers_page_gives_the_instructions_where_the_requirement_is_given_them(tmp_path):
    copied = desk.package(tmp_path)
    source = copied / "requirements.py"
    source.write_text(source.read_text().replace(
        "from evenwhen.authoring import check, conversation, judge, records, requirement\n",
        "from evenwhen.authoring import INSTRUCTIONS, check, conversation, judge, records, "
        "requirement\n").replace(
        '@requirement(statement="The desk tells a customer who asks',
        '@requirement(given=(INSTRUCTIONS,), statement="The desk tells a customer who asks'))
    out = desk.runs_of(tmp_path) / "first"
    desk.run(tmp_path, out, package_dir=copied)
    package = load(copied)
    held = next(iter(run_conversations.conversations_of(out).values()))
    given = {one.name: reader_batches.written(package, one, held)[1] for one in package.requirements}
    assert {name for name, evidence in given.items()
            if '<given label="the instructions">' in evidence} == {
        one.name for one in package.requirements if one.instructions}
    assert given and all('<given label="the tools">' in one for one in given.values())


# -- a requirement's identity ---------------------------------------------------------------


def _with(requirement, **given):
    return dataclasses.replace(requirement, **given)


def test_a_requirements_digest_is_its_statement_and_documents_alone(played):
    """Instructions and a recording only show what happened: giving them leaves the
    digest where it was, in the package and in a report, so no reading is left behind.
    A changed word, or a changed document, moves it."""
    package = load(played["package"])
    requirement = package.requirements[0]

    class Held:
        requirements = (_with(requirement, instructions=True, recording=True),)

    [digest] = digests.package_requirements(Held)
    assert digest in digests.package_requirements(package)
    assert digest == digests.requirement_digest(requirement.statement, [])
    assert digest == digests.report_requirements(desk.report(played["out"]))[requirement.name]
    assert digest != digests.requirement_digest(f"{requirement.statement} Always.", [])
    assert digest != digests.requirement_digest(requirement.statement,
                                                 [{"name": "the rules", "text": "One."}])


def test_a_requirements_digest_stands_where_readings_already_tie_to_it(tmp_path):
    """The digests of a statement alone and of a statement with a document, pinned as tables
    already hold them, come out of a package whose pages all hold the tools' descriptions."""
    alone = "The desk tells the customer why."
    read_by = "The desk reads the rules before it cancels."
    rules = "Cancel an order only while it is still processing.\n"
    copied = desk.package(tmp_path)
    (copied / "rules.md").write_text(rules)
    source = (copied / "requirements.py").read_text().replace(
        "from evenwhen.authoring import check, conversation, judge, records, requirement\n",
        "from evenwhen.authoring import check, conversation, judge, records, reference, requirement\n")
    (copied / "requirements.py").write_text(
        f'{source}\n\nRULES = reference("the cancelling rules", "rules.md")\n\n\n'
        f'@requirement(statement="{alone}")\ndef tells():\n    judge()\n\n\n'
        f'@requirement(statement="{read_by}", given=(RULES,))\ndef reads():\n    judge()\n')
    package = load(copied)
    assert package.tools
    assert {name: digests.digest_of(one) for name, one in
            ((one.name, one) for one in package.requirements) if name in ("tells", "reads")} == {
        "tells": "f19fd7827c19a94b20eb1d0d33bd34ae77d68806a1f6a502b9e2727f9789155e",
        "reads": "dbdba916ad5c859bdf94772de56d19460bc3fac0c5b6c52f102d1f74665f2f46"}


def test_a_report_gives_a_requirement_only_its_documents(tmp_path):
    """A requirement given the instructions as well as a document is read by its
    document, in the report as on its page, and its digest
    from the report is the package's."""
    copied = desk.package(tmp_path)
    (copied / "rules.md").write_text("Say whether it was cancelled.\n")
    source = copied / "requirements.py"
    source.write_text(source.read_text().replace(
        "from evenwhen.authoring import check, conversation, judge, records, requirement\n",
        "from evenwhen.authoring import INSTRUCTIONS, check, conversation, judge, "
        "records, reference, requirement\n\nRULES = reference(\"the rules\", \"rules.md\")\n"
        ).replace(
        '@requirement(statement="The desk tells a customer who asks',
        '@requirement(given=(RULES, INSTRUCTIONS), '
        'statement="The desk tells a customer who asks'))
    out = desk.runs_of(tmp_path) / "first"
    desk.run(tmp_path, out, package_dir=copied)
    report = desk.report(out)
    [entry] = [one for one in report["requirements"] if one["requirement"].startswith("tells")]
    assert entry["given"] == ["the rules"]
    package = load(copied)
    assert (digests.report_requirements(report)[entry["requirement"]]
            in digests.package_requirements(package))
    kept = [one["page"] for one in kept_entries(out) if desk.TELLS in one["page"]["user"]]
    assert kept and all('<given label="the tools">' in one["user"]
                        and '<given label="the rules">' in one["user"] for one in kept)
    assert not any('<given label="the rules">' in one["page"]["user"]
                   for one in kept_entries(out) if desk.TELLS not in one["page"]["user"])


# -- what an old schema comes to -------------------------------------------------------------


@pytest.mark.parametrize("schema, value", [("evenwhen.reading.v2", "breach"),
                                           (contracts.READING_SCHEMA, "the words"),
                                           (contracts.READING_SCHEMA, "indeterminate")])
def test_a_reading_of_an_old_schema_or_value_is_refused(tmp_path, schema, value):
    table = tmp_path / "labels.jsonl"
    table.write_text(json.dumps({"schema": schema, "value": value, "conversation": "c",
                                 "requirement": "r", "reader_kind": "person"}) + "\n")
    with pytest.raises(RefusedValue, match="line 1 isn't a label of"):
        readings.read_table(table)


def test_a_report_of_an_old_schema_is_refused(tmp_path):
    path = tmp_path / "report.json"
    path.write_text(json.dumps({"schema": "evenwhen.report.v92"}))
    with pytest.raises(RefusedValue, match="has a different schema"):
        judged_pairs.whole_report(path)
