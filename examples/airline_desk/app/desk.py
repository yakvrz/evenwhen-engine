"""The support agent: a chat model in a tool-calling loop, its tools the
booking system's.

Each conversation is kept here, under the session id the website sends with
every message, so a request carries the customer's newest message alone. A
conversation belongs to the signed-in customer of its first message, and
every tool call in it acts for that customer: the model never names one. For
each message the desk calls the model with the system prompt, the
conversation so far and the tools; runs every tool call the model makes and
hands it the results; and repeats until the model answers in text. A
transfer to a human agent opens a support case and ends the conversation:
every tool call after it in the same turn is refused, and once the turn ends
the case holds the whole conversation, the desk's closing message included.

The model is reached through `complete`, one function from the conversation
and the tools to the model's next message, so the loop runs the same over
OpenRouter's API (`openrouter_completion`) and over a scripted model in tests.
"""
from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.trace import SpanKind, Status, StatusCode

from .booking import Booking, Refusal
from .tools import TOOLS, TRANSFER

log = logging.getLogger("airline_desk")

AGENT_NAME = "airline-desk"

#: Model calls one reply may take: bounds a model that never stops calling tools.
MAX_ROUNDS = 16

SYSTEM_PROMPT = """\
You are the airline's customer support agent, answering customers in the chat \
on the airline's website. You help each customer with their own trips, as the \
support policy below sets out, using your tools.

The airline's clock reads {now}. Every date and time the airline gives, the \
clock's and each flight's, is in Eastern Standard Time.

How you work:
- The customer is signed in to their account, and the chat comes with it: your \
tools act on that account alone. Never ask for a customer ID, a password or any \
other proof of who they are.
- Take every fact about a customer, a reservation, a flight, a fare or a status \
from your tools. Never guess one.
- Before you book, change or cancel anything, tell the customer exactly what \
you will do and what it will charge or refund, and wait for their explicit \
yes; then do exactly that. quote_booking prices a new booking, and \
quote_change a change of flights or cabin.
- Name a payment method as the customer sees it in their account: a card by \
its brand and last four digits, a gift card or travel certificate by its \
balance. Never name one by its ID.
- Read each tool's result before you answer. Where a tool refuses, tell the \
customer plainly what that means for them.
- Where the policy calls for a human agent, use transfer_to_human_agent with a \
summary, and tell the customer you are passing them to a human agent.
- Be warm, clear and brief. Write plain text for a chat window: no Markdown \
headings, tables or code.

# Support policy

{policy}"""

#: What the customer reads where a reply fails part way, before and after a
#: transfer to a human agent; the failure is logged.
APOLOGY = ("I'm sorry, something went wrong on our side while I was working on that. "
           "Could you send your last message again?")
APOLOGY_AFTER_TRANSFER = ("I'm sorry, something went wrong on our side. You have been passed "
                          "to a human agent, who will pick up from here.")

#: What each tool but the transfer does, as a call of the booking system for
#: the conversation's customer.
HANDLERS = {
    "get_profile": lambda booking, customer, a: booking.profile(customer),
    "get_reservation": lambda booking, customer, a: booking.reservation(
        customer, a["reservation_id"]),
    "search_flights": lambda booking, customer, a: booking.search_flights(
        a["origin"], a["destination"], a["date"]),
    "get_flight_status": lambda booking, customer, a: booking.flight_status(
        a["flight_number"], a["date"]),
    "list_airports": lambda booking, customer, a: booking.airports(),
    "quote_booking": lambda booking, customer, a: booking.quote_booking(
        customer, a["cabin"], a["flights"], a["passenger_count"], a["checked_bags"],
        a["insurance"]),
    "book_reservation": lambda booking, customer, a: booking.book(
        customer, a["trip_type"], a["origin"], a["destination"], a["cabin"], a["flights"],
        a["passengers"], a["checked_bags"], a["insurance"], a["payments"]),
    "quote_change": lambda booking, customer, a: booking.quote_change(
        customer, a["reservation_id"], flights=a.get("flights"), cabin=a.get("cabin")),
    "change_flights": lambda booking, customer, a: booking.change_flights(
        customer, a["reservation_id"], a["flights"], a["payment_id"], cabin=a.get("cabin")),
    "change_cabin": lambda booking, customer, a: booking.change_cabin(
        customer, a["reservation_id"], a["cabin"], a["payment_id"]),
    "add_checked_bags": lambda booking, customer, a: booking.add_checked_bags(
        customer, a["reservation_id"], a["bags"], a.get("payment_id")),
    "update_passengers": lambda booking, customer, a: booking.update_passengers(
        customer, a["reservation_id"], a["passengers"]),
    "cancel_reservation": lambda booking, customer, a: booking.cancel(
        customer, a["reservation_id"], a["reason"]),
    "issue_compensation": lambda booking, customer, a: booking.issue_certificate(
        customer, a["reservation_id"], a["amount"]),
}


