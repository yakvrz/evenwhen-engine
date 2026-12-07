#!/usr/bin/env python3
"""Judge every recorded run beneath a directory, each carried into a run of its
own beneath ``--into`` (``evenwhen judge --into``), one after another, so the
pool's bound and the grant's stop hold over the whole of them; and with
``--estimate``, add their estimates up, a pass at a time, with what they come
to per 100 episodes and in wall-clock time.

A report written is a finding and the next run goes on; a command that stopped,
on its deadline, its grant or a refusal, stops them all, and the same command
again resumes, paying only for the pages not answered yet. Anything after ``--``
goes to ``evenwhen judge`` as given.

    python scripts/judge-recorded.py <runs> --into <out> --package <package> --estimate \\
        -- --budget <grant>
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from evenwhen.runs.artifacts import EPISODES  # noqa: E402

#: What a pass of real models is held to at a time.
AT_ONCE = 6
#: A pass's own deadline: long enough for the longest of these runs.
DEADLINE_SECONDS = 7200


def recorded_runs(root: Path) -> list[Path]:
    """Every run directory at or beneath ``root``, in the order of their paths."""
    return sorted(path.parent for path in root.rglob(EPISODES))


def judged(run: Path, root: Path, into: Path, args: argparse.Namespace,
           rest: list[str]) -> subprocess.CompletedProcess[str]:
    """``evenwhen judge`` of ``run`` carried to its place beneath ``into``."""
    command = [sys.executable, "-m", "evenwhen.cli.main", "judge", "--package", str(args.package),
               "--run", str(run), "--into", str(into / run.relative_to(root)),
               "--max-parallelism", str(args.at_once),
               "--deadline-seconds", str(DEADLINE_SECONDS),
               *(["--estimate"] if args.estimate else []), *rest]
    return subprocess.run(command, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE if args.estimate else None,
                          env={**os.environ, "PYTHONPATH": str(
                              Path(__file__).resolve().parents[1] / "src")})


def added_up(estimates: list[dict]) -> dict:
    """What the passes' estimates come to together."""
    usd = sum(one["cost_usd"]["usd_projected"] for one in estimates)
    reserved = sum(one["cost_usd"]["usd_reserved"] for one in estimates)
    episodes = sum(one["episodes"] for one in estimates)
    return {"runs": len(estimates), "episodes": episodes,
            "calls": {stage: round(sum(one[stage]["calls"] for one in estimates if stage in one))
                      for stage in ("judging", "brief_checking")
                      if any(stage in one for one in estimates)},
            "usd_projected": round(usd, 4), "usd_reserved": round(reserved, 4),
            "usd_per_100_episodes": round(100 * usd / episodes, 4) if episodes else None,
            "wall_clock_seconds": sum((one.get("wall_clock") or {}).get("seconds", 0)
                                      for one in estimates)}


def main(argv: list[str] | None = None) -> int:
    given = sys.argv[1:] if argv is None else argv
    rest = given[given.index("--") + 1:] if "--" in given else []
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runs", type=Path, help="A recorded run, or a directory beneath which "
                                                "recorded runs are found")
    parser.add_argument("--into", type=Path, required=True,
                        help="Where the carried runs go, each at its path beneath RUNS")
    parser.add_argument("--package", type=Path, required=True, help="The package as it stands")
    parser.add_argument("--at-once", type=int, default=AT_ONCE,
                        help="Calls a pass asks at a time (default: %(default)s)")
    parser.add_argument("--estimate", action="store_true",
                        help="Spend nothing: add up what judging them would cost and take")
    args = parser.parse_args(given[:given.index("--")] if "--" in given else given)
    runs = recorded_runs(args.runs)
    if not runs:
        print(f"no {EPISODES} at or beneath {args.runs}", file=sys.stderr)
        return 1
    estimates: list[dict] = []
    for run in runs:
        done = judged(run, args.runs, args.into, args, rest)
        if done.returncode:
            sys.stderr.write(done.stderr or "")
            print(f"stopped at {run}: exit {done.returncode}", file=sys.stderr)
            return done.returncode
        if args.estimate:
            estimates.append(json.loads(done.stdout)["estimate"])
        else:
            print(f"{run}: exit {done.returncode}")
    if args.estimate:
        print(json.dumps(added_up(estimates), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
