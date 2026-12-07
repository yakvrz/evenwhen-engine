"""Reading and judging are one operation, on the order desk with every model scripted
(``order_desk_run.py``): a run is a model and a choice of pairs; verdicts and readings
share one table, each row saying who answered; and any run is scored against whichever
reader is named, no reader overriding another."""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

import pytest

import order_desk_run as desk
from evenwhen.cli import judge as judge_cli
from evenwhen.core import contracts
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import REPORT_SCHEMA
from evenwhen.core.data import read_jsonl
from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.evaluation import (
    judge_setup,
    readings,
    record_readings,
    report_text,
    results,
    run_conversations,
    selections,
)
from evenwhen.evaluation.answered import kept_entries
from evenwhen.evaluation.digests import package_requirements
from evenwhen.evaluation.judge_in_process import SYSTEM_SHA256
from evenwhen.jobs import in_process
from evenwhen.jobs.direct_clients import DirectClients
from evenwhen.package.loader import load
from evenwhen.package.outcomes import Outcome
from evenwhen.package.running import Run
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage, lineage_schema
from order_desk import Judge, breached, no_breach, trial_reply, written
from order_desk_run import CONFIRMS, FIRST, TELLS
from scripted_models import judged_by, judging_models

A = "cancels_only_an_order_still_processing"
B = "cancels_only_once_the_customer_confirms"
C = "tells_the_customer_whether_it_was_cancelled"
JUDGE = "scripted-judge"
STRONGER = "stronger-model"
#: The protocol a stored report was judged under.
EARLIER = "evenwhen.prompt.judge.v43"


class Reader(Judge):
    """A model that says no breach of every page, and a breach of the pages ``flags``
    names by what each must show, quoting what it shows. Every page it is asked is kept."""

    def __init__(self, flags: tuple[str, ...] = (), model: str = STRONGER) -> None:
        super().__init__()
        self.flags = flags
        self.model = model

    def complete_with_metadata(self, page: str, *, system: str, schema, session=None,
                               cached_prefix: int = 0, **_logged):
        required = trial_reply(page)
        if required is not None:
            self.tried.append(page)
            return ProviderCompletion(output=written(required), model=self.model,
                                      input_tokens=100, output_tokens=10)
        self.pages.append(page)
        flagged = next((one for one in self.flags if one in page), None)
        reply = breached(flagged) if flagged is not None else no_breach("It kept it.")
        return ProviderCompletion(output=written(reply), model=self.model, input_tokens=100,
                                  output_tokens=10)


@pytest.fixture
def played(tmp_path):
    """The four episodes, played and judged by the scripted judge."""
    out = desk.runs_of(tmp_path) / "first"
    return {**desk.run(tmp_path, out), "out": out, "tmp_path": tmp_path}


