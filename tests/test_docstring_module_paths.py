"""Every module a docstring names exists.

A comment saying "see `evaluation/evaluate.py`" is how a reader navigates this
codebase — the prose is the map, deliberately, and a wrong map is worse than
none because it sends someone looking for a file that moved and lets them
conclude the mechanism was deleted. The docs gates read the paths in `docs/` and
the skills; this one reads the paths in src's own prose, which is the largest
body of prose here.

Deliberately narrow, and the narrowing is what makes it usable. It flags
`<package>/<name>` or `<package>.<name>` only when `<name>` is a module
somewhere in this tree and is not in the package named — i.e. a module that
moved. That is the whole failure mode, and it costs no false positives: a SQL
column (`runs.checks_sha256`), a filename or a run directory
(`runs/acme_widget`) is not a module, and a gate whose failures are mostly
noise gets an allowlist and then gets ignored.

A deleted module has no exemption, and there is no past-tense escape. A line
marked as history (`was`, `absorbed`, `moved to`, …) is still a path a reader
follows and still resolves to nothing; the marking only asserts that the author
knew, which is not a property the map has. Prose that needs to say a mechanism
is not where you might look for it says where it is, and prose about a module
that exists nowhere says nothing, because a note explaining a deletion is
archaeology.

A second failure mode: the check above anchors on package names, and a package
that is not in the tree leaves nothing for the anchor to be computed from — so
a path under one (`` `judging/algebra_resolver.py` ``) could not even be
matched, let alone judged. `_RETIRED_PACKAGES` is the fixed list that closes
it, and under one of those names what follows the slash does not matter: the
package is not here, so the whole path resolves to nothing. What stays
uncovered is a bare name with no package prefix at all (`` `evaluation.py` ``,
`` `judgment_cache` ``) — nothing anchors it, so a scan for it flags ordinary
English.

`test_no_src_prose_names_a_evenwhen_module_that_never_existed` closes the
gap for the fully-qualified `evenwhen.<path>` form specifically — the one
precise, low-noise shape worth gating (a bare word or a `pkg/module` under an
absent package needs no package anchor at all, so a general scan over either
noisily flags ordinary English or requires asking "was this ever a real
package", a question this file cannot answer from the current tree alone). It
resolves `evenwhen.a.b.c` by walking segments left to right: the first
segment that resolves as a module file ends the walk (valid — anything after is
a function/class/constant, not a path); a segment that resolves only as a
package directory continues the walk one segment deeper; a segment that
resolves as neither is unconditionally invalid. This is stricter than the
live-package check above (no home-lookup ambiguity — it is asking "does this
literal nested path exist", not "did this basename move"), so it also catches a
case the first check cannot: a `evenwhen.ui.inspect` fully-qualified mention
fails here even though `ui` is not in `_PACKAGES` at all.
"""
from __future__ import annotations

import ast
import inspect
import re
from pathlib import Path

from tree import PACKAGE, SRC, template_files

_PACKAGES = sorted(p.name for p in SRC.iterdir() if p.is_dir() and p.name != "__pycache__")

#: Package names prose has pointed into that this tree does not have. Fixed,
#: because the tree cannot answer it: an absent package leaves nothing for
#: `_PACKAGES` to find, so the live anchor above cannot even match a path under
#: one of these names, let alone judge it. A `judging/algebra_resolver.py` in a
#: docstring is a path a reader follows into nothing — and unlike the
#: moved-module case, what follows the slash does not matter: the package is not
#: here, so nothing under it resolves. Add a name here when a package is
#: deleted; the gate below refuses a name that is on both lists.
_RETIRED_PACKAGES = (
    "analysis", "baseline", "calibration", "cases", "compile", "judging", "orchestrator",
    "reporting", "scenarios", "semantics", "ui",
)

#: `pkg/module.py`, `pkg/module`, or `pkg.module`, anchored on a package name
#: this tree has or is known not to have. ``<pkg>.py`` is excluded: a package a
#: package author writes carries files named for the things they hold
#: (``scenarios.py``), and a sentence naming one is naming that file rather than
#: a module of this tree.
_PATH_RE = re.compile(
    r"\b(" + "|".join(sorted(set(_PACKAGES) | set(_RETIRED_PACKAGES)))
    + r")[/.](?!(?:py|jsonl?|md)\b)([a-z_][a-z0-9_]*)(?:\.py)?\b")


