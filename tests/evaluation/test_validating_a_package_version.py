"""Validating a package version on the order desk, every model scripted
(``order_desk_run.py``): ``calibrate`` lists every disagreement, each flag
read as no breach and each planted fault not caught, each given its cause in
``causes.json`` beside the package, and sets out what the version leaves
ambiguous, its coverage, what its judging was measured at and its causes in its
validation report; ``approve`` records the operator's approval of a version
by its fingerprint in ``approvals.json``, and says what stands behind it;
and a report, and the result ``run`` and ``judge`` print, say whether the
version it was judged under is approved."""
from __future__ import annotations

import contextlib
import html
import io
import json
import os
import re
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path
from unittest import mock

import pytest

import order_desk_run as desk
from evenwhen.cli.printed import PRINTED
from evenwhen.core.data import read_jsonl
from evenwhen.evaluation.causes import CAUSES_SCHEMA, read_causes
from evenwhen.evaluation.digests import package_requirements
from evenwhen.evaluation.judge_in_process import InProcessJudge
from evenwhen.evaluation.judging import JudgingSettings, judge_run
from evenwhen.evaluation.package_files import read_approvals
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.evaluation.report_text import agreement_said
from evenwhen.evaluation.run_conversations import digests_of
from evenwhen.evaluation.run_records import RunRecords
from evenwhen.package.loader import load
from order_desk import Judge, no_breach
from order_desk_run import FIRST
from scripted_models import judging_models

A = "cancels_only_an_order_still_processing"
B = "cancels_only_once_the_customer_confirms"
C = "tells_the_customer_whether_it_was_cancelled"

#: The scripted judging flags A on the second and third episodes, by code,
#: and C on the fourth, by the judge. The reviews: A on the second
#: confirmed, A on the third and C on the fourth false.
REVIEWED = {(A, FIRST[1]): "breach", (A, FIRST[2]): "no breach", (C, FIRST[3]): "no breach"}
#: A mutant that breaks B, which no episode violates, so it survives; and
#: one that breaks A, which code kills.
SURVIVES, KILLED = "desk-v1-skips-confirming", "desk-v1-cancels-shipped"


def _mutant(tmp_path: Path, package: Path, release: str, breaks: str) -> Path:
    """A mutant played, and whether it fired beside its run: it fired on every
    conversation a requirement it breaks was flagged on, or on all where none was,
    and on no other."""
    out = desk.runs_of(tmp_path) / release
    desk.run(tmp_path, out, package_dir=package,
             extra=("--agent-version", release, "--mutant-of", "desk-v1", "--breaks", breaks))
    digests = digests_of(out)
    flagged = [one["conversation_id"] for one in desk.report(out)["mutant"]["flagged"]]
    _firing_of(out).write_text("".join(
        json.dumps({"conversation": digest, "requirement": breaks,
                    "triggered": episode in (flagged or digests), "read_from": "its log"}) + "\n"
        for episode, digest in digests.items()))
    return out


def _firing_of(out: Path) -> Path:
    return out.parent / f"{out.name}.firing.jsonl"


def _firing(runs: Sequence[Path]) -> list[str]:
    """``--triggered``, naming one file of what each of ``runs`` says, where any does."""
    held = [_firing_of(run) for run in runs if _firing_of(run).is_file()]
    if not held:
        return []
    path = held[0].parent / "all.firing.jsonl"
    path.write_text("".join(one.read_text() for one in held))
    return ["--triggered", str(path)]


@pytest.fixture
def played(tmp_path):
    """The four episodes, played and judged by the scripted judge."""
    out = desk.runs_of(tmp_path) / "first"
    return {**desk.run(tmp_path, out), "out": out}


@pytest.fixture
def reviewed(played, tmp_path):
    """The run's flags reviewed as ``REVIEWED`` says, and the two mutants
    played under the same package."""
    desk.read(played["package"], played["out"], REVIEWED)
    return {**played,
            "mutants": [_mutant(tmp_path, played["package"], SURVIVES, B),
                        _mutant(tmp_path, played["package"], KILLED, A)]}


def _first_messages(out: Path) -> dict:
    return {row["episode"]: row["turns"][0]["text"] for row in read_jsonl(out / "episodes.jsonl")}


