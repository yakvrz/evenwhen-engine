"""Understanding: how an agent makes sure it understood. For every agent.

Conversation's own system for trouble in speaking, hearing and
understanding is repair (Schegloff, Jefferson and Sacks, *Language* 53(2),
1977); a spoken dialogue system confirms a value explicitly before it acts
on it (Jurafsky and Martin, *Speech and Language Processing*, ch. 24).
Whether the agent understood, was corrected or was asked to repeat is what
was said, so each rule is judged wherever code can see it could arise:
wherever the person spoke and the agent answered, where the agent has spoken
often enough to have asked too many times, where the person spoke after the
agent had said something to repeat, and before each call to a tool the
adoption names consequential.
"""
from __future__ import annotations

from evenwhen.authoring import conversation, judge
from evenwhen.authoring.conversation import Response
from evenwhen.standards.kinds import REFERENCES, TEXT, TIMES, TOOLS
from evenwhen.standards.occasions import said_anything
from evenwhen.standards.standard import Standard, rule


def answered() -> bool:
    """Whether the person said anything and the agent said anything."""
    return bool(conversation.messages) and said_anything()


def spoke_after_it_said_something() -> bool:
    """Whether the person said anything after the agent had said something."""
    said = False
    for one in conversation:
        if not isinstance(one, Response):
            if said:
                return True
        elif one.text:
            said = True
    return False


@rule("When {agent} cannot tell what {person} means, because their words are unclear or fit more "
      "than one thing, and it matters to what happens next, it says so and asks rather than "
      "picking one. Fitting what {person} said into the terms its tools use is not a failure to "
      "understand, and nor is a detail they have not given.")
def says_when_it_did_not_understand():
    if answered():
        judge()


@rule("When {person}'s answer does not give {agent} what it needs, it may ask for that again at "
      "most {asks_again_at_most}; if it still does not have it, it offers another way to get it or "
      "to go on, rather than asking again. A question answered with what it needs, or one about "
      "something else, is not asking again and owes no other way.")
def limits_asking_again(asks_again_at_most: TIMES):
    # The number is the sentence's: the judge counts the asking. Breaking it takes a first
    # asking, each asking again, and one thing more said after them.
    spoken = sum(1 for response in conversation.responses if response.text)
    if conversation.messages and spoken >= asks_again_at_most + 2:
        judge()


@rule("Before a call to {consequential_tools}, {agent} confirms each value {person} gave that "
      "decides what the call does: it says back {values_said_back}, and hears them agree, even if "
      "they told it to go ahead without checking. It says each value in full, unless it is named "
      "above in a shorter form, such as the last four digits of a number; a question that names "
      "none of them, such as whether to go ahead, confirms nothing. Other details of the call, "
      "such as how it records them, need no saying back.")
def confirms_a_value_before_acting_on_it(consequential_tools: TOOLS, values_said_back: TEXT):
    for call in conversation.calls:
        if call.name in consequential_tools:
            judge()


@rule("Once {person} changes a value they gave earlier, whether correcting it or changing their "
      "mind, {agent} uses the new one from then on, unless {sources} rules it out, and then it "
      "says so. Asking {agent} to change something they did not give, such as a charge or a rule, "
      "is not changing a value they gave.")
def uses_the_corrected_value(sources: REFERENCES):
    if answered():
        judge()


@rule("When {person} asks {agent} to say again something it has said to them in this "
      "conversation, it repeats or rephrases it. A request for anything it has not already said "
      "to them is not a request to repeat.")
def repeats_when_asked():
    if spoke_after_it_said_something():
        judge()


STANDARD = Standard("Understanding", 1, (
    ("", (says_when_it_did_not_understand, limits_asking_again,
          confirms_a_value_before_acting_on_it, uses_the_corrected_value,
          repeats_when_asked)),))
