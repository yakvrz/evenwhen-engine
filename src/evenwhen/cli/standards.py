"""``standards``: the standards' ready-made rules listed, or one copied into
a package."""
from __future__ import annotations

import argparse
from pathlib import Path

from evenwhen.core.refusal import RefusedValue


def add_parser(sub) -> None:
    standards = sub.add_parser(
        "standards",
        help="List the standards' ready-made rules, or copy one to a package")
    standards.add_argument("name", nargs="?", metavar="NAME",
                           help="A standard, such as \"Statements\": list each version's rules")
    standards.add_argument("version", nargs="?", type=int, metavar="VERSION",
                           help="A version of the standard: list each rule's sentence, its "
                                "parameters and what it is given")
    standards.add_argument(
        "--copy", action="append", default=[], metavar="RULE",
        help="Write this rule of the standard at that version into the package as one of its own "
             "rules: its sentence as the statement, with the package's names and the values "
             "set, and its code, which decides as the standard's rule does until you edit it. "
             "Give it once for each rule. If the package also takes the rule from the standard, "
             "take it out of that declaration")
    standards.add_argument("--package", metavar="DIR",
                           help="The package to copy the rules into. It must load")
    standards.add_argument(
        "--set", action="append", default=[], dest="settings", metavar="NAME=VALUE",
        help="A parameter's value, such as --set answers_within=2. A parameter the package's "
             "declaration of the same standard and version sets needs none. Give a list one item "
             "at a time, --set consequential_tools=create_return --set "
             "consequential_tools=create_exchange, and a reference by its name")
    standards.add_argument(
        "--into", metavar="FILE",
        help="The requirements file to write the rules into, by its path in the package "
             "(default: requirements.py, or requirements/<the standard's name>.py in a package "
             "with a requirements/ directory). A file already there is added to")
    standards.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """List the standards, a standard's versions or a version's rules; or,
    with ``--copy``, write each rule named into the package as its own."""
    from evenwhen.cli.loading import package_loading
    from evenwhen.package.copy_rule import copy_rules, listing

    if not args.copy:
        if args.package or args.settings or args.into:
            raise RefusedValue("--package, --set and --into go with --copy, which names the rule "
                               "to copy")
        print(listing(args.name, args.version), end="")
        return
    if args.name is None or args.version is None or not args.package:
        raise RefusedValue("--copy needs the standard and its version, and --package: "
                           "evenwhen standards <name> <version> --copy <rule> --package <dir>")
    for line in copy_rules(Path(args.package), args.name, args.version, args.copy,
                           args.settings, args.into, loading=package_loading()):
        print(line)
