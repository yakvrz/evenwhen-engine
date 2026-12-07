"""The command tree's shape, held against its design.

A command surface grows one `add_parser` at a time. Nobody chooses the whole;
each addition is individually reasonable and the aggregate is not navigable.

So the taxonomy is written down here rather than left as a convention. The rule
it encodes: **a command is a verb, and what it acts on is a flag or a
positional** — `--package` for a package, `--run` for a played run, the run itself
where the run is the subject. A namespace would put the noun in front of the
verb and make the daily path two words deep for nothing a reader gains.

This gate fails in both directions on purpose. A new command appearing outside
the table fails, so the surface cannot grow unnoticed; a command in the table
disappearing fails too, so a deliberate removal is a deliberate edit here.
"""
from __future__ import annotations

from parser_tree import command_tree

#: Every verb, grouped as an operator meets them. The grouping is for a reader
#: of this file and of `--help`; the surface itself is flat.
AUTHORING = {"init", "tools", "validate", "skills", "standards"}
CHECKING = {"ls", "show", "verify", "recheck", "report", "export"}
PLAYING_AND_JUDGING = {"budget", "run", "judge", "label", "calibrate",
                       "approve", "compare", "cost", "health"}
COMMANDS = AUTHORING | CHECKING | PLAYING_AND_JUDGING

_TREE = command_tree()
_PATHS = set(_TREE)


def test_the_commands_are_exactly_the_verbs_this_file_names():
    actual = {path[0] for path in _PATHS}
    assert actual == COMMANDS, (
        "the command surface drifted.\n"
        f"  unexpected: {sorted(actual - COMMANDS)}\n"
        f"  missing:    {sorted(COMMANDS - actual)}\n"
        "A new command is an edit here, stating which of the three groups it "
        "belongs to."
    )


def test_the_tree_is_one_level_deep():
    """A command is a verb and nothing is nested under it: the noun it acts on
    is a flag or a positional, so a second word would be a namespace by another
    name."""
    deep = sorted(" ".join(p) for p in _PATHS if len(p) > 1)
    assert not deep, f"commands nested under another command: {deep}"


def test_the_surface_stays_scannable():
    assert len(COMMANDS) <= 21, (
        f"{len(COMMANDS)} commands — too many to scan; a surface grows past that "
        "one reasonable addition at a time"
    )


def test_no_help_text_names_a_command_that_does_not_exist():
    """`--help` is the only map of this surface, and a hand-written metavar drifts
    off it silently. Nothing declares a metavar but the root parser, so argparse
    derives the list from the registered subcommands and the two cannot
    disagree. This test holds that property rather than the strings, because a
    test over strings is the thing that drifts.

    It does not reach prose help — a command's own `help=` sentence, or the root
    parser's epilog. Those are read by eye.

    The root parser keeps `<command>` on purpose: a usage line spelling out every
    verb is one nobody reads; the description above lists them grouped.
    """
    import argparse

    from evenwhen.cli.main import build_parser

    stale = []

    def walk(parser, prefix=()):
        for action in parser._actions:
            if not isinstance(action, argparse._SubParsersAction):
                continue
            declared = action.metavar or ""
            if declared.startswith("{"):
                listed = {t for t in declared.strip("{}").replace(" ", "").split(",") if t}
                real = set(action.choices)
                if listed != real:
                    stale.append(f"{' '.join(prefix) or '<root>'}: "
                                 f"names-but-absent={sorted(listed - real)} "
                                 f"real-but-unlisted={sorted(real - listed)}")
            for name, sub in action.choices.items():
                walk(sub, prefix + (name,))

    walk(build_parser())
    assert not stale, "help text disagrees with the command tree:\n  " + "\n  ".join(stale)


def test_every_command_that_takes_credentials_can_be_pointed_at_an_env_file():
    """`--env-file` is pre-parsed from anywhere in argv, but argparse still rejects a
    flag the subcommand does not declare — so a command carrying `--api-key-env` and
    not `--env-file` cannot be pointed at a credentials file at all. The only path left
    is exporting into the shell, which is the provider-env trap the docs tell operators
    to avoid.
    """
    import argparse

    from evenwhen.cli.main import build_parser

    missing = []

    def walk(parser, prefix=()):
        subs = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
        if not subs:
            opts = {s for a in parser._actions for s in a.option_strings}
            if any(o.endswith("api-key-env") for o in opts) and "--env-file" not in opts:
                missing.append(" ".join(prefix))
            return
        for action in subs:
            for name, sub in action.choices.items():
                walk(sub, prefix + (name,))

    walk(build_parser())
    assert not missing, (
        "these commands take an API key but cannot be given an env file:\n  "
        + "\n  ".join(missing)
        + "\nadd `add_env_file_arg(parser)` beside the api-key argument."
    )


def test_every_command_is_one_word():
    """A hyphenated command is a namespace spelled with a dash: `validate-package`
    puts the noun back in front of the verb, and the noun is already a flag."""
    compound = sorted(p[0] for p in _PATHS if "-" in p[0] or "_" in p[0])
    assert not compound, f"command names carrying a noun: {compound}"


