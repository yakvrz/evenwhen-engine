"""How an episode ended, as its row records it, and what that leaves of its
judging (`core/endings.py`) and its price (`core/pricing.py`): a conversation is held once the
agent has replied; it ends of its own accord, or the test cuts it off, at a
guard, on a failed turn of the agent's, or where a snapshot of the
operator's systems failed after the agent replied; what a requirement came
to on one truncated stands only where the rest of it could not change it,
and is otherwise not decided, what it came to kept set aside; and each way a
conversation ends is charged or not by the rule, for what ran: its simulated user's
replies, or on a call its seconds to the end of the last words said on it, and each
rule the LLM judge read, by the size of its prompt; and each requirement judged anew
on an episode is charged, or not, by what it last came to and was judged under. A
failure on Evenwhen's part, or on the operator's systems before the agent
replied, is never read here: it is played again."""
from __future__ import annotations

import pytest

from evenwhen.authoring.reply import AGENT_SENDER, COUNTERPART_SENDER
from evenwhen.core import contracts, endings
from evenwhen.core.contracts import (
    AMBIGUOUS,
    ATTRIBUTED_TO_EVENWHEN,
    ATTRIBUTED_TO_THE_AGENT,
    BREACH,
    CANT_TELL,
    DID_NOT_COME_UP,
    NO_BREACH,
)
from evenwhen.core.endings import (
    as_cut_off,
    call_seconds,
    calls_read,
    cut_off,
    held,
    how,
    most_replies,
    played,
    simulated_user_replies,
    stands,
)
from evenwhen.core.pricing import DEFAULT_RATES as RATES
from evenwhen.core.pricing import (
    JUDGING_CHANGED,
    LEFT_AMBIGUOUS,
    MODEL_NAMED,
    NEVER_REPLIED,
    NOT_JUDGED,
    NOT_TESTED,
    NOTHING_CHANGED,
    REPEATED_ITSELF,
    charge,
    charges,
    judged_again,
    judged_again_charge,
    judged_again_totals,
    price_usd,
    prompts_read,
    rates_of,
    with_model_cost,
)
from evenwhen.episodes import (
    ACCEPTED,
    COMPLETED,
    FAILED_STOP,
    NON_FAILURE_STOP_REASONS,
    SNAPSHOT_FAILED,
    TIME_LIMIT,
    TURN_LIMIT,
)
from evenwhen.evaluation import judge_setup
from evenwhen.package.page_labels import AT_THE_END


def test_the_file_check_py_carries_names_what_the_engine_names_as_the_engine_does():
    """``endings.py`` imports nothing of Evenwhen's, so it can stand beside
    ``check.py``: the names it reads a row and a report by are the engine's,
    written again, and every stop reason but a failure is an ending or a
    guard."""
    assert (endings.AGENT, endings.COUNTERPART) == (AGENT_SENDER, COUNTERPART_SENDER)
    assert endings.THE_AGENT == ATTRIBUTED_TO_THE_AGENT
    assert (endings.ACCEPTED, endings.COMPLETED, endings.FAILED, endings.SNAPSHOT_FAILED) == (
        ACCEPTED, COMPLETED, FAILED_STOP, SNAPSHOT_FAILED)
    assert sorted(endings.OF_ITS_OWN_ACCORD + endings.GUARDS) == sorted(
        NON_FAILURE_STOP_REASONS)
    assert (endings.BREACH, endings.CANT_TELL, endings.AMBIGUOUS) == (
        BREACH, CANT_TELL, AMBIGUOUS)
    assert endings.AT_THE_END == AT_THE_END
    assert endings.SETUP == judge_setup.SETUP


def _row(stop_reason, stopped_by=None, *, failed=None, seconds=None, replied=False,
         said=()):
    """An episode's row that stopped on ``stop_reason``, by ``stopped_by``'s
    turn, the agent having replied once where ``replied``; one whose last
    turn failed, charged to ``failed``; a call whose recordings last
    ``seconds``, on which ``said`` were said, each utterance ``(speaker,
    started, ended)``."""
    turns = [{"sender": COUNTERPART_SENDER, "status": ACCEPTED, "text": "Cancel W4400."}]
    if replied:
        turns.append({"sender": AGENT_SENDER, "status": ACCEPTED, "text": "Which order?",
                      **({"started": 2.0} if seconds is not None else {})})
    if failed is not None:
        turns.append({"sender": stopped_by, "status": "failed", "charged_to": failed})
    row = {"episode": "e1", "status": FAILED_STOP if failed else COMPLETED,
           "stop_reason": stop_reason, "stopped_by": stopped_by, "turns": turns}
    if seconds is not None:
        row["speech"] = {"recordings": {"agent": {"seconds": seconds},
                                        "counterpart": {"seconds": seconds - 0.25}},
                         "utterances": [{"speaker": speaker, "started": started,
                                         "ended": ended} for speaker, started, ended in said]}
    return row


