"""A run of the scripted order desk played through the library, and its report."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from collected import Collected
from evenwhen.episodes.deadline import Deadline
from evenwhen.episodes.receiver import Receiver
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.jobs import in_process
from evenwhen.jobs.play_settings import PlayRequest, PlaySettings
from test_library_jobs import ScriptedClients


def _request(package: Path, run: Path, clients: ScriptedClients, **given) -> PlayRequest:
    settings = given.pop("settings", {})
    given.setdefault("deadline", Deadline(time.monotonic(), 1800.0))
    given.setdefault("services", in_process.services())
    return PlayRequest(
        settings=PlaySettings(package=str(package), agent_version="desk-v1", per_scenario=4,
                              max_parallelism=1, spans_wait_seconds=0, allow_no_spans=True,
                              brief_check_model="none", second_pass_model="none", **settings),
        run_dir=run, records=PackageRecords.beside, recorded_runs=run.parent.parent,
        variables=os.environ.get, grant=None, clients=clients, observer=Collected(),
        spans=lambda wait: Receiver(0, wait).start(), **given)


def _report(run: Path) -> dict:
    return json.loads((run / "report.json").read_text())


def _without_prompts(value):
    """``value`` without the fingerprint of any prompt it names."""
    if isinstance(value, dict):
        return {key: _without_prompts(one) for key, one in value.items()
                if key not in ("asked", "prompt_sha256")}
    if isinstance(value, list):
        return [_without_prompts(one) for one in value]
    return value
