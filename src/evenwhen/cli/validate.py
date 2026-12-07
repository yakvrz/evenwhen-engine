"""``validate``: a package checked with no model calls."""
from __future__ import annotations

import argparse
import json
import os
from collections.abc import Mapping
from typing import Any

from evenwhen.cli.args import ENVIRONMENT_VARIABLES, add_env_file_arg
from evenwhen.cli.loading import package_loading
from evenwhen.core.report_format import counted
from evenwhen.jobs.validate import CALL, CHAT, ValidateRequest, validate

#: What ``--connect`` names where it names no channel: every channel the package declares.
EVERY = "every"


def render_validation(report: Mapping[str, Any]) -> str:
    """The pre-spend verdict as text: one line per row, failed and flagged
    first, and under every row that is not clean the text it carries — the
    refusal or the warnings; under any row, what it says beside them, such
    as where the stub was written. The full rows are `--json`."""
    rows = report.get("rows") or []
    lines = [f"validate: {report.get('status', '?')} — {counted(len(rows), 'row')}"]
    order = {"failed": 0, "flagged": 1}
    for row in sorted(rows, key=lambda r: (order.get(str(r.get("status")), 2), str(r.get("name")))):
        name, status = row.get("name"), row.get("status")
        detail = row.get("detail") if isinstance(row.get("detail"), Mapping) else {}
        lines.append(f"- {name}" + (f" ({detail['channel']})" if detail.get("channel") else "")
                     + f": {status}")
        texts = ([] if status == "passed" else [detail.get("error") or detail.get("reason")])
        for text in [*texts, detail.get("message")]:
            if isinstance(text, str) and text.strip():
                lines += [f"    {part}" for part in text.strip().splitlines()]
    lines.append("(--json prints every row in full)")
    return "\n".join(lines) + "\n"


def run(args: argparse.Namespace) -> None:
    """The pre-spend verdict on a package (:func:`~evenwhen.jobs.validate.validate`), printed,
    exiting 1 where it did not pass."""
    report = validate(ValidateRequest(package=args.package, variables=os.environ.get,
                                      setups=args.setups,
                                      connect=args.connect is not None,
                                      channel=None if args.connect == EVERY else args.connect,
                                      origin=args.origin,
                                      loading=package_loading(), write_stub=True))
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(render_validation(report), end="")
    if report["status"] != "passed":
        raise SystemExit(1)


def _channel(text: str) -> str:
    """A channel ``--connect`` names, chat or a call, or :data:`EVERY` where it names none."""
    if text not in (CHAT, CALL, EVERY):
        raise argparse.ArgumentTypeError(f"{text!r} isn't a channel: name {CHAT} or {CALL}, or "
                                         "none for every channel the package declares")
    return text


def add_parser(sub) -> None:
    validate = sub.add_parser(
        "validate",
        help="Check a package with no model calls: that it loads, its fingerprint, any warnings, "
             "what a run uses from agent.py, environment.py and scenarios.py, and an editor type "
             "stub")
    validate.add_argument("--package", required=True, help="A package directory")
    validate.add_argument("--json", action="store_true",
                          help="Print the rows as JSON instead of text")
    validate.add_argument(
        "--connect", nargs="?", const=EVERY, type=_channel, default=None,
        metavar=f"{{{CHAT},{CALL}}}",
        help="Also add a connect row: run the first scenario's set-up through environment.py or "
             "the set-up hook, send the agent one message through agent.py or registration.json "
             "(or, on a call, wait for ready and a few seconds of silence), read the records and "
             "remove the account where the package removes accounts, stopping at the first step "
             "that fails. A package that reaches its agent "
             f"on chat and on a call gets a row for each, or only for the one named, {CHAT} or "
             f"{CALL}. Evenwhen calls no model and needs no budget. Any model your agent calls "
             "is on your account")
    validate.add_argument(
        "--setups", action="store_true",
        help="Also add a setups row: set up one account for every scenario through environment.py "
             "or the set-up hook, read its records, remove it where the package removes accounts, "
             "and name each scenario that fails. No agent is reached and no model is called. A "
             "package with no delete_account or tear-down hook leaves the accounts in your "
             "systems")
    validate.add_argument(
        "--origin", default=None, metavar="ORIGIN",
        help="Reach the agent and every test hook in registration.json at this origin, a scheme, "
             "a host and a port such as http://127.0.0.1:8402, in place of the ones the file "
             "gives, keeping each path. registration.json isn't part of the package version, "
             "so the version stays the same. For --connect and --setups")
    add_env_file_arg(validate, holding=ENVIRONMENT_VARIABLES)
    validate.set_defaults(func=run)