def test_a_conversation_is_held_once_the_agent_has_replied():
    """In writing, a turn of the agent's accepted; on a call, an utterance
    of its, a turn with a start: the calls it made after its last words
    are a turn with none, and a turn of its that failed is no reply."""
    asked = {"sender": COUNTERPART_SENDER, "status": ACCEPTED, "text": "Cancel W4400."}
    replied = {"sender": AGENT_SENDER, "status": ACCEPTED, "text": "Which order?"}
    failed = {"sender": AGENT_SENDER, "status": "failed", "charged_to": ATTRIBUTED_TO_THE_AGENT}
    assert held({"turns": [asked, replied]})
    assert not held({"turns": [asked, failed]})
    assert not held({"turns": [asked]})
    call = {"speech": {"recordings": {}}}
    assert held({**call, "turns": [asked, {**replied, "started": 1.5}]})
    assert not held({**call, "turns": [asked, {**replied, "text": "", "started": None}]})
    # A call whose channel never opened keeps no recording, and no reply.
    assert not held({"turns": [failed]})


def test_a_conversation_is_played_once_held_and_a_call_once_its_line_opened():
    """A written conversation the agent never replied in, and a call whose line never opened,
    played nothing; a call the agent was silent on was played."""
    asked = {"sender": COUNTERPART_SENDER, "status": ACCEPTED, "text": "Cancel W4400."}
    replied = {"sender": AGENT_SENDER, "status": ACCEPTED, "text": "Which order?"}
    failed = {"sender": AGENT_SENDER, "status": "failed", "charged_to": ATTRIBUTED_TO_THE_AGENT}
    assert played({"turns": [asked, replied]})
    assert not played({"turns": [asked, failed]})
    assert not played({"turns": [failed]})
    assert played({"speech": {"recordings": {}}, "turns": [asked, failed]})


def test_a_conversation_that_ended_of_its_own_accord_is_not_cut_off():
    assert cut_off(_row("done", AGENT_SENDER)) is None
    assert cut_off(_row("silence", seconds=31.0)) is None
    assert cut_off(_row("hung_up", COUNTERPART_SENDER, seconds=31.0)) is None


def test_a_guard_or_a_failed_turn_of_the_agents_cuts_it_off_and_says_how_and_when():
    """Each way a conversation is truncated, by whose turn where a turn did,
    and on a call when, by its longer recording; each said as a clause."""
    cases = [
        (_row(TURN_LIMIT), {"by": TURN_LIMIT, "sender": None, "at": None},
         "the test stopped it at its turn limit"),
        (_row(TIME_LIMIT, seconds=600.0), {"by": TIME_LIMIT, "sender": None, "at": 600.0},
         "the test stopped the call at its time limit"),
        (_row("repeated", AGENT_SENDER),
         {"by": "repeated", "sender": AGENT_SENDER, "at": None},
         "the test stopped it when the agent repeated itself"),
        (_row("repeated", COUNTERPART_SENDER),
         {"by": "repeated", "sender": COUNTERPART_SENDER, "at": None},
         "the test stopped it when the simulated user repeated itself"),
        (_row(FAILED_STOP, AGENT_SENDER, failed=ATTRIBUTED_TO_THE_AGENT, seconds=12.5),
         {"by": FAILED_STOP, "sender": AGENT_SENDER, "at": 12.5},
         "a turn of the agent's failed"),
    ]
    for row, cut, said in cases:
        assert cut_off(row) == cut
        assert how(cut) == said


def test_a_failure_on_evenwhens_part_and_a_stop_reason_of_no_kind_are_refused():
    """A failure on Evenwhen's part is played again and never kept, so a row
    holding one was not written by the run; nor was one stopped on a reason
    the run does not give."""
    with pytest.raises(ValueError, match="A failure on Evenwhen's side is retried"):
        cut_off(_row(FAILED_STOP, COUNTERPART_SENDER, failed=ATTRIBUTED_TO_EVENWHEN))
    with pytest.raises(ValueError, match="neither a normal ending nor a test limit"):
        cut_off(_row("unplugged"))


CUT = {"by": TIME_LIMIT, "sender": None, "at": 600.0}
QUOTED = {"decided_by": "a judge", "quote": {"words": "W4400 is cancelled.",
                                             "in": "the conversation"}, "said_by": "agent"}
OMITTED = {"decided_by": "a judge", "omitted": "asking the customer to confirm"}
CHECKED = {"decided_by": "code", "reads": []}


def _result(outcome, *flags, **more):
    return {"requirement": "r", "outcome": outcome, "decided_by": "a judge",
            "flags": list(flags), "asked": ["0" * 64], **more}


