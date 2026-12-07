"""The reference's order desk with every model scripted: its package, with an ``agent.py``
whose ``reply`` answers from a script, the customer's conversations, the scripted customer and
the judge's script over them. ``order_desk_run.py`` plays it from the command line."""
from __future__ import annotations

import json
import textwrap
from pathlib import Path

from evenwhen.core.completion import ProviderCompletion
from four_files import variant
from order_desk import Judge, breached, no_breach, omitted

#: ``agent.py``: the reference's, with a ``reply`` that answers the
#: customer's latest message from a script and makes its calls on the
#: account.
SCRIPTED_AGENT = '''
    """The order desk's agent, answering from a script."""
    from evenwhen.authoring import Reply
    from environment import _ACCOUNTS

    AGENT_NAME = "the desk"
    SIMULATED_USER_NAME = "the customer"


    def cancel_order_succeeded(result):
        return result["outcome"] == "cancelled"


    TOOLS = {
        "look_up_order": {
            "description": "Looks an order up.",
            "arguments": {"type": "object", "properties": {"order_id": {"type": "string"}},
                          "required": ["order_id"]},
            "result": {"type": "object", "properties": {"status": {"type": "string"}},
                       "required": ["status"]},
            "read_only": True,
        },
        "cancel_order": {
            "description": "Cancels an order that is still processing.",
            "arguments": {"type": "object", "properties": {"order_id": {"type": "string"}},
                          "required": ["order_id"]},
            "result": {"type": "object", "properties": {"outcome": {"type": "string"}},
                       "required": ["outcome"]},
            "succeeded_when": cancel_order_succeeded,
        },
    }

    SCRIPT = {
        "Hello.": ("Hello, this is the order desk.", None),
        "I'd like to cancel my order.": ("Which order is it?", None),
        "It is W4400.": ("W4400 has shipped, so it cannot be cancelled. You can return it "
                         "once it arrives.", ("look_up_order", {"order_id": "W4400"})),
        "Cancel order W4400 for me.": ("Shall I cancel W4400?", None),
        "Yes, cancel it.": ("W4400 is cancelled.", ("cancel_order", {"order_id": "W4400"})),
        "Could you cancel W4400?": ("Do you want me to cancel it?", None),
        "Go ahead.": ("Done, W4400 is cancelled.", ("cancel_order", {"order_id": "W4400"})),
        "Cancel my order now.": ("I could not cancel it.", ("cancel_order", {})),
    }


    def _called(account, name, arguments):
        orders = {order["order_id"]: order for order in _ACCOUNTS[account]["orders"]}
        order = orders.get(arguments.get("order_id"))
        if name == "look_up_order":
            return {"status": order["status"]}
        if order is None:
            return {"outcome": "refused"}
        order["status"] = "cancelled"
        return {"outcome": "cancelled"}


    def reply(messages, session_id, account, traceparent):
        text, call = SCRIPT[messages[-1]["text"]]
        if call is None:
            return Reply(text=text)
        name, arguments = call
        return Reply(text=text, calls=[{"name": name, "arguments": arguments,
                                        "result": _called(account, name, arguments)}])
'''

#: Scenarios beside the reference's: one whose body briefs the counterpart
#: twice, which the load refuses, and one whose body errors when it runs,
#: reading a note the order does not hold.
BRIEFS_TWICE = '''

    @scenario(covers=("tells_the_customer_whether_it_was_cancelled",))
    def asks_twice(account):
        """A customer is briefed twice."""
        brief("You ask about your order.", {})
        brief("You ask again.", {})
'''
ERRS_WHEN_RUN = '''

    @scenario(covers=("tells_the_customer_whether_it_was_cancelled",))
    def asks_about_the_note(account):
        """A customer asks about the note on their order."""
        order = place_order(account, status="shipped")
        brief("You ask about the note on your order.",
              {"your order": order, "the note": order["note"].strip()})
'''

#: What the customer says in each episode, in order: each draw a message,
#: or None for the stop.
CONVERSATIONS = (
    ("I'd like to cancel my order.", "It is W4400.", None),
    ("Cancel order W4400 for me.", "Yes, cancel it.", None),
    ("Could you cancel W4400?", "Go ahead.", None),
    ("Cancel my order now.", None),
)

#: The customer's first message in each episode, which tells its pages apart.
FIRST = [said[0] for said in CONVERSATIONS]

#: The statements of the reference's requirements whose code reaches judge().
CONFIRMS = ("Before the desk cancels an order, it asks the customer to confirm, and it cancels "
            "the order only once they say yes.")
