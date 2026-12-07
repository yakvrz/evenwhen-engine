"""No two functions in src/evenwhen have the same implementation.

Two copies of one thing is not a style complaint — it is two answers to one
question, and the answers drift: two copies of "this key must be a non-empty
string" come to disagree about whitespace, and two modules declaring one
document's shape let a field added to either silently not exist in the other.

The comparison is structural, not textual: each body is reduced to its node kinds,
operators, literal values, and non-local names, with local and parameter names
erased. Two functions that differ only in what they call their locals collide.

Known blind spot, stated rather than assumed. Structural equality misses twins
that differ cosmetically: a schema walk ending `return x if isinstance(x, list)
else []` and its twin ending `if not isinstance(x, list): return []` then
`return x` are semantically identical, structurally distinct, and invisible
here; so is a copy that grew an empty-sequence guard.

Fuzzy matching is not adopted: same-name pairs at >= 0.75 body similarity are
almost all this repo's deliberate uniform per-module interface (`render_text`,
`*_from_args`, `to_dict`, `sort_key`, `_rank`) plus `__init__`. A gate whose
output is mostly legitimate needs an allowlist as long as its findings, and then
it is a list someone maintains instead of a rule someone obeys. The honest cost
of this blind spot is an occasional manual sweep, not a noisy gate.

Two floors, because they answer different questions. At >= 18 nodes a collision is
a real shared implementation. At >= 10 it also catches the small shared accessors
(`_mtime`, the mapping validator) that are individually trivial and collectively
the same drift risk. The lower floor is the one that will fire first.
"""
from __future__ import annotations

import ast
import collections
import hashlib
import re

from tree import SRC

#: Floors on the functions fingerprinted, at the large and the small size, so
#: a broken scan cannot pass by finding nothing: tripwires just under the real
#: counts.
FLOORS = {18: 330, 10: 390}



class _Shape(ast.NodeVisitor):
    def __init__(self, local_names: set[str]):
        self._local = local_names
        self.parts: list[str] = []
        self.count = 0

    def generic_visit(self, node):
        self.count += 1
        self.parts.append(type(node).__name__)
        super().generic_visit(node)

    def visit_Name(self, node):
        self.count += 1
        self.parts.append("L" if node.id in self._local else f"N:{node.id}")

    def visit_Attribute(self, node):
        self.count += 1
        self.parts.append(f"A:{node.attr}")
        self.visit(node.value)

    def visit_Constant(self, node):
        self.count += 1
        self.parts.append(f"C:{type(node.value).__name__}:{node.value!r}")

    def visit_arg(self, node):
        self.count += 1
        self.parts.append("ARG")


def _locals_of(fn: ast.AST) -> set[str]:
    names = {a.arg for a in ast.walk(fn) if isinstance(a, ast.arg)}
    for node in ast.walk(fn):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        target = getattr(node, "target", None) if isinstance(
            node, (ast.For, ast.comprehension)) else None
        for sub in ast.walk(target) if target is not None else ():
            if isinstance(sub, ast.Name):
                names.add(sub.id)
    return names


VERSIONED = re.compile(r"standards/(\w+)_\d+\.py:\d+ (\w+)$")


def _body_without_docstring(fn):
    body = list(fn.body)
    if (body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)):
        body = body[1:]
    return body


def _fingerprint(node) -> tuple[int, str | None]:
    """One function's (node count, structural key); key is None for an empty body."""
    body = _body_without_docstring(node)
    if not body:
        return 0, None
    shape = _Shape(_locals_of(node))
    for statement in body:
        shape.visit(statement)
    return shape.count, hashlib.sha256("|".join(shape.parts).encode()).hexdigest()[:16]


def _one_rule_across_versions(group: list[str]) -> bool:
    """Whether ``group`` is one function kept by versions of one standard: a published version
    never changes, so its copy cannot drift from a later one's."""
    found = {match.groups() if (match := VERSIONED.search(member)) else member for member in group}
    return len(found) == 1


def _groups(min_nodes: int) -> tuple[int, list[list[str]]]:
    buckets: dict[str, list[str]] = collections.defaultdict(list)
    counted = 0
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        module = f"{SRC.name}/{path.relative_to(SRC)}"
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            count, key = _fingerprint(node)
            if key is None or count < min_nodes:
                continue
            counted += 1
            buckets[key].append(f"{module}:{node.lineno} {node.name}")
    return counted, [v for v in buckets.values() if len(v) > 1 and not _one_rule_across_versions(v)]


def _assert_no_duplicates(min_nodes: int, floor: int):
    counted, groups = _groups(min_nodes)
    assert counted >= floor, (
        f"only {counted} functions fingerprinted at >= {min_nodes} nodes — the scan broke")
    assert not groups, (
        f"functions sharing one implementation (>= {min_nodes} nodes) — give them ONE "
        f"home, or they will drift apart:\n"
        + "\n".join(f"  x{len(g)}\n" + "\n".join(f"      {m}" for m in g) for g in groups))


def test_no_shared_implementations():
    _assert_no_duplicates(18, floor=FLOORS[18])


def test_no_shared_small_accessors():
    _assert_no_duplicates(10, floor=FLOORS[10])


def test_the_gate_would_catch_a_duplicate_pair():
    """Proof of fire (conftest's rule for every scan in this tier): a known
    duplicate pair — same body, different local and parameter names — must
    collide, and a near-miss differing in one literal must not. The floors
    above guard only the denominator; without this, a `_Shape` change that
    made every bucket size 1 would pass both tests forever."""
    twin_a, twin_b, near_miss = ast.parse(
        "def read_doc(path, default):\n"
        "    raw = path.read_text(encoding='utf-8')\n"
        "    doc = json.loads(raw)\n"
        "    if not isinstance(doc, dict):\n"
        "        return default\n"
        "    return doc\n"
        "def load_json(source, fallback):\n"
        "    text = source.read_text(encoding='utf-8')\n"
        "    parsed = json.loads(text)\n"
        "    if not isinstance(parsed, dict):\n"
        "        return fallback\n"
        "    return parsed\n"
        "def read_doc_v2(path, default):\n"
        "    raw = path.read_text(encoding='ascii')\n"
        "    doc = json.loads(raw)\n"
        "    if not isinstance(doc, dict):\n"
        "        return default\n"
        "    return doc\n"
    ).body
    count_a, key_a = _fingerprint(twin_a)
    count_b, key_b = _fingerprint(twin_b)
    _count_m, key_m = _fingerprint(near_miss)
    assert count_a == count_b >= 10, "the planted pair must clear the small-accessor floor"
    assert key_a == key_b, "renamed locals/params must still collide — the gate went blind"
    assert key_m != key_a, "a body differing in one literal must NOT collide"
