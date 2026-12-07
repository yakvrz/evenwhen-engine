"""``show``, ``export``, ``label`` and ``approve`` called as library functions, with nothing
imported from the command line: a scripted run played and judged through the jobs, then shown,
exported, its pairs chosen and one of its flags marked, and its package approved with the run
behind it. None of those jobs loads a module of ``cli/``."""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import order_desk_scripted as desk
from collected import Collected
from evenwhen.core.contracts import BREACH, COUNTERPART_STAGE
from evenwhen.episodes.deadline import Deadline
from evenwhen.episodes.receiver import Receiver
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.jobs import in_process, reading_pages
from evenwhen.jobs.approve import ApproveRequest, approve
from evenwhen.jobs.export import ExportRequest, export
from evenwhen.jobs.label import ChooseRequest, MarkRequest, PairChoice, choose_pairs, mark_flag
from evenwhen.jobs.play import play
from evenwhen.jobs.play_settings import PlayRequest, PlaySettings
from evenwhen.jobs.show import NotShown, ShowRequest, show
from evenwhen.package.loader import load
from tree import SRC

#: The jobs the command line's checking and labelling commands call.
JOBS = ("evenwhen.jobs.show", "evenwhen.jobs.export", "evenwhen.jobs.label",
        "evenwhen.jobs.approve")


class ScriptedClients:
    """The scripted customer as the simulated user, and the scripted judge for every judging
    stage."""

    def __init__(self) -> None:
        self.judge = desk.judge()

    def text(self, stage, model):
        return desk.Customer() if stage == COUNTERPART_STAGE else self.judge

    def live_caller(self, model):
        raise AssertionError("the order desk plays no spoken conversation")

    def transcriber(self, model):
        raise AssertionError("the order desk plays no spoken conversation")

    def missing_key(self, client):
        return None


@pytest.fixture(scope="module")
def judged(tmp_path_factory) -> dict[str, Path]:
    """The scripted order desk, played and judged through the play job."""
    tmp_path = tmp_path_factory.mktemp("checking")
    package = desk.package(tmp_path)
    run = desk.runs_of(tmp_path) / "first"
    played = play(PlayRequest(services=in_process.services(),
        settings=PlaySettings(package=str(package), agent_version="desk-v1", per_scenario=4,
                              max_parallelism=1, spans_wait_seconds=0, allow_no_spans=True,
                              brief_check_model="none", second_pass_model="none"),
        run_dir=run, records=PackageRecords.beside, recorded_runs=run.parent.parent,
        variables=os.environ.get, grant=None, clients=ScriptedClients(), observer=Collected(),
        spans=lambda wait: Receiver(0, wait).start(),
        deadline=Deadline(time.monotonic(), 1800.0)))
    assert not played.failed
    return {"root": tmp_path, "package": package, "run": run}


def test_no_checking_job_loads_the_command_line():
    imported = subprocess.run(
        [sys.executable, "-c", "import importlib, sys\n"
                               f"for name in {JOBS!r}: importlib.import_module(name)\n"
                               "print(sorted(m for m in sys.modules if m.startswith("
                               "'evenwhen.cli')))"],
        capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(SRC.parent)},
        timeout=120)
    assert imported.returncode == 0, imported.stderr
    assert imported.stdout.strip() == "[]"
    tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    assert not [node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
                and (node.module or "").startswith("evenwhen.cli")]


def test_show_gives_a_run_its_conversation_and_what_it_cannot_show(judged):
    told = Collected()
    summary = show(ShowRequest(run=str(judged["run"]), observer=told))
    assert summary.data["judged"] and len(summary.data["conversations"]) == 4
    assert summary.text.startswith(f"run              {summary.data['run_id']}\n")
    first = summary.data["conversations"][0]["conversation_id"]
    one = show(ShowRequest(run=str(judged["run"]), observer=told, conversation=first[:8]))
    assert one.data["conversation_id"] == first and one.data["transcript"]
    assert one.text.startswith(f"conversation  {first}\n")
    with pytest.raises(NotShown, match="has no spoken conversations"):
        show(ShowRequest(run=str(judged["run"]), observer=told, metrics=True))


def test_export_writes_a_record_its_check_passes(judged, tmp_path):
    exported = export(ExportRequest(run=str(judged["run"]), out=str(tmp_path / "record"),
                                    observer=Collected(), package=str(judged["package"])))
    assert exported.report == "run/report.json" and not exported.package_left_out
    assert not exported.withheld
    checked = subprocess.run([sys.executable, "-I", "-S", str(tmp_path / "record" / "check.py")],
                             capture_output=True, text=True, timeout=120)
    assert checked.returncode == 0, checked.stdout


def test_label_chooses_pairs_and_marks_a_flag(judged, tmp_path):
    table = tmp_path / "labels.jsonl"
    chosen = choose_pairs(ChooseRequest(reading_pages=reading_pages.written, package=str(judged["package"]), runs=[str(judged["run"])],
                                        table=table, observer=Collected(),
                                        choice=PairChoice(every=True)))
    assert chosen["pairs"] > 0 and chosen["table"] == str(table)
    report = json.loads((judged["run"] / "report.json").read_text(encoding="utf-8"))
    conversation, rule = next((one["conversation_id"], row["requirement"])
                              for one in report["conversations"]
                              for row in one["requirements"] if row["outcome"] == BREACH)
    told = Collected()
    marked = mark_flag(MarkRequest(runs=[str(judged["run"])], conversation=conversation[:8],
                                   rule=rule, mark="confirmed", by="Dana Reyes",
                                   observer=told, labels=str(table)))
    assert marked == {"table": str(table), "run": str(judged["run"]),
                      "conversation": conversation, "rule": rule, "mark": "confirmed",
                      "by": "Dana Reyes"}
    assert "recorded Dana Reyes's label" in told.statuses()


def test_approve_records_the_version_with_the_run_behind_it(judged):
    fingerprint = load(str(judged["package"]), with_dry_run=False).sha256()
    approved = approve(ApproveRequest(package=str(judged["package"]), fingerprint=fingerprint,
                                      by="Dana Reyes", observer=Collected(),
                                      root=str(judged["root"])))
    assert approved.approval["package"] == fingerprint
    assert [Path(one).resolve() for one in approved.behind["runs"]] == [judged["run"].resolve()]
    assert approved.kept.is_file()
