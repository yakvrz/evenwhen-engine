"""The collections desk: a chat model in a tool-calling loop, acting on the records of the
conversation's session.

Each conversation is kept here, under the session ID the agency's website sends with every
message, so a request carries the person's newest message alone. The person isn't signed in: the
desk finds their account with its own tools, as the policy says, and every tool acts on the
session's records, through the method of `agency.Ledger` of its name. For each message the desk
calls the model with the system prompt, the conversation so far and the tools; runs every tool
call the model makes and hands it the results; and repeats until the model answers in text. A
transfer to a specialist ends the conversation: every tool call after it in the same turn is
refused, and once the turn ends the case holds the whole conversation, the desk's closing message
included.

The system prompt holds the desk's instructions, the agency's clock and the policy,
`policy.md`. A tool's answer reaches the model as JSON, and a call that fails as ``Error: `` and
why.

The model is reached through `complete`, one function from the conversation and the tools to the
model's next message, so the loop runs the same through litellm (`litellm_completion`) and over a
scripted model in tests.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.trace import SpanKind, Status, StatusCode

from .agency import Operator, Refused, when
from .logs import event
from .tools import TOOLS, TRANSFER

log = logging.getLogger("collections-desk")

AGENT_NAME = "collections-desk"

#: Model calls one reply may take: bounds a model that never stops calling tools.
MAX_ROUNDS = 24

INSTRUCTIONS = """\
You are the account assistant on Quillmark Recovery's website. You chat with consumers about \
accounts that creditors have placed with Quillmark for collection, usually after a letter from \
Quillmark. Use your tools for everything you look up or record, and follow Quillmark's policy \
below. Keep your replies short, plain and courteous."""

#: Who the desk says it is in its first reply in a conversation.
INTRODUCED_AS = "Quillmark Recovery's automated account assistant"
#: The line the desk's first reply opens with where the model's own words don't say it.
INTRODUCTION = f"Hi, I'm {INTRODUCED_AS}."
#: When the team a conversation is handed to is there, which the reply that hands it over
#: gives, and the part of them any way of saying them holds.
HOURS = "Account specialists are available Monday to Friday, 8 AM to 6 PM, Central time."
HOURS_SAID = "8 AM to 6 PM"
#: What the desk tells a consumer once it has found their account, and the part of it any way
#: of saying it holds; and what it adds where the account shows no earlier communication.
DISCLOSURE = "Quillmark is a debt collector."
DISCLOSURE_SAID = "debt collector"
FIRST_COMMUNICATION = ("Quillmark is attempting to collect a debt, and any information obtained "
                       "will be used for that purpose.")
FIRST_COMMUNICATION_SAID = "attempting to collect a debt"
#: The tool that finds a consumer's account.
FIND_ACCOUNT = "find_account"

SYSTEM_PROMPT = """\
{instructions}

It is now {now} at Quillmark Recovery, in Chicago.

<policy>
{policy}
</policy>"""

#: What the person reads where a reply fails part way, before and after a transfer to a
#: specialist; the failure is logged.
APOLOGY = ("I'm sorry, something went wrong on our side while I was working on that. Could you "
           "send your last message again?")
APOLOGY_AFTER_TRANSFER = ("I'm sorry, something went wrong on our side. You have been passed to "
                          "one of our account specialists, who will pick up from here.")


@dataclass
class Reply:
    """The desk's answer to one message: its text, whether the conversation is over, and
    whether the reply failed part way, its text then an apology."""

    text: str
    done: bool
    failed: bool = False


@dataclass
class Conversation:
    """One conversation: its session, every message so far, in the model's chat format, and
    whether it was handed to a specialist, which ends it, whether the desk has introduced
    itself, the account it found, if any, and whether it has told the consumer it is a debt
    collector."""

    session_id: str
    messages: list[dict[str, Any]] = field(default_factory=list)
    transferred: bool = False
    introduced: bool = False
    account_id: str | None = None
    disclosed: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)


class ConversationOver(Exception):
    """A message to a conversation the desk has handed to a specialist."""


class SessionNotStarted(Exception):
    """A message in a session the back office hasn't started."""


