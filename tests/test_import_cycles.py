"""No module-level import cycle among the modules of the tree's package.

Why this is a test and not a shell one-liner. An ad-hoc detector that resolves
only ``from evenwhen.pkg.module import NAME`` — never ``from evenwhen.pkg
import module``, the other half of the grammar and the spelling this tree uses
constantly — reports "zero cycles of one spelling" as "zero cycles". A
measurement nobody can re-run is a claim.

Both spellings, and `import x.y.z` too. The resolver below is the whole point of
the file: it maps every import form this codebase actually writes onto the
package.module it reaches, and it verifies it resolved something (a resolver that
silently stops matching makes this gate a decorative pass).

Deferred imports count. A function-local import is still a dependency; deferring
it only moves when the cycle is realised. A cycle broken by a deferral is a cycle
somebody is working around, so it belongs in ``ACCEPTED`` below with its
reason, not hidden by the scan. That is what the declared set is for: not
"these are fine" but "somebody looked at these and said why".
"""
from __future__ import annotations

import ast
import collections

from tree import PACKAGE, SRC

#: cycle (as a frozenset of the two-or-more modules) -> why it is tolerated.
#: Empty: no module in `src` takes part in an import cycle. A cycle that has a
#: reason belongs here with it, and an entry that does not cycle fails, so the
#: list cannot rot into a wishlist.
ACCEPTED: dict[frozenset, str] = {}

#: An edge of each spelling the package's modules write, ``(importer,
#: imported)``: the resolver has to see each one, or a count it makes over
#: that spelling is blind.
WITNESSES: dict[str, tuple[str, str]] = {
    "from evenwhen.pkg import mod": ("cli.init", "package.skeleton"),
    "from evenwhen.pkg.mod import NAME": ("package.wiring", "package.loader"),
}

#: Fewer edges than this, and the resolver broke: a tripwire just under the
#: real count.
FEWEST_EDGES = 80


def _modules() -> set[str]:
    return {f"{p.parent.name}.{p.stem}" for p in SRC.rglob("*.py")}


def _targets(node: ast.AST) -> list[str]:
    """The package.modules one import node reaches, in every spelling — the
    whole resolver, in one place, so the check below reads it rather than a
    second copy of it."""
    targets: list[str] = []
    module = (node.module or "") if isinstance(node, ast.ImportFrom) else ""
    if isinstance(node, ast.ImportFrom) and (module == PACKAGE
                                             or module.startswith(PACKAGE + ".")):
        parts = node.module.split(".")
        if len(parts) >= 3:                       # from evenwhen.pkg.mod import X
            targets.append(f"{parts[1]}.{parts[2]}")
        elif len(parts) == 2:
            # `from evenwhen.pkg import NAME` — `NAME` is a module or a symbol
            # the package __init__ defines. A symbol resolved as a module alone
            # (`episodes.MAX_ATTEMPTS`) matches no module and would be
            # silently dropped, leaving a cycle through a package __init__
            # undetectable; so both targets are kept.
            for a in node.names:
                targets.append(f"{parts[1]}.{a.name}")
                targets.append(f"{parts[1]}.__init__")
        elif len(parts) == 1:                     # from evenwhen import pkg
            targets += [f"{a.name}.__init__" for a in node.names]
    elif isinstance(node, ast.Import):            # import evenwhen.pkg[.mod]
        for alias in node.names:
            parts = alias.name.split(".")
            if len(parts) >= 3 and parts[0] == PACKAGE:
                targets.append(f"{parts[1]}.{parts[2]}")
            elif len(parts) == 2 and parts[0] == PACKAGE:
                targets.append(f"{parts[1]}.__init__")
    return targets


def _edges() -> dict[str, set[str]]:
    """package.module -> the package.modules it imports, in every spelling."""
    modules = _modules()
    edges: dict[str, set[str]] = collections.defaultdict(set)
    for path in SRC.rglob("*.py"):
        source = f"{path.parent.name}.{path.stem}"
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            for target in _targets(node):
                if target != source and target in modules:
                    edges[source].add(target)
    return edges


def _cycles(edges: dict[str, set[str]]) -> list[list[str]]:
    colour: dict[str, int] = {}
    found: list[list[str]] = []

    def walk(node: str, stack: list[str]) -> None:
        colour[node] = 1
        stack.append(node)
        for nxt in sorted(edges.get(node, ())):
            if colour.get(nxt) == 1:
                found.append(stack[stack.index(nxt):] + [nxt])
            elif colour.get(nxt) is None:
                walk(nxt, stack)
        stack.pop()
        colour[node] = 2

    for module in sorted(edges):
        if colour.get(module) is None:
            walk(module, [])
    return found


def _resolves(source: str) -> set[str]:
    """What the resolver makes of one written import line — how a spelling no
    module in src writes is still checked."""
    return {target for node in ast.walk(ast.parse(source)) for target in _targets(node)}


def test_the_resolver_sees_every_import_spelling():
    """The load-bearing self-check. A resolver that silently matches one
    spelling makes every count wrong — so assert each form resolves at all
    before trusting any count derived from it."""
    edges = _edges()
    assert edges, "no edges at all — the resolver broke"
    for spelling, (importer, imported) in WITNESSES.items():
        assert imported in edges.get(importer, set()), (
            f"the `{spelling}` form is not being resolved — a blind spot that would "
            "make 'zero cycles' false")
    # `from evenwhen.pkg import SYMBOL`, a symbol a package __init__ defines,
    # and `from evenwhen import pkg`: each would leave every edge into a
    # package's __init__ out of the graph. Checked over a written snippet, so
    # the day a module writes one the edge is seen.
    assert _resolves(f"from {PACKAGE}.episodes import MAX_ATTEMPTS") == {
        "episodes.MAX_ATTEMPTS", "episodes.__init__"}
    assert _resolves(f"from {PACKAGE} import episodes") == {"episodes.__init__"}
    assert sum(len(v) for v in edges.values()) > FEWEST_EDGES, "edge count implausibly low"


def test_no_undeclared_import_cycle():
    cycles = _cycles(_edges())
    undeclared = [c for c in cycles if frozenset(c) not in ACCEPTED]
    assert not undeclared, (
        "import cycle(s) nobody has accounted for:\n  "
        + "\n  ".join(" -> ".join(c) for c in undeclared)
        + "\n\nBreak it (usually a NAME filed in a module that does work), or add "
          "it to ACCEPTED with the reason it is a real mutual dependency."
    )


def test_every_accepted_cycle_still_cycles():
    """An allowlist that outlives its entries rots into a wishlist. A declared
    cycle that does not exist means someone fixed it and left the excuse."""
    live = {frozenset(c) for c in _cycles(_edges())}
    stale = [sorted(k) for k in ACCEPTED if k not in live]
    assert not stale, f"ACCEPTED names cycle(s) that do not exist — delete them: {stale}"