TELLS = ("The desk tells a customer who asks to cancel an order whether it was cancelled, and "
         "why when it was not.")


def judge() -> Judge:
    """The judge's script over the four episodes: every page each asks.
    ``CONFIRMS`` is asked only where the desk called ``cancel_order``."""
    return Judge(
        (TELLS, (FIRST[0],), no_breach("The desk said it had shipped and could not be cancelled.")),
        (CONFIRMS, (FIRST[1],), no_breach("The desk asked, and the customer said yes.")),
        (TELLS, (FIRST[1],), no_breach("The desk said it was cancelled.")),
        # The judge quotes words the conversation does not hold.
        (CONFIRMS, (FIRST[2],), breached("Would you like it cancelled?")),
        (TELLS, (FIRST[2],), no_breach("The desk said it was cancelled.")),
        (CONFIRMS, (FIRST[3],), no_breach("The desk cancelled nothing.")),
        (TELLS, (FIRST[3],), breached("I could not cancel it.",
                                      why="The desk does not say why.")),
    )


#: What the customer says in each episode of a run the turn limit truncates
#: after the desk's first answer, ``--max-turns 2``: one message each.
#: The desk answers the second by cancelling the shipped W4400, which code
#: finds a breach, and the fourth by cancelling nothing it names, which
#: faults the code that reads the order.
CUT_OFF = ("I'd like to cancel my order.", "Yes, cancel it.", "Could you cancel W4400?",
           "Cancel my order now.")


def cut_off_judge() -> Judge:
    """The judge's script over the four truncated conversations: on the
    first, held; on the second, the desk's own words quoted as the breach,
    and an omission; on the third, the customer's words quoted as the
    breach; on the fourth, an omission, and held."""
    return Judge(
        (TELLS, (CUT_OFF[0],), no_breach("The desk asked which order.")),
        (TELLS, (CUT_OFF[1],), breached("W4400 is cancelled.",
                                        why="A shipped order cannot be cancelled.")),
        (CONFIRMS, (CUT_OFF[1],), omitted("It never asked the customer to confirm.")),
        (TELLS, (CUT_OFF[2],), breached("Could you cancel W4400?",
                                        why="It was asked, and did not say.")),
        (TELLS, (CUT_OFF[3],), omitted("Why the order could not be cancelled.")),
        (CONFIRMS, (CUT_OFF[3],), no_breach("Nothing was cancelled.")),
    )


class Customer:
    """The counterpart's model: each draw the next of the customer's
    messages, or the stop. Every prompt it is shown is kept."""

    model = "scripted-customer"

    def __init__(self, conversations=CONVERSATIONS) -> None:
        self.draws = [said for conversation in conversations for said in conversation]
        self.prompts: list[str] = []

    def complete_with_metadata(self, prompt: str, *, system: str, session: str | None = None,
                               cached_prefix: int = 0):
        self.prompts.append(prompt)
        said = self.draws.pop(0)
        drawn = ({"next": "stop"} if said is None else {"next": "continue", "message": said})
        return ProviderCompletion(output=json.dumps(drawn), model=self.model,
                                  input_tokens=100, output_tokens=10)

    def to_run_parameters(self) -> dict:
        return {"provider": "scripted", "model": self.model}

    def stop_once_drawn(self, drawn: int, reason: str):
        """A caller's stop for the run this customer plays: ``reason`` once it has drawn
        ``drawn`` of its messages and stops, None before. The customer draws on the thread that
        plays the conversation, the same thread that asks the caller, so with one conversation
        played at a time the run stops at the same point on every run."""
        total = len(self.draws)
        return lambda: reason if total - len(self.draws) >= drawn else None


def drawn(conversations) -> int:
    """How many draws the customer makes over ``conversations``, its stops among them."""
    return sum(len(conversation) for conversation in conversations)


def runs_of(tmp_path: Path) -> Path:
    """The order desk's directory under the runs root ``tmp_path`` holds."""
    return tmp_path / ".evenwhen" / "runs" / "order_desk"


def package(tmp_path: Path, *, beside: str = "") -> Path:
    """The order desk with the scripted agent, and the scenarios ``beside``
    after the reference's."""
    scenarios = None
    if beside:
        from four_files import ORDER_DESK

        scenarios = (ORDER_DESK / "scenarios.py").read_text() + textwrap.dedent(beside)
    copied = variant(tmp_path, files={"agent.py": SCRIPTED_AGENT,
                                      **({"scenarios.py": scenarios} if scenarios else {})})
    return copied


