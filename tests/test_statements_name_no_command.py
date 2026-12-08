"""No statement a job gives its caller names a command line or an option of one.

A refusal and a status line each carry their statement apart from the advice the command line
adds to it (`core/refusal.py`, `core/observer.py`). A caller other than the command line passes
the statement on alone, so the statement must hold no command and no option: ``evenwhen``
followed by a command's name, or ``--`` followed by a word. This reads every module under
``src/evenwhen`` outside ``cli/``, finds each refusal built, each status line said and each
message worded for one, and checks the text given as the statement: its string literals and the
literal parts of its f-strings, following a name to what the function assigned it.
"""
from __future__ import annotations

import argparse
import ast
import re
from collections.abc import Iterator

from evenwhen.cli.main import build_parser
from evenwhen.core.refusal import Refusal
from tree import SRC

#: An option of a command: two hyphens and a word, as a statement would type it.
OPTION = re.compile(r"(?<![\w-])--[a-z][a-z-]*")


def _commands() -> set[str]:
    """Every command of the command line, by name."""
    parser = build_parser()
    return {name for action in parser._actions if isinstance(action, argparse._SubParsersAction)
            for name in action.choices}


#: A command line: ``evenwhen`` and the name of one of its commands.
COMMAND = re.compile(r"\bevenwhen (" + "|".join(sorted(_commands())) + r")\b")


def _refusal_classes() -> set[str]:
    """The names of :class:`~evenwhen.core.refusal.Refusal` and every class under ``src`` that
    derives from it."""
    found = {Refusal.__name__}
    modules = [path for path in SRC.rglob("*.py") if path.relative_to(SRC).parts[0] != "cli"]
    changed = True
    trees = [ast.parse(path.read_text(encoding="utf-8")) for path in modules]
    while changed:
        changed = False
        for tree in trees:
            for node in ast.walk(tree):
                if (isinstance(node, ast.ClassDef) and node.name not in found
                        and any(_name(base) in found for base in node.bases)):
                    found.add(node.name)
                    changed = True
    return found


def _name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _assigned(function: ast.AST) -> dict[str, list[ast.expr]]:
    """Each name the function assigns, with every value it assigns it."""
    held: dict[str, list[ast.expr]] = {}
    for node in ast.walk(function):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    held.setdefault(target.id, []).append(node.value)
        elif isinstance(node, ast.AugAssign | ast.AnnAssign) and isinstance(node.target, ast.Name) \
                and node.value is not None:
            held.setdefault(node.target.id, []).append(node.value)
    return held


def _literals(node: ast.expr, assigned: dict[str, list[ast.expr]],
              seen: frozenset[str] = frozenset()) -> Iterator[str]:
    """The literal text of ``node``, as it reaches the statement: its string constants, the
    constant parts and the values of its f-strings, both sides of a concatenation and of a
    conditional, and a name followed to what the function assigned it. What a call returns is
    the called code's own text, and isn't read here."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.value
    elif isinstance(node, ast.JoinedStr):
        for part in node.values:
            yield from _literals(part.value if isinstance(part, ast.FormattedValue) else part,
                                 assigned, seen)
    elif isinstance(node, ast.BinOp):
        yield from _literals(node.left, assigned, seen)
        yield from _literals(node.right, assigned, seen)
    elif isinstance(node, ast.IfExp):
        yield from _literals(node.body, assigned, seen)
        yield from _literals(node.orelse, assigned, seen)
    elif isinstance(node, ast.Name) and node.id in assigned and node.id not in seen:
        for value in assigned[node.id]:
            yield from _literals(value, assigned, seen | {node.id})


def _statement(call: ast.Call, kind: str) -> ast.expr | None:
    """The expression a call gives as its statement: the first argument, or the keyword that
    names it."""
    if call.args and not isinstance(call.args[0], ast.Starred):
        return call.args[0]
    named = {"refusal": "statement", "status": "text", "message": "statement"}[kind]
    return next((one.value for one in call.keywords if one.arg == named), None)


def statements(source: str, refusals: set[str]) -> Iterator[tuple[int, str, str]]:
    """Each statement in ``source``, a module's text, that names a command line or an option:
    its line, what kind of call gives it, and what it names."""
    tree = ast.parse(source)
    scopes = [node for node in ast.walk(tree)
              if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda)]
    owner: dict[int, ast.AST] = {}
    for scope in [tree, *scopes]:
        for node in ast.walk(scope):
            owner[id(node)] = scope
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        called = _name(node.func)
        kind = ("refusal" if called in refusals else "message" if called == "Message"
                else "status" if isinstance(node.func, ast.Attribute) and called == "status"
                else None)
        if kind is None:
            continue
        given = _statement(node, kind)
        if given is None:
            continue
        assigned = _assigned(owner[id(node)])
        for text in _literals(given, assigned):
            found = COMMAND.search(text) or OPTION.search(text)
            if found:
                yield node.lineno, kind, found.group(0)


def test_no_statement_names_a_command_or_an_option():
    refusals = _refusal_classes()
    found = [f"{path.relative_to(SRC)}:{line}: a {kind}'s statement names {named!r}"
             for path in sorted(SRC.rglob("*.py")) if path.relative_to(SRC).parts[0] != "cli"
             for line, kind, named in statements(path.read_text(encoding="utf-8"), refusals)]
    assert not found, "\n".join(found)


def test_the_scan_finds_a_command_or_an_option_in_each_kind_of_statement():
    """The scan fires on a statement that names a command or an option, through a name the
    function assigned, and passes the same words given as advice or as the command line's
    wording."""
    offending = '''
def refuse(run, observer):
    held = f"run {run} with --force"
    raise Refusal(f"{run} is taken: {held}")

def say(run, observer):
    observer.status(f"note: `evenwhen judge --run {run}` judges it", quotes=False)

def worded(run):
    return Message(f"pass --answers for {run}")
'''
    named = [(kind, text) for _, kind, text in statements(offending, {"Refusal"})]
    assert named == [("refusal", "--force"), ("status", "evenwhen judge"),
                     ("message", "--answers")]
    clean = '''
def refuse(run, observer):
    raise Refusal(f"{run} is taken", f": pass --force to move {run} aside",
                  cli_statement=f"--out-dir {run} is taken")

def say(run, observer):
    observer.status("note: nothing was judged", quotes=False,
                    advice=f". `evenwhen judge --run {run}` judges it")
'''
    assert list(statements(clean, {"Refusal"})) == []


def test_the_refusal_classes_found_are_those_that_derive_from_refusal():
    found = _refusal_classes()
    assert {"Refusal", "RefusedValue", "OutDirTaken", "JudgingStopped", "NothingToJudge"} <= found
    assert "RegistrationRefused" not in found
