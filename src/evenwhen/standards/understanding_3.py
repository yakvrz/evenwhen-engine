"""Understanding, version 3: how an agent makes sure it understood. For
every agent.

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

``confirms_a_value_before_acting_on_it`` is version 3's own, and every other
rule is version 2's (``understanding_2.py``).
"""
from __future__ import annotations

from evenwhen.authoring import conversation, judge
from evenwhen.standards.kinds import TEXT, TOOLS
from evenwhen.standards.standard import Standard, rule
from evenwhen.standards.understanding_2 import (
    limits_asking_again,
    repeats_when_asked,
    says_when_it_did_not_understand,
    uses_the_corrected_value,
)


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


STANDARD = Standard("Understanding", 3, (
    ("", (says_when_it_did_not_understand, limits_asking_again,
          confirms_a_value_before_acting_on_it, uses_the_corrected_value,
          repeats_when_asked)),))
