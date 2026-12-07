"""The tree's docs/reference/schemas.md stays true to the code.

test_schema_inventory.CANONICAL_SCHEMA_IDS is the source of truth for what is
live; the page must cite every pinned id, and every field name a row describes
must be a name the code spells — a row narrating a key the artifact does not
carry is the rot class this page exists to refuse.
"""
from __future__ import annotations

import re

from test_schema_inventory import CANONICAL_SCHEMA_IDS
from tree import DOCS as DOCS_TREE
from tree import SRC

DOCS = DOCS_TREE / "reference" / "schemas.md"


def test_every_pinned_schema_id_is_documented():
    text = DOCS.read_text(encoding="utf-8")
    missing = sorted(sid for sid in CANONICAL_SCHEMA_IDS if sid not in text)
    assert not missing, (
        "schemas.md is missing these pinned schema ids (add a table row "
        "describing what each holds and which stage produces it):\n"
        + "\n".join(f"  {sid}" for sid in missing)
    )


def stale_field_names(rows: list[str], source: str) -> list[tuple[str, str]]:
    """(schema id, name) for every backticked snake_case name a row describes
    that the source spells nowhere."""
    return sorted(
        (row.split("`")[1], name)
        for row in rows
        for name in set(re.findall(r"`([a-z][a-z0-9_]*)`", row))
        if ("_" in name or len(name) > 3) and name not in source)


def test_every_field_name_a_row_describes_is_spelled_in_source():
    """A backticked snake_case name in a schema row is a key, value or id the
    artifact carries; the code must spell it somewhere, or the row is
    describing a shape the code does not write."""
    source = "\n".join(p.read_text(encoding="utf-8")
                       for p in SRC.rglob("*.py"))
    rows = [line for line in DOCS.read_text(encoding="utf-8").splitlines()
            if line.startswith("| `evenwhen.")]
    assert rows, "schemas.md has no schema rows"
    stale = stale_field_names(rows, source)
    assert not stale, (
        "schemas.md describes names the code does not spell "
        "(re-read the writer and fix the row):\n"
        + "\n".join(f"  {sid}: `{name}`" for sid, name in stale)
    )


def test_the_field_name_scan_fires_on_a_name_the_code_does_not_spell():
    row = "| `evenwhen.example.v1` | carries `kept_key` and `dropped_key` | `checks` |"
    source = 'doc["kept_key"] = 1  # written by the checks stage'
    assert stale_field_names([row], source) == [("evenwhen.example.v1", "dropped_key")]


def test_the_judge_protocols_layouts_are_documented_as_the_code_records_them():
    from evenwhen.evaluation.judge_reply import LAYOUTS

    rows = re.findall(r"^\| `(evenwhen\.prompt\.judge\.v[0-9]+)` \| ([0-9]+) \|$",
                      DOCS.read_text(encoding="utf-8"), re.MULTILINE)
    assert {version: int(layout) for version, layout in rows} == LAYOUTS
