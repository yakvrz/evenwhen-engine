"""``ls``: the runs found, one per line (:mod:`evenwhen.jobs.listing`)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from evenwhen.cli.args import add_json_arg, add_root_arg
from evenwhen.cli.printed import PRINTED
from evenwhen.jobs.listing import ListRequest, list_runs


def add_parser(sub) -> None:
    ls = sub.add_parser("ls", help="List the runs found, one per line: name, kind, package and "
                                   "whether judged")
    add_root_arg(ls, help="Directory to search (default: the current directory)")
    ls.add_argument("--package", help="Only runs of this package")
    ls.add_argument("--limit", type=int, help="Show at most this many runs (most recent first)")
    add_json_arg(ls, what="the rows")
    ls.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """The runs found, one per line, as a table or as JSON."""
    rows = list_runs(ListRequest(root=args.root, observer=PRINTED, package=args.package,
                                 limit=args.limit))
    if args.json:
        print(json.dumps(rows, indent=2, sort_keys=True))
        return
    if not rows:
        print(f"no runs under {Path(args.root).resolve()} matching the filters")
        return
    columns = ("name", "kind", "package", "judged", "finished", "dir")
    rendered = [{c: ("-" if r[c] is None else str(r[c])) for c in columns} for r in rows]
    widths = {c: max(len(c), *(len(r[c]) for r in rendered)) for c in columns}
    print("  ".join(c.ljust(widths[c]) for c in columns))
    for r in rendered:
        print("  ".join(r[c].ljust(widths[c]) for c in columns))
