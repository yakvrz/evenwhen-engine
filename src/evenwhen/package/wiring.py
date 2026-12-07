"""The pre-spend verdict `validate` prints: the package loads, and its
fingerprint, the version `approve` names; what the load warns of, each warning about a rule a
run may not test naming the rule; and what a
run uses of ``agent.py``, ``environment.py`` and ``scenarios.py`` — its
scenarios, and the manners each episode draws one of — with nothing called but
what the load calls; and, where asked, the stub of the words the author's editor reads,
written into the package's directory (`package/stub.py`). Nothing else is written there."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from evenwhen.core.report_format import counted
from evenwhen.package.loaded import Package, Refused
from evenwhen.package.loader import DEFAULT_LOADING, PackageLoading, load
from evenwhen.package.stub import write_stub as stub_written

VALIDATION_SCHEMA = "evenwhen.validation.v26"

#: Every row the verdict holds, in order — the one list a refused load names
#: the rest of as skipped, rather than leaving them out.
ROWS = ("load", "warnings", "agent", "environment", "scenarios", "stub")


def _in_manner(package: Package) -> str:
    """What a package's counterpart does in its manner: writes, on a text
    episode, and speaks, on a spoken one."""
    if package.reply is None:
        return "speaks"
    return "writes or speaks" if package.speaks is not None else "writes"


def validation(package_path: str, origin: str | None = None,
               loading: PackageLoading = DEFAULT_LOADING, write_stub: bool = False
               ) -> tuple[dict[str, Any], Package | None]:
    """The verdict, and the package it loaded — None where it was refused — its registration's
    addresses at ``origin`` where one is given, loaded as ``loading`` says
    (:class:`~evenwhen.package.loader.PackageLoading`); the stub
    written into the package's directory only ``write_stub``, its row skipped otherwise.
    ``status`` is ``failed`` where the load refuses the package, and
    ``passed`` otherwise; a warning flags its row and fails nothing, and a
    note stands beside the warnings and flags nothing."""
    report: dict[str, Any] = {"schema": VALIDATION_SCHEMA, "path": package_path, "name": None,
                              "status": "passed", "rows": []}
    try:
        package = load(package_path, origin=origin, loading=loading)
    except Refused as refused:
        _row(report, "load", "failed", {"reasons": list(refused.reasons),
                                        "error": "\n".join(refused.reasons)})
        if refused.warnings:
            _row(report, "warnings", "flagged", {"warnings": [{"message": one}
                                                              for one in refused.warnings],
                                                 "error": "\n".join(refused.warnings)})
        for name in ROWS[1 + bool(refused.warnings):]:
            _row(report, name, "skipped", {"reason": "the package didn't load (see 'load')"})
        report["status"] = "failed"
        return report, None
    report["name"] = package.name
    sha256 = package.sha256()
    _row(report, "load", "passed", {"name": package.name, "sha256": sha256,
                                    "requirements": len(package.requirements),
                                    "statements": [
                                        {"name": one.name, "statement": one.statement,
                                         "section": one.section}
                                        for one in package.requirements],
                                    "message": f"fingerprint {sha256}"})
    rules = {said: rule for rule, said in package.coverage}
    _row(report, "warnings", "flagged" if package.warnings else "passed",
         {"warnings": [{"message": one, **({"rule": rules[one]} if one in rules else {})}
                       for one in package.warnings],
          "error": "\n".join(package.warnings),
          "notes": list(package.notes), "message": "\n".join(package.notes)})
    _row(report, "agent", "passed", {
        "names": {"agent": package.agent_name, "simulated_user": package.simulated_user_name},
        "opens": package.agent_name if package.agent_opens else package.simulated_user_name,
        **({"opens_a_call": package.agent_name if package.opens_a_call
            else package.simulated_user_name} if package.speaks is not None else {}),
        "tools": list(package.tools),
        "tools_with_succeeded_when": list(package.succeeded_when_names),
        "read_only_tools": [name for name, tool in package.tools.items()
                            if tool.get("read_only") is True]})
    _row(report, "environment", "passed",
         {"records": list(package.records.get("properties") or {})})
    _row(report, "scenarios", "passed" if package.scenarios else "flagged",
         {"scenarios": [one.name for one in package.scenarios],
          "manners": list(package.manners),
          **({"message": f"{counted(len(package.manners), 'manner')} in MANNERS: each conversation "
                         f"picks one by its seed, and its simulated user {_in_manner(package)} in "
                         "it"}
             if package.manners else {}),
          **({} if package.scenarios else {"error": "scenarios.py has no scenarios, so a run of "
                                                    "this package plays nothing"})})
    if not write_stub:
        _row(report, "stub", "skipped", {"reason": "the stub for the editor wasn't asked for"})
        return report, package
    written = stub_written(package.path, package.tools, package.records,
                           spoken=package.speaks is not None)
    _row(report, "stub", "passed", {
        "path": str(written),
        "message": f"the authoring API, typed from RECORDS and TOOLS, is written to {written} for "
                   f"your editor. Open {package.path} itself as the project, because Pyright and "
                   "Pylance read stubs from typings at the project's root"})
    return report, package


def _row(report: dict[str, Any], name: str, status: str, detail: Mapping[str, Any]) -> None:
    report["rows"].append({"name": name, "status": status, "detail": dict(detail)})