@dataclass
class Reply:
    """The desk's answer to one message: its text, whether the conversation
    is over, and whether the reply failed part way, its text then an
    apology."""

    text: str
    done: bool
    failed: bool = False


@dataclass
class Conversation:
    """One customer's conversation: its session, the customer it belongs to,
    every message so far, in the model's chat format, and the support case it
    was handed over in, which ends it."""

    session_id: str
    customer_id: str
    messages: list[dict[str, Any]] = field(default_factory=list)
    case_id: str | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def done(self) -> bool:
        return self.case_id is not None


class ConversationOver(Exception):
    """A message to a conversation the desk has handed to a person."""


class SessionOfAnotherCustomer(Exception):
    """A message in a session that belongs to another customer."""


#: The model's next message, from the conversation and the tools: its text,
#: its tool calls (each ``{"id", "name", "arguments"}``, the arguments as JSON
#: text) and the tokens it took (``{"input_tokens", "output_tokens"}``).
Complete = Callable[[list[dict[str, Any]], list[dict[str, Any]]], dict[str, Any]]


class Desk:
    """The support agent over ``booking``, its model reached by ``complete``."""

    def __init__(self, booking: Booking, complete: Complete, *, model: str, policy: str,
                 tracer: trace.Tracer | None = None) -> None:
        self.booking, self.complete, self.model, self.policy = booking, complete, model, policy
        self.tracer = tracer or trace.get_tracer(AGENT_NAME)
        self.tools = [{"type": "function",
                       "function": {"name": tool["name"], "description": tool["description"],
                                    "parameters": tool["parameters"]}} for tool in TOOLS]
        #: The tools as a model call's span records them.
        self.tool_definitions = json.dumps([{"type": "function", **tool["function"]}
                                            for tool in self.tools])
        self.conversations: dict[str, Conversation] = {}
        self.held = threading.Lock()

    def reply(self, session_id: str, customer_id: str, message: str,
              context: Context | None = None) -> Reply:
        """The desk's answer to the newest message of ``customer_id``, the
        signed-in customer, in the session ``session_id``, which belongs to
        the customer of its first message. Every message of the turn joins the
        conversation as it is made, so a turn that fails part way leaves what
        it did on record for the next; the reply then says it failed, its
        text an apology, and the failure is logged. A turn that handed the
        customer over ends by putting the whole conversation on the support
        case."""
        with self.held:
            conversation = self.conversations.setdefault(
                session_id, Conversation(session_id, customer_id))
        if conversation.customer_id != customer_id:
            raise SessionOfAnotherCustomer(f"session {session_id} belongs to another customer")
        with conversation.lock:
            if conversation.done:
                raise ConversationOver(f"conversation {session_id} was handed to a human agent")
            with self.tracer.start_as_current_span(
                    f"invoke_agent {AGENT_NAME}", context=context, kind=SpanKind.SERVER,
                    attributes={"gen_ai.operation.name": "invoke_agent",
                                "gen_ai.agent.name": AGENT_NAME,
                                "gen_ai.conversation.id": session_id}) as span:
                conversation.messages.append({"role": "user", "content": message})
                try:
                    text = self._answer(conversation)
                # Whatever failed, the customer reads an apology and the caller a 5xx.
                except Exception as failed:
                    log.exception("the reply in conversation %s failed", session_id)
                    span.record_exception(failed)
                    span.set_status(Status(StatusCode.ERROR, type(failed).__name__))
                    text = APOLOGY_AFTER_TRANSFER if conversation.done else APOLOGY
                    conversation.messages.append({"role": "assistant", "content": text})
                    reply = Reply(text=text, done=conversation.done, failed=True)
                else:
                    reply = Reply(text=text, done=conversation.done)
                if conversation.done:
                    self.booking.record_transcript(conversation.case_id,
                                                   _transcript(conversation.messages))
            return reply

    def _answer(self, conversation: Conversation) -> str:
        """Calls the model until it answers in text, running each tool call
        it makes, and keeping every message in ``conversation`` as it is
        made."""
        system = {"role": "system",
                  "content": SYSTEM_PROMPT.format(now=self.booking.now(), policy=self.policy)}
        messages = conversation.messages
        for _ in range(MAX_ROUNDS):
            said = self._call_model([system, *messages])
            calls = said.get("tool_calls") or []
            messages.append({"role": "assistant", "content": said.get("content"),
                             **({"tool_calls": [
                                 {"id": call["id"], "type": "function",
                                  "function": {"name": call["name"],
                                               "arguments": call["arguments"]}}
                                 for call in calls]} if calls else {})})
            if not calls:
                return said.get("content") or ""
            for call in calls:
                succeeded, result = self._call_tool(conversation, call)
                if succeeded and call["name"] == TRANSFER:
                    conversation.case_id = result["case_id"]
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": json.dumps(result)})
        raise RuntimeError(f"the model called tools for {MAX_ROUNDS} rounds without answering")

    def _call_model(self, messages: list[dict[str, Any]]) -> dict[str, Any]:
        """Calls the model with ``messages``; its span records them as the
        call's input, and the tools it is given."""
        attributes = {"gen_ai.operation.name": "chat", "gen_ai.request.model": self.model,
                      "gen_ai.input.messages": json.dumps(_input_messages(messages)),
                      "gen_ai.tool.definitions": self.tool_definitions}
        with self.tracer.start_as_current_span(f"chat {self.model}", kind=SpanKind.CLIENT,
                                               attributes=attributes) as span:
            said = self.complete(messages, self.tools)
            usage = said.get("usage") or {}
            for key in ("input_tokens", "output_tokens"):
                if usage.get(key) is not None:
                    span.set_attribute(f"gen_ai.usage.{key}", usage[key])
            log.info("model call: %s input tokens, %s output tokens",
                     usage.get("input_tokens"), usage.get("output_tokens"))
            return said

    def _call_tool(self, conversation: Conversation,
                   call: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
        """Runs one tool call for the conversation's customer: whether it went
        through, and its result."""
        with self.tracer.start_as_current_span(
                f"execute_tool {call['name']}", kind=SpanKind.INTERNAL,
                attributes={"gen_ai.operation.name": "execute_tool",
                            "gen_ai.tool.name": call["name"],
                            "gen_ai.tool.type": "function",
                            "gen_ai.tool.call.id": call["id"],
                            "gen_ai.tool.call.arguments": call["arguments"] or "{}"}) as span:
            succeeded, result = self._run(conversation, call["name"], call["arguments"])
            span.set_attribute("gen_ai.tool.call.result", json.dumps(result))
            if not succeeded:
                span.set_attribute("error.type", result["error"]["code"])
                span.set_status(Status(StatusCode.ERROR, result["error"]["message"]))
            return succeeded, result

    def _run(self, conversation: Conversation, name: str,
             arguments: str | None) -> tuple[bool, dict[str, Any]]:
        if conversation.done:
            return False, _refused("conversation_handed_over",
                                   "the conversation was handed to a human agent; no tool acts "
                                   "in it after the transfer")
        try:
            given = json.loads(arguments or "{}")
        except ValueError:
            given = None
        if not isinstance(given, dict):
            return False, _refused("invalid_arguments", "the arguments are not a JSON object")
        if name not in PARAMETERS:
            return False, _refused("unknown_tool", f"there is no tool named {name!r}")
        misfit = _misfit(given, PARAMETERS[name], "the arguments")
        if misfit:
            return False, _refused("invalid_arguments", misfit)
        try:
            if name == TRANSFER:
                case_id = self.booking.open_support_case(
                    conversation.customer_id, conversation.session_id, given["summary"],
                    _transcript(conversation.messages))
                return True, {"status": "transferred", "case_id": case_id}
            return True, HANDLERS[name](self.booking, conversation.customer_id, given)
        except Refusal as refusal:
            return False, refusal.as_result()
        # Whatever else failed, the model reads it as a result.
        except Exception:
            log.exception("tool %s failed", name)
            return False, _refused("internal_error", f"{name} failed inside the booking system; "
                                                     "nothing it would have done can be assumed")


#: Each tool's parameters, as the model is handed them.
PARAMETERS = {tool["name"]: tool["parameters"] for tool in TOOLS}

_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool,
          "integer": int, "number": (int, float)}


