"""Import-direction gate over the subpackage tree.

The layering is enforced, not aspirational: a package may import only from the
layers at or below it. An AST walk over every module's import statements fails
the build on an upward import, so the tree cannot silently rot into a tangle.

Layers, bottom to top (imports flow downward only):

    core                             # dependency-light plumbing: the names
                                     #   two stages agree on, JSON, data
                                     #   files, schema validation, quotes
    runs                             # the run domain (uses core's plumbing): the
                                     #   lineage, the artifact locator, and the
                                     #   evidence read back
    authoring                        # the words a package is written in: the
                                     #   requirement, the episode it reads, the
                                     #   scenario and its brief
    standards                        # the standards Evenwhen publishes, written
                                     #   in those words, beside them
    package                          # a package read: the loader, its dry run
                                     #   on synthetic episodes, and what a
                                     #   requirement runs on
    environment                      # each episode's account and its snapshots
    episodes                         # playing episodes: the agent and its
                                     #   counterpart, turn by turn
    evaluation                       # a run played and judged
    estimates                        # what a run or a judging pass will cost,
                                     #   estimated before it starts
    jobs                             # the jobs a caller runs as a library
    cli                              # the outermost surface, and a judged run
                                     #   rechecked against its evidence

Audited exceptions are listed explicitly with the reason; adding one is a
design decision, not a test edit.
"""
from __future__ import annotations

import ast
from pathlib import Path

from tree import PACKAGE, SRC

LAYER: dict[str, int] = {
    "core": 0,
    "runs": 1,
    # The words a package is written in: the requirement, the episode it
    # reads, the scenario and its brief, which a package is written against
    # without the loader it is later read through.
    "authoring": 2,
    # The standards Evenwhen publishes: rules written in the words a
    # package's requirements are written in, which the loader adopts into a
    # package. Beside the words, which they import as a package does.
    "standards": 2,
    # A package read: the loader, its dry run on synthetic episodes, and what
    # a requirement runs on.
    "package": 3,
    # Each episode's account and its snapshots: it depends on the loaded
    # package at layer 3 and core's plumbing, and nothing more. It reaches no
    # model, so it is not a spend stage; it has no notion of runs, so the
    # layer that uses it imports downward and no sibling allowance is needed.
    "environment": 4,
    "episodes": 5,
    # A run played and judged: it drives the runner (layer 5) and pays for its
    # own judge, called only from the command line.
    "evaluation": 6,
    # What a run or a judging pass will cost, estimated before it starts: it
    # counts the pages the judge is put with the evaluation's own code, and
    # is read by the commands that pay.
    "estimates": 7,
    # The jobs a caller runs as a library: playing and judging a run, judging it again,
    # comparing, reporting, calibrating and validating, over every layer below.
    "jobs": 8,
    "cli": 9,
}

#: Sibling imports within one layer, allowed only where audited here:
#: (pkg_from, pkg_to) -> reason.
#: Adding one is a design decision — put it here with its reason, and the gate
#: fails on an entry nothing exercises so a cleared edge cannot be re-licensed
#: by a stale row.
ALLOWED_SIBLINGS: dict[tuple[str, str], str] = {
    ("standards", "authoring"): "a standard's rules are written in the words a package's "
                                "requirements are written in, and the words import "
                                "nothing of Evenwhen's own, the standards least of all",
}


def _package_of(module: str) -> str | None:
    parts = module.split(".")
    if len(parts) >= 2 and parts[0] == PACKAGE and parts[1] in LAYER:
        return parts[1]
    return None


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


#: The ratchet: the audited upward edges. The gate fails on any new upward edge
#: and on a stale entry, so the set only shrinks deliberately.
#: Empty: every import in `src` flows downward or is an audited sibling. An
#: upward edge is a design decision — add it here with its reason, and the gate
#: fails on an entry nothing exercises so a cleared edge cannot be re-licensed
#: by a stale row.
AUDITED_DEBT: set[tuple[str, str]] = set()


def test_imports_flow_downward_only():
    breaches: list[str] = []
    used_debt: set[tuple[str, str]] = set()
    used_siblings: set[tuple[str, str]] = set()
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC)
        if len(rel.parts) < 2:
            continue  # top-level files (only __init__.py remains)
        from_pkg = rel.parts[0]
        if from_pkg not in LAYER:
            continue
        for module in _imports(path):
            to_pkg = _package_of(module)
            if to_pkg is None or to_pkg == from_pkg:
                continue
            if LAYER[to_pkg] < LAYER[from_pkg]:
                continue  # downward: always fine
            if LAYER[to_pkg] == LAYER[from_pkg] and (from_pkg, to_pkg) in ALLOWED_SIBLINGS:
                used_siblings.add((from_pkg, to_pkg))
                continue
            if (str(rel), to_pkg) in AUDITED_DEBT:
                used_debt.add((str(rel), to_pkg))
                continue
            breaches.append(f"{rel}: imports {module} ({from_pkg} -> {to_pkg})")
    assert not breaches, (
        "new upward or un-audited sibling import (extend ALLOWED_SIBLINGS/AUDITED_DEBT "
        "only as a deliberate design decision):\n" + "\n".join(sorted(breaches))
    )
    # Both allowance sets only ratchet if a cleared edge leaves the list: a
    # stale entry would silently license the edge to come back.
    stale = AUDITED_DEBT - used_debt
    assert not stale, (
        "AUDITED_DEBT entries nothing exercises — delete them (the edge was cleared):\n"
        + "\n".join(f"  {entry}" for entry in sorted(stale))
    )
    stale_siblings = set(ALLOWED_SIBLINGS) - used_siblings
    assert not stale_siblings, (
        "ALLOWED_SIBLINGS entries nothing exercises — delete them (the edge was cleared):\n"
        + "\n".join(f"  {entry}" for entry in sorted(stale_siblings))
    )


def test_every_subpackage_is_placed_in_the_layering():
    """The gate above skips a package it has no layer for
    (`from_pkg not in LAYER: continue`) — so a new subpackage would be silently unchecked, importing
    upward freely, and nothing would say so. Placing it is the design decision;
    this makes forgetting to loud."""
    packages = {p.name for p in SRC.iterdir()
                if p.is_dir() and p.name != "__pycache__" and (p / "__init__.py").exists()}
    unplaced = sorted(packages - set(LAYER))
    assert not unplaced, (
        f"subpackages with no layer — the import gate skips them entirely: {unplaced}")
    phantom = sorted(set(LAYER) - packages)
    assert not phantom, f"LAYER names packages that do not exist: {phantom}"
