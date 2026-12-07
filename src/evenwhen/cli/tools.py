"""``tools``: the package's TOOLS written from a file of function-calling
schemas or an MCP server's tools/list response."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from evenwhen.cli.args import delegate as _delegate
from evenwhen.core.report_format import counted


def add_parser(sub) -> None:
    tools = sub.add_parser(
        "tools",
        help="Write TOOLS into the package's agent.py from a file of function-calling schemas or "
             "an MCP server's tools/list response. Declare what a tool returns if the file "
             "doesn't say")
    tools.add_argument("--package", required=True, help="A package directory")
    tools.add_argument("--import", required=True, dest="import_file", metavar="FILE",
                       help="A JSON list of function schemas, "
                            "{\"type\": \"function\", \"function\": "
                            "{\"name\", \"description\", \"parameters\", \"result\"}} "
                            "or plain {\"name\", \"description\", \"parameters\", "
                            "\"result\"}, where \"result\", the JSON Schema of what the tool "
                            "returns, is optional; or an MCP server's tools/list response, "
                            "{\"tools\": [{\"name\", \"description\", \"inputSchema\", "
                            "\"outputSchema\"}]}, its outputSchema read as the result. "
                            "It must be JSON: write tools declared in Python out with json.dumps "
                            "first. A tool already declared keeps its result, succeeded_when and "
                            "read_only where the file gives none, and one the file doesn't "
                            "declare is kept as it is, and named")
    tools.set_defaults(func=run)


def run(args: argparse.Namespace) -> None:
    """Write the tools a file of function schemas, or an MCP server's
    tools/list, declares into ``TOOLS`` in the package's agent.py, and say which tools ``TOOLS``
    already declared that the file doesn't, kept as they were, and what is still to be declared by
    hand of the tools imported: each one's result where the file gives none, and those with no
    succeeded_when and no read_only, with what a run takes without them."""
    from evenwhen.package.tools import import_tools

    written = _delegate(import_tools, Path(args.package), Path(args.import_file),
                        catch=(ValueError, OSError, SyntaxError))
    print(json.dumps(written, sort_keys=True))
    for said in [*not_in_the_file(written, args.import_file), *still_to_declare(written)]:
        print(said, file=sys.stderr)


def not_in_the_file(written: dict, imported: str) -> list[str]:
    """What an import says of the tools ``TOOLS`` declared that the file ``imported`` doesn't,
    which it kept as they were: a paragraph, or none where there are none."""
    kept = written["not_in_file"]
    if not kept:
        return []
    return [f"{counted(len(kept), 'tool')} in TOOLS {'isn' if len(kept) == 1 else 'aren'}'t in "
            f"{imported}: " + ", ".join(kept) + ". The import kept them as they were. If the "
            "agent doesn't have them, delete them from TOOLS in agent.py, and change any rule, "
            "scenario or succeeded_when function that names them."]


def still_to_declare(written: dict) -> list[str]:
    """What an import leaves to be declared by hand, a paragraph each: the result of each tool
    the file gave none, which the package needs to load; and the tools with no succeeded_when
    and no read_only, which a file of schemas never says, with what a run takes without
    them."""
    said = []
    if written["without_result"]:
        said.append(f"{counted(len(written['without_result']), 'tool')} with no declared result "
                    "yet: " + ", ".join(written["without_result"]) + ". Declare each one's "
                    "result as JSON Schema; the package loads once every tool declares its "
                    "result.")
    if written["without_succeeded_when"]:
        said.append(f"{counted(len(written['without_succeeded_when']), 'tool')} with no "
                    "succeeded_when: " + ", ".join(written["without_succeeded_when"]) + ". "
                    "Without it, a call succeeds unless the agent reports an error for it: an "
                    "\"error\" on the call it reports, or a span whose status is an error. For a "
                    "tool whose result can say it failed, such as {\"error\": ...} or "
                    "{\"status\": \"rejected\"}, add \"succeeded_when\": the name of a function "
                    "of the result that returns True when the call went through. Define the "
                    "function above TOOLS in agent.py: TOOLS is built when the file is "
                    "imported, so a name defined below it isn't there yet.")
    if written["without_read_only"]:
        said.append(f"{counted(len(written['without_read_only']), 'tool')} with no read_only: "
                    + ", ".join(written["without_read_only"]) + ". Without it, a call is taken "
                    "to be able to change the records, so a snapshot taken before it doesn't "
                    "show the records after it, and a rule that reads them there can't tell. Add "
                    "\"read_only\": True to each tool that never changes the records, such as a "
                    "look-up. Neither is read from the file, since its schemas don't say.")
    return said