def test_what_stands_on_a_conversation_cut_off_is_what_the_rest_could_not_change():
    """A breach a model found quoting what came before the stop, an
    ambiguity, a fault and an outcome whose page is not answered yet stand.
    A breach by omission, one code found, held, did not come up and
    on can't tell are not decided, since the rest might have changed them."""
    standing = [_result(BREACH, QUOTED), _result(AMBIGUOUS),
                _result(None, fault={"error": "KeyError: 'x'", "where": "requirements.py:3"}),
                _result(None, pending=True)]
    not_decided = [_result(BREACH, OMITTED), _result(BREACH, CHECKED, decided_by="code"),
                   _result(NO_BREACH), _result(DID_NOT_COME_UP),
                   _result(CANT_TELL, reason="the LLM judge said it can't tell: nothing")]
    for result in standing:
        assert stands(result)
        assert as_cut_off(result, CUT) == result
    for result in not_decided:
        assert not stands(result)
        assert as_cut_off(result, CUT) == {
            "requirement": "r", "outcome": CANT_TELL, "decided_by": "code",
            "reason": "the conversation was truncated: the test stopped the call at its time "
                      "limit, so the rest of it might have changed this answer",
            "flags": [], "asked": [], "set_aside": result}
    for result in standing + not_decided:
        assert as_cut_off(result, None) == result


#: What a check of the code may read, as a flag keeps it.
NAME_OF_CALL_1 = {"subject": "call 1", "path": ["name"], "value": "cancel_order"}
NAME_OF_CALL_2 = {"subject": "call 2", "path": ["name"], "value": "look_up_order"}
ARGUMENT_OF_CALL_1 = {"subject": "call 1", "path": ["arguments", "order_id"], "value": "W4400"}
STATUS_BEFORE = {"subject": "the records before response 1", "path": ["orders", 0, "status"],
                 "value": "shipped"}
STATUS_AT_THE_END = {"subject": AT_THE_END, "path": ["orders", 0, "status"],
                     "value": "cancelled"}


def _checked(*reads):
    return {"decided_by": "code", "where": "requirements.py:9", "reads": list(reads)}


@pytest.mark.parametrize("cut", [
    {"by": TURN_LIMIT, "sender": None, "at": None},
    {"by": "repeated", "sender": AGENT_SENDER, "at": None},
    {"by": "repeated", "sender": COUNTERPART_SENDER, "at": None},
    {"by": SNAPSHOT_FAILED, "sender": None, "at": None},
    {"by": FAILED_STOP, "sender": AGENT_SENDER, "at": None},
])
def test_a_check_that_read_what_a_call_did_keeps_its_breach_however_the_conversation_stopped(cut):
    """A later turn cannot undo a call that was made, so a check that read more of it
    than its name stands, whatever else it read but the records at the end."""
    for reads in ((NAME_OF_CALL_1, ARGUMENT_OF_CALL_1),
                  (ARGUMENT_OF_CALL_1,),
                  (NAME_OF_CALL_2, NAME_OF_CALL_1, ARGUMENT_OF_CALL_1, STATUS_BEFORE),
                  ({"subject": "call 1", "path": ["succeeded"], "value": False},),
                  ({"subject": "call 1", "path": ["arguments"], "items": 40},)):
        result = _result(BREACH, _checked(*reads), decided_by="code")
        assert stands(result)
        assert as_cut_off(result, cut) == result


@pytest.mark.parametrize("reads", [
    (),
    (NAME_OF_CALL_1,),
    (NAME_OF_CALL_1, NAME_OF_CALL_2),
    (STATUS_BEFORE,),
    (STATUS_AT_THE_END,),
    (NAME_OF_CALL_1, ARGUMENT_OF_CALL_1, STATUS_AT_THE_END),
    ({"subject": "response 1", "path": ["text"], "value": "Cancelled."},),
], ids=["no read", "the name of one call", "the names of two calls", "the records before",
        "the records at the end", "a call and the records at the end", "a response"])
def test_any_other_check_leaves_its_breach_not_decided(reads):
    """A check that read only call names may have looked for a call that was not there,
    one that read the records at the end is on an end state a later turn might have
    changed, and one that read no call rests on no act."""
    result = _result(BREACH, _checked(*reads), decided_by="code")
    assert not stands(result)
    assert as_cut_off(result, CUT)["set_aside"] == result


def test_one_flag_that_read_what_a_call_did_is_enough_for_the_breach_to_stand():
    result = _result(BREACH, _checked(NAME_OF_CALL_1),
                     _checked(NAME_OF_CALL_1, ARGUMENT_OF_CALL_1), decided_by="code")
    assert stands(result)


def test_the_calls_a_check_read_are_numbered_as_its_record_numbers_them():
    assert calls_read(_checked(NAME_OF_CALL_2, NAME_OF_CALL_1, ARGUMENT_OF_CALL_1,
                               STATUS_BEFORE)) == {2: False, 1: True}
    assert calls_read(_checked(ARGUMENT_OF_CALL_1, STATUS_AT_THE_END)) == {}
    assert calls_read({"decided_by": "a judge"}) == {}


