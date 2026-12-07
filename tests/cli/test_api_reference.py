"""The generated authoring API reference (drift-proof) and the
regeneration-equality gate (the code is canonical; the emitted artifact
cannot drift): docs/reference/authoring-api.md — the words
``evenwhen.authoring`` exports, which a package is written in."""
from __future__ import annotations

import inspect
from pathlib import Path

import pytest

import evenwhen.authoring as words_mod
from evenwhen.cli.api_reference import (
    WORDS,
    coverage_gaps,
    render_authoring_api,
)
from evenwhen.evaluation.library_in_process import InProcessLibrary
from evenwhen.standards.catalog import CHANGES, STANDARDS
from evenwhen.standards.reference_page import render_standards

REPO = Path(__file__).resolve().parents[2]


def test_documented_vocabulary_is_complete_and_documented():
    """Every word the authoring module exports is documented, and every
    documented word carries a docstring to publish."""
    assert coverage_gaps() == []


def test_authoring_api_md_is_current():
    committed = (REPO / "docs" / "reference" / "authoring-api.md").read_text()
    assert committed == render_authoring_api(), (
        "docs/reference/authoring-api.md is stale — run `scripts/build-docs.sh`"
    )


def test_standards_md_is_current():
    committed = (REPO / "docs" / "reference" / "standards.md").read_text()
    assert committed == render_standards(InProcessLibrary().listing()), (
        "docs/reference/standards.md is stale — run `scripts/build-docs.sh`"
    )


def test_every_later_version_of_a_standard_says_what_it_changed():
    firsts = {one.name: min(held.version for held in STANDARDS if held.name == one.name)
              for one in STANDARDS}
    assert set(CHANGES) == {(one.name, one.version) for one in STANDARDS
                            if one.version > firsts[one.name]}


def test_the_standards_reference_names_each_current_version_and_marks_the_older():
    listing = InProcessLibrary().listing()
    page = render_standards(listing)
    newest = listing.current()
    for name, standard in newest.items():
        assert f"| {name} | {standard.version} | " in page
    for one in listing.standards:
        marked = f"Superseded by version {newest[one.name].version}."
        section = page.split(f"## {one.label}\n", 1)[1].split("\n## ", 1)[0]
        assert (marked in section) == (one is not newest[one.name])


def test_a_word_the_module_grows_and_the_reference_does_not_name_is_a_gap(monkeypatch):
    """Vacuity check on the completeness half: a word exported beside the
    others and left out of the reference fails here, rather than going
    undocumented."""
    monkeypatch.setattr(words_mod, "__all__", [*words_mod.__all__, "newly_spelled"])
    assert any("'newly_spelled'" in gap for gap in coverage_gaps())


def test_a_word_the_reference_does_not_offer_stays_off_its_page():
    page = render_authoring_api()
    assert "chat_endpoint" not in page
    assert "reached through a registered endpoint" in page


def test_a_word_held_back_the_module_does_not_export_is_a_gap(monkeypatch):
    import evenwhen.cli.api_reference as doc

    monkeypatch.setattr(doc, "NOT_OFFERED", ("unspelled_word",))
    assert any("'unspelled_word'" in gap for gap in coverage_gaps())


def test_a_documented_word_the_module_does_not_export_is_a_gap(monkeypatch):
    import evenwhen.cli.api_reference as doc

    monkeypatch.setattr(doc, "WORDS", (*WORDS, "unspelled_word"))
    assert any("'unspelled_word'" in gap for gap in coverage_gaps())


def test_a_word_without_a_docstring_is_a_gap(monkeypatch):
    def undocumented(x):
        return x

    monkeypatch.setattr(words_mod, "check", undocumented)
    assert any("'check' carries no docstring" in gap for gap in coverage_gaps())


def test_the_page_carries_each_words_whole_docstring_and_its_import():
    """Not a bullet apiece: what a word says past its first sentence is what
    an author needs to read. A signature nobody can import is a shape, not an
    API, so each word carries the import that reaches it."""
    page = render_authoring_api()
    for name in WORDS:
        word = getattr(words_mod, name)
        doc = inspect.getdoc(word if inspect.isfunction(word) or inspect.isclass(word)
                             else type(word))
        assert doc and doc in page, f"{name}'s docstring is not on the prompt whole"
        assert f"`from evenwhen.authoring import {name}`" in page, name


