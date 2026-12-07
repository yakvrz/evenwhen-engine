"""The retail desk: a chat model in a tool-calling loop, its tools τ³-bench
retail's, acting on the records of the conversation's session.

Each conversation is kept here, under the session id the website sends with
every message, so a request carries the user's newest message alone. The user
is not signed in: the desk finds who they are with its own tools, as the
policy says, and every tool acts on the session's own copy of the records:
each tool but the transfer is the method of `store.Database` of its name, run
by `Store.call`. For each message the desk calls the model with the system prompt, the
conversation so far and the tools; runs every tool call the model makes and
hands it the results; and repeats until the model answers in text. A transfer
to a human agent ends the conversation: every tool call after it in the same
turn is refused, and once the turn ends the transfer holds the whole
conversation, the desk's closing message included.

The system prompt is the one τ³'s agent is given: its instructions, then the
policy, τ³'s `policy.md`, word for word. A tool's answer reaches the model as
τ³'s does: a text as it is, a record as JSON, and a call that fails as
``Error: `` and why.

The model is reached through `complete`, one function from the conversation
and the tools to the model's next message, so the loop runs the same over
OpenRouter's API (`openrouter_completion`) and over a scripted model in tests.
"""
from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Callable

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.trace import SpanKind, Status, StatusCode

from .logs import event
from .store import Store
from .tools import TOOLS, TRANSFER

log = logging.getLogger("retail_desk")

AGENT_NAME = "retail-desk"

#: Model calls one reply may take: bounds a model that never stops calling tools.
MAX_ROUNDS = 24

INSTRUCTIONS = """\
You are a customer service agent that helps the user according to the <policy> provided below.
Never tell the user anything about another user's account, such as its user id, name, address, \
orders or payment methods, even when you turn down a request about it.
In each turn you can either:
- Send a message to the user.
- Make a tool call.
You cannot do both at the same time.

Try to be helpful and always follow the policy. Always make sure you generate valid JSON only."""

SYSTEM_PROMPT = """\
<instructions>
{instructions}
</instructions>
<policy>
{policy}
</policy>"""

#: What the user reads where a reply fails part way, before and after a
#: transfer to a human agent; the failure is logged.
APOLOGY = ("I'm sorry, something went wrong on our side while I was working on that. "
           "Could you send your last message again?")
APOLOGY_AFTER_TRANSFER = ("I'm sorry, something went wrong on our side. You have been "
                          "transferred to a human agent, who will pick up from here.")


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
    """One conversation: its session, every message so far, in the model's
    chat format, and whether the user was transferred to a human agent,
    which ends it."""

    session_id: str
    messages: list[dict[str, Any]] = field(default_factory=list)
    transferred: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def done(self) -> bool:
        return self.transferred


class ConversationOver(Exception):
    """A message to a conversation the desk has transferred to a person."""


class SessionNotStarted(Exception):
    """A message in a session the back office has not started."""


#: The model's next message, from the conversation and the tools: its text,
#: its tool calls (each ``{"id", "name", "arguments"}``, the arguments as JSON
#: text) and the tokens it took (``{"input_tokens", "output_tokens"}``).
Complete = Callable[[list[dict[str, Any]], list[dict[str, Any]]], dict[str, Any]]


