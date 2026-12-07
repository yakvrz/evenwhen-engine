"""``export``: a judged run written as a record anyone can check without Evenwhen
(:mod:`evenwhen.jobs.export`)."""
from __future__ import annotations

import argparse
from pathlib import Path

from evenwhen.cli.args import add_root_arg
from evenwhen.cli.printed import PRINTED
from evenwhen.cli.run_dir import resolve_run_positional
from evenwhen.core.report_format import counted
from evenwhen.jobs.export import ExportRequest, export


def add_parser(sub) -> None:
    export_cmd = sub.add_parser(
        "export",
        help="Write a judged run as a record that can be checked without Evenwhen",
        description="Write a judged run as a record anyone can check with plain Python and no "
                    "Evenwhen: the run's files as recorded, any second pass, the package's files "
                    "as the report was judged under them, a manifest of every file's sha256, "
                    "check.py and a README. No model, no network, and nothing is written into the "
                    "run")
    export_cmd.add_argument(
        "run", metavar="RUN",
        help="A run ID or a run directory, exported with its latest report, the last one "
             "judged, leaving out a second pass's; or a report beside a run, exported with that "
             "report. The output names the report exported")
    add_root_arg(export_cmd)
    export_cmd.add_argument(
        "--out", required=True, metavar="DIR",
        help="The folder to write the record into. Created if missing, and refused if not empty")
    export_cmd.add_argument(
        "--package", metavar="PKG",
        help="Where to read the package's files, by default where the report says they were. A "
             "file is exported if its bytes match the report's fingerprint, and otherwise left "
             "out and named")
    export_cmd.add_argument(
        "--second-pass", default=None, metavar="ANNOTATOR",
        help="Which second pass to include, by annotator name, if the run has second passes by "
             "two annotators")
    export_cmd.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """Export the run named, resolved as a run is, and say where, how to
    check it, and which of the package's files it leaves out."""
    written = export(ExportRequest(run=resolve_run_positional(args.run, args.root), out=args.out,
                                   observer=PRINTED, package=args.package,
                                   second_pass=args.second_pass))
    print(f"exported {written.report} to {written.out}: {counted(written.files, 'file')}"
          + (f", with the second pass by {written.second_pass}"
             if written.second_pass is not None else ""))
    print(f"manifest.json sha256 {written.manifest_sha256}")
    if written.package_left_out:
        PRINTED.status(f"left out {counted(len(written.package_left_out), 'package file')}, not "
                       "found with the bytes the report was judged under. Pass --package with the "
                       "package's directory: " + ", ".join(written.package_left_out), quotes=True)
    print(f"check it with: python3 {Path(written.out) / 'check.py'}")
