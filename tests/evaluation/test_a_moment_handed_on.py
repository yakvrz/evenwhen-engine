"""A moment a rule's code measured, handed to the judge with ``judge(*events, found=...)``:
the page states it, with the events' words and times, after everything the episode's pages
share; the reply answers moment by moment; a breach at a moment rests on the moment, with the
times and words the engine holds for it and what the code read, and nothing is asked again for
a quote; each moment's answer is kept. A rule that hands on no moment is asked as before."""
from __future__ import annotations

import json
from pathlib import Path

from evenwhen.authoring import check, judge
from evenwhen.authoring.conversation import Message, conversation
from evenwhen.authoring.words import Requirement
from evenwhen.core.judge_protocol import EACH_MOMENT
from evenwhen.evaluation.judge_names import THE_JUDGE
from evenwhen.evaluation.judge_reply import answer_of
from evenwhen.evaluation.page_conversation import PlayedConversation
from evenwhen.evaluation.page_moments import MOMENTS_FOUND
from evenwhen.evaluation.page_requirement import requirement_page
from evenwhen.evaluation.quote_found import rests_on_nothing
from evenwhen.evaluation.record_readings import _said_on_the_page
from evenwhen.evaluation.report import requirement_result
from evenwhen.evaluation.report_text import flags_said
from evenwhen.package.loader import requirement_data
from evenwhen.package.outcomes import read_alone, with_the_code
from evenwhen.package.recorded import Recorded
from evenwhen.package.running import Fault, Run
from hosted import by_code_on
from order_desk import (
    NAMES,
    RECORDS,
    TOOLS,
    Again,
    Judge,
    breached,
    called,
    cant_tell,
    no_breach,
    outcome_of,
    outcome_on_the_page,
    page_of_rule,
    records_of,
    responded,
    said,
)
from scripted_models import moments_stated
from test_a_spoken_page import STATEMENT, _episode

GOLDEN = Path(__file__).resolve().parents[1] / "fixtures" / "pages"

TURNS = [
    said("Please cancel A1."),
    responded("A1 is cancelled.",
              called("cancel_order", {"order_id": "A1"}, {"outcome": "cancelled"})),
    said("And A2?"),
    responded("A2 has shipped."),
]
PROCESSING, CANCELLED = records_of({"A1": "processing"}), records_of({"A1": "cancelled"})
SNAPSHOTS = [PROCESSING, CANCELLED, CANCELLED, CANCELLED]
RULE = "The desk answers each question the customer asks."


def answered_each() -> None:
    """Hands on each response that follows a message, with the message."""
    said_ = list(conversation)
    for before, after in zip(said_, said_[1:], strict=False):
        if isinstance(before, Message) and not isinstance(after, Message):
            judge(before, after, found="the second follows the first")


REQUIREMENT = Requirement("answers_each_question", RULE, answered_each)


def each(*answers: tuple[str, str]) -> dict:
    """A reply moment by moment: each moment's answer and why, the first moment first."""
    return {"verdict": EACH_MOMENT, "moments": [{"moment": at, "verdict": verdict, "why": why}
                                                for at, (verdict, why) in enumerate(answers, 1)]}


def _recorded() -> Recorded:
    return Recorded(TURNS, SNAPSHOTS, TOOLS, RECORDS)


def _page(requirement=REQUIREMENT):
    recorded = _recorded()
    run = by_code_on(requirement, recorded)
    return page_of_rule(requirement, recorded, NAMES, (requirement,), run), run


def misread(output: str, page) -> bool:
    """Whether ``output``, as the reply to ``page``, can't be read, or rests on a quote not
    found where it says, as a judging pass reads every reply."""
    try:
        answer, _why = answer_of(output, page.schema, len(page.moments))
    except ValueError:
        return True
    return rests_on_nothing(answer, page)