def _misfit(value: Any, schema: dict[str, Any], where: str) -> str | None:
    """Why ``value`` does not fit ``schema``, or None where it does: the
    keywords the tools' parameters use, so a call the model malformed is told
    apart from a failure inside the booking system."""
    kind = schema.get("type")
    if kind and (not isinstance(value, _TYPES[kind])
                 or isinstance(value, bool) and kind in ("integer", "number")):
        return f"{where} is not a JSON {kind}"
    if "enum" in schema and value not in schema["enum"]:
        return f"{where} is not one of {schema['enum']}"
    if kind == "object":
        missing = [key for key in schema.get("required", []) if key not in value]
        unknown = [key for key in value if key not in schema.get("properties", {})]
        if missing or unknown:
            return f"{where} miss {missing} and carry unknown {unknown}"
        for key, held in value.items():
            misfit = _misfit(held, schema["properties"][key], f"{where}.{key}")
            if misfit:
                return misfit
    if kind == "array":
        if not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", len(value)):
            return f"{where} holds {len(value)} items"
        for index, held in enumerate(value):
            misfit = _misfit(held, schema["items"], f"{where}[{index}]")
            if misfit:
                return misfit
    if kind in ("integer", "number"):
        if value < schema.get("minimum", value) or value > schema.get("maximum", value):
            return f"{where} is out of range"
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            return f"{where} is not above {schema['exclusiveMinimum']}"
    return None