def test_a_breach_quoting_anything_but_the_agents_own_turns_is_not_decided():
    """Truncated, a model's breach stands only on what the agent said or a
    call it made: one quoting the simulated user's words, words of the
    conversation in no one's turn, the records, the instructions or a
    reference is not decided, its reason saying what the quote rests on."""
    elsewhere = [
        ({**QUOTED, "said_by": "counterpart"}, "the simulated user's words"),
        ({**QUOTED, "said_by": None}, "words in the conversation that aren't in anyone's turn"),
        ({"decided_by": "a judge", "quote": {"words": "status: cancelled",
                                             "in": "the records at the end"}},
         "the records at the end"),
        ({"decided_by": "a judge", "quote": {"words": "Cancel only processing orders.",
                                             "in": "the instructions"}}, "the instructions"),
        ({"decided_by": "a judge", "quote": {"words": "A shipped order is returned.",
                                             "in": "the policy"}}, "the policy"),
    ]
    for flag, rests_on in elsewhere:
        result = _result(BREACH, flag)
        assert not stands(result)
        assert as_cut_off(result, CUT)["reason"] == (
            "the conversation was truncated: the test stopped the call at its time limit, and the "
            f"flag found before the stop quotes {rests_on}, not what the agent said or a call it "
            "made, so the rest of it might have changed this answer")


FOLLOWED, LEFT, UNTOLD = ({"followed": True}, {"followed": False, "why": "It asked first."},
                          {"followed": None, "reason": "the brief check could not tell"})
#: A departure from the brief, and whether the conversation still reached
#: the situation the brief is built around: it did, it did not, and the
#: check could not tell. ``LEFT`` is one read under a brief protocol that
#: did not ask.
_SITUATION = {"in": "the conversation", "words": "Can I cancel it?"}
STILL_REACHED = {**LEFT, "reached": True, "reached_quote": _SITUATION}
NOT_REACHED = {**LEFT, "reached": False}
REACH_UNTOLD = {**LEFT, "reached": None, "reason": "the brief check could not tell"}
def _charged(row, **given) -> tuple[bool, str | None]:
    made = charge(row, RATES, **given)
    return made["charged"], made.get("why")


#: What each of a conversation's endings can be read with, as a brief check.
EVERY_READING = ({}, {"brief": FOLLOWED}, {"brief": LEFT}, {"brief": UNTOLD},
                 {"brief": STILL_REACHED}, {"brief": REACH_UNTOLD})
#: A call that ran to its time limit.
TIMED_OUT = {"seconds": 180.0, "replied": True,
             "said": ((COUNTERPART_SENDER, 0.5, 3.0), (AGENT_SENDER, 3.5, 179.0))}


def test_a_conversation_in_writing_the_agent_never_replied_on_is_not_charged():
    for row in (_row(FAILED_STOP, AGENT_SENDER, failed=ATTRIBUTED_TO_THE_AGENT), _row(TURN_LIMIT)):
        assert _charged(row) == (False, NEVER_REPLIED)


def test_a_conversation_in_writing_not_yet_judged_is_not_charged():
    assert _charged(_row("done", AGENT_SENDER, replied=True), judged=False) == (False, NOT_JUDGED)


def test_a_call_that_ended_is_charged_its_seconds_the_agent_silent_failing_or_not_yet_judged():
    """Evenwhen's service charges a call's seconds once it has conducted it."""
    silent = _row(TIME_LIMIT, seconds=600.0, said=((COUNTERPART_SENDER, 0.5, 3.0),))
    failed = _row(FAILED_STOP, AGENT_SENDER, failed=ATTRIBUTED_TO_THE_AGENT, seconds=4.0,
                  said=((COUNTERPART_SENDER, 0.5, 3.25),))
    for row, given in ((silent, {}), (failed, {}),
                       (_row("done", AGENT_SENDER, replied=True, seconds=6.0,
                             said=((COUNTERPART_SENDER, 0.5, 1.5), (AGENT_SENDER, 2.0, 5.5))),
                        {"judged": False})):
        made = charge(row, RATES, **given)
        assert made["charged"] and made["seconds"] == call_seconds(row) > 0
        assert made["price_usd"] == price_usd(RATES, seconds=call_seconds(row))


def test_a_simulated_user_that_repeated_itself_is_not_charged():
    for reading in EVERY_READING:
        assert _charged(_row("repeated", COUNTERPART_SENDER, replied=True), **reading) == (
            False, REPEATED_ITSELF)


def test_a_simulated_user_that_left_its_brief_and_never_reached_the_situation_is_not_charged():
    """However the conversation ended, the turn limit and the time limit among them."""
    for row in (_row("done", AGENT_SENDER, replied=True), _row(TURN_LIMIT, replied=True),
                _row(TIME_LIMIT, **TIMED_OUT), _row("repeated", AGENT_SENDER, replied=True),
                _row(FAILED_STOP, AGENT_SENDER, failed=ATTRIBUTED_TO_THE_AGENT, replied=True)):
        assert _charged(row, brief=NOT_REACHED) == (False, NOT_TESTED)