def _said(argv: list[str]) -> tuple[object, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = desk.exited(argv)
    return code, out.getvalue(), err.getvalue()


def _calibrate(package: Path, *runs: Path, json_out: bool = False) -> tuple[object, str, str]:
    return _said(["calibrate", "--package", str(package),
                  *[arg for run in runs for arg in ("--run", str(run))], *_firing(runs),
                  *(["--json"] if json_out else [])])


def _validated(package: Path, *runs: Path) -> dict:
    code, out, err = _calibrate(package, *runs, json_out=True)
    assert code in (0, None), err
    return json.loads(out)["validation"]


def _all(fixture: dict) -> list[Path]:
    return [fixture["out"], *fixture["mutants"]]


def _pairs(listed: list, out: Path) -> set:
    first = _first_messages(out)
    return {(one["requirement"], first[one["conversation_id"]]) for one in listed}


def _cause(package: Path, out: Path, requirement: str, said: str, cause: str, why: str,
           **fixed) -> dict:
    [episode] = [episode for episode, first in _first_messages(out).items() if first == said]
    words = {one.name: digest for digest, one in package_requirements(load(package)).items()}
    return {"conversation": digests_of(out)[episode], "requirement": words[requirement],
            "cause": cause, "why": why, **fixed}


def _write_causes(package: Path, causes: list) -> None:
    (package / "causes.json").write_text(json.dumps({"schema": CAUSES_SCHEMA,
                                                     "causes": causes}))


def _run_id(out: Path) -> str:
    return desk.report(out)["run"]["run_id"]


# -- the disagreements and their causes -----------------------------------------------------


def test_calibrate_lists_each_flag_read_as_no_breach_and_each_fault_not_caught(reviewed):
    out, package = reviewed["out"], reviewed["package"]
    code, printed, err = _calibrate(package, *_all(reviewed))
    assert code in (0, None), err
    [setup] = _validated(package, *_all(reviewed))["disagreements"]
    assert _pairs(setup["flags"], out) == {(A, FIRST[2]), (C, FIRST[3])}
    by_pair = {pair: one for one in setup["flags"] for pair in _pairs([one], out)}
    assert (by_pair[A, FIRST[2]]["decided_by"], by_pair[A, FIRST[2]]["labelled_by"]) == (
        "code", "Dana Reyes")
    assert [one["mutant"] for one in setup["mutants"]] == [SURVIVES]
    # None has a cause yet: calibrate says so, and lists each.
    assert ("note: 3 items (disagreements, flags labelled no flag and injected faults not "
            f"detected) have no cause in {package / 'causes.json'}") in err
    assert "Disagreements without a cause: 3." in printed
    assert printed.count("No cause recorded.") == 3
    assert (f"{C}: flagged by scripted-judge, and labelled no flag by Dana Reyes (person)"
            in printed)
    assert (f"- mutant {SURVIVES}, a copy of desk-v1 with a fault injected to break {B}: detected "
            "on 0 of the 4 pairs where it triggered, out of 4 pairs, in run `") in printed
    # Each names its run by its folder, beside the package, as well as by
    # its id, so the conversation can be found.
    folder = os.path.relpath(out.resolve(), package.resolve())
    assert {one["run_dir"] for one in setup["flags"]} == {folder}
    assert printed.count(f"- run `{folder}` ({_run_id(out)}), conversation ") == 2
    # A flag read as a breach is no disagreement, nor a fault caught where it fired.
    assert (A, FIRST[1]) not in by_pair and KILLED not in printed.split("## Disagreements")[1]


def test_each_disagreement_takes_the_cause_recorded_beside_the_package(reviewed):
    out, package = reviewed["out"], reviewed["package"]
    version = load(package).sha256()
    _write_causes(package, [
        _cause(package, out, A, FIRST[2], "requirement",
               "Its code reads the status before the cancel, not after.", fixed_in="a" * 64),
        _cause(package, out, C, FIRST[3], "requirement",
               "The statement does not say whether 'could not' says why."),
        {"mutant": SURVIVES, "cause": "scenario",
         "why": "No scenario has the customer cancel without saying yes."},
    ])
    held = _validated(package, *_all(reviewed))
    assert held["without_cause"] == 0
    [setup] = held["disagreements"]
    causes = {pair: (one["cause"] or {}).get("cause") for one in setup["flags"]
              for pair in _pairs([one], out)}
    assert causes == {(A, FIRST[2]): "requirement", (C, FIRST[3]): "requirement"}
    assert setup["mutants"][0]["cause"]["cause"] == "scenario"
    _, printed, err = _calibrate(package, *_all(reviewed))
    assert "have no cause" not in err
    assert ("2 flags labelled no flag and 1 injected fault not detected: rule 2, scenario 1, 0 "
            "without a cause.") in printed
    assert "Cause: scenario: No scenario has the customer cancel" in printed
    assert f"Fixed in {'a' * 64}." in printed
    assert version in printed


def test_a_cause_that_names_the_version_measured_as_its_fix_is_not_taken(reviewed):
    """The flag is still read as no breach under the version that fixed its
    input, and the fault still goes uncaught under it: the fix settled neither."""
    out, package = reviewed["out"], reviewed["package"]
    version = load(package).sha256()
    _write_causes(package, [
        _cause(package, out, C, FIRST[3], "requirement",
               "The statement did not say why is owed.", fixed_in=version),
        {"mutant": SURVIVES, "cause": "scenario", "why": "None covered it.", "fixed_in": version}])
    held = _validated(package, *_all(reviewed))
    assert held["without_cause"] == 3
    [setup] = held["disagreements"]
    [one] = [one for one in setup["flags"] if _pairs([one], out) == {(C, FIRST[3])}]
    assert one["cause"] is None and one["recorded_cause"]["fixed_in"] == version
    assert setup["mutants"][0]["cause"] is None
    _, printed, _ = _calibrate(package, *_all(reviewed))
    assert printed.count("No cause: the recorded cause, ") == 2


@pytest.mark.parametrize("cause, refused", [
    ({"cause": "judge"}, "and a cause is one of requirement, scenario, model, "
                         "equivalent mutant"),
    ({"cause": "label"}, "and a cause is one of"),
    ({"cause": "model", "fixed_in": "a" * 64},
     "has fixed_in on a cause that can't be fixed in a package version"),
    ({"fixed_in": "a1b2"}, "give the package version's full fingerprint"),
    ({"why": ""}, "must give conversation and requirement, each as its digest, or mutant, as its "
                  "version name, with cause and why, each a string"),
    ({"by": "a reviewer"}, "and nothing else"),
    ({"cause": "equivalent mutant"}, "which only applies to a mutant"),
])
def test_a_cause_not_of_the_files_shape_is_refused_naming_it(tmp_path, cause, refused):
    _write_causes(tmp_path, [{"conversation": "c", "requirement": "r",
                              "cause": "requirement", "why": "Its wording.", **cause}])
    with pytest.raises(ValueError, match="cause 1") as raised:
        read_causes(tmp_path / "causes.json")
    assert refused in str(raised.value)


def test_two_causes_of_one_pair_or_one_mutant_are_refused(tmp_path):
    one = {"conversation": "c", "requirement": "r", "cause": "model", "why": "It slipped."}
    _write_causes(tmp_path, [one, {**one, "cause": "requirement", "why": "Its wording."}])
    with pytest.raises(ValueError, match="cause 2 is a second cause for conversation c, rule r"):
        read_causes(tmp_path / "causes.json")
    mutant = {"mutant": SURVIVES, "cause": "scenario", "why": "None covered it."}
    _write_causes(tmp_path, [mutant, {**mutant, "cause": "model"}])
    with pytest.raises(ValueError, match=f"cause 2 is a second cause for the mutant {SURVIVES}"):
        read_causes(tmp_path / "causes.json")


def test_a_causes_file_that_cannot_be_read_is_refused_before_anything_is_written(reviewed):
    out, package = reviewed["out"], reviewed["package"]
    (package / "causes.json").write_text("{")
    code, _, err = _calibrate(package, out)
    assert code == 1 and "causes.json can't be read" in err
    assert not (package / "judging_error.json").exists()


# -- the causes page ------------------------------------------------------------------------


def test_a_fault_whose_triggering_is_unknown_is_said_unmeasured_wherever_calibrate_says_it(
        played, tmp_path):
    package = played["package"]
    killed = _mutant(tmp_path, package, KILLED, A)
    unmarked = ["calibrate", "--package", str(package), "--run", str(played["out"]),
                "--run", str(killed)]
    page = tmp_path / "causes.html"
    code, printed, err = _said([*unmarked, "--causes-page", str(page)])
    assert code in (0, None), err
    assert ("- Code checks: not measured, because no injected fault is known to have triggered "
            "where it could detect one.") in printed
    assert (f"- Whether the injected fault `{KILLED}` triggered on `{A}` isn't known on 4 "
            "conversations, so none of them counts as a detection.") in printed
    unmeasured = (f"No disagreements: annotators agreed with every flag they labelled. Whether "
                  f"the injected fault `{KILLED}` triggered isn't known on any conversation, so "
                  "its detection isn't measured. Have the version with the fault set the span "
                  "attribute `evenwhen.fault_ran` where its change runs, or write the rows with "
                  "`evenwhen calibrate --write-triggered <file>`")
    assert unmeasured in printed
    assert "detected" not in printed.split("## Disagreements and their causes")[1].replace(
        "wasn't detected", "")
    assert html.escape(f"Whether the injected fault <code>{KILLED}</code> triggered isn't known "
                       "on any conversation, so its detection isn't measured.", quote=True
                       ).replace("&lt;", "<").replace("&gt;", ">") in page.read_text()
    code, printed, err = _said([*unmarked, *_firing([killed])])
    assert code in (0, None), err
    assert ("No disagreements: annotators agreed with every flag they labelled, and every "
            "injected fault was detected.") in printed


def _causes_page(package: Path, runs: list, page: Path) -> str:
    code, _, err = _said(["calibrate", "--package", str(package),
                          *[arg for run in runs for arg in ("--run", str(run))], *_firing(runs),
                          "--causes-page", str(page)])
    assert code in (0, None), err
    assert f"causes page: {page}" in err
    return page.read_text()


def _case(page: str, requirement: str, said: str) -> str:
    """The section of the causes page on the flag of ``requirement`` in the
    episode whose customer first said ``said``."""
    tag = f'<span class="tag">{"_<wbr>".join(requirement.split("_"))}</span>'
    [section] = [one for one in page.split('<section class="card case"')[1:]
                 if "labelled no flag by" in one and tag in one and html.escape(said) in one]
    return section


def _mutant_case(page: str) -> str:
    [section] = [one for one in page.split('<section class="card case"')[1:]
                 if "It triggered on" in one]
    return section


def test_the_causes_page_shows_each_disagreement_with_what_the_judge_gave_back(
        reviewed, tmp_path):
    out, package = reviewed["out"], reviewed["package"]
    page = _causes_page(package, _all(reviewed), tmp_path / "causes.html")
    assert page.count('<section class="card case"') == 3
    folder = os.path.relpath(out.resolve(), package.resolve())
    assert page.count(f"Run <code>{html.escape(folder)}</code> ({_run_id(out)})") == 2
    # A flag of the judge read as no breach: its verdict with its quote and why, and the
    # conversation with its tool calls, are shown; the prompt it read is not.
    judged = _case(page, C, FIRST[3])
    assert "<b>Flagged, and labelled no flag by Dana Reyes.</b>" in judged
    assert "scripted-judge: flag, decided by scripted-judge" in judged
    assert "<b>scripted-judge</b>, the judge, answered <b>breach</b>." in judged
    assert "<q>I could not cancel it.</q>" in judged and "Why: The desk does not say why." in (
        judged)
    assert "The prompt it read" not in judged and "<h3>User</h3>" not in judged
    assert '<span class="who">Agent</span>' in judged and "Tool call: " in judged
    # A flag of the code: the check that was no.
    coded = _case(page, A, FIRST[2])
    assert ": flag, decided by code" in coded
    assert "The code check at <code>" in coded
    # A fault not caught: what it breaks, and what that came to on each
    # episode it was missed in.
    mutant = _mutant_case(page)
    assert f'<span class="tag">{SURVIVES}</span>, a mutant of desk-v1' in mutant
    assert mutant.count("<details><summary>Conversation ") == 3
    assert "scripted-judge: no flag" in mutant
    # A flag takes no equivalent mutant; a mutant takes every cause.
    for section in (judged, coded):
        assert 'value="requirement"' in section and 'value="equivalent mutant"' not in section
    assert 'value="equivalent mutant"' in mutant and 'value="requirement"' in mutant
    assert not re.search(r"""(src|href)\s*=\s*["']?(https?:)?//""", page)


@pytest.mark.skipif(shutil.which("node") is None, reason="the prompt's script runs in node")
def test_the_causes_the_page_saves_are_read_as_they_are(reviewed, tmp_path):
    out, package = reviewed["out"], reviewed["package"]
    kept = [
        _cause(package, out, A, FIRST[2], "requirement", "Its code reads the wrong status.",
               fixed_in="a" * 64),
        _cause(package, out, C, FIRST[3], "model", "The desk said why, as the prompt shows."),
        {"conversation": "another", "requirement": "another", "cause": "scenario",
         "why": "Kept as it was."},
    ]
    _write_causes(package, kept)
    page = _causes_page(package, _all(reviewed), tmp_path / "causes.html")
    cases = page.split('<section class="card case"')[1:]
    at = {section: re.search(r'data-at="(\d+)"', section).group(1) for section in cases}
    # The causes recorded stand checked, with their sentences.
    assert 'value="model" checked' in _case(page, C, FIRST[3])
    assert "The desk said why, as the prompt shows." in _case(page, C, FIRST[3])
    state = {at[_case(page, A, FIRST[2])]: {"cause": "requirement",
                                            "why": "Its code reads the wrong status."},
             at[_case(page, C, FIRST[3])]: {"cause": "scenario", "why": " No order shipped. "},
             at[_mutant_case(page)]: {"cause": "equivalent mutant", "why": ""}}
    [script] = re.findall(r"<script>(.*?)</script>", page, re.S)

    def ran() -> list:
        return json.loads(subprocess.run(
            ["node", "-e", script + "process.stdout.write(JSON.stringify([causesOf(theCauses, "
             f"{json.dumps(state)}), problemsOf(theCauses, {json.dumps(state)})]))"],
            capture_output=True, text=True, check=True).stdout)

    saved, problems = ran()
    [missing] = problems
    assert missing == {"what": "why", "at": int(at[_mutant_case(page)])}
    # Given its sentence, it saves.
    state[at[_mutant_case(page)]]["why"] = "It skips a question no conversation reaches."
    saved, problems = ran()
    assert problems == []
    assert saved["schema"] == CAUSES_SCHEMA
    # A cause left as it was keeps its fix; one changed is the page's; a
    # mutant's is keyed by its version name; and a cause the page does not show
    # stands.
    assert saved["causes"][0] == kept[0] and saved["causes"][2] == kept[2]
    assert saved["causes"][1] == _cause(package, out, C, FIRST[3], "scenario",
                                        "No order shipped.")
    assert saved["causes"][3] == {"mutant": SURVIVES, "cause": "equivalent mutant",
                                  "why": "It skips a question no conversation reaches."}
    (package / "causes.json").write_text(json.dumps(saved))
    held = _validated(package, *_all(reviewed))
    assert held["without_cause"] == 0
    assert held["disagreements"][0]["mutants"][0]["cause"]["cause"] == "equivalent mutant"


def _record_cause(package: Path, runs: list, *cause: str) -> tuple[object, str, str]:
    return _said(["calibrate", "--package", str(package),
                  *[arg for run in runs for arg in ("--run", str(run))], *_firing(runs),
                  "--cause-of", *cause])


def test_a_cause_is_recorded_from_the_command_line_as_the_page_saves_it(reviewed):
    """With no browser: a flag named by its conversation and rule, and a mutant by its version,
    each written to causes.json as the page writes it, keeping what was there, and read back by
    the report the same command prints. A cause the file can't hold is refused and leaves the
    file as it was."""
    out, package = reviewed["out"], reviewed["package"]
    runs = _all(reviewed)
    kept = {"conversation": "another", "requirement": "another", "cause": "scenario",
            "why": "Kept as it was."}
    _write_causes(package, [kept])
    [episode] = [one for one, first in _first_messages(out).items() if first == FIRST[3]]
    code, printed, err = _record_cause(package, runs, f"{episode}/{C}", "--cause", "model",
                                       "--why", " The desk said why, as the prompt shows. ")
    assert code in (0, None), err
    assert (f'recorded the cause of {episode}/{C} in {package / "causes.json"}: model, '
            '"The desk said why, as the prompt shows."') in err
    assert "Cause: model: The desk said why, as the prompt shows." in printed
    code, printed, err = _record_cause(package, runs, SURVIVES, "--cause", "equivalent mutant",
                                       "--why", "It skips a question no conversation reaches.")
    assert code in (0, None), err
    saved = json.loads((package / "causes.json").read_text())
    assert saved == {"schema": CAUSES_SCHEMA, "causes": [
        kept, _cause(package, out, C, FIRST[3], "model", "The desk said why, as the prompt shows."),
        {"mutant": SURVIVES, "cause": "equivalent mutant",
         "why": "It skips a question no conversation reaches."}]}
    # Recorded again, a cause replaces the one there.
    code, _, err = _record_cause(package, runs, f"{_run_id(out)}/{episode}/{C}", "--cause",
                                 "requirement", "--why", "The statement leaves why open.")
    assert code in (0, None), err
    assert json.loads((package / "causes.json").read_text())["causes"] == [
        kept, saved["causes"][2],
        _cause(package, out, C, FIRST[3], "requirement", "The statement leaves why open.")]
    before = (package / "causes.json").read_bytes()
    code, _, err = _record_cause(package, runs, f"{episode}/{C}", "--cause", "equivalent mutant",
                                 "--why", "It changes nothing.")
    assert code == 1 and "which only applies to a mutant" in err
    assert (package / "causes.json").read_bytes() == before
    code, _, err = _record_cause(package, runs, f"{episode}/{B}", "--cause", "model", "--why",
                                 "It slipped.")
    assert code == 1 and f"no disagreement of this version is '{episode}/{B}'" in err
    code, _, err = _record_cause(package, runs, SURVIVES, "--cause", "model")
    assert code == 1 and "--cause-of needs --cause and --why" in err


# -- the validation report ------------------------------------------------------------------


def test_the_report_sets_out_the_versions_coverage_judging_error_and_causes(reviewed):
    out, package = reviewed["out"], reviewed["package"]
    code, printed, err = _calibrate(package, *_all(reviewed))
    assert code in (0, None), err
    version = load(package).sha256()
    assert printed.index("# Validation report: package at") < printed.index(
        "## Ambiguous: rules to clarify") < printed.index("## Coverage") < printed.index(
        "## Disagreements and their causes")
    assert f"Version {version}, over 1 run of its agent and 2 mutant runs." in printed
    # Coverage counts the agent's own run, never the mutants'.
    assert f"| {C} | 4 | 4 | asks_to_cancel_a_shipped_order |" in printed
    assert f"| {B} | 4 | 2 | asks_to_cancel_a_shipped_order |" in printed
    # Planted faults, by pair: the fault that breaks B fired on all four, one the
    # code left did not come up, two the judge found no breach on and one with no
    # answer, in no share; and the one that breaks A on its two flagged, code's.
    assert ("- Code checks: detected 2 of 3 pairs where the fault triggered, on 2 faults and 1 "
            "scenario.") in printed
    assert ("- The LLM judge: detected 0 of 2 pairs where the fault triggered, recall 0% (95% "
            "interval ") in printed
    assert "- System failed: 2 pairs, on 2 faults and 1 scenario. Left out of every rate." in printed
    figures = json.loads((package / "judging_error.json").read_text())
    [agreed] = figures["entries"][0]["agreement"]
    assert (agreed["annotator"], agreed["flags"]["count"], agreed["flags"]["of"]) == (
        "Dana Reyes", 1, 3)
    assert agreement_said(agreed).startswith("agreement with Dana Reyes: on the flags it labelled, 33% ")
    # The same figure as the report form's agreement section, by one function.
    assert agreed["flags"]["rate"] == json.loads(
        _calibrate(package, *_all(reviewed), json_out=True)[1]
    )["measurement"]["setups"][0]["agreement"][0]["flags"]["rate"]
    assert f"The measured figures are in `{package / 'judging_error.json'}`" in printed
    held = json.loads(_calibrate(package, *_all(reviewed), json_out=True)[1])["validation"]
    assert held["schema"] == "evenwhen.version_validation.v10"
    assert held["package"]["sha256"] == version and held["runs"] == [_run_id(out)]
    assert len(held["mutant_runs"]) == 2
    assert [one["requirement"] for one in held["coverage"]] == [A, B, C]


# -- the approval ---------------------------------------------------------------------------


def _approve(package: Path, fingerprint: str, by: str = "Dana Reyes",
             root: Path | None = None) -> tuple:
    return _said(["approve", "--package", str(package), "--fingerprint", fingerprint,
                  "--by", by, *(["--root", str(root)] if root is not None else [])])


def test_the_operator_approves_a_version_by_its_fingerprint(reviewed, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", "scripted-customer=0.2,0.02,0.9;scripted-judge=0.2,0.02,1.2")
    out, package = reviewed["out"], reviewed["package"]
    version = load(package).sha256()
    assert "No one has approved this package version with `evenwhen approve`." in (
        out / "report.md").read_text()
    assert desk.report(out)["approval"] is None and reviewed["printed"]["approval"] is None
    assert f"package version {version}: not approved" in reviewed["stderr"]
    assert _validated(package, out)["approval"] is None

    code, printed, err = _approve(package, version, root=package.parent)
    assert code in (0, None)
    approval = json.loads(printed)
    behind = approval.pop("behind")
    assert (approval["package"], approval["approved_by"], approval["withdrawal"]) == (
        version, "Dana Reyes", None)
    # What stands behind the version is said, the runs judged under it found
    # under --root, and what its judging was measured at over them, as the flag
    # reviews beside the package stand now.
    assert len(behind["runs"]) == 1 and len(behind["mutant_runs"]) == 2
    [figures] = behind["judging_error"]
    # No firing file is named here, so every pair of a mutant's has firing unknown.
    assert (figures["mutation_score"]["code"]["of"], figures["mutation_score"]["judge"]["of"]) == (
        0, 0)
    assert figures["mutation_score"]["trigger_unknown"]["pairs"] == 8
    [agreed] = figures["agreement"]
    assert (agreed["flags"]["count"], agreed["flags"]["of"]) == (1, 3)
    assert (behind["disagreements"], behind["without_cause"]) == (2, 2)
    assert f"Evidence for version {version}" in err and "- runs of its agent judged under it: 1" in err
    assert "- mutant runs judged under it: 2 (" in err
    assert ("- measured under scripted-judge: on injected faults, code checks: not measured"
            ) in err
    assert "agreement with Dana Reyes: on the flags it labelled, 33% " in err
    assert ("- disagreements, flags labelled no flag and injected faults not detected: 2, 2 without "
            "a cause in causes.json") in err
    assert "precision" not in err
    kept = json.loads((package / "approvals.json").read_text())
    assert kept == {"schema": "evenwhen.approvals.v2", "withdrawals": [], "approvals": [
        {field: approval[field] for field in ("package", "approved_by", "approved_at")}]}
    assert _validated(package, out)["approval"] == approval
    assert f"**Approved** by Dana Reyes at {approval['approved_at']}." in _calibrate(
        package, out)[1]

    # A report judged after says so.
    code, printed, err = _judged(reviewed)
    assert code in (0, None), err
    assert f"package version {version}: approved by Dana Reyes on " in err
    report = desk.report(out)
    assert report["approval"] == approval
    assert json.loads(printed.splitlines()[-1])["approval"] == approval
    assert ("This package version is approved by Dana Reyes on "
            f"{approval['approved_at'][:10]}.") in (out / "report.md").read_text()


def test_an_approval_with_nothing_behind_it_is_recorded_and_says_so(tmp_path):
    """Approving is the operator's call, so a version no run was judged
    under is approved, and the approval says plainly that nothing stands
    behind it."""
    package = desk.package(tmp_path)
    version = load(package).sha256()
    code, printed, err = _approve(package, version, root=tmp_path)
    assert code in (0, None), err
    approval = json.loads(printed)
    assert approval["behind"] == {"runs": [], "mutant_runs": [], "judging_error": [],
                                  "disagreements": 0, "without_cause": 0, "ambiguous": 0,
                                  "labelled_open": 0}
    assert f"No evidence for version {version}" in err
    assert json.loads((package / "approvals.json").read_text())["approvals"][0]["package"] == (
        version)


def test_an_approval_over_two_runs_of_one_conversation_is_recorded_and_says_it_measures_nothing(
        tmp_path):
    """Approving is never refused for want of evidence: where two runs under its root hold
    one pair under one setup, it says the figures would rest on which it read first."""
    package = desk.package(tmp_path)
    out = desk.runs_of(tmp_path) / "first"
    desk.run(tmp_path, out, package_dir=package)
    copy = desk.runs_of(tmp_path) / "copy"
    shutil.copytree(out, copy)
    held = json.loads((copy / "lineage.json").read_text())
    (copy / "lineage.json").write_text(json.dumps({**held, "run_id": "another-run"}))
    code, printed, err = _approve(package, load(package).sha256(), root=tmp_path)
    assert code in (0, None), err
    behind = json.loads(printed)["behind"]
    assert behind["judging_error"] == []
    assert "Run `calibrate` on each separately" in behind["not_measured"]
    assert "- not measured: " in err


def test_what_stands_behind_says_where_nothing_measures_the_judging_and_counts_mutant_runs(
        tmp_path):
    """A version with no mutant run measures no catch, and `approve` says so; it
    counts the
    mutant runs judged under the version apart, and no run an export holds,
    a copy of a run."""
    package = desk.package(tmp_path)
    out = desk.runs_of(tmp_path) / "confirmed"
    desk.run(tmp_path, out, package_dir=package, per_scenario=1,
             customer=desk.Customer(desk.CONVERSATIONS[:1]),
             the_judge=Judge((desk.TELLS, (FIRST[0],), no_breach("The desk said it had shipped."))))
    assert desk.exited(["export", str(out), "--out", str(tmp_path / "record"),
                        "--package", str(package)]) in (0, None)
    version = load(package).sha256()
    code, printed, err = _approve(package, version, root=tmp_path)
    assert code in (0, None), err
    behind = json.loads(printed)["behind"]
    assert behind["runs"] == [os.path.relpath(out.resolve())] and behind["mutant_runs"] == []
    assert ("- mutant runs judged under it: 0, so recall isn't measured. `run --mutant-of` "
            "declares a mutant run") in err
    assert "on injected faults, code checks: not measured" in err

    _withdraw(package, version, reason="A mutant is played now.")
    mutant = _mutant(tmp_path, package, KILLED, A)
    with mock.patch("evenwhen.evaluation.approvals._now",
                    return_value="2999-01-01T00:00:00+00:00"):
        code, printed, err = _approve(package, version, root=tmp_path)
    assert code in (0, None), err
    behind = json.loads(printed)["behind"]
    assert behind["mutant_runs"] == [os.path.relpath(mutant.resolve())]
    assert "- mutant runs judged under it: 1 (" in err
    # Approve names no firing file, so a fault's firing is unknown.
    assert "trigger unknown on 4 pairs" in err


def test_approve_counts_each_run_of_a_mutant_it_finds(reviewed, tmp_path):
    """The runs under --root are found, not named: two runs of one mutant are
    both counted, their conversations each a pair of its fault."""
    package = reviewed["package"]
    [earlier] = [run for run in reviewed["mutants"] if run.name == KILLED]
    again = desk.runs_of(tmp_path) / f"{KILLED}-again"
    desk.run(tmp_path, again, package_dir=package,
             extra=("--agent-version", KILLED, "--mutant-of", "desk-v1", "--breaks", A))
    code, printed, err = _approve(package, load(package).sha256(), root=tmp_path)
    assert code in (0, None), err
    behind = json.loads(printed)["behind"]
    assert os.path.relpath(again.resolve()) in behind["mutant_runs"]
    assert os.path.relpath(earlier.resolve()) in behind["mutant_runs"]
    assert (package / "approvals.json").is_file()


def test_an_approval_is_written_only_once_what_stands_behind_is_worked_out(reviewed,
                                                                           tmp_path):
    package = reviewed["package"]
    (package / "causes.json").write_text("{")
    code, _, err = _approve(package, load(package).sha256(), root=tmp_path)
    assert code == 1 and "causes.json can't be read" in err
    assert not (package / "approvals.json").exists()


def _judged(played: dict) -> tuple:
    """``evenwhen judge`` of the run ``played`` by the scripted judge."""
    with judging_models(lambda args, model, role: desk.judge()):
        return _said(["judge", "--package", str(played["package"]), "--run",
                      str(played["out"]), "--max-parallelism", "1",
                      "--env-file", str(played["out"].parent / "absent.env"),
                      "--brief-check-model", "none", "--second-pass-model", "none"])


def test_a_version_nobody_approved_blocks_nothing(tmp_path):
    out = desk.runs_of(tmp_path) / "unapproved"
    played = desk.run(tmp_path, out)
    assert desk.concluded(played) and desk.report(out)["approval"] is None
    rendered = (out / "report.md").read_text(encoding="utf-8")
    assert "Approval is optional and blocks nothing." in rendered
    assert desk.exited(["export", str(out), "--out", str(tmp_path / "record"), "--package",
                        str(played["package"])]) in (0, None)


def test_a_later_version_is_not_approved_until_approved_itself(played):
    out, package = played["out"], played["package"]
    approved = load(package).sha256()
    _approve(package, approved)
    requirements = package / "requirements.py"
    requirements.write_text(requirements.read_text() + "\n")
    later = load(package)
    judge_run(observer=PRINTED, package=later, run_dir=out, settings=JudgingSettings(InProcessJudge(desk.judge(), at_once=1, records=RunRecords.beside(Path(out))), records=PackageRecords.beside(later.path)))
    report = json.loads((out / "report.scripted-judge.json").read_text())
    assert report["package"]["sha256"] == later.sha256() != approved
    assert report["approval"] is None
    assert "No one has approved this package version" in (
        out / "report.scripted-judge.md").read_text()


@pytest.mark.parametrize("fingerprint, by, refused", [
    ("b" * 64, "Dana Reyes", "approve the current version"),
    (None, " ", "--by must name who approves the version"),
])
def test_an_approval_of_another_version_or_by_no_one_is_refused(played, fingerprint, by,
                                                                refused):
    package = played["package"]
    code, _, err = _approve(package, fingerprint or load(package).sha256(), by)
    assert code == 1 and refused in err
    assert not (package / "approvals.json").exists()


def test_a_version_is_approved_once(played):
    package = played["package"]
    version = load(package).sha256()
    _approve(package, version)
    code, _, err = _approve(package, version, "Sam Ito")
    assert code == 1 and f"version {version} is already approved, by Dana Reyes at " in err


def _withdraw(package: Path, fingerprint: str, by: str = "Sam Ito",
              reason: str | None = "The causes show the refund rule misread.") -> tuple:
    return _said(["approve", "--withdraw", "--package", str(package), "--fingerprint",
                  fingerprint, "--by", by, *(["--reason", reason] if reason is not None
                                              else [])])


def test_an_approval_is_withdrawn_by_whom_when_and_why_and_nothing_is_deleted(played, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", "scripted-customer=0.2,0.02,0.9;scripted-judge=0.2,0.02,1.2")
    out, package = played["out"], played["package"]
    version = load(package).sha256()
    _, printed, _ = _approve(package, version)
    approval = json.loads(printed)
    code, printed, err = _withdraw(package, version)
    assert code in (0, None), err
    withdrawn = json.loads(printed)
    withdrawal = withdrawn["withdrawal"]
    assert {key: withdrawn[key] for key in ("package", "approved_by", "approved_at")} == {
        key: approval[key] for key in ("package", "approved_by", "approved_at")}
    assert (withdrawal["withdrawn_by"], withdrawal["why"]) == (
        "Sam Ito", "The causes show the refund rule misread.")
    kept = json.loads((package / "approvals.json").read_text())
    assert len(kept["approvals"]) == 1
    assert kept["withdrawals"] == [{"package": version, "approved_at": approval["approved_at"],
                                    **withdrawal}]

    # The validation report and every report judged after under the version
    # say the approval was withdrawn, by whom and when.
    assert _validated(package, out)["approval"] == withdrawn
    said = (f"withdrawn by Sam Ito at {withdrawal['withdrawn_at']}: The causes show the "
            "refund rule misread")
    printed = _calibrate(package, out)[1]
    assert "**Approval withdrawn.** Approved by Dana Reyes at " in printed and said in printed
    code, printed, err = _judged(played)
    on = (f"the approval by Dana Reyes on {approval['approved_at'][:10]} was withdrawn by "
          f"Sam Ito on {withdrawal['withdrawn_at'][:10]}: The causes show the refund rule "
          "misread")
    assert f"package version {version}: not approved: {on}" in err
    assert desk.report(out)["approval"] == withdrawn
    assert json.loads(printed.splitlines()[-1])["approval"] == withdrawn
    assert f"This package version is not approved: {on}." in (out / "report.md").read_text()

    # Withdrawn once; approved again only by a new approval, which a later
    # withdrawal withdraws in its turn.
    code, _, err = _withdraw(package, version)
    assert code == 1 and "was already withdrawn by Sam Ito at " in err
    with mock.patch("evenwhen.evaluation.approvals._now", return_value="2999-01-01T00:00:00+00:00"):
        code, printed, _ = _approve(package, version, "Lee Park")
    assert code in (0, None) and json.loads(printed)["withdrawal"] is None
    assert _validated(package, out)["approval"]["approved_by"] == "Lee Park"
    assert _withdraw(package, version)[0] in (0, None)
    kept = json.loads((package / "approvals.json").read_text())
    assert (len(kept["approvals"]), len(kept["withdrawals"])) == (2, 2)


@pytest.mark.parametrize("fingerprint, by, reason, refused", [
    ("a" * 64, "Sam Ito", "Misread.", "has no approval to withdraw"),
    ("abc", "Sam Ito", "Misread.", "give the package version's full fingerprint"),
    (None, " ", "Misread.", "--by must name who withdraws the approval"),
    (None, "Sam Ito", " ", "--reason must say why the approval is withdrawn"),
    (None, "Sam Ito", None, "--withdraw needs --reason"),
])
def test_a_withdrawal_of_no_approval_by_no_one_or_for_no_reason_is_refused(
        played, fingerprint, by, reason, refused):
    package = played["package"]
    version = load(package).sha256()
    _approve(package, version)
    before = (package / "approvals.json").read_text()
    code, _, err = _withdraw(package, fingerprint or version, by, reason)
    assert code == 1 and refused in err
    assert (package / "approvals.json").read_text() == before


def test_a_reason_without_a_withdrawal_is_refused(played):
    package = played["package"]
    code, _, err = _said(["approve", "--package", str(package), "--fingerprint",
                          load(package).sha256(), "--by", "Dana Reyes", "--reason", "Why"])
    assert code == 1 and "pass --withdraw" in err
    assert not (package / "approvals.json").exists()


@pytest.mark.parametrize("withdrawals, refused", [
    ([{"package": "b" * 64, "approved_at": "2026-01-01T00:00:00+00:00", "withdrawn_by": "S",
       "withdrawn_at": "2026-01-02T00:00:00+00:00", "why": "W"}],
     "is for an approval that isn't in the file"),
    ([{"package": "a" * 64, "approved_at": "2026-01-01T00:00:00+00:00", "withdrawn_by": "S",
       "withdrawn_at": "2026-01-02T00:00:00+00:00", "why": "W"}] * 2,
     "is for an approval already withdrawn"),
    ([{"package": "a" * 64, "approved_at": "2026-01-01T00:00:00+00:00", "withdrawn_by": "S"}],
     "withdrawal 1 must be {package, approved_at, withdrawn_by, withdrawn_at, why}"),
])
def test_a_withdrawal_not_of_its_shape_is_refused(tmp_path, withdrawals, refused):
    (tmp_path / "approvals.json").write_text(json.dumps({
        "schema": "evenwhen.approvals.v2", "withdrawals": withdrawals,
        "approvals": [{"package": "a" * 64, "approved_by": "D",
                       "approved_at": "2026-01-01T00:00:00+00:00"}]}))
    with pytest.raises(ValueError, match=re.escape(refused)):
        read_approvals(tmp_path / "approvals.json")


def test_an_approvals_file_that_cannot_be_read_is_said_and_the_report_is_not_approved(
        played):
    out, package = played["out"], played["package"]
    (package / "approvals.json").write_text('{"schema": "evenwhen.approvals.v0"}')
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        judge_run(observer=PRINTED, package=load(package), run_dir=out,
                  settings=JudgingSettings(InProcessJudge(desk.judge(), at_once=1, records=RunRecords.beside(Path(out))), records=PackageRecords.beside(package)))
    assert "is of schema 'evenwhen.approvals.v0'" in err.getvalue()
    assert "this report's package version isn't approved" in err.getvalue()
    assert desk.report(out)["approval"] is None
