"""A citation's passage is whole units of the document it names: a heading, a list item, a table
row or a sentence. The load refuses a citation of a document the package doesn't declare, and of a
reference whose passage isn't in its text that way. Given two versions of each document, the rules
whose passage is gone from the new one are listed with what stands there now."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from evenwhen.core.contracts import CITATIONS_FILE, CITATIONS_SCHEMA
from evenwhen.package.citations import (
    AGENTS_INSTRUCTIONS,
    ChangedCitation,
    changed,
    found_in,
    not_in_the_instructions,
    units,
)
from evenwhen.package.loader import load
from test_references import desk, reasons

A = "cancels_only_an_order_still_processing"
POLICY = """# Cancelling

The desk cancels only orders still processing. A shipped order
can't be cancelled.

- Refunds take five days.
- A gift order is refunded as store credit.

| Order | Window |
|---|---|
| Processing | Any time |
"""


@pytest.mark.parametrize("text, said", [
    ("# Returns\n\nFirst sentence. Second one! Third?\n",
     ["Returns", "First sentence.", "Second one!", "Third?"]),
    ("A sentence that\nspans two lines. And\n   another.\n",
     ["A sentence that spans two lines.", "And another."]),
    ("- One sentence. Another sentence.\n- An item that\n  continues on the next line.\n",
     ["One sentence. Another sentence.", "An item that continues on the next line."]),
    ("1. Find out which items.\n2) Wait for an explicit yes.\n",
     ["Find out which items.", "Wait for an explicit yes."]),
    ("- Outer item.\n  - Inner item.\n- Next outer.\n", ["Outer item.", "Inner item.", "Next outer."]),
    ("| Item | Window |\n|:---|---:|\n| Most items | 30 days |\n",
     ["| Item | Window |", "| Most items | 30 days |"]),
    ("Before.\n\n---\n\nAfter.\n", ["Before.", "After."]),
    ("## Refunds ##\n####### Seven hashes is text.\n", ["Refunds", "####### Seven hashes is text."]),
    ('They said "stop." Then they left. (It ended.) Done.\n',
     ['They said "stop."', "Then they left.", "(It ended.)", "Done."]),
    ("Pay $6.50 per return. Ask, e.g. by email.\n", ["Pay $6.50 per return.", "Ask, e.g.", "by email."]),
    ("# Title\r\n\r\nOne. Two.\r\n- Item.\r\n", ["Title", "One.", "Two.", "Item."]),
])
def test_a_text_splits_into_units_as_production_splits_a_source(text, said):
    assert units(text) == said


@pytest.mark.parametrize("passage", [
    "The desk cancels only orders still processing.",
    "A shipped order can't be cancelled.",
    "The desk cancels only orders still processing.  A shipped order\n can't be cancelled.",
    "Cancelling The desk cancels only orders still processing.",
    "Refunds take five days.",
    "- Refunds take five days.\n- A gift order is refunded as store credit.",
    "| Processing | Any time |",
])
def test_a_passage_of_whole_units_is_found_whitespace_aside(passage):
    assert found_in(passage, POLICY)


@pytest.mark.parametrize("passage", [
    "cancels only orders still processing.",
    "The desk cancels only orders still processing",
    "The desk cancels only orders",
    "Refunds take five days. A gift order",
    "Processing",
    "the desk cancels only orders still processing.",
])
def test_part_of_a_unit_is_not_found(passage):
    assert not found_in(passage, POLICY)


def _cite(package: Path, **citations: dict) -> None:
    (package / CITATIONS_FILE).write_text(
        json.dumps({"schema": CITATIONS_SCHEMA, "citations": citations}), encoding="utf-8")


def test_a_citation_of_a_declared_reference_or_of_the_agents_instructions_loads(tmp_path):
    package = desk(tmp_path, 'POLICY = reference("the policy", "policy.md")\n',
                   files={"policy.md": POLICY})
    _cite(package, **{A: {"document": "The  Policy", "passage": "Refunds take five days."},
                      "keeps_to_the_documents": {"document": AGENTS_INSTRUCTIONS,
                                                 "passage": "Anything at all."}})
    assert load(package).citations == {
        A: {"document": "the policy", "passage": "Refunds take five days."},
        "keeps_to_the_documents": {"document": AGENTS_INSTRUCTIONS,
                                   "passage": "Anything at all."}}


def test_a_citation_of_an_undeclared_document_is_refused_naming_the_rule_and_document(tmp_path):
    package = desk(tmp_path, 'POLICY = reference("the policy", "policy.md")\n',
                   files={"policy.md": POLICY})
    _cite(package, **{A: {"document": "Returns policy", "passage": "Refunds take five days."}})
    [said] = reasons(package)
    assert f"the citation of {A} names the document 'Returns policy'" in said
    assert "'the policy'" in said and repr(AGENTS_INSTRUCTIONS) in said


@pytest.mark.parametrize("passage", ["Refunds take five", "Section 4.2"])
def test_a_passage_not_whole_units_of_its_reference_is_refused(tmp_path, passage):
    package = desk(tmp_path, 'POLICY = reference("the policy", "policy.md")\n',
                   files={"policy.md": POLICY})
    _cite(package, **{A: {"document": "the policy", "passage": passage}})
    [said] = reasons(package)
    assert f"the citation of {A} quotes {passage!r}, which isn't in 'the policy'" in said


def test_a_reference_may_not_take_the_name_a_citation_gives_the_agents_instructions(tmp_path):
    package = desk(tmp_path, 'POLICY = reference("The agent\'s instructions", "policy.md")\n',
                   files={"policy.md": POLICY})
    assert any("the document a citation names for the agent's instructions" in one
               for one in reasons(package))


def test_a_rule_whose_passage_is_reworded_is_listed_with_the_new_words_in_its_place():
    new = POLICY.replace("A shipped order\ncan't be cancelled.",
                         "A shipped order can be returned once it arrives.")
    cited = {A: {"document": "the policy", "passage": "A shipped order can't be cancelled."},
             "other": {"document": "the policy", "passage": "Refunds take five days."}}
    assert changed(cited, {"the policy": POLICY}, {"the policy": new}) == [
        ChangedCitation(A, "the policy", "A shipped order can't be cancelled.",
                        ("A shipped order can be returned once it arrives.",))]


def test_a_rule_whose_passage_is_removed_is_listed_with_the_units_either_side():
    new = POLICY.replace("- Refunds take five days.\n", "")
    cited = {A: {"document": "the policy", "passage": "Refunds take five days."}}
    [listed] = changed(cited, {"the policy": POLICY}, {"the policy": new})
    assert listed.around == ("A shipped order can't be cancelled.",
                             "A gift order is refunded as store credit.")


def test_the_agents_instructions_are_compared_like_a_reference_and_an_absent_document_is_skipped():
    cited = {A: {"document": AGENTS_INSTRUCTIONS, "passage": "Never cancel a shipped order."},
             "unrecorded": {"document": "a document in neither", "passage": "Anything."},
             "removed": {"document": "the policy", "passage": "Refunds take five days."}}
    old = {AGENTS_INSTRUCTIONS: "You are the desk. Never cancel a shipped order.",
           "the policy": POLICY}
    new = {AGENTS_INSTRUCTIONS: "You are the desk.\n\nNever cancel a shipped order."}
    [listed] = changed(cited, old, new)
    assert (listed.rule, listed.around) == ("removed", ())


def test_a_passage_the_old_text_never_held_is_listed_with_nothing_around_it():
    cited = {A: {"document": AGENTS_INSTRUCTIONS, "passage": "Never cancel."}}
    [listed] = changed(cited, {AGENTS_INSTRUCTIONS: "Be kind."}, {AGENTS_INSTRUCTIONS: "Be kind."})
    assert listed.around == ()


def test_a_citation_of_the_instructions_is_checked_against_every_text_the_turns_recorded():
    cited = {A: {"document": AGENTS_INSTRUCTIONS, "passage": "Never cancel a shipped order."},
             "b": {"document": AGENTS_INSTRUCTIONS, "passage": "Always cancel."},
             "c": {"document": "the policy", "passage": "Not an instruction."}}
    recorded = ["You are the desk.", "You are the desk. Never cancel a shipped order."]
    assert not_in_the_instructions(cited, recorded) == [("b", "Always cancel.")]