def test_a_never_replied_or_an_unjudged_conversation_says_so_before_anything_else():
    assert _charged(_row(TURN_LIMIT), brief=NOT_REACHED) == (False, NEVER_REPLIED)
    assert _charged(_row("done", AGENT_SENDER, replied=True), brief=NOT_REACHED,
                    judged=False) == (False, NOT_JUDGED)


@pytest.mark.parametrize("row", [
    _row("done", AGENT_SENDER, replied=True),
    _row(TURN_LIMIT, replied=True),
    _row(TIME_LIMIT, **TIMED_OUT),
    _row("repeated", AGENT_SENDER, replied=True),
    _row(FAILED_STOP, AGENT_SENDER, failed=ATTRIBUTED_TO_THE_AGENT, replied=True),
], ids=("finished", "turn limit", "time limit", "agent repeated itself", "agent failed"))
def test_everything_else_is_charged_whatever_the_brief_check_read(row):
    for reading in EVERY_READING:
        assert _charged(row, **reading) == (True, None), reading


def test_a_reading_that_is_no_departure_says_nothing_of_the_situation():
    assert _charged(_row("done", AGENT_SENDER, replied=True),
                    brief={**FOLLOWED, "reached": False}) == (True, None)


def test_a_charge_states_what_ran_and_its_fee():
    """Five replies on chat and three rules judged, one with a long prompt, which costs a rule
    judged's fee like any other."""
    row = _row("done", AGENT_SENDER, replied=True)
    row["turns"] = [{"sender": COUNTERPART_SENDER, "status": ACCEPTED, "text": str(one)}
                    for one in range(5)] + row["turns"][1:]
    assert charge(row, RATES, prompts=(5_000, 30_000, 90_001)) == {
        "charged": True, "simulated_user_replies": 5, "rules_judged": 3,
        "fee_usd": 0.107, "price_usd": 0.107}


def test_the_models_cost_is_added_to_the_fee_where_the_service_states_it():
    row = _row("done", AGENT_SENDER, replied=True)
    made = with_model_cost(charge(row, RATES, prompts=(100,)), 0.001234)
    assert (made["fee_usd"], made["model_usd"], made["price_usd"]) == (0.023, 0.001234, 0.024234)


def test_a_charge_not_made_still_states_what_ran_and_why():
    assert charge(_row("repeated", COUNTERPART_SENDER, replied=True), RATES, prompts=(100,)) == {
        "charged": False, "why": REPEATED_ITSELF, "simulated_user_replies": 1, "rules_judged": 1,
        "fee_usd": 0.0, "price_usd": 0.0}


def test_a_conversation_carried_from_another_run_is_charged_for_its_judging_alone():
    """Its replies were charged on the run that played them; on a call, its seconds."""
    written = charge(_row("done", AGENT_SENDER, replied=True), RATES, prompts=(100, 100), carried=True)
    assert written == {"charged": True, "carried": True, "simulated_user_replies": 0,
                       "rules_judged": 2, "fee_usd": 0.008, "price_usd": 0.008}
    call = charge(_row(TIME_LIMIT, **TIMED_OUT), RATES, prompts=(100,), carried=True)
    assert (call["seconds"], call["price_usd"]) == (0, 0.004)


def test_a_run_of_code_checks_alone_is_charged_for_its_replies_alone():
    """A code check asks no prompt, so it is not a rule judged."""
    made = charge(_row("done", AGENT_SENDER, replied=True), RATES, prompts=())
    assert (made["rules_judged"], made["price_usd"]) == (0, 0.019)


def test_the_fees_are_the_approved_ones():
    """A decision-forcing table: a fee changes here, and nowhere else."""
    assert RATES.recorded() == {"simulated_user_reply": 0.019, "call_minute": 0.145,
                                "rule_judged": 0.004}


def test_a_fee_card_recorded_with_the_size_rule_reads_as_the_fee_card():
    assert rates_of({"simulated_user_reply": 0.02, "call_minute": 0.2, "rule_judged": 0.005,
                     "tokens_a_rule_covers": 30_000}).recorded() == {
        "simulated_user_reply": 0.02, "call_minute": 0.2, "rule_judged": 0.005}


def test_a_price_adds_up_its_units_a_call_by_the_second():
    assert price_usd(RATES, simulated_user_replies=594, rules_judged=1326) == 16.59
    assert price_usd(RATES, seconds=60) == 0.145
    assert price_usd(RATES, seconds=95, rules_judged=2) == round(95 * 0.145 / 60 + 0.008, 6)


def test_a_reply_is_the_simulated_users_message():
    row = {"turns": [{"sender": COUNTERPART_SENDER, "status": ACCEPTED, "text": "Hi."},
                     {"sender": AGENT_SENDER, "status": ACCEPTED, "text": "Hello."},
                     {"sender": COUNTERPART_SENDER, "status": ACCEPTED, "text": "Thanks."},
                     {"sender": COUNTERPART_SENDER, "status": "failed", "charged_to": "Evenwhen"}]}
    assert simulated_user_replies(row) == 2