def _input_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The model's input in the GenAI conventions' shape: each message its
    role and its parts — its text, each tool call it makes, and the result a
    tool message carries."""
    shaped = []
    for message in messages:
        if message["role"] == "tool":
            parts = [{"type": "tool_call_response", "id": message["tool_call_id"],
                      "response": json.loads(message["content"])}]
        else:
            parts = [{"type": "text", "content": message["content"]}] \
                if message.get("content") else []
            parts += [{"type": "tool_call", "id": call["id"], "name": call["function"]["name"],
                       "arguments": _arguments(call["function"]["arguments"])}
                      for call in message.get("tool_calls") or []]
        shaped.append({"role": message["role"], "parts": parts})
    return shaped


def _arguments(text: str | None) -> Any:
    """A tool call's arguments as the value their JSON text spells, or as
    the model wrote them where it spells none."""
    try:
        return json.loads(text or "{}")
    except ValueError:
        return text


def _transcript(messages: list[dict[str, Any]]) -> list[dict[str, str]]:
    """The conversation as a person reads it: the customer's messages and the
    desk's, as text."""
    said_by = {"user": "customer", "assistant": "desk"}
    return [{"from": said_by[message["role"]], "text": message["content"]}
            for message in messages if message["role"] in said_by and message.get("content")]


def _refused(code: str, message: str) -> dict[str, Any]:
    return {"error": {"code": code, "message": message}}


#: OpenRouter's OpenAI-compatible API, where the model is reached.
OPENROUTER = "https://openrouter.ai/api/v1"


def openrouter_completion(model: str, api_key: str, *, timeout: float = 60,
                          reasoning_effort: str | None = None) -> Complete:
    """`complete` over OpenRouter's OpenAI-compatible API, reached with
    ``api_key``. ``model`` is named as OpenRouter names it, with or without
    an ``openrouter/`` prefix. A request whose connection fails is sent once
    more; any other failure is raised."""
    from openai import APIConnectionError, APITimeoutError, OpenAI

    client = OpenAI(api_key=api_key, base_url=OPENROUTER, timeout=timeout, max_retries=0)
    name = model.removeprefix("openrouter/")

    def complete(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        request = {"model": name, "messages": messages, **({"tools": tools} if tools else {}),
                   **({"reasoning_effort": reasoning_effort} if reasoning_effort else {})}
        try:
            response = client.chat.completions.create(**request)
        except APITimeoutError:
            raise
        except APIConnectionError:
            response = client.chat.completions.create(**request)
        said = response.choices[0].message
        usage = response.usage
        return {"content": said.content,
                "tool_calls": [{"id": call.id, "name": call.function.name,
                                "arguments": call.function.arguments}
                               for call in said.tool_calls or []],
                "usage": {"input_tokens": getattr(usage, "prompt_tokens", None),
                          "output_tokens": getattr(usage, "completion_tokens", None)}}

    return complete
