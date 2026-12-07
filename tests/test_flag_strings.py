"""No string in the product names a flag or a command the parser does not have.

Every remedy, hint, caveat and docstring that says ``--something`` is read by
someone who will type it. A flag that does not exist there sends them to a
refusal, and nothing else catches it: argparse validates what the operator
types, never what the product says. This walks every string constant under
``src/evenwhen`` and every template of the files ``init`` writes, and checks each
``--flag`` token against the union of every parser's option strings. Three shapes are not CLI flags and are skipped by
their own evidence: CSS custom properties (a string that also uses ``var(--``),
git's ``--porcelain``, the ``rev-parse`` flags that find a run's worktree and the
``describe`` flags that name a source tree's commit, and the ``--port``, ``--staging-url``, ``--create``,
``--database``, ``--agent-url`` and ``--spans-url`` of the mocks the scaffold writes.
"""
from __future__ import annotations

import ast
import re

import pytest

from evenwhen.cli.main import build_parser
from tree import SRC, template_files

pytestmark = pytest.mark.gate

_FLAG = re.compile(r"(?<![\w-])(--[a-z][a-z0-9-]*[a-z0-9])(-\*)?(?![a-z0-9-])")
#: Flags a string may name that belong to another program or to a file the
#: product writes, each with the reason it is not the CLI's.
_FOREIGN = {
    "--porcelain": "git status --porcelain, run by the lineage's code-revision capture",
    **{flag: "git rev-parse, run to find the linked worktree a run is kept in"
       for flag in ("--path-format", "--git-dir", "--git-common-dir", "--show-toplevel")},
    **{flag: "git describe, run to name the commit a source tree is at"
       for flag in ("--dirty", "--tags", "--long", "--always", "--match", "--exclude")},
    "--port": "the argparse flag of the mocks `init` writes",
    "--staging-url": "the argparse flag of the mock agent service `init` writes: the "
                     "staging API its tools call",
    "--create": "the argparse flag of the mock staging API `init` writes: the empty "
                "database it writes",
    "--database": "the argparse flag of the mock staging API `init` writes: the "
                  "database it serves",
    "--agent-url": "the argparse flag of the mock voice line `init --voice` writes: the "
                   "agent service it passes the customer's requests to",
    "--spans-url": "the argparse flag of the mock agent service `init` writes: "
                   "where a run listens for its spans",
}


def _parser_options() -> set[str]:
    import argparse

    found: set[str] = set()

    def walk(parser: argparse.ArgumentParser) -> None:
        for action in parser._actions:
            found.update(action.option_strings)
            if isinstance(action, argparse._SubParsersAction):
                for sub in action.choices.values():
                    walk(sub)

    walk(build_parser())
    return found


def _command_tree() -> dict[str, set[str]]:
    """Top-level command -> its subcommands (empty when it has none)."""
    import argparse

    tree: dict[str, set[str]] = {}
    for action in build_parser()._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                tree[name] = set()
                for inner in sub._actions:
                    if isinstance(inner, argparse._SubParsersAction):
                        tree[name].update(inner.choices)
    return tree


def _strings():
    """``(site, text)`` for every string constant under ``src/evenwhen``, and for every
    template of the files `init` writes, whole."""
    for path in sorted(SRC.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                yield f"{path.relative_to(SRC.parent.parent)}:{node.lineno}", node.value
    for path in template_files():
        yield str(path.relative_to(SRC.parent.parent)), path.read_text(encoding="utf-8")


_PHRASE = re.compile(r"`(?:evenwhen )?([a-z][a-z-]*) ([a-z][a-z-]*)`")
_COMMAND = re.compile(r"`evenwhen ([a-z][a-z-]*)`")


def _named_command_phrases() -> dict[str, set[str]]:
    """Backticked ``command word`` phrases whose first word is a CLI command."""
    tree = _command_tree()
    named: dict[str, set[str]] = {}
    for site, text in _strings():
        for command, word in _PHRASE.findall(text):
            if command not in tree:
                continue
            if word in tree[command]:
                continue
            named.setdefault(f"{command} {word}", set()).add(site)
        for command in _COMMAND.findall(text):
            if command not in tree:
                named.setdefault(command, set()).add(site)
    return named


def _named_flags() -> dict[str, set[str]]:
    named: dict[str, set[str]] = {}
    for site, text in _strings():
        if "var(--" in text:
            continue  # a stylesheet: custom properties, not flags
        for match in _FLAG.finditer(text):
            if match.group(2):
                continue  # ``--judge-*`` names a family of flags, not one
            named.setdefault(match.group(1), set()).add(site)
    return named


def test_every_flag_a_string_names_is_one_the_parser_has():
    options = _parser_options()
    unknown = {flag: sites for flag, sites in _named_flags().items()
               if flag not in options and flag not in _FOREIGN}
    assert not unknown, "strings name flags the CLI does not have:\n" + "\n".join(
        f"  {flag}: {', '.join(sorted(sites))}" for flag, sites in sorted(unknown.items()))


def test_the_foreign_allowlist_is_still_needed():
    named = _named_flags()
    stale = [flag for flag in _FOREIGN if flag not in named]
    assert not stale, f"no string names {stale}; drop them from the allowlist"


def test_every_command_phrase_a_string_names_is_one_the_parser_has():
    unknown = _named_command_phrases()
    assert not unknown, "strings name subcommands the CLI does not have:\n" + "\n".join(
        f"  {phrase}: {', '.join(sorted(sites))}" for phrase, sites in sorted(unknown.items()))
