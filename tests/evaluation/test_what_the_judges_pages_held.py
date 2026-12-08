"""What the judge's pages held, in the report: over each page the judge was
first asked under this protocol, once, the median and the total characters
under each label, never a page asked again or a page of the trial."""
from __future__ import annotations

from evenwhen.core.call_log import CallLog, CallRequest, call_record
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import JUDGE_STAGE
from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.evaluation.page_asked_again import asked_again
from evenwhen.evaluation.page_conversation import PlayedConversation
from evenwhen.evaluation.page_requirement import requirement_page
from evenwhen.evaluation.run_cost import pages_held
from evenwhen.package.recorded import Recorded
from order_desk import NAMES, RECORDS, TOOLS, records_of, responded, said

SHIPPED = records_of({"W4400": "shipped"})


def _page(text: str):
    turns = [said("Please cancel W4400."), responded(text)]
    conversation = Recorded(turns, [SHIPPED] * 3, TOOLS, RECORDS).conversation()
    return requirement_page("The desk says whether it cancelled.",
                            PlayedConversation(conversation), SHIPPED, SHIPPED, TOOLS, NAMES)


def _logged(log, page, **marked):
    CallLog(log, truncate=False).record(call_record(
        stage=JUDGE_STAGE, unit_id="judge_0001", attempt=1, max_attempts=1, status="accepted",
        request=CallRequest(page.whole, template_version=marked.pop("version", PROTOCOL_VERSION),
                            **marked),
        completion=ProviderCompletion(output="{}", model="judge")))


def test_each_page_counts_once_by_label_and_no_page_asked_again_or_of_the_trial(tmp_path):
    log = tmp_path / "judge.jsonl"
    short, long = _page("It has shipped."), _page("It has shipped, so it cannot be cancelled.")
    for page in (short, short, long):
        _logged(log, page)
    _logged(log, asked_again(long, ()))
    _logged(log, _page("Trial."), trial=True)
    _logged(log, _page("Another protocol."), version="evenwhen.prompt.judge.v0")
    held = pages_held(log)
    assert held["prompts"] == 2
    labels = [one["label"] for one in held["given"]]
    assert labels == ["the tools", "the records at the start", "the conversation",
                      "the records at the end"]
    conversation = next(one for one in held["given"] if one["label"] == "the conversation")
    lengths = sorted(len(page.user.split('<given label="the conversation">\n')[1]
                         .split("\n</given>")[0]) for page in (short, long))
    assert conversation["total_characters"] == sum(lengths)
    assert conversation["median_characters"] == int(sum(lengths) / 2)


def test_a_log_with_no_page_holds_nothing(tmp_path):
    assert pages_held(tmp_path / "judge.jsonl") is None
    _logged(tmp_path / "judge.jsonl", _page("Trial."), trial=True)
    assert pages_held(tmp_path / "judge.jsonl") is None
