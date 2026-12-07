"""A package's recorded runs, and the calls their logs hold, as an estimate learns from them."""
from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Mapping
from pathlib import Path
from typing import Any

from evenwhen.core import contracts
from evenwhen.core.call_log import MEASURED_CALL_RECORD_SCHEMAS
from evenwhen.core.logged_calls import count_of

#: The turn limit a run is taken to have run under where its lineage records
#: none: the CLI's default.
DEFAULT_MAX_TURNS = 32

#: What of a logged call measures it.
_MEASURED_FIELDS = ("input_tokens", "output_tokens", "total_tokens", "cache_hit_tokens",
                    "cache_miss_tokens", "cache_write_tokens", "charge_usd", "template_version",
                    "reasoning_effort", "reasoning_tokens", "model", "recorded_at",
                    "routing_session", "prefix_sha256", "latency_ms")

def _lineage(run_dir: Path) -> Mapping[str, Any]:
    """What a run's lineage records; nothing where it cannot be read. The
    runs are optional evidence, and one that cannot be read measures as a
    run of no package."""
    try:
        held = json.loads((run_dir / contracts.LINEAGE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return held if isinstance(held, dict) else {}


def _turn_limit(lineage: Mapping[str, Any]) -> float:
    """The turn limit a run played under, as its lineage records it, and the
    CLI's default where it records none."""
    config = lineage.get("config")
    turns = config.get("max_turns") if isinstance(config, Mapping) else None
    return float(turns) if type(turns) is int and turns > 0 else float(DEFAULT_MAX_TURNS)


def _packages_recorded(run_dir: Path) -> list[Mapping[str, Any]]:
    """The packages a run records: the one its lineage records it played,
    and each one a report of it records it was judged under. A record that
    cannot be read names none: the runs are optional evidence."""
    held = [_lineage(run_dir).get("package")]
    for path in contracts.run_reports(run_dir):
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        held.append(report.get("package") if isinstance(report, dict) else None)
    return [one for one in held if isinstance(one, Mapping)]


def is_the_packages(run_dir: Path, package: Mapping[str, Any]) -> bool:
    """Whether the run in ``run_dir`` is ``package``'s, the package as it
    stands, by its identity (``{"path", "sha256"}``, as a run's lineage
    records it): where a package the run records, the one it played or one
    it was judged under (:func:`_packages_recorded`), was at the package's
    directory or had its fingerprint, its name and its files. The
    fingerprint keeps a package's runs its own wherever it is moved or
    copied to under its name; the directory keeps them its own while it is
    edited where it stands. A run is never the package's by where it is
    kept."""
    where, fingerprint = Path(package["path"]).resolve(), package["sha256"]
    for held in _packages_recorded(run_dir):
        path, sha256 = held.get("path"), held.get("sha256")
        if (isinstance(sha256, str) and sha256 == fingerprint) or (
                isinstance(path, str) and path and Path(path).resolve() == where):
            return True
    return False


def package_runs(runs_root: Path | None, package: Mapping[str, Any]) -> list[Path]:
    """The recorded runs of ``package``, the package's identity: every
    directory beneath ``runs_root``, the folder of recorded runs,
    whose lineage is there and which is the package's (:func:`is_the_packages`),
    wherever it sits there, in the order of their paths; none where
    ``runs_root`` is None. A run is the package's by what it
    recorded, never by where it is kept: ``runs/<package>/<run>/`` and
    ``runs/<run>/`` are found alike. A pass a forced run replaced keeps a
    copy of its run's lineage beside its call logs, and is found with them."""
    if runs_root is None:
        return []
    return sorted(lineage.parent for lineage in runs_root.rglob(contracts.LINEAGE_FILE)
                  if is_the_packages(lineage.parent, package))


def recorded_calls(runs_root: Path, package: Mapping[str, Any],
                    rows: Callable[[Path], Iterable[Mapping[str, Any]]],
                    prefixes: Mapping[str, str] = {},
                    models: Collection[str] = (), own: bool = False
                    ) -> Iterable[tuple[bool, str, float, Mapping[str, Any]]]:
    """Every call the runs under ``runs_root`` logged that reported its usage,
    as ``(own, run, turn limit, row)``, each call once, whatever it came
    to — ``own`` whether the run is ``package``'s (:func:`is_the_packages`),
    every one of them where ``own`` is given, and the run named by its path
    beneath ``runs_root``, wherever it is kept there: a call cut off at its
    cap, or whose reply could not be read, billed what it billed.

    A run that re-judges or re-plays another's episodes starts from a copy of
    that run's call logs, so the same call can stand in several run
    directories: it is counted where it is first found, by the moment it was
    recorded, the prompt it carried and the call and attempt it was. A row
    that is not a call of a schema the estimate learns from
    (``MEASURED_CALL_RECORD_SCHEMAS``), reported no usage, or asked a page of
    the trial, which the engine ships and no package wrote, measures nothing
    and is passed over: the runs are optional evidence.

    A call at one of ``models`` whose row names no prefix, as a v9 record,
    holds ``prefix_held``, the fingerprint of the one of ``prefixes``,
    ``{fingerprint: how a page with that prefix begins as it is logged}``,
    its page begins with (:func:`_prefix_held`)."""
    seen: set[tuple[Any, ...]] = set()
    whose: dict[Path, bool] = {}
    for path in sorted(runs_root.glob(f"**/{contracts.CALL_LOGS_DIR}/*.jsonl")):
        run_dir = path.parent.parent
        if run_dir not in whose:
            whose[run_dir] = own or is_the_packages(run_dir, package)
        turns = _turn_limit(_lineage(run_dir))
        run = run_dir.relative_to(runs_root).as_posix()
        for row in rows(path):
            stage, model = row.get("stage"), row.get("model")
            if (row.get("schema") not in MEASURED_CALL_RECORD_SCHEMAS or row.get("trial")
                    or not isinstance(stage, str)
                    or not stage or not isinstance(model, str) or not model
                    or not count_of(row.get("input_tokens"))
                    or not count_of(row.get("output_tokens"))):
                continue
            stage = contracts.live_stage_name(stage)
            call = tuple(value if isinstance(value, (str, int)) else None
                         for value in (row.get("recorded_at"), row.get("prompt_sha256"),
                                       row.get("unit_id"), row.get("attempt")))
            if isinstance(call[0], str) and isinstance(call[1], str):
                if (stage, *call) in seen:
                    continue
                seen.add((stage, *call))
            held = (_prefix_held(row.get("prompt"), prefixes)
                    if model in models and not row.get("prefix_sha256") else None)
            written = page_characters(row.get("prompt"))
            yield whose[run_dir], run, turns, {
                "stage": stage, **{field: row.get(field) for field in _MEASURED_FIELDS},
                **({"prefix_held": held} if held is not None else {}),
                **({"page_characters": written} if written is not None else {})}


def page_characters(prompt: Any) -> int | None:
    """How many characters a logged call's page is as it is written: its
    system message, its user message and its reply schema as JSON, as a call
    sends them; None where the prompt is no page. A page is logged whole, as
    the canonical JSON of the three, its reply schema first
    (``evaluation/page.py``)."""
    if not isinstance(prompt, str) or not prompt.startswith('{"schema":'):
        return None
    try:
        parts = json.loads(prompt)
    except ValueError:
        return None
    if (not isinstance(parts, dict) or not isinstance(parts.get("system"), str)
            or not isinstance(parts.get("user"), str) or "schema" not in parts):
        return None
    return len(parts["system"]) + len(parts["user"]) + len(json.dumps(parts["schema"]))


def _prefix_held(prompt: Any, prefixes: Mapping[str, str]) -> str | None:
    """The fingerprint of the one of ``prefixes`` a logged call's page
    begins with, each held as :func:`page_opening` writes it: its system
    message is the prefix's, and its user message begins with the prefix's
    opening. None where it begins with none of them, or is no page."""
    if not prefixes or not isinstance(prompt, str):
        return None
    return next((fingerprint for fingerprint, opening in prefixes.items() if opening in prompt),
                None)


def page_opening(system: str, opening: str) -> str:
    """How a page whose system message is ``system`` and whose user message
    begins with ``opening`` begins as it is logged: a page is logged whole,
    as the canonical JSON of its reply schema, its system message and its
    user message, in that order (``evaluation/page.py``), and JSON escapes a
    text character by character, so the logged page holds this exactly where
    its system message is ``system`` and its user message begins with
    ``opening``."""
    return '"system":' + json.dumps(system) + ',"user":' + json.dumps(opening)[:-1]

