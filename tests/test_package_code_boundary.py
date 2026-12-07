"""Gate: only the modules that implement a package's side of the host interface
(`package/host.py`) run or inspect a package's Python, and only the modules of Evenwhen's side in
:data:`EVENWHENS_CODE` run or inspect the standards' code, Evenwhen's own, with the same words.

Every other module holds a loaded package as data and a handle on its host. The scan reads each
module's syntax tree, outside :data:`PACKAGE_SIDE`, for what reaches a package's code directly:

- a code object or what holds one: an attribute ``function``, ``__code__``, ``__globals__``,
  ``__closure__``, ``__wrapped__``, ``cell_contents``, ``f_code``, ``f_globals`` or any ``co_*``;
- a function's source or a module's namespace: ``inspect.getsource``, ``getsourcefile``,
  ``getsourcelines``, ``getfile``, ``getmodule``, ``getclosurevars``, ``signature``, ``vars``,
  ``exec``, ``eval``, ``compile``, ``__import__`` and ``importlib.import_module``;
- a tool's ``succeeded_when``, by that key;
- an import of a package-side module, or of a name in one that runs or reads a package's code.

What it can't see: a call through a callable a module was handed, since nothing in the syntax says
where a callable came from. That is held by the loaded package being plain data, every field of
it, which `tests/package/test_where_a_packages_code_runs.py` checks on a loaded package, and by
:attr:`~evenwhen.package.loaded.Package.reply` and
:attr:`~evenwhen.package.loaded.Package.environment` being served by the host. A module that
reaches a package's code through ``getattr`` with a name it builds at run time isn't seen either.
"""
from __future__ import annotations

import ast
from pathlib import Path

from tree import PACKAGE, SRC

#: The modules that run or inspect a package's Python, by their path under the source, each with
#: why. A directory's entry covers every module under it.
PACKAGE_SIDE: dict[str, str] = {
    "authoring/": "the words a package's code is written in, which its code calls back into",
    "package/loader.py": "imports and checks a package",
    "package/modules.py": "imports a package's modules",
    "package/layout.py": "reads what a package's modules declare",
    "package/agent_checks.py": "checks agent.py's declarations as imported",
    "package/registration_checks.py": "checks what a package declares beside a registration",
    "package/requirements_checks.py": "checks the requirements as imported",
    "package/scenario_checks.py": "checks the scenarios as imported",
    "package/metric_checks.py": "checks metrics.py as imported",
    "package/scenario_source.py": "reads the scenarios' source",
    "package/dry_run.py": "runs the rules on synthetic conversations as the package loads",
    "package/running.py": "runs a rule or a metric on a conversation",
    "package/recorded.py": ("builds the conversation a rule's code reads, handing each call its "
                            "tool's succeeded_when; a loaded package's tools hold none, so where "
                            "it builds one for a loaded package it hands none"),
    "package/synthetic.py": "reads what each tool's succeeded_when names",
    "package/in_process.py": "the host that runs a package's code in this process",
    "package/child.py": "the child process a package's code runs in",
}

#: The modules of Evenwhen's side that run or inspect Evenwhen's own code, the standards' rules
#: and the words a package is written in, by their path under the source, each with why. None of
#: them runs a package's code: a package names the rules it takes, and their code runs here.
EVENWHENS_CODE: dict[str, str] = {
    "standards/": "the standards' rules and how each is bound to its values, written out and "
                  "fingerprinted",
    "evaluation/taken_rules.py": "runs the rules a package takes by name on a conversation",
    "evaluation/library_in_process.py": "lists the standards, writes a rule out and dry-runs the "
                                        "rules a package takes by name",
    "cli/api_reference.py": "documents the authoring API, Evenwhen's own functions",
}

#: Other uses of what the scan looks for that reach no package's code, by module and use.
NOT_A_PACKAGES_CODE: dict[tuple[str, str], str] = {
    ("cli/main.py", "vars"): "the command line's parsed arguments",
    ("cli/main.py", "importlib.import_module"): "the module of the command that runs",
    ("jobs/validate.py", "importlib.import_module"): "the rows that reach the agent and its "
                                                    "systems, loaded only for them",
}

_ATTRIBUTES = frozenset({"function", "__code__", "__globals__", "__closure__", "__wrapped__",
                         "cell_contents", "f_code", "f_globals"})
_INSPECT = frozenset({"getsource", "getsourcefile", "getsourcelines", "getfile", "getmodule",
                      "getclosurevars", "signature"})
_BUILTINS = frozenset({"vars", "exec", "eval", "compile", "__import__"})

#: The names in package-side modules that run or read a package's code.
_RUNS_CODE: dict[str, frozenset[str]] = {
    "running": frozenset({"RequirementRun", "run_of", "metric_value", "can_reach_the_judge"}),
    "loader": frozenset({"authored", "requirement_data", "scenario_data"}),
    "in_process": frozenset({"InProcess", "Code", "Environment", "hosted"}),
    "scenario_source": frozenset({"played_from", "checked"}),
    "synthetic": frozenset({"named_by"}),
    "modules": frozenset({"import_modules", "imported_when_called"}),
    "dry_run": frozenset({"dry_run"}),
    "scenario": frozenset({"briefed"}),
    "words": frozenset({"loading"}),
}