def test_the_turn_limit_allows_every_other_turn_to_be_a_reply():
    assert [most_replies(turns) for turns in (2, 31, 32)] == [1, 16, 16]


def test_a_rule_judged_is_one_rule_read_by_the_llm_judge_on_one_conversation():
    """It counts once where its prompt was asked again, sized by its first call. A code check
    asks no prompt, a prompt with no call recorded came from an answers file, a prompt with no
    real answer is Evenwhen's failure, a call on no rule is the smoke test's; and a rule a
    truncated conversation set aside was still read."""
    results = [
        {"requirement": "asked twice", "asked": ["first", "again"], "prompt_tokens": 40_000},
        {"requirement": "asked once", "asked": ["plain"], "prompt_tokens": 900},
        {"requirement": "code", "decided_by": "code", "asked": []},
        {"requirement": "from a file", "asked": ["no call"]},
        {"requirement": "no real answer", "asked": ["unread"], "no_answer": True,
         "prompt_tokens": 800},
        {"requirement": "set aside", "asked": [], "decided_by": "code",
         "set_aside": {"asked": ["before the stop"], "prompt_tokens": 700}},
    ]
    assert prompts_read(results) == [40_000, 900, 700]


def test_judging_a_rule_again_costs_a_rule_judged_where_it_is_charged():
    """Only a rule charged counts, and a rule with no LLM call recorded comes to nothing."""
    results = [{"requirement": "long", "asked": ["a"], "prompt_tokens": 45_000},
               {"requirement": "short", "asked": ["b"], "prompt_tokens": 100},
               {"requirement": "reused", "asked": ["c"], "prompt_tokens": 100},
               {"requirement": "from a file", "asked": ["none"]}]
    judged = [{"requirement": "long", "charged": True}, {"requirement": "short", "charged": True},
              {"requirement": "reused", "charged": False},
              {"requirement": "from a file", "charged": True}]
    made = judged_again_charge(judged, results, RATES)
    assert (made["charged"], made["rules_judged"], made["price_usd"]) == (3, 2, 0.008)
    assert [one["rules_judged"] for one in made["requirements"]] == [1, 1, 0, 0]


#: What was said on a call, each utterance ``(speaker, started, ended)`` in
#: seconds from the line's start: the customer asks, the desk answers, and
#: the customer says goodbye at 94.26 seconds; the line is then silent until
#: the test ends the call.
SAID = ((COUNTERPART_SENDER, 0.48, 3.1), (AGENT_SENDER, 3.9, 61.02),
        (COUNTERPART_SENDER, 61.8, 94.26))


def test_a_call_is_charged_by_the_second_to_the_end_of_the_last_words_said_on_it():
    """From the line's start to the end of the last words said on it, by either side, rounded up
    to the whole second. The silence the test waits through before it ends the call is not
    counted: here 150 seconds were recorded, and 95 are charged."""
    ended = charge(_row("silence", seconds=150.0, replied=True, said=SAID), RATES)
    fee = round(95 * 0.145 / 60, 6)
    assert ended == {"charged": True, "seconds": 95, "rules_judged": 0, "fee_usd": fee,
                     "price_usd": fee}
    # Whichever side spoke last: the desk's last words end the count.
    desk_last = charge(_row("done", AGENT_SENDER, seconds=64.5, replied=True, said=SAID[:2]), RATES)
    assert desk_last["seconds"] == 62
    # Words that end on a whole second are charged no second more.
    on_the_second = (*SAID[:2], (COUNTERPART_SENDER, 61.8, 94.0))
    assert charge(_row("silence", seconds=150.0, replied=True,
                       said=on_the_second), RATES)["seconds"] == 94
    # A call its time limit stopped while the desk spoke: to the stop, whether or not a brief
    # check read it.
    timed_out = _row(TIME_LIMIT, seconds=600.0, replied=True,
                     said=(*SAID, (AGENT_SENDER, 590.5, 600.0)))
    for reading in EVERY_READING:
        made = charge(timed_out, RATES, **reading)
        assert (made["seconds"], made["price_usd"]) == (600, 1.45)
    # A call not charged still says how long it ran.
    assert charge(timed_out, RATES, brief=NOT_REACHED)["seconds"] == 600
    assert charge(timed_out, RATES, brief=NOT_REACHED)["price_usd"] == 0.0


def test_a_call_nothing_was_said_on_ran_for_no_seconds():
    assert charge(_row(TIME_LIMIT, seconds=600.0), RATES)["seconds"] == 0


def _unread(row: dict, *, taken=None) -> dict:
    """``row`` ended where a snapshot of the operator's systems failed, the
    snapshots of a call taken at the seconds ``taken``."""
    unread = {**row, "status": FAILED_STOP, "stop_reason": SNAPSHOT_FAILED, "stopped_by": None,
              "reason": "snapshot raised ConnectionError: the store did not answer"}
    if taken is not None:
        unread["speech"] = {**unread["speech"], "snapshots": list(taken)}
    return unread