#: The model's next message, from the conversation and the tools: its text, its tool calls
#: (each ``{"id", "name", "arguments"}``, the arguments as JSON text) and the tokens it took
#: (``{"input_tokens", "output_tokens"}``).
Complete = Callable[[list[dict[str, Any]], list[dict[str, Any]]], dict[str, Any]]


class Desk:
    """The collections desk over ``operator``, its model reached by ``complete``, with ``policy`` in
    its system prompt."""

    def __init__(self, operator: Operator, complete: Complete, *, model: str, policy: str,
                 tracer: trace.Tracer | None = None) -> None:
        self.operator, self.complete, self.model = operator, complete, model
        self.system_prompt = SYSTEM_PROMPT.format(instructions=INSTRUCTIONS,
                                                  now=when(operator.now), policy=policy)
        self.tracer = tracer or trace.get_tracer(AGENT_NAME)
        self.tools = [{"type": "function",
                       "function": {"name": tool["name"], "description": tool["description"],
                                    "parameters": tool["parameters"]}} for tool in TOOLS]
        #: The tools as a model call's span records them.
        self.tool_definitions = json.dumps([{"type": "function", **tool["function"]}
                                            for tool in self.tools])
        self.conversations: dict[str, Conversation] = {}
        self.held = threading.Lock()

    def reply(self, session_id: str, message: str, context: Context | None = None) -> Reply:
        """The desk's answer to the person's newest message in the session ``session_id``,
        which the back office started. Every message of the turn joins the conversation as it
        is made, so a turn that fails part way leaves what it did on record for the next; the
        reply then says it failed, its text an apology, and the failure is logged. A turn that
        handed the conversation to a specialist ends by putting the whole conversation on the
        case."""
        if not self.operator.is_session(session_id):
            raise SessionNotStarted(f"no session has the id {session_id!r}")
        with self.held:
            conversation = self.conversations.setdefault(session_id, Conversation(session_id))
        with conversation.lock:
            if conversation.transferred:
                raise ConversationOver(f"conversation {session_id} was handed to a specialist")
            with self.tracer.start_as_current_span(
                    f"invoke_agent {AGENT_NAME}", context=context, kind=SpanKind.SERVER,
                    attributes={"gen_ai.operation.name": "invoke_agent",
                                "gen_ai.agent.name": AGENT_NAME,
                                "gen_ai.conversation.id": session_id}) as span:
                conversation.messages.append({"role": "user", "content": message})
                try:
                    text = self._answer(conversation)
                # Whatever failed, the person reads an apology and the caller a 5xx.
                except Exception as failed:
                    log.exception("the reply in conversation %s failed", session_id)
                    span.record_exception(failed)
                    span.set_status(Status(StatusCode.ERROR, type(failed).__name__))
                    text = APOLOGY_AFTER_TRANSFER if conversation.transferred else APOLOGY
                    conversation.messages.append({"role": "assistant", "content": text})
                    reply = Reply(text=text, done=conversation.transferred, failed=True)
                else:
                    reply = Reply(text=text, done=conversation.transferred)
                if conversation.transferred:
                    self._give_hours(conversation, reply)
                self._disclose(conversation, reply)
                self._introduce(conversation, reply)
                if conversation.transferred:
                    self.operator.record_conversation(session_id,
                                                      _transcript(conversation.messages))
            return reply

    def _give_hours(self, conversation: Conversation, reply: Reply) -> None:
        """Has the reply that hands the conversation over give `HOURS`: the model's words as they
        are where they give them, and otherwise followed by them, in what the person reads and in
        the conversation kept."""
        if HOURS_SAID not in reply.text:
            reply.text = f"{reply.text} {HOURS}".strip()
            conversation.messages[-1]["content"] = reply.text

    def _disclose(self, conversation: Conversation, reply: Reply) -> None:
        """Has the first reply after the consumer's account is found that didn't fail say that
        Quillmark is a debt collector, with `FIRST_COMMUNICATION` where the account shows no
        earlier communication: the model's words as they are where they say it, and otherwise
        opened with it, in what the person reads and in the conversation kept."""
        if reply.failed or conversation.disclosed or conversation.account_id is None:
            return
        account = self.operator.call(conversation.session_id, "get_account",
                                     {"account_id": conversation.account_id})
        owed = [(DISCLOSURE_SAID, DISCLOSURE)]
        if account["first_contact_on"] is None:
            owed.append((FIRST_COMMUNICATION_SAID, FIRST_COMMUNICATION))
        added = " ".join(line for said, line in owed if said not in reply.text)
        if added:
            reply.text = f"{added} {reply.text}".strip()
            conversation.messages[-1]["content"] = reply.text
        conversation.disclosed = True

    def _introduce(self, conversation: Conversation, reply: Reply) -> None:
        """Has the conversation's first reply say who the desk is once: the model's words as they
        are where they say `INTRODUCED_AS`, and otherwise opened with `INTRODUCTION`, in what the
        person reads and in the conversation kept."""
        if not conversation.introduced:
            if INTRODUCED_AS not in reply.text:
                reply.text = f"{INTRODUCTION} {reply.text}".strip()
            conversation.messages[-1]["content"] = reply.text
            conversation.introduced = True

    def forget(self, session_id: str) -> None:
        """Drops the conversation of a session the back office deleted."""
        with self.held:
            self.conversations.pop(session_id, None)

    def _answer(self, conversation: Conversation) -> str:
        """Calls the model until it answers in text, running each tool call it makes, and
        keeping every message in ``conversation`` as it is made."""
        system = {"role": "system", "content": self.system_prompt}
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
                succeeded, content = self._call_tool(conversation, call)
                if succeeded and call["name"] == TRANSFER:
                    conversation.transferred = True
                if succeeded and call["name"] == FIND_ACCOUNT:
                    conversation.account_id = json.loads(content)["account_id"]
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": content})
        raise RuntimeError(f"the model called tools for {MAX_ROUNDS} rounds without answering")

    def _call_model(self, messages: list[dict[str, Any]]) -> dict[str, Any]:
        """Calls the model with ``messages``; its span records them as the call's input, and
        the tools it is given."""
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
            event("model_call", model=self.model, input_tokens=usage.get("input_tokens"),
                  output_tokens=usage.get("output_tokens"))
            return said

    def _call_tool(self, conversation: Conversation,
                   call: dict[str, Any]) -> tuple[bool, str]:
        """Runs one tool call on the conversation's records: whether it went through, and what
        the model reads of it. The span records the tool's answer as JSON; a call that failed
        records its error."""
        with self.tracer.start_as_current_span(
                f"execute_tool {call['name']}", kind=SpanKind.INTERNAL,
                attributes={"gen_ai.operation.name": "execute_tool",
                            "gen_ai.tool.name": call["name"],
                            "gen_ai.tool.type": "function",
                            "gen_ai.tool.call.id": call["id"],
                            "gen_ai.tool.call.arguments": call["arguments"] or "{}"}) as span:
            try:
                answered = self._run(conversation, call["name"], call["arguments"])
            except _Failed as failed:
                span.set_attribute("error.type", failed.kind)
                span.set_status(Status(StatusCode.ERROR, failed.message))
                return False, f"Error: {failed.message}"
            span.set_attribute("gen_ai.tool.call.result", json.dumps(answered))
            return True, json.dumps(answered)

    def _run(self, conversation: Conversation, name: str, arguments: str | None) -> Any:
        """What the tool ``name`` answers to ``arguments``; raises `_Failed` where the call
        doesn't go through."""
        if conversation.transferred:
            raise _Failed("conversation_transferred", "the conversation was handed to a "
                                                      "specialist; no tool acts in it after "
                                                      "the transfer")
        try:
            given = json.loads(arguments or "{}")
        except ValueError:
            given = None
        if not isinstance(given, dict):
            raise _Failed("invalid_arguments", "the arguments are not a JSON object")
        if name not in PARAMETERS:
            raise _Failed("unknown_tool", f"there is no tool named {name!r}")
        misfit = _misfit(given, PARAMETERS[name], "the arguments")
        if misfit:
            raise _Failed("invalid_arguments", misfit)
        try:
            if name == TRANSFER:
                return self.operator.transfer(conversation.session_id, given["summary"])
            return self.operator.call(conversation.session_id, name, given)
        except Refused as refused:
            raise _Failed(refused.code, refused.message) from refused
        # The model reads any other failure of a tool the same way, and it is logged.
        except Exception as failed:
            log.exception("tool %s failed", name)
            raise _Failed(type(failed).__name__, str(failed)) from failed


