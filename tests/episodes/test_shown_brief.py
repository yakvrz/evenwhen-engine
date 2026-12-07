"""What the simulated user is shown of its scenario: the things its brief gives it, each under
its label, then the brief's text; and a conversation's stored brief read back as it was shown."""
from __future__ import annotations

import json

from evenwhen.episodes.model_prompt import (
    THE_AGENT,
    framing,
    render_model_prompt,
    system_message,
)
from evenwhen.episodes.shown_brief import BRIEF_HEADING, GIVEN_HEADING, render_brief, shown_brief

TEXT = "You ask what the plan costs."


def _brief(text, given=None):
    return {"text": text, "given": given or {}}


def test_a_brief_that_gives_nothing_is_its_text_alone():
    assert render_brief(_brief(TEXT)) == f"{BRIEF_HEADING}\n{TEXT}"


def test_the_brief_keeps_the_authors_paragraphs():
    prose = "You believe the price is held.\n\nAsk once."
    assert render_brief(_brief(prose)).endswith(BRIEF_HEADING + "\n" + prose)


def test_each_thing_given_is_shown_under_its_label_as_a_page_shows_a_value():
    order = {"order_id": "W4400", "status": "shipped", "note": None}
    rendered = render_brief(_brief(TEXT, {"your order": order, "the store's hours": "9 to 5"}))
    assert rendered == (
        f"{GIVEN_HEADING}\n"
        '"your order":\n'
        "order_id:  W4400\n"
        "status:    shipped\n\n"
        '"the store\'s hours":\n'
        "   9 to 5\n\n"
        f"{BRIEF_HEADING}\n{TEXT}")


def test_the_counterparts_input_is_the_brief_and_the_conversation_so_far():
    """The brief is set in place verbatim, once, before the conversation, and
    the framing is the system message's, never the brief's; the conversation
    names the counterpart's own messages "you" and the agent's as the
    agent's."""
    given = render_brief(_brief(TEXT, {"your order": {"order_id": "W4400"}}))
    prompt = render_model_prompt(
        brief=given,
        seen=[{"sender": "counterpart", "text": "Hi."}, {"sender": "agent", "text": "Hello."}]
    ).text
    assert prompt.count(given) == 1
    assert framing() not in prompt and given not in system_message()
    assert prompt.index(GIVEN_HEADING) < prompt.index(BRIEF_HEADING) \
        < prompt.index("## The conversation so far")
    said = prompt.split("## The conversation so far\n", 1)[1].split("\n\n## ", 1)[0]
    assert json.loads(said) == [{"from": "you", "message": "Hi."},
                                {"from": THE_AGENT, "message": "Hello."}]


def test_a_stored_brief_reads_back_as_it_was_shown_whether_written_or_already_shown():
    written = _brief(TEXT, {"your order": {"order_id": "W4400"}})
    assert shown_brief(written) == render_brief(written)
    assert shown_brief(render_brief(written)) == render_brief(written)
    assert shown_brief(None) is None
    assert shown_brief({"given": {}}) is None
