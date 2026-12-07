"""Walk the real argparse tree.

Several gates need the same thing: every command path the parser actually built.
Building the parser is the only way to see what an operator can really type.
"""
from __future__ import annotations

import argparse


def command_tree() -> dict[tuple[str, ...], argparse.ArgumentParser]:
    """Map each runnable command path to its parser, every command installed
    among them. Group parsers (a namespace with subcommands and nothing
    runnable of its own) are walked through, not returned."""
    from evenwhen.cli import main as cli_main

    root: dict[str, argparse.ArgumentParser] = {}
    for action in cli_main.build_parser()._actions:
        if isinstance(action, argparse._SubParsersAction):
            root.update(action.choices)
    return _walk(root)


def _walk(root: dict[str, argparse.ArgumentParser]) -> dict[tuple[str, ...], argparse.ArgumentParser]:
    out: dict[tuple[str, ...], argparse.ArgumentParser] = {}

    def walk(prefix: tuple[str, ...], parsers: dict[str, argparse.ArgumentParser]) -> None:
        for name, parser in parsers.items():
            path = prefix + (name,)
            children: dict[str, argparse.ArgumentParser] = {}
            for action in parser._actions:
                if isinstance(action, argparse._SubParsersAction):
                    children.update(action.choices)
            if children:
                walk(path, children)
            else:
                out[path] = parser

    walk((), root)
    return out
