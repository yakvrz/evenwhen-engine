"""The reverse of test_schema_docs_sync: no doc may name a schema version that
does not exist.

`test_schema_docs_sync` asks "does schemas.md mention every pinned id" — it
cannot see a doc confidently citing `evenwhen.report.v1` when the code pins
`.v31`, because the pinned id is present elsewhere on the page and the stale
one is just extra text.

The rule, and why it needs no allowlist: only fully-qualified mentions
(`evenwhen.<name>.v<N>`) are checked, and each must equal the version
pinned for that name. Prose about versions is written bare — "v1 -> v2",
"bumped to v8" — so it never trips this, while a confident current-truth
citation of a dead version always does. A name with no pinned id at all is
skipped: it belongs to the artifact-naming vocabulary this inventory does not
own, and inventing an allowlist for it would be the drift this file exists to
prevent.
"""
from __future__ import annotations

import re

from test_schema_inventory import CANONICAL_SCHEMA_IDS
from tree import DOCS, SKILLS

#: `evenwhen.<name>.v<N>` — the fully-qualified form a doc uses when it
#: states which schema an artifact carries. The name may be multi-segment
#: (`evenwhen.prompt.simulated_user.v1`).
_QUALIFIED = re.compile(r"evenwhen\.[a-z_0-9]+(?:\.[a-z_0-9]+)*\.v\d+")


def _pinned_by_name() -> dict[str, set[str]]:
    """name -> the pinned id(s) for it. A set, not a scalar: one name may be
    pinned at two live versions (a producer mid-migration), and the gate must
    accept either rather than force a false choice."""
    out: dict[str, set[str]] = {}
    for sid in CANONICAL_SCHEMA_IDS:
        out.setdefault(sid.rpartition(".")[0], set()).add(sid)
    return out


#: The bare spelling of the same citation (`report.v31` with no
#: `evenwhen.` prefix). The version gate below cannot check it — the name
#: gives no way to tell a citation from a coined word — so for inventoried
#: names the bare spelling itself is banned: qualify it and the version gate
#: owns it.
_BARE = re.compile(r"(?<![a-z0-9_.])([a-z_0-9]+)\.v\d+\b")

#: Fewer pages than this, or fewer qualified citations, and a layout change
#: broke the scan, which then passes vacuously: tripwires just under the real
#: counts.
FEWEST_PAGES = 15
FEWEST_CITATIONS = 30


def test_an_inventoried_schema_name_is_cited_fully_qualified():
    """A bare `<name>.vN` for an inventoried name dodges the version check
    below, and lets a page carry several versions of one schema while every
    gate passes. Names outside the inventory stay free."""
    names = {sid.rpartition(".")[0].rpartition(".")[2] for sid in CANONICAL_SCHEMA_IDS}
    offenders: list[str] = []
    pages = sorted(DOCS.rglob("*.md")) + sorted(SKILLS.rglob("*.md"))
    assert len(pages) > FEWEST_PAGES, (
        "the prompt walk came back nearly empty — a layout change broke the scan")
    for path in pages:
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for match in _BARE.finditer(line):
                if match.group(1) in names:
                    offenders.append(
                        f"{path.relative_to(DOCS.parent)}:{lineno}: {match.group(0)}")
    assert not offenders, (
        "bare schema-version spelling(s) for an inventoried name — write "
        "`evenwhen.<name>.vN` so the version gate can check the claim:\n"
        + "\n".join(f"  {s}" for s in offenders)
    )


def test_no_doc_cites_a_schema_version_that_does_not_exist():
    pinned = _pinned_by_name()
    stale: list[str] = []
    checked = 0
    for path in sorted(DOCS.rglob("*.md")):
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for match in _QUALIFIED.finditer(line):
                sid = match.group(0)
                live = pinned.get(sid.rpartition(".")[0])
                if live is None:
                    continue  # not an inventoried schema name
                checked += 1
                if sid not in live:
                    stale.append(
                        f"{path.relative_to(DOCS.parent)}:{lineno}: cites {sid}, "
                        f"pinned is {' or '.join(sorted(live))}")
    assert checked >= FEWEST_CITATIONS, (
        f"only {checked} qualified schema citations found across docs/ — the scan broke "
        "(a regex or layout change), and a broken scan passes vacuously")
    assert not stale, (
        "doc(s) citing a schema version that does not exist — a stale version is a "
        "stale claim exactly like a moved file. Update the citation, or write the "
        "historical mention bare (`v1 -> v2: ...`) if it is deliberately about the "
        "past:\n" + "\n".join(f"  {s}" for s in stale)
    )
