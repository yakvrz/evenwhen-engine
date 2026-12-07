"""``skills``: the skills a coding agent uses, and the standards, written to
a directory (:mod:`evenwhen.jobs.skills`)."""
from __future__ import annotations

import argparse
from importlib import resources

from evenwhen.cli.printed import PRINTED
from evenwhen.jobs.skills import SkillsRequest, write_skills

#: Where ``skills`` writes unless ``--out-dir`` names a directory.
DEFAULT_SKILLS_DIR = ".evenwhen/skills"


def add_parser(sub) -> None:
    skills = sub.add_parser(
        "skills",
        help="Write the skills a coding agent uses to connect, write, run and mutation-test a "
             "package, and the standards, to a directory")
    skills.add_argument("--out-dir", default=DEFAULT_SKILLS_DIR, metavar="DIR",
                        help="The directory your coding agent loads skills from, such as "
                             ".claude/skills in the project for Claude Code (default: "
                             "%(default)s). It's created if missing. A file already there with the "
                             "same text is left alone. A file with different text stops the "
                             "command, and nothing is written")
    skills.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """Write the skills the engine ships, ``skills/`` beside its modules, and the standards beside
    them (:func:`~evenwhen.jobs.skills.write_skills`), saying each file as it is written or
    kept."""
    write_skills(SkillsRequest(out=args.out_dir, observer=PRINTED,
                               skills=resources.files("evenwhen").joinpath("skills")))
