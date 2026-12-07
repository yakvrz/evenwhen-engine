"""The engine outside the command line can be called as a library.

Every module of `src/evenwhen/` outside `cli/` is scanned for what only a command line may do:
read its arguments with `argparse`, print, stop the process with `SystemExit`, read standard
input, use standard output or error directly, read the current directory, import from `cli/`,
or read the environment. A module that reads the environment, stops the process or uses a
standard stream is listed below with what it reads, why it stops or what it uses the stream
for; an unlisted one fails, and so does a listed module that no longer does it.
"""
from __future__ import annotations

import ast
from pathlib import Path

from tree import PACKAGE, SRC

#: Each module outside `cli/` that reads the environment, by its path under the package, and
#: what it reads there.
READS_THE_ENVIRONMENT: dict[str, str] = {
    "jobs/direct_clients.py": "each model's key, by the variable its model names: the clients "
                              "the command line calls the providers with",
    "package/child_process.py": "its default launcher starts the child process a package's code "
                                "runs in with this process's environment, this engine put first "
                                "on its import path",
}

#: Each module outside `cli/` that stops the process, by its path under the package, and why.
STOPS_THE_PROCESS: dict[str, str] = {}

#: Each module outside `cli/` that uses a standard stream, by its path under the package, and
#: what for.
USES_A_STANDARD_STREAM: dict[str, str] = {
    "package/child.py": "the entry point of the child process a package's code runs in, which "
                        "reads its requests on its own standard input",
}

#: Names a module outside `cli/` may not use, with why.
_COMMAND_LINE_ONLY = {"SystemExit": "stops the process", "print": "prints",
                      "input": "reads standard input"}
_STREAMS = {"stdin", "stdout", "stderr"}


def _modules() -> list[Path]:
    return sorted(path for path in SRC.rglob("*.py")
                  if path.relative_to(SRC).parts[0] != "cli")


def _faults(path: Path) -> tuple[list[str], bool]:
    """What the module at ``path`` does that only the command line may, and whether it reads
    the environment."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    faults: list[str] = []
    reads = False
    for node in ast.walk(tree):
        where = f"{path.relative_to(SRC)}:{getattr(node, 'lineno', 0)}"
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "argparse" or alias.name.startswith(f"{PACKAGE}.cli"):
                    faults.append(f"{where} imports {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module == "argparse" or module.startswith(f"{PACKAGE}.cli"):
                faults.append(f"{where} imports from {module}")
        elif isinstance(node, ast.Name) and node.id in _COMMAND_LINE_ONLY:
            if node.id == "SystemExit" and path.relative_to(SRC).as_posix() in STOPS_THE_PROCESS:
                continue
            faults.append(f"{where} uses {node.id}, which {_COMMAND_LINE_ONLY[node.id]}")
        elif isinstance(node, ast.Attribute):
            if (isinstance(node.value, ast.Name) and node.value.id == "sys"
                    and node.attr in _STREAMS
                    and path.relative_to(SRC).as_posix() not in USES_A_STANDARD_STREAM):
                faults.append(f"{where} uses sys.{node.attr}")
            if isinstance(node.value, ast.Name) and node.value.id == "os":
                if node.attr in ("environ", "getenv", "environb"):
                    reads = True
                elif node.attr == "getcwd":
                    faults.append(f"{where} reads the current directory")
            if (isinstance(node.value, ast.Name) and node.value.id == "Path"
                    and node.attr == "cwd"):
                faults.append(f"{where} reads the current directory")
    return faults, reads


def test_nothing_outside_the_command_line_parses_arguments_prints_or_exits():
    faults = [fault for path in _modules() for fault in _faults(path)[0]]
    assert not faults, "\n".join(faults)


def test_only_the_modules_listed_read_the_environment():
    reading = {path.relative_to(SRC).as_posix() for path in _modules() if _faults(path)[1]}
    unlisted = sorted(reading - set(READS_THE_ENVIRONMENT))
    stale = sorted(set(READS_THE_ENVIRONMENT) - reading)
    assert not unlisted, f"read the environment without being listed: {unlisted}"
    assert not stale, f"listed, but read nothing of the environment: {stale}"


def test_each_module_listed_as_using_a_standard_stream_uses_one():
    for relative in USES_A_STANDARD_STREAM:
        tree = ast.parse((SRC / relative).read_text(encoding="utf-8"))
        assert any(isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                   and node.value.id == "sys" and node.attr in _STREAMS
                   for node in ast.walk(tree)), relative


def test_only_the_modules_listed_stop_the_process():
    stopping = {path.relative_to(SRC).as_posix() for path in _modules()
                if "SystemExit" in path.read_text(encoding="utf-8")}
    assert stopping == set(STOPS_THE_PROCESS)