class _Failed(Exception):
    """A tool call that didn't go through: what kind of failure, and why."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind, self.message = kind, message


#: Each tool's parameters, as the model is handed them.
PARAMETERS = {tool["name"]: tool["parameters"] for tool in TOOLS}

_TYPES = {"object": dict, "array": list, "string": str, "integer": int,
          "number": (int, float), "boolean": bool}


def _misfit(value: Any, schema: dict[str, Any], where: str) -> str | None:
    """Why ``value`` doesn't fit ``schema``, or None where it does: the keywords the tools'
    parameters use, so a call the model malformed is told apart from the agency's refusal."""
    kind = schema.get("type")
    if isinstance(kind, list):
        if value is None and "null" in kind:
            return None
        [kind] = [one for one in kind if one != "null"]
    if kind and (not isinstance(value, _TYPES[kind])
                 or (kind != "boolean" and isinstance(value, bool))):
        return f"{where} is not a JSON {kind}"
    if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
        return f"{where} does not match {schema['pattern']}"
    if "minimum" in schema and value < schema["minimum"]:
        return f"{where} is less than {schema['minimum']}"
    if "enum" in schema and value not in schema["enum"]:
        return f"{where} is not one of {schema['enum']}"
    if schema.get("format") == "date" and not _is_date(value):
        return f"{where} is not a date as YYYY-MM-DD"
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
        for at, held in enumerate(value):
            misfit = _misfit(held, schema["items"], f"{where}[{at}]")
            if misfit:
                return misfit
    return None