def _package_side(relative: str) -> bool:
    return any(relative == one or (one.endswith("/") and relative.startswith(one))
               for one in PACKAGE_SIDE)


def _runs_code(relative: str) -> bool:
    """Whether the module at ``relative`` may run or inspect code: a package's, or Evenwhen's
    own."""
    return _package_side(relative) or any(
        relative == one or (one.endswith("/") and relative.startswith(one))
        for one in EVENWHENS_CODE)


def _side_module(name: str) -> bool:
    """Whether the module named ``name`` is package-side, by its import name."""
    parts = name.split(".")
    if parts[0] != PACKAGE:
        return False
    relative = "/".join(parts[1:])
    return _package_side(f"{relative}.py") or _package_side(f"{relative}/")


def reaches(relative: str, source: str) -> list[str]:
    """Each place the module at ``relative`` under the source, of text ``source``, reaches a
    package's code directly, as ``line: what``."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        what = _reached(node)
        if what is not None and (relative, what.split("(")[0]) not in NOT_A_PACKAGES_CODE:
            found.append(f"{node.lineno}: {what}")
    return found


def _reached(node: ast.AST) -> str | None:
    if isinstance(node, ast.Attribute) and (node.attr in _ATTRIBUTES
                                            or node.attr.startswith("co_")):
        return f".{node.attr}"
    if isinstance(node, ast.Call):
        called = node.func
        if isinstance(called, ast.Name) and called.id in _BUILTINS:
            return called.id
        if (isinstance(called, ast.Attribute) and isinstance(called.value, ast.Name)
                and ((called.value.id == "inspect" and called.attr in _INSPECT)
                     or (called.value.id == "importlib" and called.attr == "import_module"))):
            return f"{called.value.id}.{called.attr}"
        if (isinstance(called, ast.Attribute) and called.attr == "get" and node.args
                and isinstance(node.args[0], ast.Constant)
                and node.args[0].value == "succeeded_when"):
            return '.get("succeeded_when")'
    if (isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant)
            and node.slice.value == "succeeded_when"):
        return '["succeeded_when"]'
    if isinstance(node, ast.Import):
        side = [one.name for one in node.names if _side_module(one.name)]
        return f"import {side[0]}" if side else None
    if isinstance(node, ast.ImportFrom) and node.module:
        return _imported(node.module, [one.name for one in node.names])
    return None


def _imported(module: str, names: list[str]) -> str | None:
    if not _side_module(module):
        return next((f"from {module} import {name}" for name in names
                     if _side_module(f"{module}.{name}")), None)
    runs = _RUNS_CODE.get(module.rsplit(".", 1)[-1], frozenset())
    return next((f"from {module} import {name}" for name in names if name in runs), None)


def _modules() -> list[tuple[str, str]]:
    return [(path.relative_to(SRC).as_posix(), path.read_text(encoding="utf-8"))
            for path in sorted(SRC.rglob("*.py"))]


def test_only_the_package_side_reaches_a_packages_code():
    found = {relative: places for relative, source in _modules()
             if not _runs_code(relative) and (places := reaches(relative, source))}
    assert not found, ("these modules reach a package's code, which only the modules that "
                       f"implement its host's side may: {found}")


def test_every_entry_names_a_module_that_is_there_and_every_exception_is_used():
    held = {relative for relative, _ in _modules()}
    assert all(one in held or any(path.startswith(one) for path in held)
               for one in (*PACKAGE_SIDE, *EVENWHENS_CODE))
    for (relative, use), _why in NOT_A_PACKAGES_CODE.items():
        assert f"{use}(" in Path(SRC / relative).read_text(encoding="utf-8"), (relative, use)


def test_the_scan_finds_each_way_of_reaching_a_packages_code():
    offender = '''
from evenwhen.package.running import run_of
from evenwhen.package import in_process
import evenwhen.package.dry_run
import inspect


def reached(requirement, tool, scenario):
    requirement.function()
    code = scenario.function.__code__
    first = code.co_firstlineno
    source = inspect.getsource(scenario.function)
    held = vars(requirement)
    judged = tool.get("succeeded_when") or tool["succeeded_when"]
'''
    found = reaches("evaluation/offender.py", offender)
    assert sorted(one.split(": ", 1)[1] for one in found) == sorted([
        "from evenwhen.package.running import run_of",
        "from evenwhen.package import in_process",
        "import evenwhen.package.dry_run",
        ".function", ".__code__", ".function", ".co_firstlineno", "inspect.getsource",
        ".function", "vars", '.get("succeeded_when")', '["succeeded_when"]'])
    assert reaches("evaluation/clean.py", "from evenwhen.package.running import Fault, Run\n") == []
