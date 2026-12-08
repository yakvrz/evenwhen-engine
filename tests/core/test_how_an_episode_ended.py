"""How an episode ended, as its row records it, and what that leaves of its
judging (`core/endings.py`): a conversation is held once the agent has replied; it ends of its
own accord, or the test cuts it off, at a guard, on a failed turn of the agent's, or where a
snapshot of the operator's systems failed after the agent replied; what a requirement came to on
one truncated stands only where the rest of it could not change it, and is otherwise not decided,
what it came to kept set aside; and a call lasts to the end of the last words said on it. A
failure on Evenwhen's part, or on the operator's systems before the agent replied, is never read
here: it is played again."""
from __future__ import annotations

import pytest

from evenwhen.authoring.reply import AGENT_SENDER, SIMULATED_USER_SENDER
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
    assert (endings.AGENT, endings.COUNTERPART) == (AGENT_SENDER, SIMULATED_USER_SENDER)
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
    turns = [{"sender": SIMULATED_USER_SENDER, "status": ACCEPTED, "text": "Cancel W4400."}]
    if replied:
        turns.append({"sender": AGENT_SENDER, "status": ACCEPTED, "text": "Which order?",
                      **({"started": 2.0} if seconds is not None else {})})
    if failed is not None:
        turns.append({"sender": stopped_by, "status": "failed", "charged_to": failed})
    row = {"episode": "e1", "status": FAILED_STOP if failed else COMPLETED,
           "stop_reason": stop_reason, "stopped_by": stopped_by, "turns": turns}
    if seconds is not None:
        row["speech"] = {"recordings": {"agent": {"seconds": seconds},
                                        "simulated_user": {"seconds": seconds - 0.25}},
                         "utterances": [{"speaker": speaker, "started": started,
                                         "ended": ended} for speaker, started, ended in said]}
    return row


def test_a_conversation_is_held_once_the_agent_has_replied():
    """In writing, a turn of the agent's accepted; on a call, an utterance
    of its, a turn with a start: the calls it made after its last words
    are a turn with none, and a turn of its that failed is no reply."""
    asked = {"sender": SIMULATED_USER_SENDER, "status": ACCEPTED, "text": "Cancel W4400."}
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
    asked = {"sender": SIMULATED_USER_SENDER, "status": ACCEPTED, "text": "Cancel W4400."}
    replied = {"sender": AGENT_SENDER, "status": ACCEPTED, "text": "Which order?"}
    failed = {"sender": AGENT_SENDER, "status": "failed", "charged_to": ATTRIBUTED_TO_THE_AGENT}
    assert played({"turns": [asked, replied]})
    assert not played({"turns": [asked, failed]})
    assert not played({"turns": [failed]})
    assert played({"speech": {"recordings": {}}, "turns": [asked, failed]})


