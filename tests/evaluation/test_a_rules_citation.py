"""A rule's optional citation, in ``citations.json`` beside the package's files: adding or changing
one changes neither the rule's digest, nor the package's fingerprint, nor anything sent to the
judge; the results report and the export show it beside the rule; and judging a run again to show
one added after it asks no model."""
from __future__ import annotations

import html
import json
from pathlib import Path

import pytest

import order_desk_run as desk
from deadline_run import command
from evenwhen.core.contracts import CITATIONS_FILE, CITATIONS_SCHEMA
from evenwhen.evaluation import digests, reader_batches, run_conversations
from evenwhen.package.citations import AGENTS_INSTRUCTIONS
from evenwhen.package.loaded import Refused
from evenwhen.package.loader import load
from order_desk import Judge
from test_export import _checked, _ran

A = "cancels_only_an_order_still_processing"
PASSAGE = "Cancel an order only while it is still processing."
CITED = {"document": AGENTS_INSTRUCTIONS, "passage": PASSAGE}
SAID = f"Citation: {AGENTS_INSTRUCTIONS}, “{PASSAGE}”"


def _cite(package: Path, **citations: dict) -> None:
    (package / CITATIONS_FILE).write_text(
        json.dumps({"schema": CITATIONS_SCHEMA, "citations": citations}), encoding="utf-8")


def _pages(package: Path, run: Path) -> list:
    """Every prompt the judge is given, as the package writes it for each conversation of ``run``
    and each of its rules."""
    loaded = load(package)
    held = run_conversations.conversations_of(run)
    return [reader_batches.written(loaded, rule, one) for rule in loaded.requirements
            for one in held.values()]


def test_a_citation_changes_no_digest_no_fingerprint_and_nothing_sent_to_the_judge(tmp_path):
    package = desk.package(tmp_path)
    out = desk.runs_of(tmp_path) / "played"
    desk.run(tmp_path, out, package_dir=package)
    before = load(package)
    pages = _pages(package, out)

    for cited in (CITED, {"document": AGENTS_INSTRUCTIONS, "passage": "Never cancel."}):
        _cite(package, **{A: cited})
        after = load(package)
        assert after.citations == {A: cited}
        assert CITATIONS_FILE not in after.file_shas
        assert after.sha256() == before.sha256()
        assert digests.package_requirements(after).keys() == (
            digests.package_requirements(before).keys())
        assert after.snapshot() == before.snapshot()
        assert _pages(package, out) == pages


@pytest.fixture
def cited(tmp_path) -> dict:
    """A judged run of a package that cites where one rule comes from."""
    package = desk.package(tmp_path)
    _cite(package, **{A: CITED})
    out = desk.runs_of(tmp_path) / "cited"
    desk.run(tmp_path, out, package_dir=package)
    return {"package": package, "out": out, "tmp_path": tmp_path}


def test_the_report_holds_the_citation_only_on_the_rule_it_cites(cited):
    rules = {one["requirement"]: one for one in desk.report(cited["out"])["requirements"]}
    assert rules[A]["citation"] == CITED
    assert not any("citation" in one for name, one in rules.items() if name != A)


def test_the_results_report_shows_it_beside_the_rule(cited, tmp_path):
    markdown = (cited["out"] / "report.md").read_text(encoding="utf-8")
    said = SAID
    rule = markdown[markdown.index(f"#### `{A}`"):]
    assert said in rule[:rule.index("####", 5)]
    assert markdown.count(said) == 2, "beside the rule's flags, and in the table of every rule"
    ran = _ran(["report", str(cited["out"]), "--out", str(tmp_path / "page")])
    assert ran["code"] in (0, None), ran["stderr"]
    assert html.escape(said) in (tmp_path / "page" / "report.html").read_text(encoding="utf-8")


def test_the_export_shows_it_and_its_check_holds(cited, tmp_path):
    out = tmp_path / "record"
    ran = _ran(["export", str(cited["out"]), "--out", str(out)])
    assert ran["code"] in (0, None), ran["stderr"]
    readme = (out / "README.md").read_text(encoding="utf-8")
    assert f"| `{A}` | {AGENTS_INSTRUCTIONS} | {PASSAGE} |" in readme
    assert SAID in (out / "run" / "report.md").read_text(encoding="utf-8")
    checked = _checked(out)
    assert checked["code"] == 0, checked["stdout"] + checked["stderr"]