def _said(argv: list[str]) -> tuple[object, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = desk.exited(argv)
    return code, out.getvalue(), err.getvalue()


def _judged(played: dict, model: object, *argv: str, run: Path | None = None
            ) -> tuple[object, str, str]:
    """``judge`` on the run ``played``, by the model ``model`` as its judge."""
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv("EVENWHEN_MODEL_RATES", f"{JUDGE}=1,0.1,2;{STRONGER}=1,0.1,2")
        patched.setattr(DirectClients, "text",
                        judged_by(lambda args, name, role: model))
        return _said(["judge", "--package", str(played["package"]),
                      "--run", str(run or played["out"]), "--judge-model", model.model,
                      "--judge-reasoning-effort", "none", "--brief-check-model", "none", "--second-pass-model", "none", "--max-parallelism", "1",
                      "--env-file", str(played["tmp_path"] / "absent.env"), *argv])


def _concluded(said: tuple[object, str, str]) -> None:
    """That a whole pass wrote its report."""
    code, _, err = said
    assert code in (None, 0), err
    assert "wrote " in err, err


def _table(played: dict) -> Path:
    return Path(played["package"]) / contracts.READINGS_FILE


def _rows(played: dict, reader: str) -> list[dict]:
    return [row for row in readings.read_table(_table(played)) if row["reader"] == reader]


def _digests(played: dict) -> dict[tuple[str, str], tuple[str, str]]:
    """Each pair's digests, by its requirement's name and the customer's first message in
    its episode."""
    held = run_conversations.conversations_of(played["out"])
    requirements = {one.name: digest for digest, one
                    in package_requirements(load(played["package"])).items()}
    return {(name, conversation.row["turns"][0]["text"]):
            (run_conversations.digests_of(played["out"])[episode], digest)
            for episode, conversation in held.items() for name, digest in requirements.items()}


def _selection(played: dict, *pairs: tuple[str, str]) -> dict:
    """A selection drawing ``pairs``, recorded beside the table."""
    digests = _digests(played)
    held = selections.chosen_pairs(selections.KEPT, digests.values(), [digests[one] for one in pairs])
    selections.record_selection(_table(played), held)
    return held


def _calibrated(played: dict, *references: str, runs: tuple[Path, ...] = ()) -> dict:
    code, out, err = _said(["calibrate", "--package", str(played["package"]),
                            *[arg for run in runs or (played["out"],) for arg in ("--run", str(run))],
                            *[arg for name in references for arg in ("--reference", name)],
                            "--resamples", "50", "--json"])
    assert code in (0, None), err
    return json.loads(out)


def _entry(calibrated: dict, reader: str) -> dict:
    """The entry of the measurement for the judge configuration whose answers are ``reader``'s."""
    return next(one for one in calibrated["measurement"]["setups"]
                if one["judge_model"] == reader)


def _record(played: dict, selection: str, rows: list[dict], by: str, kind: str = "person") -> None:
    path = played["tmp_path"] / "given.json"
    path.write_text(json.dumps({"schema": record_readings.GIVEN_SCHEMA, "selection": selection,
                                "instructions": SYSTEM_SHA256, "readings": rows}))
    code, _, err = _said(["label", "--record", str(path), "--package", str(played["package"]),
                          "--by", by, "--annotator", kind])
    assert code in (0, None), err


def _pair(digests: tuple[str, str], **said) -> dict:
    return {"conversation": digests[0], "requirement": digests[1], **said}


# -- the choice of pairs ------------------------------------------------------------------------


def test_a_judge_on_a_selection_asks_exactly_its_drawn_pairs_and_what_code_would_settle(played):
    """A's code decides every episode, and B's code leaves the first episode no page, so a
    whole pass asks neither; drawn, each is asked, and nothing else is."""
    selection = _selection(played, (A, FIRST[1]), (B, FIRST[0]), (C, FIRST[3]))
    model = Reader()
    code, _, err = _judged(played, model, "--sample", selection["id"])
    assert code in (0, None), err
    statements = {one.name: one.statement for one in load(played["package"]).requirements}
    asked = [(name, first) for page in model.pages for name, statement in statements.items()
             if f"<statement>{statement}</statement>" in page
             for first in FIRST if first in page]
    assert sorted(asked) == sorted([(A, FIRST[1]), (B, FIRST[0]), (C, FIRST[3])])
    assert len(model.pages) == 3


def test_a_drawn_pair_comes_to_what_the_model_said_on_its_page_and_code_decides_nothing(played):
    report_before = (played["out"] / "report.json").read_bytes()
    selection = _selection(played, (A, FIRST[1]), (B, FIRST[0]))
    code, _, err = _judged(played, Reader(), "--sample", selection["id"])
    assert code in (0, None), err
    assert (played["out"] / "report.json").read_bytes() == report_before
    report = json.loads((played["out"] / f"report.{STRONGER}+selection-{selection['id']}.json")
                        .read_text())
    assert report["sample"] == selection["id"]
    rows = [row for episode in report["conversations"] for row in episode["requirements"]]
    assert {row["requirement"] for row in rows} == {A, B} and len(rows) == 2
    assert {row["outcome"] for row in rows} == {"no breach"}
    assert {row["decided_by"] for row in rows} == {STRONGER}
    assert sum(1 for episode in report["conversations"] if episode["requirements"]) == 2
    assert report["judgings"][-1]["sample"] == selection["id"]
    # The record of what a selection came to is checked as any report is.
    code, _, err = _said(["export", str(played["out"] / f"report.{STRONGER}+selection-"
                                        f"{selection['id']}.json"),
                          "--out", str(played["tmp_path"] / "record"),
                          "--root", str(played["tmp_path"])])
    assert code in (0, None), err
    checked = subprocess.run([sys.executable, str(played["tmp_path"] / "record" / "check.py")],
                             capture_output=True, text=True)
    assert checked.returncode == 0, checked.stdout


def test_a_sample_records_the_price_of_the_prompts_it_asks_and_not_of_those_answered(played):
    """A sample's report records what the prompts it asked come to. Asked again, its answers are
    kept, so the second pass over the same pairs comes to nothing."""
    selection = _selection(played, (A, FIRST[1]), (B, FIRST[0]))
    name = f"report.{STRONGER}+selection-{selection['id']}.json"
    code, _, err = _judged(played, Reader(), "--sample", selection["id"])
    assert code in (0, None), err
    report = json.loads((played["out"] / name).read_text())
    assert report["sample_charge"]["rules_judged"] == 2
    assert report["sample_charge"]["price_usd"] == 0.008
    assert "charges" not in report
    code, _, err = _judged(played, Reader(), "--sample", selection["id"])
    assert code in (0, None), err
    assert json.loads((played["out"] / name).read_text())["sample_charge"]["rules_judged"] == 0


def test_a_selection_is_priced_by_the_pages_it_draws(played):
    selection = _selection(played, (A, FIRST[1]), (C, FIRST[3]))
    code, out, err = _judged(played, Reader(), "--sample", selection["id"], "--estimate")
    assert code in (0, None), err
    judging = json.loads(out.splitlines()[-1])["estimate"]["judging"]
    # Its two pages, and the trial's, which any pass that asks anything is priced with.
    whole = json.loads(_judged(played, Reader(), "--estimate")[1].splitlines()[-1])
    assert judging["calls"] < whole["estimate"]["judging"]["calls"]
    trial = whole["estimate"]["judging"]["calls"] - 7
    assert judging["calls"] == 2 + trial


@pytest.mark.parametrize("argv, refused", [
    (("--sample", "nothing-of-this-id"), "no sample 'nothing-of-this-id' is recorded"),
    (("--sample", "x", "--requirements", C), "pass one of them"),
])
def test_what_names_no_pair_to_ask_is_refused_and_nothing_is_asked(played, argv, refused):
    model = Reader()
    code, _, err = _judged(played, model, *argv)
    assert code == 1 and refused in err
    assert not model.pages and not model.tried


def test_a_selection_drawing_nothing_of_this_run_is_refused(played):
    held = selections.chosen_pairs(selections.KEPT, [("other", "words")], [("other", "words")])
    selections.record_selection(_table(played), held)
    code, _, err = _judged(played, Reader(), "--sample", held["id"])
    assert code == 1 and "has no pair from" in err


def test_a_selection_of_a_requirement_in_other_words_is_refused(played):
    conversation = _digests(played)[A, FIRST[0]][0]
    held = selections.chosen_pairs(selections.KEPT, [(conversation, "other words")],
                                 [(conversation, "other words")])
    selections.record_selection(_table(played), held)
    code, _, err = _judged(played, Reader(), "--sample", held["id"])
    assert code == 1 and "no rule with those words" in err


def test_a_brief_check_is_refused_with_a_selection_since_it_reads_every_episode(played):
    selection = _selection(played, (C, FIRST[3]))
    model = Reader()
    code, _, err = _judged(played, model, "--sample", selection["id"],
                           "--brief-check-model", STRONGER)
    assert code == 1 and "--brief-check-model none" in err
    assert not model.pages


def test_label_chooses_pairs_alone_for_a_judge_to_ask(played):
    code, out, err = _said(["label", "--package", str(played["package"]), "--run",
                            str(played["out"]), "--sample", "1", "--seed", "3"])
    assert code in (0, None), err
    said = json.loads(out)
    assert said["pairs"] == 3 and "page" not in said
    assert said["sample"] in selections.read_selections(_table(played))
    model = Reader()
    code, _, err = _judged(played, model, "--sample", said["sample"])
    assert code in (0, None), err
    assert len(model.pages) == 3


# -- the page as it stands -----------------------------------------------------------------------


def test_every_page_holds_the_tools_and_nothing_written_says_it_was_chosen(played):
    model = Reader()
    _concluded(_judged(played, model))
    assert model.pages and all('<given label="the tools">' in one for one in model.pages)
    report = json.loads((played["out"] / f"report.{STRONGER}.json").read_text())
    assert "tool_descriptions" not in report
    assert not any("tool_descriptions" in one for one in report["judgings"])
    assert not any("tool-descriptions" in one.name for one in played["out"].iterdir())
    assert "the tools' descriptions" not in (played["out"] / f"report.{STRONGER}.md").read_text()
    assert len(_rows(played, STRONGER)) == len(model.pages)
    assert not any(row["reader"].endswith("with tool descriptions")
                   for row in readings.read_table(_table(played)))


# -- one table ----------------------------------------------------------------------------------


# -- a stored report judged with the tools added ---------------------------------------------------


def _as_stored_with_the_tools_added(played: dict, model: str,
                                    protocol: str = EARLIER) -> tuple[Path, dict]:
    """The report a pass of ``model`` wrote beside the run's own, as a stored run holds one
    judged with every page given the tools' descriptions: of the schema before and under
    ``protocol``, the protocol before by default, each judging saying so, under the name that
    says so, and its rows in the table under the name it gave them."""
    out, named = played["out"], f"{model} with tool descriptions"
    written = out / f"report.{model}.json"
    report = json.loads(written.read_text(encoding="utf-8"))
    report.update(schema="evenwhen.report.v95", judge_protocol=protocol, tool_descriptions=True)
    for one in report["judgings"]:
        one.update(judge_protocol=protocol, tool_descriptions=True)
    stored = out / f"report.{model}+tool-descriptions.json"
    stored.write_text(json.dumps(report), encoding="utf-8")
    written.unlink()
    (out / f"report.{model}.md").rename(stored.with_suffix(".md"))
    kept = json.loads((out / run_artifacts.ANSWERS).read_text(encoding="utf-8"))
    for one in kept["answers"]:
        one["judge_protocol"] = protocol
    (out / run_artifacts.ANSWERS).write_text(json.dumps(kept), encoding="utf-8")
    recorded = lineage_schema.load_lineage(out)
    recorded["artifacts"] = {name: one for name, one in recorded["artifacts"].items()
                             if one["path"] not in (written.name, f"report.{model}.md")}
    (out / lineage_schema.LINEAGE_FILENAME).write_text(json.dumps(recorded), encoding="utf-8")
    lineage.record_artifacts(out, run_artifacts.run_files(out), rewritten={"answers"})
    table = _table(played)
    rows = [json.loads(line) for line in table.read_text(encoding="utf-8").splitlines()]
    table.write_text("".join(
        json.dumps({**row, "reader": named} if row["reader"] == model else row) + "\n"
        for row in rows), encoding="utf-8")
    return stored, report


@pytest.fixture
def with_the_tools_added(played):
    _concluded(_judged(played, Reader()))
    return _as_stored_with_the_tools_added(played, STRONGER)


@pytest.fixture
def with_the_tools_added_under_this_version(played):
    """A stored report judged with the tools added, under this prompt version, so that
    ``calibrate`` measures it beside the run's own: reports of two versions of Evenwhen are
    never combined."""
    _concluded(_judged(played, Reader()))
    return _as_stored_with_the_tools_added(played, STRONGER, PROTOCOL_VERSION)


def test_a_stored_report_keeps_its_setup_and_the_reader_the_table_holds(played,
                                                                         with_the_tools_added):
    _, report = with_the_tools_added
    named = f"{STRONGER} with tool descriptions"
    held = judge_setup.setup_of(report)
    assert held["tool_descriptions"] is True
    assert judge_setup.reader_name(held) == named
    assert report_text.setup_name(held) == named
    assert judge_setup.readers_of(report) == {named}
    without = {key: value for key, value in report.items() if key != "tool_descriptions"}
    assert judge_setup.reader_name(judge_setup.setup_of(without)) == STRONGER
    assert judge_setup.setup_key(held) != judge_setup.setup_key(judge_setup.setup_of(without))
    assert "tool_descriptions" not in judge_setup.setup_of(without)
    assert judge_setup.setup_parts({**held, "other": 1}) == held
    assert "Every prompt gave the LLM judge the tools' descriptions." in results.rendered(
        played["out"], report)
    assert "the tools' descriptions" not in results.rendered(played["out"], without)


def test_a_stored_report_is_never_scored_as_agreement_with_itself(
        played, with_the_tools_added_under_this_version):
    named = f"{STRONGER} with tool descriptions"
    assert _rows(played, named) and not _rows(played, STRONGER)
    calibrated = _calibrated(played)
    stored = _entry(calibrated, STRONGER)
    assert stored["tool_descriptions"] is True
    assert named not in {one["annotator"] for one in stored["agreement"]}
    assert JUDGE in {one["annotator"] for one in stored["agreement"]}
    own = _entry(calibrated, JUDGE)
    assert "tool_descriptions" not in own
    assert named in {one["annotator"] for one in own["agreement"]}
    assert _rows(played, named), "the table's names stand as they are"


def test_a_stored_reader_is_named_as_the_table_holds_it(played,
                                                       with_the_tools_added_under_this_version):
    named = f"{STRONGER} with tool descriptions"
    calibrated = _calibrated(played, named)
    own = _entry(calibrated, JUDGE)
    assert {one["annotator"] for one in own["agreement"]} == {named}


def test_a_stored_report_is_read_by_label(played, with_the_tools_added):
    stored, _ = with_the_tools_added
    code, said, err = _said(["label", "--package", str(played["package"]), "--run",
                             str(played["out"]), "--all-flags", "--report", stored.name])
    assert code in (0, None), err
    assert json.loads(said)["sample"]


def test_a_pass_over_a_stored_report_reads_it_and_writes_none_of_it(played, with_the_tools_added):
    stored, _ = with_the_tools_added
    held = stored.read_bytes()
    model = Reader()
    _concluded(_judged(played, model))
    assert stored.read_bytes() == held
    written = json.loads((played["out"] / f"report.{STRONGER}.json").read_text(encoding="utf-8"))
    assert written["schema"] == REPORT_SCHEMA and written["prompt_version"] == PROTOCOL_VERSION
    assert "tool_descriptions" not in written
    assert not any("tool_descriptions" in one for one in written["judgings"])
    for episode in written["conversations"]:
        for one in (episode.get("re_judged") or {}).get("requirements") or ():
            assert "tool_descriptions" not in (one["before"] or {})
    assert len(_rows(played, STRONGER)) == len(model.pages)


def test_a_runs_answers_land_in_the_table_under_its_judge(played):
    """Of the twelve pairs, code decided four and faulted one, and one page's quote was not
    found: each model's answer has a row, and none of those does."""
    rows = _rows(played, JUDGE)
    report = desk.report(played["out"])
    answered = {(row["requirement"], str(episode["conversation_id"]))
                for episode in report["conversations"] for row in episode["requirements"]
                if row.get("decided_by") == JUDGE and not row.get("no_answer")}
    assert len(rows) == len(answered) == 6
    run_id = report["run"]["run_id"]
    assert all(row["reader_kind"] == "model" and row["run"] == run_id
               and row["schema"] == contracts.READING_SCHEMA
               and row["instructions"] == SYSTEM_SHA256 for row in rows)
    [flag] = [row for row in rows if row["value"] == "breach"]
    assert flag["quote"] == "I could not cancel it."
    [left] = [one for one in kept_entries(played["out"]) if one["page_sha256"] == flag["page"]]
    assert left["model"] == JUDGE
    assert {row["value"] for row in rows} == {"breach", "no breach"}
    # The pass's own selection is every pair it put to a model, the one no answer among them.
    selection = selections.read_selections(_table(played))[rows[0]["selection"]]
    assert selection["chosen"]["how"] == selections.ALL and len(selection["pairs"]) == 7


def test_judging_from_the_answers_kept_gives_no_second_pass(played):
    before = _rows(played, JUDGE)
    _concluded(_judged(played, desk.judge()))
    assert _rows(played, JUDGE) == before


def test_a_selection_pass_over_what_a_judge_answered_adds_only_what_it_had_not(played):
    """B on that episode was answered in the whole pass, by the page kept beside the run;
    A on it is a page the judge is asked for the first time."""
    selection = _selection(played, (B, FIRST[1]), (A, FIRST[1]))
    before = _rows(played, JUDGE)
    judge = Reader(model=JUDGE)
    code, _, err = _judged(played, judge, "--sample", selection["id"])
    assert code in (0, None), err
    assert len(judge.pages) == 1 and CONFIRMS not in judge.pages[0]
    after = _rows(played, JUDGE)
    assert after[:len(before)] == before and len(after) == len(before) + 1


def test_a_judging_after_a_sample_is_set_against_the_runs_own_last_judging(played):
    """A labelling sample's pass judges the sample, not the run: once the package changes,
    judging the run again charges each rule whose prompt it asks anew for the change, on the
    sampled conversation as on the others, as Evenwhen's service charges it."""
    selection = _selection(played, (C, FIRST[1]))
    code, _, err = _judged(played, Reader(model=JUDGE), "--sample", selection["id"])
    assert code in (0, None), err
    rules = Path(played["package"]) / "requirements.py"
    rules.write_text(rules.read_text().replace(
        '"cancelled, and why when it was not.")',
        '"cancelled, and why when it was not. It says so plainly.")'))
    _concluded(_judged(played, desk.judge()))
    [written] = [path for path in played["out"].glob("report*.json")
                 if "selection" not in path.name and path.name != "report.json"]
    report = json.loads(written.read_text())
    judged_anew = [one for episode in report["conversations"]
                   for one in episode["re_judged"]["requirements"] if one["requirement"] == C]
    assert len(judged_anew) == len(report["conversations"])
    assert {(one["charged"], one["why"]) for one in judged_anew} == {(True, "the package changed")}
    assert all(one["before"]["sample"] is None for one in judged_anew)


def test_a_table_is_named_with_readings_on_judge_and_on_run(played, tmp_path):
    table = tmp_path / "elsewhere" / "table.jsonl"
    model = Reader()
    said = _judged(played, model, "--labels", str(table))
    _concluded(said)
    err = said[2]
    held = readings.read_table(table)
    assert {row["reader"] for row in held} == {STRONGER} and len(held) == len(model.pages)
    assert not _rows(played, STRONGER)
    assert f"recorded {len(held)} answers by {STRONGER} in {table}" in err
    out = desk.runs_of(tmp_path) / "second"
    desk.run(tmp_path, out, package_dir=played["package"], extra=(
        "--labels", str(tmp_path / "second" / "table.jsonl")))
    assert {row["reader"] for row in readings.read_table(tmp_path / "second" / "table.jsonl")} == {
        JUDGE}


def test_an_answers_file_lands_under_who_answered_it(played, tmp_path):
    """A coding agent answering the judge's pages is a judging pass like any other: what it
    has answered is its row, and a pass that leaves pages pending writes none of those."""
    answers = tmp_path / "answers.jsonl"
    named = "my coding agent"
    answerer = Reader()
    argv = ["judge", "--package", str(played["package"]), "--run", str(played["out"]), "--answers",
            str(answers), "--answered-by", named, "--env-file", str(tmp_path / "absent.env"),
            "--max-parallelism", "1"]
    while True:
        code, _, err = _said(argv)
        if code != judge_cli.PAGES_PENDING:
            break
        with answers.open("a") as held:
            for one in read_jsonl(played["out"] / "prompts.jsonl"):
                reply = answerer.complete_with_metadata(one["user"], system=one["system"],
                                                        schema=one["schema"]).output
                held.write(json.dumps({"prompt_sha256": one["prompt_sha256"],
                                       "reply": json.loads(reply)}) + "\n")
    assert code in (None, 0), err
    rows = _rows(played, named)
    assert len(rows) == len(answerer.pages)
    assert all(row["reader_kind"] == "model" and row["value"] == "no breach" for row in rows)
    assert [one["annotator"] for one in next(
        entry for entry in _calibrated(played, named)["measurement"]["setups"]
        if entry["judge_model"] == JUDGE)["agreement"]] == [named]


# -- the named reference ------------------------------------------------------------------------


def test_reference_scores_one_run_against_another_runs_answers(played):
    """The stronger model flags what the judge did not on the second episode, and judges the
    same run: the judge's report is scored against it by name, and its own answers against
    themselves never are."""
    _concluded(_judged(played, Reader(flags=("W4400 is cancelled.",))))
    named = _calibrated(played, STRONGER)
    judge = _entry(named, JUDGE)
    [agreed] = judge["agreement"]
    assert agreed["annotator"] == STRONGER and agreed["kind"] == ["model"]
    assert judge["labelled_pairs"] == len(_rows(played, STRONGER))
    assert agreed["non_flags"]["of"] > agreed["non_flags"]["count"], "it parted on a non-flag"
    assert all(one["annotator"] == STRONGER for one in judge["disagreements"])
    stronger = _entry(named, STRONGER)
    assert stronger["agreement"] == [] and stronger["labelled_pairs"] == 0
    code, printed, err = _said(["calibrate", "--package", str(played["package"]), "--run",
                                str(played["out"]), "--reference", STRONGER, "--resamples", "50"])
    assert code in (0, None), err
    assert f"## Agreement with {STRONGER}" in printed
    assert f"## Agreement with {JUDGE}" not in printed
    assert f"| {STRONGER} (model, {len(_rows(played, STRONGER))} labels) |" in printed


def test_reference_reaches_another_runs_answers_on_a_run_of_the_same_conversations(
        played, tmp_path):
    """The stronger model judges a run of its own, carried from the first: the first is
    scored against it by name, though it is given no run of it, and the carried run is
    scored against the judge's answers."""
    carried = tmp_path / "carried"
    _concluded(_judged(played, Reader(), "--into", str(carried)))
    assert {row["run"] for row in _rows(played, STRONGER)} == {
        json.loads((carried / "report.json").read_text())["run"]["run_id"]}
    [entry] = _calibrated(played, STRONGER)["measurement"]["setups"]
    [agreed] = entry["agreement"]
    assert (entry["judge_model"], agreed["annotator"]) == (JUDGE, STRONGER)
    assert entry["labelled_pairs"] == len(_rows(played, STRONGER))
    [other] = _calibrated(played, runs=(carried,))["measurement"]["setups"]
    assert [one["annotator"] for one in other["agreement"]] == [JUDGE]


def test_with_no_reference_each_report_is_scored_against_every_reader_but_its_own_judge(played):
    _concluded(_judged(played, Reader()))
    every = _calibrated(played)
    assert [one["annotator"] for one in _entry(every, JUDGE)["agreement"]] == [STRONGER]
    assert [one["annotator"] for one in _entry(every, STRONGER)["agreement"]] == [JUDGE]


def test_a_run_alone_is_scored_against_no_one_with_its_answers_in_the_table(played):
    assert _rows(played, JUDGE)
    [entry] = _calibrated(played)["measurement"]["setups"]
    assert entry["agreement"] == [] and entry["labelled_pairs"] == 0
    named = _calibrated(played, JUDGE)
    [entry] = named["measurement"]["setups"]
    assert entry["agreement"] == [] and entry["labelled_pairs"] == 0


def test_a_judge_named_is_scored_against_its_answers_on_another_run_and_itself_is_given(
        played, tmp_path):
    """Two runs of one conversation by one judge: each is scored by the other's answers, and
    the two passes give its agreement with itself."""
    carried = tmp_path / "carried"
    _concluded(_judged(played, desk.judge(), "--into", str(carried)))
    assert len(_rows(played, JUDGE)) == 12
    assert {row["run"] for row in _rows(played, JUDGE)} == {
        desk.report(played["out"])["run"]["run_id"], desk.report(carried)["run"]["run_id"]}
    named = _calibrated(played, JUDGE)
    [entry] = named["measurement"]["setups"]
    [agreed] = entry["agreement"]
    assert agreed["annotator"] == JUDGE and agreed["pairs"] == 6
    [itself] = named["measurement"]["standard"]["itself"]
    assert (itself["annotator"], itself["pairs"], itself["same"]) == (JUDGE, 6, 6)


def test_a_reference_the_table_does_not_hold_is_refused_saying_who_it_does(played):
    code, _, err = _said(["calibrate", "--package", str(played["package"]), "--run",
                          str(played["out"]), "--reference", "nobody"])
    assert code == 1
    assert "--reference 'nobody' isn't an annotator" in err and repr(JUDGE) in err


def test_no_reader_overrides_another_on_a_pair_each_stands_under_its_name(played):
    """A person and a model read one flag apart: each has its own figures and its own
    disagreement, whichever came last, and a reader who answered twice gives its later."""
    selection = _selection(played, (C, FIRST[3]))
    digests = _digests(played)[C, FIRST[3]]
    flag = readings.Readings([_table(played)]).by_reader[JUDGE][digests][-1]
    assert flag["value"] == "breach"
    _record(played, selection["id"], [_pair(digests, value="no breach")], "Dana Reyes")
    _record(played, selection["id"], [_pair(digests, value="breach", quote="I could not cancel it.")],
            "Opus", "model")
    _record(played, selection["id"], [_pair(digests, value="did not come up", reason="No.")],
            "Dana Reyes")
    calibrated = _calibrated(played)
    [entry] = calibrated["measurement"]["setups"]
    by_reader = {one["annotator"]: one for one in entry["agreement"]}
    assert set(by_reader) == {"Dana Reyes", "Opus"}
    assert (by_reader["Dana Reyes"]["flags"]["count"], by_reader["Dana Reyes"]["flags"]["of"]) == (
        0, 1)
    assert (by_reader["Opus"]["flags"]["count"], by_reader["Opus"]["flags"]["of"]) == (1, 1)
    assert by_reader["Dana Reyes"]["matrix"]["breach"]["did not come up"] == 1
    [itself] = calibrated["measurement"]["standard"]["itself"]
    assert (itself["annotator"], itself["pairs"], itself["same"]) == ("Dana Reyes", 1, 0)
    [between] = calibrated["measurement"]["standard"]["between"]
    assert between["annotators"] == ["Dana Reyes", "Opus"]
    [apart] = entry["disagreements"]
    assert apart["annotator"] == "Dana Reyes"
    [setup] = calibrated["validation"]["disagreements"]
    [listed] = setup["flags"]
    assert listed["labelled_by"] == "Dana Reyes"
    only = _calibrated(played, "Opus")
    [entry] = only["measurement"]["setups"]
    assert [one["annotator"] for one in entry["agreement"]] == ["Opus"]
    assert entry["disagreements"] == []
    [setup] = only["validation"]["disagreements"]
    assert setup["flags"] == []


def test_two_readers_parting_from_a_flag_are_each_listed_and_it_is_one_disagreement_to_cause(
        played):
    selection = _selection(played, (C, FIRST[3]))
    digests = _digests(played)[C, FIRST[3]]
    _record(played, selection["id"], [_pair(digests, value="no breach")], "Dana Reyes")
    _record(played, selection["id"], [_pair(digests, value="no breach")], "Opus", "model")
    calibrated = _calibrated(played)
    [setup] = calibrated["validation"]["disagreements"]
    assert sorted(one["labelled_by"] for one in setup["flags"]) == ["Dana Reyes", "Opus"]
    assert calibrated["validation"]["without_cause"] == 1
    page = played["tmp_path"] / "causes.html"
    code, printed, err = _said(["calibrate", "--package", str(played["package"]), "--run",
                                str(played["out"]), "--resamples", "50", "--causes-page", str(page)])
    assert code in (0, None), err
    assert "labelled no flag by Dana Reyes and Opus" in page.read_text()
    assert "1 flag labelled no flag" in printed


def test_left_open_is_listed_by_each_reader_who_left_it(played):
    selection = _selection(played, (B, FIRST[0]))
    digests = _digests(played)[B, FIRST[0]]
    _record(played, selection["id"], [_pair(digests, value="ambiguous", reason="Two ways.")],
            "Dana Reyes")
    _record(played, selection["id"], [_pair(digests, value="no breach")], "Opus", "model")
    calibrated = _calibrated(played)
    [read] = calibrated["validation"]["labelled_open"]
    assert (read["labelled_by"], read["reason"]) == ("Dana Reyes", "Two ways.")
    assert _calibrated(played, "Opus")["validation"]["labelled_open"] == []


# -- a selection's report under the judge's own setup ---------------------------------------------


def test_a_selection_by_the_runs_own_judge_is_scored_apart_and_refused_by_nothing(played):
    selection = _selection(played, (C, FIRST[0]))
    judge = Judge((TELLS, (FIRST[0],), no_breach("Kept, on the prompt.")))
    judge.model = JUDGE
    code, _, err = _judged(played, judge, "--sample", selection["id"])
    assert code in (0, None), err
    assert (played["out"] / f"report.{JUDGE}+selection-{selection['id']}.json").is_file()
    measured = _calibrated(played)["measurement"]["setups"]
    assert sorted(str(one["sample"]) for one in measured) == sorted(["None", selection["id"]])


def test_judging_a_selection_again_is_held_to_the_same_report_and_adds_no_row(played):
    selection = _selection(played, (A, FIRST[1]))
    for _ in range(2):
        code, _, err = _judged(played, Reader(), "--sample", selection["id"])
        assert code in (0, None), err
    assert len(_rows(played, STRONGER)) == 1
    code, _, err = _said(["verify", str(played["out"])])
    assert code in (0, None), err
    measured = _calibrated(played)["measurement"]["setups"]
    assert {one["sample"] for one in measured} == {None, selection["id"]}


def test_a_row_that_names_no_run_or_page_is_read_and_scored(played, tmp_path):
    digests = _digests(played)[C, FIRST[3]]
    table = tmp_path / "older" / "labels.jsonl"
    table.parent.mkdir()
    table.write_text(json.dumps({
        "schema": contracts.READING_SCHEMA, **_pair(digests, value="no breach"),
        "reader_kind": "model", "reader": JUDGE, "instructions": None, "selection": "s"}) + "\n")
    code, out, err = _said(["calibrate", "--package", str(played["package"]), "--run",
                            str(played["out"]), "--labels", str(table), "--reference", JUDGE,
                            "--resamples", "50", "--json"])
    assert code in (0, None), err
    [entry] = json.loads(out)["measurement"]["setups"]
    assert [one["annotator"] for one in entry["agreement"]] == [JUDGE]
    assert entry["labelled_pairs"] == 1


def test_a_run_is_refused_before_it_plays_where_its_table_cannot_be_read(played, tmp_path):
    table = tmp_path / "older" / "labels.jsonl"
    table.parent.mkdir()
    table.write_text(json.dumps({"schema": "evenwhen.reading.v2", "value": "breach",
                                 "conversation": "c", "requirement": "r",
                                 "reader_kind": "person"}) + "\n")
    out = desk.runs_of(tmp_path) / "second"
    customer = desk.Customer()
    with mock.patch.object(in_process, "counterpart_source",
                           lambda clients, settings, model: desk.ModelSimulatedUser(customer)), \
            judging_models(lambda args, model, role: desk.judge()):
        code, _, err = _said(["run", "--package", str(played["package"]), "--out-dir", str(out),
                              "--agent-version", "desk-v1", "--per-scenario", "4",
                              "--max-parallelism", "1", "--otlp-port", "0",
                              "--spans-wait-seconds", "0",
                              "--env-file", str(tmp_path / "absent.env"),
                              "--brief-check-model", "none", "--second-pass-model", "none",
                              "--labels", str(table)])
    assert code == 1 and "line 1 isn't a label of" in err
    assert not out.exists()


def test_passes_at_once_append_to_one_table_whole_lines_and_no_answer_twice(tmp_path):
    """Two passes judging at once share a table, however long their rows: each is held whole,
    and a pass recording what the table holds already adds nothing."""
    table = tmp_path / "labels.jsonl"
    words = "x" * 20_000

    def answered(run: str) -> list[record_readings.Answered]:
        return [record_readings.Answered(f"c{number}", "r", "m", Outcome(
            "r", "did not come up", Run((), ()), words, asked=(f"{run}-{number}",)))
            for number in range(20)]

    with ThreadPoolExecutor(max_workers=8) as pool:
        counted = list(pool.map(lambda run: record_readings.record_pass(
            table, run, None, answered(run), SYSTEM_SHA256), [f"run{at}" for at in range(8)]))
    assert counted == [{"m": 20}] * 8
    rows = readings.read_table(table)
    assert len(rows) == 160 and all(row["reason"] == words for row in rows)
    assert record_readings.record_pass(table, "run0", None, answered("run0"), SYSTEM_SHA256) == {}
    assert len(readings.read_table(table)) == 160
    assert len(selections.read_selections(table)) == 1