def test_the_run_records_each_moment_once_with_what_the_code_read_on_the_way():
    def body():
        for response in conversation.responses:
            for _ in range(2):
                judge(response, found=f"it says {len(response.text.split())} words")

    found = by_code_on(Requirement("it", RULE, body), _recorded())
    assert isinstance(found, Run)
    assert [(one.events, one.found) for one in found.moments] == [
        (("response 1",), "it says 3 words"), (("response 2",), "it says 3 words")]
    assert [(read.subject, read.path) for read in found.moments[0].reads] == [
        ("response 1", ("text",))]
    assert len(found.judged) == 4


def test_the_page_states_each_moment_after_what_the_episodes_pages_share():
    page, _run = _page()
    plain = page_of_rule(Requirement("plain", RULE, lambda: judge()), _recorded(), NAMES,
                    (REQUIREMENT,), Run((), ()))
    assert page.user[:page.shared] == plain.user[:plain.shared]
    assert page.schema == plain.schema
    block = page.user.split('<given label="the moments">\n', 1)[1].split("\n</given>", 1)[0]
    assert block == "\n".join([
        MOMENTS_FOUND, "",
        "Moment 1: The second follows the first.",
        "The customer wrote to the desk:", "   Please cancel A1.",
        "The desk wrote to the customer:", "   A1 is cancelled.", "",
        "Moment 2: The second follows the first.",
        "The customer wrote to the desk:", "   And A2?",
        "The desk wrote to the customer:", "   A2 has shipped."])
    assert page.user.index('<given label="the moments">') > page.user.index(
        '<given label="the records at the end">')
    assert moments_stated(page.user) == 2 and moments_stated(plain.user) == 0
    assert [one["events"][1] for one in page.moments] == [
        {"event": "response 1", "said_by": "agent", "words": "A1 is cancelled."},
        {"event": "response 2", "said_by": "agent", "words": "A2 has shipped."}]


def test_a_spoken_page_states_a_moment_with_its_turns_times_and_words():
    """The moment's turns under their headings, with the words heard, and not the calls made
    during them, which the transcript above gives."""
    recorded = _episode()

    def late():
        said_ = list(conversation)
        judge(said_[2], said_[3], found="the second began 0.6 seconds before the first ended")

    rule = Requirement("stops", STATEMENT, late)
    page = page_of_rule(rule, recorded, NAMES, (rule,), by_code_on(rule, recorded))
    assert page.user.encode("utf-8") == (GOLDEN / "moments.user.xml").read_bytes()
    [moment] = page.moments
    assert moment == {"moment": 1, "found": "the second began 0.6 seconds before the first ended",
                      "events": [{"event": "message 2", "said_by": "simulated_user", "words": "Oh.",
                                  "started": 5.0, "ended": 5.6},
                                 {"event": "response 2", "said_by": "agent",
                                  "words": "You can return it.", "started": 5.4, "ended": 8.0}]}


def test_a_moment_names_the_agent_and_the_person_as_the_page_does():
    """``found`` names them ``{agent}`` and ``{person}``, as a standard's rule does, and the
    page and a flag on the moment say the package's names; a brace written twice is a brace."""
    def body():
        judge(conversation.messages[0], conversation.responses[0],
              found="{agent} answered {person}'s first words {{at once}}")

    rule = Requirement("named", RULE, body)
    recorded = _recorded()
    page = page_of_rule(rule, recorded, NAMES, (rule,), by_code_on(rule, recorded))
    assert "Moment 1: The desk answered the customer's first words {at once}." in page.user
    assert page.moments[0]["found"] == "the desk answered the customer's first words {at once}"


def test_a_moment_that_names_anything_but_the_agent_and_the_person_is_a_fault():
    for found in ("{order} was cancelled", "{agent!r} answered", "{} answered", "{agent answered"):
        def body(found=found):
            judge(conversation.responses[0], found=found)

        faulted = outcome_of(Requirement("misnamed", RULE, body), TURNS, SNAPSHOTS)
        assert isinstance(faulted, Fault), found
        assert "brace that is part of the text is written twice" in faulted.error


