"""No source file is longer than 800 lines and no function longer than 80.

A file that long holds several jobs, and a function that long holds several
steps; both are hard to change safely. The exceptions are the files and
functions over the limit when the check was added, each with its size then, in
``size_exceptions.json`` beside this test. The list only shrinks: an excepted
file or function may not grow past its recorded size, one that has shrunk has
its recorded size lowered, and one now within the limit leaves the list.

A file that is shipped whole, such as the checker copied into an exported
record, is listed under ``shipped_whole`` with the reason, and its length is
not limited. Its functions are.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

from tree import SRC, TESTS

FILE_LIMIT = 800
FUNCTION_LIMIT = 80
EXCEPTIONS = TESTS / "size_exceptions.json"

#: Fewer measured functions than this, and the scan broke: a tripwire well
#: under the real count.
FEWEST_FUNCTIONS = 2000


def _functions(tree: ast.AST, prefix: str = ""):
    """Each function and method in ``tree`` as ``(qualified name, lines)``,
    nested ones included."""
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            name = prefix + node.name
            yield name, node.end_lineno - node.lineno + 1
            yield from _functions(node, name + ".")
        elif isinstance(node, ast.ClassDef):
            yield from _functions(node, prefix + node.name + ".")
        else:
            yield from _functions(node, prefix)


def measure(src: Path) -> tuple[dict[str, int], dict[str, int]]:
    """Every file under ``src`` with its length, and every function with its
    length, keyed ``<file>: <qualified name>``; a name defined twice in one
    file keeps the longer."""
    files: dict[str, int] = {}
    functions: dict[str, int] = {}
    for path in sorted(src.rglob("*.py")):
        rel = path.relative_to(src).as_posix()
        text = path.read_text(encoding="utf-8")
        files[rel] = len(text.splitlines())
        for name, lines in _functions(ast.parse(text)):
            key = f"{rel}: {name}"
            functions[key] = max(lines, functions.get(key, 0))
    return files, functions


def problems(src: Path, exceptions: dict) -> list[str]:
    """What is wrong with the sizes under ``src`` against ``exceptions``, one
    line each."""
    files, functions = measure(src)
    found: list[str] = []
    whole = exceptions.get("shipped_whole", {})
    for rel in sorted(whole):
        if rel not in files:
            found.append(f"{rel} is listed under shipped_whole and no longer exists: "
                         "remove it from the list")
    checked = {rel: lines for rel, lines in files.items() if rel not in whole}
    for kind, sizes, limit, listed in (
            ("file", checked, FILE_LIMIT, exceptions.get("files", {})),
            ("function", functions, FUNCTION_LIMIT, exceptions.get("functions", {}))):
        unit = "a file" if kind == "file" else "a function"
        for name, lines in sorted(sizes.items()):
            recorded = listed.get(name)
            if recorded is None and lines > limit:
                found.append(f"{kind} {name} is {lines} lines, over the limit of {limit} for "
                             f"{unit}: split it by job")
            elif recorded is not None and lines > recorded:
                found.append(f"{kind} {name} is {lines} lines, over its recorded {recorded} and "
                             f"the limit of {limit}: it may not grow; split it by job")
        for name, recorded in sorted(listed.items()):
            lines = sizes.get(name)
            if lines is None or lines <= limit:
                now = "no longer exists" if lines is None else f"is {lines} lines"
                found.append(f"{kind} {name} {now}, within the limit of {limit}: remove it "
                             f"from {EXCEPTIONS.name}")
            elif lines < recorded:
                found.append(f"{kind} {name} is {lines} lines, under its recorded {recorded}: "
                             f"lower its size in {EXCEPTIONS.name} to {lines}")
    return found


def test_no_file_or_function_is_over_its_limit():
    found = problems(SRC, json.loads(EXCEPTIONS.read_text(encoding="utf-8")))
    assert not found, "\n".join(found)


def test_the_scan_measures_the_source():
    files, functions = measure(SRC)
    assert len(functions) > FEWEST_FUNCTIONS, "function count implausibly low"
    assert "cli/main.py" in files


def test_the_check_fires_on_a_long_file_a_long_function_and_a_stale_entry(tmp_path):
    """The check's proof of fire: a file and a function over the limit, an
    excepted function that grew, and an exception that has shrunk or gone."""
    long_function = "def long():\n" + "    x = 1\n" * FUNCTION_LIMIT
    (tmp_path / "big.py").write_text("x = 1\n" * FILE_LIMIT + long_function, encoding="utf-8")
    (tmp_path / "grew.py").write_text("def long():\n" + "    x = 1\n" * (FUNCTION_LIMIT + 10),
                                      encoding="utf-8")
    (tmp_path / "short.py").write_text("def short():\n    pass\n", encoding="utf-8")
    found = problems(tmp_path, {"files": {"gone.py": 900},
                                "functions": {"grew.py: long": FUNCTION_LIMIT + 5,
                                              "short.py: short": 90}})
    text = "\n".join(found)
    assert f"file big.py is {FILE_LIMIT + FUNCTION_LIMIT + 1} lines" in text
    assert f"function big.py: long is {FUNCTION_LIMIT + 1} lines" in text
    assert "function grew.py: long" in text and "may not grow" in text
    assert "file gone.py no longer exists" in text
    assert "function short.py: short is 2 lines, within the limit" in text
    assert "split it by job" in text


def test_a_shrunk_exception_must_be_lowered_and_a_whole_file_is_not_limited(tmp_path):
    (tmp_path / "whole.py").write_text("x = 1\n" * (FILE_LIMIT + 50), encoding="utf-8")
    (tmp_path / "shrunk.py").write_text("x = 1\n" * (FILE_LIMIT + 10), encoding="utf-8")
    found = problems(tmp_path, {"shipped_whole": {"whole.py": "runs alone"},
                                "files": {"shrunk.py": FILE_LIMIT + 20}})
    assert found == [f"file shrunk.py is {FILE_LIMIT + 10} lines, under its recorded "
                     f"{FILE_LIMIT + 20}: lower its size in {EXCEPTIONS.name} to "
                     f"{FILE_LIMIT + 10}"]