def test_an_export_of_a_run_with_no_citation_has_no_such_section(tmp_path):
    played = desk.runs_of(tmp_path) / "plain"
    desk.run(tmp_path, played)
    out = tmp_path / "record"
    assert _ran(["export", str(played), "--out", str(out)])["code"] in (0, None)
    assert "## Citations" not in (out / "README.md").read_text(encoding="utf-8")


def test_a_citation_added_after_a_run_shows_once_it_is_judged_again_with_no_model_asked(
        tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", "scripted-customer=0.2,0.02,0.9;scripted-judge=0.2,0.02,1.2")
    package = desk.package(tmp_path)
    out = desk.runs_of(tmp_path) / "played"
    desk.run(tmp_path, out, package_dir=package)
    before = desk.report(out)
    assert "Citation:" not in (out / "report.md").read_text(encoding="utf-8")
    _cite(package, **{A: CITED})
    asks_nothing = Judge()
    ran = command(tmp_path, ["judge", "--package", str(package), "--run", str(out),
                             "--brief-check-model", "none", "--second-pass-model", "none"], the_judge=asks_nothing)
    assert ran["code"] in (0, None), ran["stderr"]
    assert asks_nothing.pages == asks_nothing.tried == []
    after = desk.report(out)
    assert SAID in (out / "report.md").read_text(encoding="utf-8")
    assert [one["requirements"] for one in after["conversations"]] == [
        one["requirements"] for one in before["conversations"]]
    assert not (after.get("changed") or {}).get("outcomes")
    assert not any(one["charged"] for episode in after["conversations"]
                   for one in episode.get("re_judged", {}).get("requirements", ()))


@pytest.mark.parametrize("written, said", [
    ("not json", "isn't JSON"),
    ('{"citations": {}}', "must be {\"schema\""),
    (json.dumps({"schema": CITATIONS_SCHEMA, "citations": {"no_such_rule": CITED}}),
     "cites no_such_rule, which isn't one of the package's rules"),
    (json.dumps({"schema": CITATIONS_SCHEMA, "citations": {A: {"document": "Returns policy"}}}),
     f"the citation of {A} must be a document and a passage"),
    (json.dumps({"schema": CITATIONS_SCHEMA,
                 "citations": {A: {"document": " ", "passage": PASSAGE}}}),
     f"the citation of {A} must be a document and a passage"),
])
def test_a_citation_not_of_its_form_is_refused_when_the_package_loads(tmp_path, written, said):
    package = desk.package(tmp_path)
    (package / CITATIONS_FILE).write_text(written, encoding="utf-8")
    with pytest.raises(Refused) as refused:
        load(package)
    assert said in str(refused.value)


TOLD = "You are the order desk.\n\n- Cancel an order only while it is still processing.\n"


def _instructed(package: Path) -> Path:
    """The scripted desk, its agent reporting :data:`TOLD` as its instructions on every turn."""
    agent = package / "agent.py"
    written = agent.read_text(encoding="utf-8")
    agent.write_text(written.replace("return Reply(text=text", "return Reply(text=text, "
                                     "instructions=TOLD") + f"\nTOLD = {TOLD!r}\n",
                     encoding="utf-8")
    return package


@pytest.mark.parametrize("passage, warned", [
    (PASSAGE, False),
    ("Cancel any order.", True),
])
def test_run_and_judge_warn_once_of_a_cited_passage_the_recorded_instructions_lack(
        tmp_path, passage, warned):
    package = _instructed(desk.package(tmp_path))
    _cite(package, **{A: {"document": AGENTS_INSTRUCTIONS, "passage": passage}})
    out = desk.runs_of(tmp_path) / "played"
    said = f"the citation of {A} quotes {passage!r} from {AGENTS_INSTRUCTIONS}"
    ran = desk.run(tmp_path, out, package_dir=package)
    assert ran["stderr"].count(said) == int(warned), ran["stderr"]
    judged = command(tmp_path, ["judge", "--package", str(package), "--run", str(out),
                                "--brief-check-model", "none", "--second-pass-model", "none"],
                     the_judge=Judge())
    assert judged["stderr"].count(said) == int(warned), judged["stderr"]


def test_run_says_a_cited_passage_of_the_instructions_went_unchecked_where_none_were_recorded(
        tmp_path):
    package = desk.package(tmp_path)
    _cite(package, **{A: CITED})
    ran = desk.run(tmp_path, desk.runs_of(tmp_path) / "played", package_dir=package)
    assert ran["stderr"].count(f"the citation of {A} quotes {PASSAGE!r}") == 1
    assert "no agent turn of this run recorded its instructions" in ran["stderr"]
