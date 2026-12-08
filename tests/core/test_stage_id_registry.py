"""The ids a call log is keyed by have one spelling each, imported from
``core/contracts.py``.

The hazard this guards: the same id re-typed as a free literal where a call
log is written or read. A rename that reaches only some of them silently
zeroes whatever keys on the old string — a completeness check reading
"missing calls" on a healthy run.

The ids are plain words (``judge``, ``agent``, ``simulated_user``), and the
same words are ordinary dict keys and labels elsewhere, so the check looks
only where an id is a key: the value of a ``stage=`` argument, the model
argument of ``call_log(...)``, and a comparison against a name ``stage``. An
AST walk over src/evenwhen fails on any string constant there equal to a
registered id outside ``contracts.py``.
"""
from __future__ import annotations

import ast

from evenwhen.core import contracts
from tree import SRC

REGISTRY_MODULE = "contracts.py"

REGISTERED_IDS = {contracts.JUDGE_STAGE, contracts.AGENT_STAGE, contracts.COUNTERPART_STAGE}


def _is_id(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value in REGISTERED_IDS


def _called(node: ast.Call) -> str:
    func = node.func
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")


def _keyed(tree: ast.AST) -> list[ast.Constant]:
    """Every string constant standing where a call log's id is a key."""
    out: list[ast.AST] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            out += [kw.value for kw in node.keywords if kw.arg == "stage"]
            if _called(node) == "call_log":
                out += node.args[1:2]
        elif isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            if any(isinstance(side, ast.Name) and side.id == "stage" for side in sides):
                out += sides
    return [one for one in out if _is_id(one)]


def _breaches() -> list[str]:
    out: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        if path.name == REGISTRY_MODULE:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        out += [f"{path.relative_to(SRC)}:{node.lineno}: bare {node.value!r}"
                for node in _keyed(tree)]
    return out


def test_stage_ids_are_imported_from_the_registry():
    breaches = _breaches()
    assert not breaches, (
        "a call log's ids must be imported from core/contracts.py, never re-typed "
        "(a partial rename silently zeroes whatever keys on the old string):\n  "
        + "\n  ".join(breaches)
    )


def test_the_check_sees_a_retyped_id_where_it_is_a_key():
    tree = ast.parse('call_record(stage="judge")\ncall_log(run, "agent")\n'
                     'stage == "simulated_user"\nrow = {"judge": 1}\n')
    assert sorted(node.value for node in _keyed(tree)) == ["agent", "judge", "simulated_user"]