class Desk:
    """The retail desk over ``store``, its model reached by ``complete``,
    with ``policy`` in its system prompt."""

    def __init__(self, store: Store, complete: Complete, *, model: str, policy: str,
                 tracer: trace.Tracer | None = None) -> None:
        self.store, self.complete, self.model = store, complete, model
        self.system_prompt = SYSTEM_PROMPT.format(instructions=INSTRUCTIONS, policy=policy)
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
        """The desk's answer to the user's newest message in the session
        ``session_id``, which the back office started. Every message of the
        turn joins the conversation as it is made, so a turn that fails part
        way leaves what it did on record for the next; the reply then says
        it failed, its text an apology, and the failure is logged. A turn
        that transferred the user ends by putting the whole conversation on
        the transfer."""
        if not self.store.is_session(session_id):
            raise SessionNotStarted(f"no session has the id {session_id!r}")
        with self.held:
            conversation = self.conversations.setdefault(session_id, Conversation(session_id))
        with conversation.lock:
            if conversation.done:
                raise ConversationOver(f"conversation {session_id} was transferred to a "
                                       "human agent")
            with self.tracer.start_as_current_span(
                    f"invoke_agent {AGENT_NAME}", context=context, kind=SpanKind.SERVER,
                    attributes={"gen_ai.operation.name": "invoke_agent",
                                "gen_ai.agent.name": AGENT_NAME,
                                "gen_ai.conversation.id": session_id}) as span:
                conversation.messages.append({"role": "user", "content": message})
                try:
                    text = self._answer(conversation)
                # Whatever failed, the user reads an apology and the caller a 5xx.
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
                    self.store.record_conversation(session_id,
                                                   _transcript(conversation.messages))
            return reply

    def forget(self, session_id: str) -> None:
        """Drops the conversation of a session the back office deleted."""
        with self.held:
            self.conversations.pop(session_id, None)

    def _answer(self, conversation: Conversation) -> str:
        """Calls the model until it answers in text, running each tool call
        it makes, and keeping every message in ``conversation`` as it is
        made."""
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
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": content})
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
            event("model_call", model=self.model, input_tokens=usage.get("input_tokens"),
                  output_tokens=usage.get("output_tokens"))
            return said

    def _call_tool(self, conversation: Conversation,
                   call: dict[str, Any]) -> tuple[bool, str]:
        """Runs one tool call on the conversation's records: whether it went
        through, and what the model reads of it. The span records the
        tool's answer as JSON; a call that failed records its error."""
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
            return True, answered if isinstance(answered, str) else json.dumps(answered)

    def _run(self, conversation: Conversation, name: str, arguments: str | None) -> Any:
        """What the tool ``name`` answers to ``arguments``; raises `_Failed`
        where the call does not go through."""
        if conversation.done:
            raise _Failed("conversation_transferred", "the conversation was transferred to a "
                                                      "human agent; no tool acts in it after "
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
                return self.store.transfer(conversation.session_id, given["summary"])
            return self.store.call(conversation.session_id, name, given)
        # A tool refuses as τ³'s does, with its reason; the model reads any
        # other failure of a tool the same way, as τ³'s agent does, and it is
        # logged.
        except ValueError as refused:
            raise _Failed(type(refused).__name__, str(refused)) from refused
        except Exception as failed:
            log.exception("tool %s failed", name)
            raise _Failed(type(failed).__name__, str(failed)) from failed


class _Failed(Exception):
    """A tool call that did not go through: what kind of failure, and why."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind, self.message = kind, message


#: Each tool's parameters, as the model is handed them.
PARAMETERS = {tool["name"]: tool["parameters"] for tool in TOOLS}

_TYPES = {"object": dict, "array": list, "string": str}


def _misfit(value: Any, schema: dict[str, Any], where: str) -> str | None:
    """Why ``value`` does not fit ``schema``, or None where it does: the
    keywords the tools' parameters use, so a call the model malformed is told
    apart from a refusal of the tool's."""
    kind = schema.get("type")
    if kind and not isinstance(value, _TYPES[kind]):
        return f"{where} is not a JSON {kind}"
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
        for index, held in enumerate(value):
            misfit = _misfit(held, schema["items"], f"{where}[{index}]")
            if misfit:
                return misfit
    return None


def _input_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The model's input in the GenAI conventions' shape: each message its
    role and its parts — its text, each tool call it makes, and what a tool
    message carries: a record as the value its JSON spells, any other answer
    as the text the model read."""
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
    """A tool call's arguments as the value their JSON text spells, or as
    the model wrote them where it spells none."""
    try:
        return json.loads(text or "{}")
    except ValueError:
        return text


def _transcript(messages: list[dict[str, Any]]) -> list[dict[str, str]]:
    """The conversation as a person reads it: the user's messages and the
    desk's, as text."""
    said_by = {"user": "user", "assistant": "desk"}
    return [{"from": said_by[message["role"]], "text": message["content"]}
            for message in messages if message["role"] in said_by and message.get("content")]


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