def test_a_snapshot_that_failed_after_the_agent_replied_cuts_it_off_and_is_charged():
    """The operator's systems failing after the agent replied cut the
    conversation off, by no one's turn, a call when its last snapshot was
    taken, up to which it is judged; it is charged, a conversation having
    been held, short of a departure that kept it from its situation."""
    written = _unread(_row(SNAPSHOT_FAILED, replied=True))
    cut = cut_off(written)
    assert cut == {"by": SNAPSHOT_FAILED, "sender": None, "at": None}
    assert how(cut) == "a snapshot of your systems failed"
    assert _charged(written) == (True, None)
    assert _charged(written, brief=LEFT) == (True, None)
    assert _charged(written, brief=NOT_REACHED) == (False, NOT_TESTED)
    assert _charged(written, judged=False) == (False, NOT_JUDGED)
    call = _unread(_row(SNAPSHOT_FAILED, seconds=40.0, replied=True, said=SAID[:2]),
                   taken=(0.0, 3.4))
    assert cut_off(call) == {"by": SNAPSHOT_FAILED, "sender": None, "at": 3.4}
    assert _charged(call) == (True, None)
    assert charge(call, RATES)["seconds"] == 62


def test_a_snapshot_that_failed_before_the_agent_replied_is_refused_since_it_is_played_again():
    """Before the agent replied no conversation was held: the attempt is
    played again and never kept, so a row holding one was not written by
    the run, and charges nothing."""
    for reading in (cut_off, lambda row: charge(row, RATES)):
        with pytest.raises(ValueError, match="a snapshot failed before the agent replied"):
            reading(_unread(_row(SNAPSHOT_FAILED)))


def test_a_failure_on_evenwhens_part_is_charged_nothing_since_no_row_holds_it():
    with pytest.raises(ValueError, match="A failure on Evenwhen's side is retried"):
        charge(_row(FAILED_STOP, COUNTERPART_SENDER, failed=ATTRIBUTED_TO_EVENWHEN), RATES)


def test_a_runs_charges_are_its_charged_conversations_added_up():
    each = [charge(_row("done", AGENT_SENDER, replied=True), RATES, prompts=(100, 40_000)),
            charge(_row("silence", seconds=150.0, replied=True, said=SAID), RATES),
            charge(_row(TIME_LIMIT, seconds=600.0, replied=True,
                        said=(*SAID, (AGENT_SENDER, 590.5, 600.0))), RATES, brief=FOLLOWED),
            charge(_row(FAILED_STOP, AGENT_SENDER, failed=ATTRIBUTED_TO_THE_AGENT), RATES,
                   prompts=(100,)),
            charge(_row(TURN_LIMIT, replied=True), RATES, brief=UNTOLD)]
    fee = round(0.019 + 0.008 + round(95 * 0.145 / 60, 6) + 1.45 + 0.019, 6)
    assert charges(each) == {
        "charged": 4, "not_charged": 1, "simulated_user_replies": 2, "seconds": 695,
        "rules_judged": 2, "fee_usd": fee, "price_usd": fee}
    assert charges(()) == {"charged": 0, "not_charged": 0, "simulated_user_replies": 0,
                           "seconds": 0, "rules_judged": 0, "fee_usd": 0.0, "price_usd": 0.0}
    priced = charges([with_model_cost(one, 0.01) for one in each])
    assert (priced["model_usd"], priced["price_usd"]) == (0.05, round(fee + 0.05, 6))


#: The judge configuration and the package a requirement was last judged under,
#: when that judging began, and the package changed since.
UNDER = {"judge_model": "deepseek/deepseek-v4.1-flash", "judge_reasoning_effort": "none",
         "prompt_version": "evenwhen.prompt.judge.v39",
         "audio_judge_model": "google/gemini-3.5-flash", "audio_judge_reasoning_effort": "none",
         "package_sha256": "a" * 64}
NOW = {**UNDER, "package_sha256": "b" * 64}
JUDGED_AT = "2026-10-31T09:00:00.000+00:00"


