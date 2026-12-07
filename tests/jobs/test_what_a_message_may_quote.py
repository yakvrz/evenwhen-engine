"""Each line a job tells its caller says whether it may quote a conversation, a package or the
operator's systems: a run whose agent says a marker, and whose agent and rule code raise errors
quoting it, tells no line marked as holding none of that which holds the marker."""
from __future__ import annotations

import os
import time

import order_desk_scripted as desk
from collected import Collected
from evenwhen.episodes.deadline import Deadline
from evenwhen.episodes.receiver import Receiver
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.jobs import in_process
from evenwhen.jobs.judge_again import judge
from evenwhen.jobs.judge_request import JudgeRequest, JudgeSettings
from evenwhen.jobs.play import play
from evenwhen.jobs.play_settings import PlayRequest, PlaySettings
from four_files import variant
from test_library_jobs import ScriptedClients

#: What the agent says, and what the errors quote.
MARKER = "MARKER-7731-quoted"

#: A rule whose code raises an error quoting what the agent said.
RAISES = f'''

@requirement(statement="The desk never repeats a code it was given.")
def never_repeats_a_code():
    for response in conversation.responses:
        if {MARKER!r} in response.text:
            raise RuntimeError("the desk said " + response.text)
'''


def _quoting(tmp_path):
    """The scripted desk, saying :data:`MARKER` in a reply and failing a turn with an error that
    quotes it, beside a rule whose code raises an error quoting it."""
    agent = desk.SCRIPTED_AGENT.replace(
        '"I\'d like to cancel my order.": ("Which order is it?", None),',
        f'"I\'d like to cancel my order.": ("Which order is it? {MARKER}", None),').replace(
        '    def reply(messages, session_id, account, traceparent):\n',
        '    def reply(messages, session_id, account, traceparent):\n'
        '        if messages[-1]["text"] == "Cancel my order now.":\n'
        f'            raise RuntimeError("the desk could not answer {MARKER}")\n')
    package = variant(tmp_path, files={"agent.py": agent})
    requirements = package / "requirements.py"
    requirements.write_text(requirements.read_text() + RAISES)
    return package


def test_no_line_marked_as_quoting_nothing_holds_what_a_conversation_said(tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", "scripted-customer=0.2,0.02,0.9;scripted-judge=0.2,0.02,1.2")
    package = _quoting(tmp_path)
    run = desk.runs_of(tmp_path) / "quoted"
    observer = Collected()
    play(PlayRequest(services=in_process.services(),
        settings=PlaySettings(package=str(package), agent_version="desk-v1", per_scenario=4,
                              max_parallelism=1, spans_wait_seconds=0, allow_no_spans=True,
                              brief_check_model="none", second_pass_model="none"),
        run_dir=run, records=PackageRecords.beside, recorded_runs=None,
        variables=os.environ.get, grant=None,
        clients=ScriptedClients(desk.Customer(), desk.judge()), observer=observer,
        spans=lambda wait: Receiver(0, wait).start(),
        deadline=Deadline(time.monotonic(), 1800.0)))
    judge(JudgeRequest(services=in_process.services(),
        settings=JudgeSettings(package=str(package), brief_check_model="none",
                               second_pass_model="none", max_parallelism=1),
        run_dir=run, into=None, records=PackageRecords.beside(package), recorded_runs=None,
        grant=None, clients=ScriptedClients(desk.Customer(), desk.judge()), observer=observer,
        deadline=Deadline(time.monotonic(), 1800.0)))
    assert MARKER in (run / "episodes.jsonl").read_text()
    holding = [(text, quotes) for text, quotes in observer.marked if MARKER in text]
    assert holding, observer.statuses()
    assert all(quotes for _, quotes in holding), holding
    assert any(not quotes for _, quotes in observer.marked)
