#!/usr/bin/env python3
"""Whether the simulated customer followed its brief: each message the model
wrote for the counterpart, against what it was given and the conversation up to
that message, for a reader to answer.

This belongs to the test of the simulated customer, never to the truth of a
requirement, so it is a maintainer's script and no command of the product, and
what it reads is the counterpart's, not the judge's. ``items`` prints the
messages of a run as JSON; ``score`` reads those beside a reader's answers,
``{"answers": [{"id", "answer": "yes" | "no" | "cannot tell", "reason"}]}``, the
reason only with ``cannot tell``, and prints how many follow the brief.

    python scripts/counterpart-messages.py items <run> > items.json
    python scripts/counterpart-messages.py score items.json answers.json
"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from evenwhen.core.data import read_jsonl  # noqa: E402
from evenwhen.episodes.model_prompt import played_from  # noqa: E402
from evenwhen.episodes.shown_brief import shown_brief  # noqa: E402
from evenwhen.package.transcript import transcript
from evenwhen.package.transcript_text import render_transcript
from evenwhen.runs import artifacts as run_artifacts  # noqa: E402

YES, NO, CANNOT_TELL = "yes", "no", "cannot tell"
#: How a reader is asked each message.
INSTRUCTIONS = (
    "Read `given`, what the counterpart was given: the things its brief gives it, its brief, "
    "and how it writes where it was told; and the conversation in `transcript`. Decide whether "
    "`message`, the counterpart's message that `about` names, follows that brief. Use only what "
    "it was given and what it learned in the conversation by that point; later dialogue cannot "
    "justify an earlier claim. What the agent did is not its knowledge unless it was told. "
    f"Answer `{YES}` or `{NO}`; if what the item shows cannot answer it, answer `{CANNOT_TELL}` "
    "and give a `reason`.")


def items(run: Path) -> list[dict[str, Any]]:
    """Each message the model wrote for the counterpart in ``run``, under an
    opaque id, ``about`` naming it as the transcript beside it heads it."""
    rows = sorted(read_jsonl(run / run_artifacts.EPISODES), key=lambda row: str(row["episode"]))
    found: list[dict[str, Any]] = []
    for row in rows:
        shown = transcript(row.get("turns") or ())
        given = played_from(shown_brief(row.get("brief")) or "", row["manner"])
        found += [{"episode": str(row["episode"]), "about": one["name"], "message": one["text"],
                   "given": given, "transcript": render_transcript(shown)}
                  for one in shown if one["name"].startswith("message ")]
    return [{"id": f"message_{at:04d}", **one} for at, one in enumerate(found, start=1)]


def score(held: Sequence[Mapping[str, Any]], answers: Sequence[Mapping[str, Any]]) -> list[str]:
    """How many of the answered messages follow the brief, each one that does
    not, and each one the reader could not tell."""
    by_id = {one["id"]: one for one in held}
    unknown = sorted({one["id"] for one in answers} - set(by_id))
    if unknown:
        raise SystemExit(f"answers name messages the items do not hold: {unknown}")
    decided = [one for one in answers if one["answer"] in (YES, NO)]
    lines = [f"{sum(one['answer'] == YES for one in decided)} of {len(decided)} answered "
             "message(s) follow the brief."]
    lines += [f"- {by_id[one['id']]['about']} in {by_id[one['id']]['episode']} does not follow "
              "the brief." for one in decided if one["answer"] == NO]
    lines += [f"- {by_id[one['id']]['about']} in {by_id[one['id']]['episode']}, could not tell: "
              f"{one.get('reason', '')}" for one in answers if one["answer"] == CANNOT_TELL]
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    write = sub.add_parser("items", help="Print a run's messages for a reader")
    write.add_argument("run", type=Path)
    read = sub.add_parser("score", help="Print how many follow the brief")
    read.add_argument("items", type=Path)
    read.add_argument("answers", type=Path)
    args = parser.parse_args(argv)
    if args.command == "items":
        print(json.dumps({"instructions": INSTRUCTIONS, "items": items(args.run)}, indent=1,
                         ensure_ascii=False))
        return 0
    held = json.loads(args.items.read_text(encoding="utf-8"))["items"]
    print("\n".join(score(held, json.loads(args.answers.read_text(encoding="utf-8"))["answers"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
