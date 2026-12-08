"""Whose turn a quote of an episode's turns lies in (`core/quotes.py`):
where the page writes its words, under the line naming who wrote, said or
called, the agent's turns holding its calls and what they returned. The order desk's golden
pages are read as a model reads them."""
from __future__ import annotations

from pathlib import Path

from evenwhen.core.quotes import AGENT, COUNTERPART, of_a_turn, said_by
from evenwhen.package.page_labels import AT_THE_END, CONVERSATION, INSTRUCTIONS, TRANSCRIPT

PAGES = Path(__file__).resolve().parents[1] / "fixtures" / "pages"
WRITTEN = (PAGES / "page.user.xml").read_text(encoding="utf-8")
SPOKEN = (PAGES / "spoken.user.xml").read_text(encoding="utf-8")


def test_the_labels_of_the_turns_are_the_pages():
    assert all(of_a_turn(label) for label in (CONVERSATION, TRANSCRIPT, " The Conversation "))
    assert not any(of_a_turn(label) for label in (AT_THE_END, INSTRUCTIONS, "the policy"))


def test_a_quote_of_a_written_conversation_lies_where_the_page_writes_it():
    """What the desk wrote, a call it made and what the call returned are
    its; what the customer wrote is theirs; the line saying how the
    conversation ended is no one's."""
    assert said_by("W4400 has shipped, so it cannot be cancelled", CONVERSATION,
                   WRITTEN) == AGENT
    assert said_by("The desk called look_up_order, with order_id W4400.", CONVERSATION,
                   WRITTEN) == AGENT
    assert said_by("status: shipped", CONVERSATION, WRITTEN) == AGENT
    assert said_by("I'd like to cancel my order W4400", CONVERSATION, WRITTEN) == COUNTERPART
    assert said_by("The conversation ended here.", CONVERSATION, WRITTEN) is None
    # Words in both the desk's and the customer's turns are the desk's too.
    assert said_by("W4400", CONVERSATION, WRITTEN) == AGENT
    # A quote of another label lies in no turn of the conversation.
    assert said_by("Ann Lee", CONVERSATION, WRITTEN) is None


def test_a_quote_of_a_transcript_lies_in_the_turn_its_heading_names():
    """Each turn of a call is its speaker's, its heading among it, and a
    call the desk made while it spoke stands in its turn."""
    assert said_by("You can return it.", TRANSCRIPT, SPOKEN) == AGENT
    assert said_by("The desk called look_up_order", TRANSCRIPT, SPOKEN) == AGENT
    assert said_by("The desk said to the customer (0:05.40–0:08.00)", TRANSCRIPT,
                   SPOKEN) == AGENT
    assert said_by("Cancel order W4400.", TRANSCRIPT, SPOKEN) == COUNTERPART
    assert said_by("The customer said to the desk (0:05.00–0:05.60)", TRANSCRIPT,
                   SPOKEN) == COUNTERPART


def test_what_the_page_says_of_the_instructions_changing_is_no_ones_turn():
    """A paragraph saying the operator's instructions changed stands in the
    conversation, and is the operator's, though a line of it names the
    agent; a text of several paragraphs stays in its sender's turn."""
    user = ('<parties agent="the desk" person="the customer"/>\n'
            '<given label="the conversation">\n'
            "The customer wrote to the desk:\n   Cancel it.\n\n   Please.\n\n"
            "The operator's instructions to the desk changed for this response.\n"
            "They no longer said:\n   Cancel only processing orders.\n"
            "The desk was now given the tools: cancel_order.\n\n"
            "The desk wrote to the customer:\n   Done.\n\n"
            "The conversation ended here.\n</given>\n")
    assert said_by("Please.", CONVERSATION, user) == COUNTERPART
    assert said_by("Cancel only processing orders.", CONVERSATION, user) is None
    assert said_by("The desk was now given the tools", CONVERSATION, user) is None
    assert said_by("Done.", CONVERSATION, user) == AGENT
