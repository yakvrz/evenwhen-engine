"""Each conversation of a run is built once for a judging pass and the estimate before it,
and each of its pages is written once, whichever requirement asks it. The pages are the
same, byte for byte, as a page written alone on a conversation built for it."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

import order_desk_run as desk
from deadline_run import command, package_of, price_and_shorten
from evenwhen.cli import judge as judge_cli
from evenwhen.core.data import read_jsonl
from evenwhen.evaluation.page import whole_of
from evenwhen.evaluation.page_conversation import PlayedConversation
from evenwhen.evaluation.page_requirement import EpisodeEvidence, requirement_page
from evenwhen.evaluation.run_conversations import conversations_of
from evenwhen.evaluation.trial import is_trial_page
from evenwhen.package.in_process import InProcess
from evenwhen.package.loaded import Package
from evenwhen.package.loader import load
from evenwhen.package.outcomes import by_code
from evenwhen.package.recorded import Recorded
from evenwhen.package.running import Run
from order_desk import NAMES, RECORDS, TOOLS, called, page_for_rule, records_of, responded, said

SCRIPTED = ("--judge-model", "scripted-judge", "--judge-reasoning-effort", "none")


@pytest.fixture(autouse=True)
def _priced(monkeypatch):
    price_and_shorten(monkeypatch)


def _unjudged(tmp_path: Path) -> Path:
    out = desk.runs_of(tmp_path) / "unjudged"
    ran = command(tmp_path, ["run", "--package", str(package_of(tmp_path)), "--out-dir", str(out),
                             "--agent-version", "desk-v1", "--per-scenario", "4",
                             "--max-parallelism", "1", "--otlp-port", "0",
                             "--spans-wait-seconds", "0", "--no-judge",
                             "--brief-check-model", "none", "--second-pass-model", "none"])
    assert desk.concluded(ran), ran["stderr"]
    return out


def test_a_judging_pass_writes_each_page_as_it_is_written_alone(tmp_path):
    out = _unjudged(tmp_path)
    answers = tmp_path / "answers.jsonl"
    answers.touch()
    judged = desk.judged_from(tmp_path, {"package": package_of(tmp_path), "out": out}, answers)
    assert judged["code"] == judge_cli.PAGES_PENDING, judged["stderr"]
    written = [whole_of(row) for row in read_jsonl(out / "prompts.jsonl")]
    written = [one for one in written if not is_trial_page(one)]
    package = load(package_of(tmp_path))
    alone = []

    def fresh(held) -> Recorded:
        return package.recorded(held.row, held.snapshots, held.run)

    for held in conversations_of(out).values():
        for requirement in package.requirements:
            if isinstance(by_code(requirement, fresh(held)), Run):
                alone.append(page_for_rule(requirement, fresh(held), package.names, package.requirements).whole)
    assert written and sorted(written) == sorted(alone)


def test_a_judge_builds_each_conversation_once_for_its_estimate_and_its_pass(tmp_path,
                                                                             monkeypatch):
    """Each conversation is built once, and the package's code reads it once, every rule run
    on it at once, for the estimate and the pass alike."""
    out = _unjudged(tmp_path)
    built: list[str] = []
    read: list[str] = []
    recorded, reading = Package.recorded, InProcess.read

    def counted(self, row, *arguments, **named):
        built.append(str(row["episode"]))
        return recorded(self, row, *arguments, **named)

    def read_counted(self, conversation, rules):
        read.append(str(conversation["row"]["episode"]))
        return reading(self, conversation, rules)

    monkeypatch.setattr(Package, "recorded", counted)
    monkeypatch.setattr(InProcess, "read", read_counted)
    ran = command(tmp_path, ["judge", "--package", str(package_of(tmp_path)), "--run", str(out),
                             "--brief-check-model", "none", "--second-pass-model", "none",
                             "--max-parallelism", "1", *SCRIPTED])
    assert desk.concluded(ran), ran["stderr"]
    episodes = [str(row["episode"]) for row in read_jsonl(out / "episodes.jsonl")]
    assert sorted(built) == sorted(read) == sorted(episodes)


#: A conversation under two sets of instructions, so a requirement given them is shown what
#: changed and one not given them isn't.
TURNS = [
    said("Please cancel A1."),
    responded("Shall I cancel A1?", instructions="Confirm before you cancel."),
    said("Yes."),
    responded("", called("cancel_order", {"order_id": "A1"}, {"outcome": "cancelled"}),
              instructions="Confirm before you cancel."),
    said("Bye."),
    responded("Goodbye.", instructions="Say what you did."),
]
PROCESSING, CANCELLED = records_of({"A1": "processing"}), records_of({"A1": "cancelled"})
SNAPSHOTS = [PROCESSING, PROCESSING, CANCELLED, CANCELLED, CANCELLED]
ASKED = [("The desk cancels an order only once the customer says yes.", True),
         ("The desk says whether it cancelled.", False),
         ("The desk names the order it cancelled.", True)]


@pytest.mark.parametrize("order", [ASKED, ASKED[::-1]], ids=["given first", "not given first"])
def test_one_episodes_evidence_writes_each_requirements_page_as_written_alone(order):
    conversation = Recorded(TURNS, SNAPSHOTS, TOOLS, RECORDS).conversation()
    shared = EpisodeEvidence(PlayedConversation(conversation), PROCESSING, CANCELLED, TOOLS, NAMES,
                             instructions=True)
    pages = []
    for statement, instructions in order:
        alone = requirement_page(statement,
                                 PlayedConversation(Recorded(TURNS, SNAPSHOTS, TOOLS, RECORDS)
                                 .conversation()), PROCESSING, CANCELLED, TOOLS, NAMES,
                                 instructions=instructions)
        page = shared.page(statement, instructions=instructions)
        assert replace(page, schema=alone.schema) == alone
        pages.append(page)
    # Every page has the schema of a page given the instructions, which one of them is.
    assert all(page.schema == pages[0].schema for page in pages)
    assert "the instructions" in json.dumps(pages[0].schema)