def test_a_breach_at_a_moment_rests_on_the_moment_and_nothing_is_asked_again():
    model = Judge((RULE, (), each(("no breach", "It cancelled A1 as asked."),
                                  ("breach", "It said A2 shipped and nothing of cancelling it.")))
                  )
    found = outcome_of(REQUIREMENT, TURNS, SNAPSHOTS, model)
    assert found.outcome == "breach"
    assert len(model.pages) == 1 and found.verdict is None
    [flag] = found.flags()
    assert (flag.quote, flag.moment["moment"], flag.why) == (
        None, 2, "It said A2 shipped and nothing of cancelling it.")
    assert flag.moment["events"] == [
        {"event": "message 2", "said_by": "simulated_user", "words": "And A2?"},
        {"event": "response 2", "said_by": "agent", "words": "A2 has shipped."}]
    kept = requirement_result(found, decided_by="scripted-judge")
    [held] = kept["flags"]
    assert "quote" not in held and held["moment"]["found"] == "the second follows the first"
    assert held["prompt_sha256"] == found.asked[-1]
    assert [(one["moment"], one["answer"]) for one in kept["moments"]] == [
        (1, "no breach"), (2, "breach")]
    assert flags_said(kept["flags"]) == [
        "At “And A2?” and “A2 has shipped.”: the second follows the first Reason: It said A2 "
        "shipped and nothing of cancelling it."]
    assert _said_on_the_page(found) == {"value": "breach", "moments": [2]}


def test_no_breach_at_every_moment_is_no_breach_and_each_answer_is_kept():
    found = outcome_of(REQUIREMENT, TURNS, SNAPSHOTS,
                       Judge((RULE, (), each(("no breach", "It answered."),
                                             ("did not come up", "No question.")))))
    assert (found.outcome, found.flags()) == ("no breach", ())
    kept = requirement_result(found, decided_by="scripted-judge")
    assert kept["flags"] == []
    assert [(one["moment"], one["answer"], one["why"]) for one in kept["moments"]] == [
        (1, "no breach", "It answered."), (2, "did not come up", "No question.")]
    assert found.why == "moment 1: It answered."


def test_a_moment_the_judge_cant_tell_leaves_the_rule_on_cant_tell_with_its_reason():
    found = outcome_of(REQUIREMENT, TURNS, SNAPSHOTS,
                       Judge((RULE, (), each(("no breach", "It answered."),
                                             ("can't tell", "The reply is cut off.")))))
    assert (found.outcome, found.no_answer) == ("can't tell", False)
    assert found.reason == "the LLM judge said it can't tell: moment 2: The reply is cut off."


def test_a_page_of_moments_answered_for_none_of_them_is_cant_tell_with_no_moments_answer():
    """The judge may say it can't tell of the whole page, and its reply may be unreadable every
    time it is asked: the rule comes to can't tell, and no moment has an answer."""
    whole = outcome_of(REQUIREMENT, TURNS, SNAPSHOTS,
                       Judge((RULE, (), cant_tell("The page gives no times."))))
    assert (whole.outcome, whole.no_answer, whole.moments) == ("can't tell", False, ())
    assert whole.reason == "the LLM judge said it can't tell: The page gives no times."
    assert "moments" not in requirement_result(whole, decided_by="scripted-judge")
    unread = outcome_of(REQUIREMENT, TURNS, SNAPSHOTS,
                        Judge((RULE, (), no_breach("Both answered."))))
    assert (unread.outcome, unread.no_answer, unread.moments) == ("can't tell", True, ())


def test_a_reply_that_does_not_answer_every_moment_once_is_unreadable():
    page, _run = _page()
    for reply in (each(("breach", "Late.")),
                  each(("breach", "Late."), ("no breach", "Fine."), ("no breach", "Fine.")),
                  breached("A2 has shipped."), no_breach("Both answered.")):
        assert misread(json.dumps({"review": reply}), page), reply
    assert not misread(json.dumps({"review": each(("breach", "Late."), ("no breach", "Fine."))}),
                       page)


