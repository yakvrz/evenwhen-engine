"""No function under ``src/evenwhen/`` takes more than 10 parameters.

A long parameter list is settings passed one by one through layer after layer:
every layer names them all again, and adding one means editing each. Settings
that travel together are one value. The parameters counted are every one a
caller can pass, ``*args`` and ``**kwargs`` among them, and not a method's
``self`` or ``cls``. The exceptions are listed with their counts under
``parameters`` in ``size_exceptions.json`` beside this test, as the files and
functions over their length are, and the list only shrinks: an excepted
function may not take more than its recorded count, one that takes fewer has
its count lowered, and one now within the limit leaves the list.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

from evenwhen.core.report_format import counted
from tree import SRC, TESTS

PARAMETER_LIMIT = 10
EXCEPTIONS = TESTS / "size_exceptions.json"

#: Fewer measured functions than this, and the scan broke: a tripwire well
#: under the real count.
FEWEST_FUNCTIONS = 2000


def _parameters(function: ast.FunctionDef | ast.AsyncFunctionDef, method: bool) -> int:
    """How many parameters a caller can pass ``function``; a method's first, its
    ``self`` or ``cls``, not counted, unless it is a static method."""
    held = function.args
    count = (len(held.posonlyargs) + len(held.args) + len(held.kwonlyargs)
             + (held.vararg is not None) + (held.kwarg is not None))
    static = any(isinstance(one, ast.Name) and one.id == "staticmethod"
                 for one in function.decorator_list)
    return count - 1 if method and not static and (held.posonlyargs or held.args) else count


def _functions(tree: ast.AST, prefix: str = "", in_class: bool = False):
    """Each function and method in ``tree`` as ``(qualified name, parameters)``,
    nested ones included."""
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            name = prefix + node.name
            yield name, _parameters(node, in_class)
            yield from _functions(node, name + ".")
        elif isinstance(node, ast.ClassDef):
            yield from _functions(node, prefix + node.name + ".", in_class=True)
        else:
            yield from _functions(node, prefix, in_class)


def measure(src: Path) -> dict[str, int]:
    """Every function under ``src`` with how many parameters it takes, keyed
    ``<file>: <qualified name>``; a name defined twice in one file keeps the
    larger count."""
    counts: dict[str, int] = {}
    for path in sorted(src.rglob("*.py")):
        rel = path.relative_to(src).as_posix()
        for name, count in _functions(ast.parse(path.read_text(encoding="utf-8"))):
            key = f"{rel}: {name}"
            counts[key] = max(count, counts.get(key, 0))
    return counts


def problems(src: Path, listed: dict[str, int]) -> list[str]:
    """What is wrong with the parameter counts under ``src`` against the exceptions
    ``listed``, one line each."""
    counts = measure(src)
    found: list[str] = []
    for name, count in sorted(counts.items()):
        recorded = listed.get(name)
        if recorded is None and count > PARAMETER_LIMIT:
            found.append(f"function {name} takes {counted(count, 'parameter')}, over the limit "
                         f"of {PARAMETER_LIMIT}: pass the ones that travel together as one value")
        elif recorded is not None and count > recorded:
            found.append(f"function {name} takes {counted(count, 'parameter')}, over its "
                         f"recorded {recorded} and the limit of {PARAMETER_LIMIT}: it may not "
                         "grow; pass the ones that travel together as one value")
    for name, recorded in sorted(listed.items()):
        count = counts.get(name)
        if count is None or count <= PARAMETER_LIMIT:
            now = "no longer exists" if count is None else f"takes {counted(count, 'parameter')}"
            found.append(f"function {name} {now}, within the limit of {PARAMETER_LIMIT}: "
                         f"remove it from {EXCEPTIONS.name}")
        elif count < recorded:
            found.append(f"function {name} takes {counted(count, 'parameter')}, under its "
                         f"recorded {recorded}: lower its count in {EXCEPTIONS.name} to {count}")
    return found


def test_no_function_takes_more_than_its_limit_of_parameters():
    listed = json.loads(EXCEPTIONS.read_text(encoding="utf-8")).get("parameters", {})
    found = problems(SRC, listed)
    assert not found, "\n".join(found)


def test_the_scan_counts_the_source():
    counts = measure(SRC)
    assert len(counts) > FEWEST_FUNCTIONS, "function count implausibly low"
    assert "cli/main.py: main" in counts


def test_the_check_fires_on_a_long_list_a_grown_exception_and_a_stale_one(tmp_path):
    """The check's proof of fire: a function over the limit, an excepted one that
    grew, one that shrank and one now within the limit or gone; a method's
    ``self`` and a static method's first parameter counted as they should be."""
    names = ", ".join(f"p{n}" for n in range(PARAMETER_LIMIT + 1))
    (tmp_path / "long.py").write_text(f"def long({names}):\n    pass\n", encoding="utf-8")
    (tmp_path / "methods.py").write_text(
        "class Held:\n"
        f"    def method(self, {', '.join(f'p{n}' for n in range(PARAMETER_LIMIT))}):\n"
        "        pass\n\n"
        "    @staticmethod\n"
        f"    def static({names}):\n"
        "        pass\n", encoding="utf-8")
    (tmp_path / "starred.py").write_text(
        f"def starred({', '.join(f'p{n}' for n in range(PARAMETER_LIMIT - 1))}, *args, "
        "**kwargs):\n    pass\n", encoding="utf-8")
    (tmp_path / "short.py").write_text("def short(a):\n    pass\n", encoding="utf-8")
    found = problems(tmp_path, {"starred.py: starred": PARAMETER_LIMIT + 1,
                                "long.py: long": PARAMETER_LIMIT + 3,
                                "short.py: short": PARAMETER_LIMIT + 1,
                                "gone.py: gone": PARAMETER_LIMIT + 1})
    text = "\n".join(found)
    assert f"function methods.py: Held.static takes {PARAMETER_LIMIT + 1} parameters" in text
    assert "Held.method" not in text and "starred.py" not in text
    assert (f"function long.py: long takes {PARAMETER_LIMIT + 1} parameters, under its recorded "
            f"{PARAMETER_LIMIT + 3}: lower its count") in text
    assert "function short.py: short takes 1 parameter, within the limit" in text
    assert "function gone.py: gone no longer exists" in text
    grown = problems(tmp_path, {"long.py: long": PARAMETER_LIMIT + 1,
                                "methods.py: Held.static": PARAMETER_LIMIT})
    assert any("Held.static takes" in one and "may not grow" in one for one in grown)
    assert not any("long.py" in one for one in grown)