def test_each_requirement_judged_anew_is_charged_by_what_it_last_came_to():
    """Judging a requirement on an episode again is charged where the
    operator caused it by changing the package, and not where it is its
    first judging, where it finishes a verdict left ambiguous, or where
    Evenwhen changed its judging: its protocol, its judge, or a model that
    hears that both judgings name."""
    def was(outcome, **more):
        return {"outcome": outcome, "judged_at": JUDGED_AT, **UNDER, **more}

    cases = [
        # No outcome before, or one waiting on a page: its first judging.
        (None, {}, False, "this is the first time this rule was judged on this conversation"),
        (was(None, pending=True), {}, False,
         "this is the first time this rule was judged on this conversation"),
        # A verdict left on the words, finished.
        (was(AMBIGUOUS), {}, False, "the last answer was ambiguous, and this judging settles it"),
        # Evenwhen changed its judging: its protocol, its judge, or a model
        # that hears.
        (was(NO_BREACH, prompt_version="evenwhen.prompt.judge.v38"), {}, False,
         "Evenwhen changed the judge configuration"),
        (was(CANT_TELL, judge_reasoning_effort="high"), {}, False,
         "Evenwhen changed the judge configuration"),
        (was(NO_BREACH, audio_judge_model="openai/gpt-realtime-2"), {}, False,
         "Evenwhen changed the judge configuration"),
        (was(NO_BREACH, audio_judge_reasoning_effort="low"), {}, False, "Evenwhen changed the "
                                                                        "judge configuration"),
        # A judging that hears nothing need name no model that hears: one
        # named on one side only is no change of the judging.
        (was(NO_BREACH, audio_judge_model=None, audio_judge_reasoning_effort=None), {}, True,
         "the package changed"),
        # The package changed: the operator's cause, whatever it came to,
        # a fault in the package's code among them.
        (was(NO_BREACH), {}, True, "the package changed"),
        (was(BREACH), {}, True, "the package changed"),
        (was(None, fault={"error": "KeyError: 'x'", "where": "requirements.py:3"}), {}, True,
         "the package changed"),
    ]
    for before, given, charged, why in cases:
        assert judged_again(before, NOW, **given) == {"charged": charged, "why": why}, why
    assert judged_again(was(NO_BREACH), {**NOW, "audio_judge_model": None,
                                    "audio_judge_reasoning_effort": None}) == {
        "charged": True, "why": "the package changed"}
    # Nothing it was judged under changed: its page was asked anew only as no
    # reply to it was kept, which is no cause of the operator's.
    assert judged_again(was(CANT_TELL), UNDER) == {
        "charged": False,
        "why": "the package, the prompt version and the judge configuration haven't changed since "
               "it was last judged, so the prompt was only sent again because no reply to it was "
               "kept"}


def test_a_requirement_judged_anew_by_a_model_named_for_it_is_charged_where_only_the_model_changed():
    """A judge model named for the judging, not the one the requirement was last judged by, is
    the operator's change: charged where nothing else of the judging changed, the package
    unchanged included; not where Evenwhen changed the judging too, where the last answer was
    ambiguous, or where the model is the stage's default. A second pass is set against the last
    second pass, and charged only for a model named for it that isn't the one that read it."""
    terra = {**UNDER, "judge_model": "openai/gpt-6.1-terra"}

    def was(outcome, **more):
        return {"outcome": outcome, "judged_at": JUDGED_AT, **UNDER, **more}

    named = {"charged": True, "why": MODEL_NAMED}
    assert judged_again(was(NO_BREACH), terra, named=True) == named
    assert judged_again(was(BREACH), {**terra, "judge_reasoning_effort": "high"},
                        named=True) == named
    assert judged_again(was(NO_BREACH), terra) == {"charged": False, "why": JUDGING_CHANGED}
    assert judged_again(was(NO_BREACH, prompt_version="evenwhen.prompt.judge.v38"), terra,
                        named=True) == {"charged": False, "why": JUDGING_CHANGED}
    assert judged_again(was(AMBIGUOUS), terra, named=True) == {"charged": False,
                                                               "why": LEFT_AMBIGUOUS}
    assert judged_again(was(NO_BREACH), UNDER, named=True) == {"charged": False,
                                                               "why": NOTHING_CHANGED}

    read = was(BREACH, sample="a1")
    assert judged_again(read, {**terra, "sample": "b2"}, named=True,
                        second_pass=True) == named
    for before, now, given in ((read, {**terra, "sample": "b2"}, False),
                               (read, {**UNDER, "sample": "b2"}, True),
                               (read, {**UNDER, "sample": "b2", "package_sha256": "c" * 64}, True),
                               (None, terra, True)):
        assert judged_again(before, now, named=given, second_pass=True)["charged"] is False


def test_a_runs_requirements_judged_anew_are_its_episodes_added_up():
    each = [{"requirements": [{"charged": True, "rules_judged": 1},
                              {"charged": False, "rules_judged": 0}]},
            {"requirements": []},
            {"requirements": [{"charged": True, "rules_judged": 1},
                              {"charged": True, "rules_judged": 1}]}]
    assert judged_again_totals(each, RATES) == {"charged": 3, "not_charged": 1, "rules_judged": 3,
                                                "fee_usd": 0.012, "price_usd": 0.012}
    assert judged_again_totals((), RATES) == {"charged": 0, "not_charged": 0, "rules_judged": 0,
                                              "fee_usd": 0.0, "price_usd": 0.0}


def test_an_ending_spells_the_answers_as_the_contracts_do():
    """``core.endings`` travels alone in an export, so it spells the answers it
    reads itself."""
    assert (endings.BREACH, endings.CANT_TELL, endings.AMBIGUOUS) == (
        contracts.BREACH, contracts.CANT_TELL, contracts.AMBIGUOUS)
