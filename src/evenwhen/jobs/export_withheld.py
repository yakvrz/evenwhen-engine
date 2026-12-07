"""The run's files in an export, rewritten to leave out what is not the customer's results: the
simulated user's reply as it came, which a conversation of an earlier schema holds of each turn;
and in a customer's copy, what its model calls cost (:mod:`~evenwhen.runs.withheld`), from each
report and its rendering and the lineage. The lineage then gives each rewritten file's sha256 as
the copy holds it."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.data import read_jsonl, write_json, write_json_object
from evenwhen.core.json_contracts import load_json_object
from evenwhen.jobs.export_readme import rendered_name
from evenwhen.jobs.report import customer_report
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs.withheld import lineage_without_cost

#: What a report's rendering leaves out, as the manifest names it: the row of its run details that
#: says what the run's model calls cost.
RENDERED_ROW = "Run details: Model cost"


def withhold_cost(run: Path, copied: Path, held: Sequence[str],
                  reports: Sequence[str]) -> dict[str, list[str]]:
    """Rewrite the files ``held`` of the run at ``run``, copied into ``copied``, to leave out what
    its model calls cost: each of ``reports`` and its rendering, and the lineage.
    The fields left out of each file, by its path in the export, as the manifest lists them, and
    of a rendering, :data:`RENDERED_ROW`."""
    fields: dict[str, list[str]] = {}
    lineage = load_json_object(copied / run_artifacts.LINEAGE, "the lineage")
    resealed: dict[str, dict[str, Any]] = {}
    for name in reports:
        report, text, removed = customer_report(run, load_json_object(run / name, name))
        write_json(copied / name, report)
        resealed[name] = _sealed((copied / name).read_bytes())
        if rendered_name(name) in held:
            (copied / rendered_name(name)).write_text(text, encoding="utf-8")
            resealed[rendered_name(name)] = _sealed((copied / rendered_name(name)).read_bytes())
            fields[rendered_name(name)] = [RENDERED_ROW]
        if removed:
            fields[name] = removed
    lineage, removed = lineage_without_cost(lineage)
    for entry in (lineage.get("artifacts") or {}).values():
        if isinstance(entry, dict) and entry.get("path") in resealed:
            entry.update(resealed[entry["path"]])
    write_json_object(copied / run_artifacts.LINEAGE, lineage)
    if removed:
        fields[run_artifacts.LINEAGE] = removed
    return {f"{run_artifacts.EXPORTED_RUN}/{name}": one for name, one in sorted(fields.items())}


def without_raw_replies(copied: Path) -> None:
    """Rewrite the conversations copied into ``copied`` without the simulated user's reply as it
    came, ``raw_output``, on each turn that holds it, and the lineage to give their sha256 as the
    copy holds them; nothing where no turn holds one."""
    episodes = copied / run_artifacts.EPISODES
    rows = list(read_jsonl(episodes)) if episodes.is_file() else []
    if not any(_RAW in turn for row in rows for turn in row.get("turns") or ()):
        return
    episodes.write_text("".join(json.dumps(
        {**row, "turns": [{key: value for key, value in turn.items() if key != _RAW}
                          for turn in row.get("turns") or ()]}, sort_keys=True) + "\n"
        for row in rows), encoding="utf-8")
    lineage = load_json_object(copied / run_artifacts.LINEAGE, "the lineage")
    for entry in (lineage.get("artifacts") or {}).values():
        if isinstance(entry, dict) and entry.get("path") == run_artifacts.EPISODES:
            entry.update(_sealed(episodes.read_bytes()))
            entry.pop("bytes", None)
    write_json_object(copied / run_artifacts.LINEAGE, lineage)


#: What a turn of a conversation of an earlier schema holds of the simulated user's reply as it
#: came, which no reader takes.
_RAW = "raw_output"


def _sealed(data: bytes) -> dict[str, Any]:
    """What the lineage records of a file holding ``data``: its sha256."""
    return {"sha256": hashlib.sha256(data).hexdigest()}