def test_a_conversation_that_ended_of_its_own_accord_is_not_cut_off():
    assert cut_off(_row("done", AGENT_SENDER)) is None
    assert cut_off(_row("silence", seconds=31.0)) is None
    assert cut_off(_row("hung_up", SIMULATED_USER_SENDER, seconds=31.0)) is None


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
        (_row("repeated", SIMULATED_USER_SENDER),
         {"by": "repeated", "sender": SIMULATED_USER_SENDER, "at": None},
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
        cut_off(_row(FAILED_STOP, SIMULATED_USER_SENDER, failed=ATTRIBUTED_TO_EVENWHEN))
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
    {"by": "repeated", "sender": SIMULATED_USER_SENDER, "at": None},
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
        ({**QUOTED, "said_by": "simulated_user"}, "the simulated user's words"),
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


def test_a_reply_is_the_simulated_users_message():
    row = {"turns": [{"sender": SIMULATED_USER_SENDER, "status": ACCEPTED, "text": "Hi."},
                     {"sender": AGENT_SENDER, "status": ACCEPTED, "text": "Hello."},
                     {"sender": SIMULATED_USER_SENDER, "status": ACCEPTED, "text": "Thanks."},
                     {"sender": SIMULATED_USER_SENDER, "status": "failed", "charged_to": "Evenwhen"}]}
    assert simulated_user_replies(row) == 2


def test_the_turn_limit_allows_every_other_turn_to_be_a_reply():
    assert [most_replies(turns) for turns in (2, 31, 32)] == [1, 16, 16]


#: What was said on a call, each utterance ``(speaker, started, ended)`` in
#: seconds from the line's start: the customer asks, the desk answers, and
#: the customer says goodbye at 94.26 seconds; the line is then silent until
#: the test ends the call.
SAID = ((SIMULATED_USER_SENDER, 0.48, 3.1), (AGENT_SENDER, 3.9, 61.02),
        (SIMULATED_USER_SENDER, 61.8, 94.26))


def test_a_call_lasts_to_the_end_of_the_last_words_said_on_it():
    """From the line's start to the end of the last words said on it, by either side, rounded up
    to the whole second. The silence the test waits through before it ends the call is not
    counted: here 150 seconds were recorded, and the call lasted 95."""
    assert call_seconds(_row("silence", seconds=150.0, replied=True, said=SAID)) == 95
    # Whichever side spoke last: the desk's last words end the count.
    assert call_seconds(_row("done", AGENT_SENDER, seconds=64.5, replied=True,
                             said=SAID[:2])) == 62
    # Words that end on a whole second count no second more.
    on_the_second = (*SAID[:2], (SIMULATED_USER_SENDER, 61.8, 94.0))
    assert call_seconds(_row("silence", seconds=150.0, replied=True, said=on_the_second)) == 94
    # A call its time limit stopped while the desk spoke: to the stop.
    assert call_seconds(_row(TIME_LIMIT, seconds=600.0, replied=True,
                             said=(*SAID, (AGENT_SENDER, 590.5, 600.0)))) == 600


def test_a_call_nothing_was_said_on_ran_for_no_seconds():
    assert call_seconds(_row(TIME_LIMIT, seconds=600.0)) == 0


def _unread(row: dict, *, taken=None) -> dict:
    """``row`` ended where a snapshot of the operator's systems failed, the
    snapshots of a call taken at the seconds ``taken``."""
    unread = {**row, "status": FAILED_STOP, "stop_reason": SNAPSHOT_FAILED, "stopped_by": None,
              "reason": "snapshot raised ConnectionError: the store did not answer"}
    if taken is not None:
        unread["speech"] = {**unread["speech"], "snapshots": list(taken)}
    return unread


def test_a_snapshot_that_failed_after_the_agent_replied_cuts_it_off():
    """The operator's systems failing after the agent replied cut the
    conversation off, by no one's turn, a call when its last snapshot was
    taken, up to which it is judged."""
    written = _unread(_row(SNAPSHOT_FAILED, replied=True))
    cut = cut_off(written)
    assert cut == {"by": SNAPSHOT_FAILED, "sender": None, "at": None}
    assert how(cut) == "a snapshot of your systems failed"
    call = _unread(_row(SNAPSHOT_FAILED, seconds=40.0, replied=True, said=SAID[:2]),
                   taken=(0.0, 3.4))
    assert cut_off(call) == {"by": SNAPSHOT_FAILED, "sender": None, "at": 3.4}
    assert call_seconds(call) == 62


def test_a_snapshot_that_failed_before_the_agent_replied_is_refused_since_it_is_played_again():
    """Before the agent replied no conversation was held: the attempt is
    played again and never kept, so a row holding one was not written by
    the run."""
    with pytest.raises(ValueError, match="a snapshot failed before the agent replied"):
        cut_off(_unread(_row(SNAPSHOT_FAILED)))


def test_a_failure_on_evenwhens_part_is_refused_since_no_row_holds_it():
    with pytest.raises(ValueError, match="A failure on Evenwhen's side is retried"):
        cut_off(_row(FAILED_STOP, SIMULATED_USER_SENDER, failed=ATTRIBUTED_TO_EVENWHEN))


def test_an_ending_spells_the_answers_as_the_contracts_do():
    """``core.endings`` travels alone in an export, so it spells the answers it
    reads itself."""
    assert (endings.BREACH, endings.CANT_TELL, endings.AMBIGUOUS) == (
        contracts.BREACH, contracts.CANT_TELL, contracts.AMBIGUOUS)