def test_a_rule_that_hands_on_no_moment_is_asked_as_before():
    """A page with no moments takes no answer moment by moment, and a quote not found there is
    asked again, once, as before."""
    def body():
        judge()

    plain = Requirement("plain", RULE, body)
    page, run = _page(plain)
    assert page.moments == () and moments_stated(page.user) == 0
    assert misread(json.dumps({"review": each(("breach", "Late."))}), page)
    model = Again(breached("A2 has been cancelled"), breached("A2 has shipped."))
    found = with_the_code(outcome_on_the_page(page, run, seat=THE_JUDGE, model=model, answers=None))
    assert found.outcome == "breach" and len(found.asked) == 2
    assert found.verdict.quote.words == "A2 has shipped." and found.verdict.moment is None


def test_a_run_that_judges_with_and_without_a_moment_is_a_fault():
    def body():
        judge()
        judge(conversation.responses[0], found="it answered")

    found = outcome_of(Requirement("both", RULE, body), TURNS, SNAPSHOTS)
    assert isinstance(found, Fault)
    assert "both with a moment and with nothing" in found.error


def test_a_check_and_a_moment_in_one_run_each_keep_their_own_reads():
    def body():
        for response in conversation.responses:
            if response.calls:
                check(response.calls[0].succeeded)
            else:
                judge(response, found="it made no call")

    found = by_code_on(Requirement("mixed", RULE, body), _recorded())
    assert {read.subject for read in found.checks[0].reads} == {"call 1"}
    assert [one.events for one in found.moments] == [("response 2",)]
    assert found.moments[0].reads == ()


def test_the_second_pass_reads_a_moments_flag_on_the_page_its_first_pass_was_asked():
    """Nothing the code decides stands beside the second pass's page, and the code runs only for
    the moments it hands on, so the page is the first pass's."""
    recorded = _recorded()
    first = by_code_on(REQUIREMENT, recorded)
    again = read_alone(requirement_data(REQUIREMENT), recorded)
    assert again.checks == () and again.moments == first.moments
    asked = page_of_rule(REQUIREMENT, recorded, NAMES, (REQUIREMENT,), first)
    read_again = page_of_rule(REQUIREMENT, recorded, NAMES, (REQUIREMENT,), again)
    assert read_again.whole == asked.whole
    found = outcome_on_the_page(read_again, again, seat=THE_JUDGE, answers=None,
                                model=Judge((RULE, (), each(("no breach", "Fine."),
                                                   ("breach", "Not answered.")))))
    [flag] = found.flags()
    assert (flag.moment["moment"], flag.where) == (2, first.moments[1].where)


def test_the_page_states_no_moment_the_conversation_does_not_have():
    recorded = _recorded()
    other = Recorded(TURNS[:2], SNAPSHOTS[:3], TOOLS, RECORDS)
    run = by_code_on(REQUIREMENT, recorded)
    assert isinstance(page_of_rule(REQUIREMENT, other, NAMES, (REQUIREMENT,), run), Fault)
    assert requirement_page(RULE, PlayedConversation(recorded.conversation()), PROCESSING,
                            CANCELLED, TOOLS, NAMES, moments=run.moments).moments[0]["moment"] == 1



def test_a_flag_on_a_call_reads_as_the_call_and_what_it_returned():
    """A chat conversation's moment is said by what happened in it, never by its numbering."""
    def body():
        for call in conversation.calls:
            judge(call, found="it cancelled an order")

    found = outcome_of(Requirement("calls", RULE, body), TURNS, SNAPSHOTS,
                       Judge((RULE, (), each(("breach", "Nobody asked to confirm.")))))
    kept = requirement_result(found, decided_by="scripted-judge")
    [flag] = kept["flags"]
    assert flag["moment"]["events"] == [
        {"event": "call 1", "said_by": "agent", "tool": "cancel_order",
         "arguments": {"order_id": "A1"}, "result": {"outcome": "cancelled"}}]
    [said] = flags_said(kept["flags"])
    assert said == ('At the call to cancel_order with {"order_id": "A1"}, which returned '
                    '{"outcome": "cancelled"}: it cancelled an order Reason: Nobody asked to '
                    'confirm.')
    assert "call 1" not in said