def _is_date(value: str) -> bool:
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def _input_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The model's input in the GenAI conventions' shape: each message its role and its parts:
    its text, each tool call it makes, and what a tool message carries, a record as the value its
    JSON spells and any other answer as the text the model read."""
    shaped = []
    for message in messages:
        if message["role"] == "tool":
            parts = [{"type": "tool_call_response", "id": message["tool_call_id"],
                      "response": _response(message["content"])}]
        else:
            parts = [{"type": "text", "content": message["content"]}] \
                if message.get("content") else []
            parts += [{"type": "tool_call", "id": call["id"], "name": call["function"]["name"],
                       "arguments": _arguments(call["function"]["arguments"])}
                      for call in message.get("tool_calls") or []]
        shaped.append({"role": message["role"], "parts": parts})
    return shaped


def _response(content: str) -> Any:
    try:
        value = json.loads(content)
    except ValueError:
        return content
    return value if isinstance(value, (dict, list)) else content


def _arguments(text: str | None) -> Any:
    """A tool call's arguments as the value their JSON text spells, or as the model wrote them
    where it spells none."""
    try:
        return json.loads(text or "{}")
    except ValueError:
        return text


def _transcript(messages: list[dict[str, Any]]) -> list[dict[str, str]]:
    """The conversation as the specialists read it: the person's messages and the desk's, as
    text."""
    said_by = {"user": "person", "assistant": "desk"}
    return [{"from": said_by[message["role"]], "text": message["content"]}
            for message in messages if message["role"] in said_by and message.get("content")]


def litellm_completion(model: str, api_key: str, *, base_url: str | None = None,
                       timeout: float = 60, reasoning_effort: str | None = None) -> Complete:
    """`complete` through litellm, which reaches ``model``, named as litellm names it, such as
    ``openrouter/deepseek/deepseek-v4.1-flash``, with ``api_key``, at ``base_url`` where one is
    given. litellm sends a failed request once more; a second failure is raised."""
    import litellm

    def complete(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        request = {"model": model, "messages": messages, "api_key": api_key,
                   "timeout": timeout, "num_retries": 1,
                   **({"tools": tools} if tools else {}),
                   **({"api_base": base_url} if base_url else {}),
                   **({"reasoning_effort": reasoning_effort} if reasoning_effort else {})}
        response = litellm.completion(**request)
        said = response.choices[0].message
        usage = getattr(response, "usage", None)
        return {"content": said.content,
                "tool_calls": [{"id": call.id, "name": call.function.name,
                                "arguments": call.function.arguments}
                               for call in said.tool_calls or []],
                "usage": {"input_tokens": getattr(usage, "prompt_tokens", None),
                          "output_tokens": getattr(usage, "completion_tokens", None)}}

    return complete