def test_the_retired_package_list_names_nothing_that_is_live():
    """An entry that comes back to life would make every reference to it an
    offender — the inverse rot, and louder than the one this list closes."""
    live = sorted(set(_RETIRED_PACKAGES) & set(_PACKAGES))
    assert not live, (
        f"{live} are on _RETIRED_PACKAGES and exist in src/ — take them off the list")


def _module_homes() -> dict[str, set[str]]:
    """module basename -> the package(s) it actually lives in."""
    homes: dict[str, set[str]] = {}
    for path in SRC.rglob("*.py"):
        if path.stem == "__init__":
            continue
        homes.setdefault(path.stem, set()).add(path.parent.name)
    return homes

def _docstrings_and_comments(path: Path):
    """(line number, text) for every docstring and comment in one file. A template
    `init` writes a file from that isn't Python has only its lines that open with ``#``."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source if path.suffix in (".py", ".py-tpl") else "")
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = getattr(node, "body", None) or []
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                and isinstance(body[0].value.value, str):
            start = body[0].value.lineno
            for offset, line in enumerate(body[0].value.value.splitlines()):
                yield start + offset, line
    for number, line in enumerate(source.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("#"):
            yield number, stripped


def test_no_src_prose_points_at_a_module_that_moved():
    homes = _module_homes()
    offenders: list[str] = []
    for path in [*sorted(SRC.rglob("*.py")), *template_files()]:
        for number, line in _docstrings_and_comments(path):
            for package, module in _PATH_RE.findall(line):
                where = f"{path.relative_to(SRC.parent.parent)}:{number}"
                if package in _RETIRED_PACKAGES:
                    offenders.append(
                        f"{where}: says {package}/{module}, and {package}/ is gone from "
                        f"this tree — {line.strip()[:70]}")
                    continue
                lives_in = homes.get(module)
                if not lives_in or package in lives_in:
                    continue  # not a module, or named where it actually lives
                offenders.append(
                    f"{where}: says {package}/{module}, "
                    f"lives in {'/'.join(sorted(lives_in))}/{module} — {line.strip()[:70]}")
    assert not offenders, (
        "src prose naming module(s) that do not exist:\n  " + "\n  ".join(offenders)
        + "\n\nThe prose is the map. Point it at the real module, or delete the "
          "path — a pointer to a module that is not there resolves to nothing."
    )


def test_the_gate_catches_a_path_to_a_module_that_moved():
    """A path to a module that lives elsewhere: `quotes` lives in `core/`, and
    nothing lives at the `runs/` path the line sends a reader to."""
    modules = {f"{p.parent.name}/{p.stem}" for p in SRC.rglob("*.py")}
    assert "core/quotes" in modules, "quotes is not in core/ — repoint this test"
    assert "runs/quotes" not in modules

    stale = "    # where a quote is found on its prompt (runs/quotes.py). Reported"
    found = _PATH_RE.findall(stale)
    assert ("runs", "quotes") in found, "the pattern misses a module that moved"
    assert _module_homes()["quotes"] == {"core"}

    # and the noise stays out: none of these is a module
    for noise in ("`runs.checks_sha256` column", "stage 03 (``scenarios.py``)",
                  ".evenwhen/runs/acme_widget/run_x"):
        homes = _module_homes()
        assert not [m for _, m in _PATH_RE.findall(noise) if m in homes], noise


def test_the_gate_catches_a_path_under_a_package_that_is_gone():
    """The absent-package half: no `judging/` is in the tree, so nothing under
    it resolves and the basename is not somewhere else to be redirected to. The
    live-package anchor cannot see this at all — there is no `judging`
    directory for `_PACKAGES` to find."""
    assert "judging" not in _PACKAGES
    stale = "    # the batching is the judging stages' own (`judging/algebra_resolver.py`)."
    assert ("judging", "algebra_resolver") in _PATH_RE.findall(stale)
    assert "algebra_resolver" not in _module_homes()  # nowhere to redirect it to
    # and the same for a prose path under an absent package whose basename
    # says nothing about a module either
    assert ("scenarios", "briefs") in _PATH_RE.findall("scenarios/briefs describe")


def test_a_past_tense_note_about_a_dead_module_is_not_exempt():
    """The absence of an escape hatch, pinned as deliberate.

    A line that marks itself as history still sends a reader to a path that
    resolves to nothing — the marking asserts the author knew, which the map
    does not care about. Re-adding a past-tense exemption fails here."""
    homes = _module_homes()
    marked = "`runs/quotes.py` was absorbed into `package/running.py`"
    moved = [(pkg, mod) for pkg, mod in _PATH_RE.findall(marked)
             if homes.get(mod) and pkg not in homes[mod]]
    assert moved, "the sample line names no moved module — repoint it at one that did move"

    # Both gates consult nothing but the pair and the tree, so a line like
    # `marked` reaches their offender lists. Pinned by reading their own source
    # rather than by re-walking src, which would be a second copy of the sweep.
    for gate in (test_no_src_prose_points_at_a_module_that_moved,
                 test_no_src_prose_names_a_evenwhen_module_that_never_existed):
        body = inspect.getsource(gate)
        assert "search(line)" not in body, (
            f"{gate.__name__} skips a line on a prose predicate — a line marking "
            "itself as history still sends an annotator to a path that resolves to nothing")


# --- second failure mode: a fully-qualified `evenwhen.*` path that never resolves ----

#: `evenwhen.a.b.c...`, the tree's package first — at least one segment after
#: it, since the package's name alone names the whole project and is never
#: wrong.
_EVENWHEN_PATH_RE = re.compile(rf"\b{PACKAGE}\.([a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*)")
#: A schema id (`evenwhen.agent.v1`) is not a module path — excluded so
#: this check never collides with tests/test_schema_inventory.py's pinned id literals.
_SCHEMA_ID_SUFFIX = re.compile(r"\.v\d+$")


def _module_and_package_paths() -> tuple[set[str], set[str]]:
    """Every real dotted path under `evenwhen.`, split into module files
    (`evaluation.evaluate`) and package directories (`core`)."""
    modules: set[str] = set()
    packages: set[str] = set()
    for path in SRC.rglob("*.py"):
        rel = path.relative_to(SRC)
        if path.stem == "__init__":
            packages.add(".".join(rel.parent.parts))
            continue
        modules.add(".".join((*rel.parent.parts, rel.stem)) if rel.parent.parts else rel.stem)
    for path in SRC.rglob("*"):
        if path.is_dir() and path.name != "__pycache__":
            packages.add(".".join(path.relative_to(SRC).parts))
    return modules, packages


def _resolves(dotted: str, modules: set[str], packages: set[str]) -> bool:
    """Walk `dotted`'s segments left to right. A module file ends the walk successfully
    (everything after it is an attribute, not a path segment); a package directory
    continues the walk one segment deeper; anything else is unresolvable."""
    segments = dotted.split(".")
    for cut in range(1, len(segments) + 1):
        candidate = ".".join(segments[:cut])
        if candidate in modules:
            return True
        if candidate in packages:
            continue
        return False
    return True  # every segment resolved as a package directory


def test_no_src_prose_names_a_evenwhen_module_that_never_existed():
    modules, packages = _module_and_package_paths()
    offenders: list[str] = []
    for path in [*sorted(SRC.rglob("*.py")), *template_files()]:
        for number, line in _docstrings_and_comments(path):
            for match in _EVENWHEN_PATH_RE.finditer(line):
                dotted = match.group(1)
                if _SCHEMA_ID_SUFFIX.search(dotted):
                    continue  # a schema id, not a module path
                if _resolves(dotted, modules, packages):
                    continue
                offenders.append(
                    f"{path.relative_to(SRC.parent.parent)}:{number}: "
                    f"{PACKAGE}.{dotted} resolves nowhere — {line.strip()[:70]}")
    assert not offenders, (
        "src prose naming an evenwhen.* module path that does not exist:\n  "
        + "\n  ".join(offenders)
        + "\n\nThe prose is the map. Point it at the real module, or delete the "
          "path — a pointer to a module that is not there resolves to nothing."
    )


def test_the_evenwhen_path_gate_refuses_a_path_that_resolves_nowhere():
    """A path that resolves nowhere is refused, whether its first segment or a
    later one is missing."""
    modules, packages = _module_and_package_paths()
    dead = ("gone", "gone.some_module", "core.no_such_module")
    for dotted in dead:
        assert not _resolves(dotted, modules, packages), dotted
    # A live nested reference with a trailing attribute (not a further module segment)
    # must still resolve — the walk stops at the first module file it reaches.
    assert _resolves("core.quotes.TAG_ESCAPE", modules, packages)
    # A bare package name (no trailing module) is a legitimate reference on its own.
    assert _resolves("package", modules, packages)
    # A schema id must be recognized and excluded, never mistaken for a module path.
    schema_id_line = f"the document is `{PACKAGE}.agent.v1`"
    matches = [m.group(1) for m in _EVENWHEN_PATH_RE.finditer(schema_id_line)]
    assert matches == ["agent.v1"]
    assert _SCHEMA_ID_SUFFIX.search(matches[0])