def test_the_reference_publishes_only_what_an_author_writes():
    """A reference naming an engine word would send a reader to write a file
    that does not load."""
    page = render_authoring_api()
    for unwritten in ("Setup", "briefed", "Requirement", "Scenario", "Brief",
                      "render_brief", "labelled"):
        assert f"### `{unwritten}`" not in page, f"the reference publishes {unwritten!r}"
    assert "Call self as a function." not in page
    assert page.split("\n")[4].startswith("A package is `registration.json`")


def test_splicing_refuses_a_page_with_no_generated_region():
    from evenwhen.cli.api_reference import splice_scaffold

    with pytest.raises(ValueError, match="carries no generated region"):
        splice_scaffold("# a guide someone deleted the markers from\n")


# --- the worked package, generated from the scaffolder -------------------------
#
# The scaffold is the one worked package a reader gets, and the guide shows it
# by generation for the same reason the reference is generated: a transcribed
# copy of `init`'s output drifts the first time either side is edited, and
# a worked example that does not load is worse than none.


def test_the_worked_package_exclusion_still_describes_the_scaffold():
    from evenwhen.cli.api_reference import scaffold_specimen_gaps

    assert scaffold_specimen_gaps() == []


def test_an_exclusion_the_scaffold_does_not_emit_is_a_gap(monkeypatch):
    """Vacuity check. `SCAFFOLD_PROSE` is the one hand-kept name in the section:
    stale, it stops excluding anything, and the next file to take that name
    would leave the worked example without a word being said."""
    import evenwhen.cli.api_reference as doc
    from evenwhen.package import skeleton as scaffold_mod

    real = scaffold_mod.files
    monkeypatch.setattr(scaffold_mod, "files",
                        lambda name: {k: v for k, v in real(name).items()
                                      if not k.endswith("/README.md")})
    gaps = doc.scaffold_specimen_gaps()
    assert any("README.md" in gap for gap in gaps), gaps


def test_a_scaffold_that_shrank_to_nothing_is_a_gap(monkeypatch):
    """The other half: a section rendering two files certifies nothing about a
    worked package, and would pass every currency check while doing it."""
    import evenwhen.cli.api_reference as doc
    from evenwhen.package import skeleton as scaffold_mod

    monkeypatch.setattr(scaffold_mod, "files",
                        lambda name: {f"{name}/README.md": "", f"{name}/scenarios.py": ""})
    assert any("holds at least agent.py" in gap for gap in doc.scaffold_specimen_gaps())


def test_init_md_worked_package_is_current():
    from evenwhen.cli.api_reference import splice_scaffold

    page = (REPO / "docs" / "guides" / "init.md").read_text(encoding="utf-8")
    assert page == splice_scaffold(page), (
        "the generated worked-package region of docs/guides/init.md is stale — "
        "run `scripts/build-docs.sh`"
    )


def test_the_worked_package_is_the_scaffold_verbatim():
    """Not a rendering of the files: the files themselves. Read straight out of the
    scaffolder and compared to what the published page carries, so a page that
    quietly diverges by one line fails here rather than at a reader's terminal."""
    from evenwhen.cli.api_reference import (
        SCAFFOLD_PROSE,
        render_scaffold_specimen,
        scaffold_specimen_name,
    )
    from evenwhen.package import skeleton as scaffold_mod

    rendered = render_scaffold_specimen()
    name = scaffold_specimen_name()
    files = scaffold_mod.files(name)
    shown = [rel for rel in files if rel not in {f"{name}/{one}" for one in SCAFFOLD_PROSE}]
    assert len(shown) >= 5, f"the scaffold shrank to {shown} — the section proves little"
    for rel in shown:
        assert files[rel].rstrip("\n") in rendered, f"{rel} is not on the prompt verbatim"


def test_splicing_the_worked_package_refuses_a_page_with_no_generated_region():
    import pytest

    from evenwhen.cli.api_reference import splice_scaffold

    with pytest.raises(ValueError, match="carries no generated region"):
        splice_scaffold("# a guide someone deleted the markers from\n")
