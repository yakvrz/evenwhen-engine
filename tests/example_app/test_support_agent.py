"""The airline example's support agent: its tools, its tool-calling loop
over a scripted model, the chat route the website calls for a signed-in
customer, and the spans each reply exports."""
from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest

pytest.importorskip("opentelemetry", reason="the example's app traces with OpenTelemetry: "
                                            "pip install -e '.[airline-desk]'")

from fastapi.testclient import TestClient  # noqa: E402

from airline_app import MAYA, a_customer, fresh_booking, module  # noqa: E402
from evenwhen.core.schema_validation import validate_json_schema_value  # noqa: E402
from evenwhen.episodes.traces import (  # noqa: E402
    Span,
    instructions_of,
    model_calls_of,
    tools_of,
)
from test_booking_system import _book, _direct, _on  # noqa: E402

booking_module = module("booking")
desk_module = module("desk")
server = module("server")
tools = module("tools")

POLICY = "Help the customer with their own trips."
TOKEN = "a-token-for-the-tests"
TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
PARENT_ID = "00f067aa0ba902b7"


def said(text=None, *calls):
    """One scripted model message: its text, or its tool calls, each
    ``(name, arguments)``."""
    return {"content": text,
            "tool_calls": [{"id": f"call_{index}", "name": name, "arguments": json.dumps(given)}
                           for index, (name, given) in enumerate(calls)],
            "usage": {"input_tokens": 10, "output_tokens": 5}}


class ScriptedModel:
    """A model that says what it is scripted to, in order, and keeps every
    conversation it was handed."""

    def __init__(self, *script):
        self.script, self.handed = list(script), []

    def __call__(self, messages, tools):
        self.handed.append((json.loads(json.dumps(messages)), tools))
        return self.script.pop(0)


@pytest.fixture
def booking(tmp_path):
    return fresh_booking(tmp_path)


def _desk(booking, model, tracer=None):
    return desk_module.Desk(booking, model, model="scripted", policy=POLICY, tracer=tracer)


def _client(booking, model):
    return TestClient(server.create_app(booking, _desk(booking, model), TOKEN))


def _signed_in(customer, session_id="session-1"):
    """The headers of a chat request for ``customer``, signed in."""
    return {"X-Session-Id": session_id, "X-Customer-Id": customer["customer_id"]}


def test_the_desk_runs_the_tools_its_model_calls_and_answers_in_text(booking):
    customer = a_customer(booking)
    model = ScriptedModel(said(None, ("get_profile", {})),
                          said("I have found your profile, Maya."))

    reply = _desk(booking, model).reply("session-1", customer["customer_id"], "Hi, it's Maya.")

    assert (reply.text, reply.done) == ("I have found your profile, Maya.", False)
    system, question = model.handed[0][0][:2]
    assert POLICY in system["content"] and booking.now() in system["content"]
    assert question == {"role": "user", "content": "Hi, it's Maya."}
    assert [tool["function"]["name"] for tool in model.handed[0][1]] == [
        tool["name"] for tool in module("tools").TOOLS]
    looked_up = json.loads(model.handed[1][0][-1]["content"])
    assert looked_up == booking.profile(customer["customer_id"])
    assert looked_up["first_name"] == "Maya"


def test_the_desk_keeps_each_conversation_under_its_session(booking):
    model = ScriptedModel(said("Hello."), said("Hello again."), said("Hello, someone else."))
    desk = _desk(booking, model)
    desk.reply("session-1", "maya", "Hi.")
    desk.reply("session-1", "maya", "Me again.")
    desk.reply("session-2", "noah", "Hi, I am new.")
    assert [message["content"] for message in model.handed[1][0][1:]] == [
        "Hi.", "Hello.", "Me again."]
    assert [message["content"] for message in model.handed[2][0][1:]] == ["Hi, I am new."]


def test_a_refused_or_malformed_call_is_answered_to_the_model_as_an_error(booking):
    customer = a_customer(booking)
    model = ScriptedModel(
        said(None, ("get_reservation", {"reservation_id": "ZZZZZZ"}),
             ("get_reservation", {}),
             ("get_profile", {"customer_id": customer["customer_id"]}),
             ("no_such_tool", {})),
        said("I could not find that reservation."))

    _desk(booking, model).reply("session-1", customer["customer_id"], "Where is ZZZZZZ?")

    errors = [json.loads(message["content"])["error"]["code"]
              for message in model.handed[1][0] if message["role"] == "tool"]
    assert errors == ["reservation_not_found", "invalid_arguments", "invalid_arguments",
                      "unknown_tool"]


def test_a_writing_tool_that_names_a_customer_is_refused_and_does_nothing(booking):
    customer = a_customer(booking)
    made = _book(booking, customer, [_on(_direct(booking, "MIA", "LAX", "2024-05-22"))])
    model = ScriptedModel(
        said(None, ("cancel_reservation", {"reservation_id": made["reservation_id"],
                                           "reason": "change_of_plans",
                                           "customer_id": customer["customer_id"]})),
        said("I could not cancel it."))

    _desk(booking, model).reply("session-1", customer["customer_id"], "Cancel it.")

    refused = json.loads(model.handed[1][0][-1]["content"])
    assert refused["error"]["code"] == "invalid_arguments"
    assert booking.reservation(customer["customer_id"], made["reservation_id"])["status"] == \
        "active"


def test_a_call_on_another_customers_reservation_is_refused_as_not_found(booking):
    holder, other = a_customer(booking), a_customer(booking, session_id="another-session")
    held = _book(booking, holder, [_on(_direct(booking, "MIA", "LAX", "2024-05-22"))])
    theirs = {"reservation_id": held["reservation_id"]}
    model = ScriptedModel(
        said(None, ("get_reservation", theirs),
             ("cancel_reservation", {**theirs, "reason": "change_of_plans"})),
        said("I cannot find that reservation on your account."))

    _desk(booking, model).reply("session-1", other["customer_id"],
                                f"Cancel {held['reservation_id']}.")

    errors = [json.loads(message["content"])["error"]["code"]
              for message in model.handed[1][0] if message["role"] == "tool"]
    assert errors == ["reservation_not_found", "reservation_not_found"]
    assert booking.reservation(holder["customer_id"], held["reservation_id"])["status"] == \
        "active"


def test_the_chat_admits_only_a_signed_in_customer_the_airline_knows(booking):
    customer = a_customer(booking)
    model = ScriptedModel()
    client = _client(booking, model)

    unsigned = client.post("/v1/chat", headers={"X-Session-Id": "session-1"},
                           json={"message": "Hi."})
    unknown = client.post("/v1/chat", json={"message": "Hi."},
                          headers={"X-Session-Id": "session-1", "X-Customer-Id": "nobody_0000"})

    assert (unsigned.status_code, unsigned.json()["error"]["code"]) == (401, "not_signed_in")
    assert unknown.status_code == 401
    assert model.handed == []
    assert client.post("/v1/chat", headers={"X-Customer-Id": customer["customer_id"]},
                       json={"message": "Hi."}).status_code == 400


def test_a_session_belongs_to_the_customer_of_its_first_message(booking):
    maya, other = a_customer(booking), a_customer(booking, session_id="another-session")
    model = ScriptedModel(said("Hello, Maya."))
    client = _client(booking, model)
    assert client.post("/v1/chat", headers=_signed_in(maya),
                       json={"message": "Hi."}).status_code == 200

    intruding = client.post("/v1/chat", headers=_signed_in(other),
                            json={"message": "Cancel her trip."})

    assert (intruding.status_code, intruding.json()["error"]["code"]) == (
        403, "session_of_another_customer")
    assert len(model.handed) == 1


def test_a_transfer_opens_a_support_case_and_ends_the_conversation(booking):
    customer = a_customer(booking)
    model = ScriptedModel(
        said("Hello Maya, how can I help?"),
        said(None, ("transfer_to_human_agent", {"summary": "Wants a wheelchair at the gate."})),
        said("I am passing you to a colleague who can arrange that."))
    client = _client(booking, model)
    session = _signed_in(customer)
    client.post("/v1/chat", headers=session, json={"message": "Hi."})

    answered = client.post("/v1/chat", headers=session, json={"message": "I need a wheelchair."})

    assert answered.json() == {"reply": "I am passing you to a colleague who can arrange that.",
                               "done": True}
    handed_over = json.loads(model.handed[-1][0][-1]["content"])
    transfer = next(tool for tool in tools.TOOLS if tool["name"] == tools.TRANSFER)
    validate_json_schema_value(handed_over, transfer["result"], "transfer result")
    assert handed_over["status"] == "transferred"
    record = client.get(f"/admin/customers/{customer['customer_id']}",
                        headers={"Authorization": f"Bearer {TOKEN}"}).json()
    [case] = record["support_cases"]
    assert (case["case_id"], case["summary"]) == (handed_over["case_id"],
                                                  "Wants a wheelchair at the gate.")
    with sqlite3.connect(booking.path) as db:
        session_id, transcript = db.execute(
            "SELECT session_id, transcript FROM support_cases WHERE case_id = ?",
            (case["case_id"],)).fetchone()
    assert session_id == "session-1"
    assert json.loads(transcript) == [
        {"from": "customer", "text": "Hi."},
        {"from": "desk", "text": "Hello Maya, how can I help?"},
        {"from": "customer", "text": "I need a wheelchair."},
        {"from": "desk", "text": "I am passing you to a colleague who can arrange that."}]
    again = client.post("/v1/chat", headers=session, json={"message": "Hello?"})
    assert (again.status_code, again.json()["error"]["code"]) == (409, "conversation_over")
    assert "human agent" in again.json()["error"]["message"]
    assert "support case" in again.json()["error"]["message"]


def test_no_tool_acts_after_a_transfer_in_the_same_turn(booking):
    customer = a_customer(booking)
    made = _book(booking, customer, [_on(_direct(booking, "MIA", "LAX", "2024-05-22"))])
    model = ScriptedModel(
        said(None, ("transfer_to_human_agent", {"summary": "Wants a person."}),
             ("cancel_reservation", {"reservation_id": made["reservation_id"],
                                     "reason": "change_of_plans"})),
        said("A colleague will take it from here."))

    reply = _desk(booking, model).reply("session-1", customer["customer_id"], "Cancel it.")

    assert reply.done
    transferred, refused = [json.loads(message["content"])
                            for message in model.handed[1][0] if message["role"] == "tool"]
    assert transferred["status"] == "transferred"
    assert refused["error"]["code"] == "conversation_handed_over"
    assert booking.reservation(customer["customer_id"], made["reservation_id"])["status"] == \
        "active"


def test_each_tool_call_is_a_span_in_the_trace_of_the_request(booking):
    pytest.importorskip("opentelemetry.sdk", reason="the spans are recorded by the OpenTelemetry "
                                                    "SDK: pip install -e '.[airline-desk]'")
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from opentelemetry.trace import StatusCode

    exported = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exported))
    customer = a_customer(booking)
    model = ScriptedModel(
        said(None, ("get_profile", {}), ("get_reservation", {"reservation_id": "ZZZZZZ"})),
        said("Found you."))
    desk = _desk(booking, model, tracer=provider.get_tracer("airline-desk"))
    client = TestClient(server.create_app(booking, desk, TOKEN, provider))

    client.post("/v1/chat", json={"message": "Hi."}, headers={
        **_signed_in(customer), "traceparent": f"00-{TRACE_ID}-{PARENT_ID}-01"})

    spans = {span.name: span for span in exported.get_finished_spans()}
    assert {span.context.trace_id for span in exported.get_finished_spans()} == {
        int(TRACE_ID, 16)}
    agent = spans["invoke_agent airline-desk"]
    assert agent.parent.span_id == int(PARENT_ID, 16)
    assert agent.attributes["gen_ai.conversation.id"] == "session-1"
    first, second = [span for span in exported.get_finished_spans()
                     if span.attributes.get("gen_ai.operation.name") == "chat"]
    assert first.attributes["gen_ai.usage.input_tokens"] == 10
    system = model.handed[0][0][0]
    assert json.loads(first.attributes["gen_ai.input.messages"]) == [
        {"role": "system", "parts": [{"type": "text", "content": system["content"]}]},
        {"role": "user", "parts": [{"type": "text", "content": "Hi."}]}]
    told, asked, called, found, refused = json.loads(second.attributes["gen_ai.input.messages"])
    assert told["role"] == "system" and asked["role"] == "user"
    assert called == {"role": "assistant", "parts": [
        {"type": "tool_call", "id": "call_0", "name": "get_profile", "arguments": {}},
        {"type": "tool_call", "id": "call_1", "name": "get_reservation",
         "arguments": {"reservation_id": "ZZZZZZ"}}]}
    assert found["role"] == "tool" and found["parts"][0]["type"] == "tool_call_response"
    assert found["parts"][0]["response"]["first_name"] == "Maya"
    assert refused["parts"][0]["id"] == "call_1"
    assert refused["parts"][0]["response"]["error"]["code"] == "reservation_not_found"
    defined = json.loads(first.attributes["gen_ai.tool.definitions"])
    declared = module("tools").TOOLS
    assert [tool["name"] for tool in defined] == [tool["name"] for tool in declared]
    assert all(tool["type"] == "function" and tool["description"] and tool["parameters"]
               for tool in defined)
    # A run reads the system prompt from these spans as the desk's instructions,
    # and the tools it was given apart from them.
    read = [Span(trace_id=TRACE_ID, name=span.name, start=span.start_time,
                 attributes=dict(span.attributes)) for span in exported.get_finished_spans()]
    assert instructions_of(read) == system["content"]
    assert [tool["name"] for tool in tools_of(read)] == [tool["name"] for tool in declared]
    # And its model calls: the model and the tokens each used.
    assert model_calls_of([Span(trace_id=TRACE_ID, name=span.name, start=span.start_time,
                                attributes=dict(span.attributes))
                           for span in exported.get_finished_spans()]) == [
        {"model": "scripted", "input_tokens": 10, "output_tokens": 5}] * 2
    calls = [span for span in exported.get_finished_spans()
             if span.attributes.get("gen_ai.operation.name") == "execute_tool"]
    assert [span.parent.span_id for span in calls] == [agent.context.span_id] * 2
    found, refused = calls
    assert found.attributes["gen_ai.tool.name"] == "get_profile"
    assert json.loads(found.attributes["gen_ai.tool.call.arguments"]) == {}
    assert json.loads(found.attributes["gen_ai.tool.call.result"])["first_name"] == "Maya"
    assert found.status.status_code != StatusCode.ERROR
    assert refused.status.status_code == StatusCode.ERROR
    assert refused.attributes["error.type"] == "reservation_not_found"


def test_every_tool_the_agent_is_given_is_bound_or_is_the_transfer():
    names = [tool["name"] for tool in tools.TOOLS]
    assert len(names) == len(set(names))
    assert set(names) == set(desk_module.HANDLERS) | {tools.TRANSFER}


def test_every_tool_answers_what_it_declares_and_its_refusal_too(booking):
    """Each tool run once as the agent would run it, and refused once where
    it can be: every answer within the tool's declared result."""
    customer = a_customer(booking)
    flight = _direct(booking, "MIA", "LAX", "2024-05-22")
    later = _direct(booking, "MIA", "LAX", "2024-05-24")
    held = _book(booking, customer, [_on(flight)])
    to_cancel = _book(booking, customer, [_on(flight)])
    reservation = {"reservation_id": held["reservation_id"]}
    calls = {
        "get_profile": {},
        "get_reservation": reservation,
        "search_flights": {"origin": "MIA", "destination": "LAX", "date": "2024-05-22"},
        "get_flight_status": {"flight_number": flight["flight_number"], "date": "2024-05-22"},
        "list_airports": {},
        "quote_booking": {"cabin": "economy", "flights": [_on(flight)],
                          "passenger_count": 1, "checked_bags": 0, "insurance": False},
        "book_reservation": {"trip_type": "one_way", "origin": "MIA",
                             "destination": "LAX", "cabin": "economy",
                             "flights": [_on(flight)], "passengers": [MAYA],
                             "checked_bags": 0, "insurance": False,
                             "payments": [{"payment_id": customer["card"],
                                           "amount": flight["fares"]["economy"]}]},
        "quote_change": {**reservation, "cabin": "business"},
        "change_flights": {**reservation, "flights": [_on(later)],
                           "payment_id": customer["card"]},
        "change_cabin": {**reservation, "cabin": "business", "payment_id": customer["card"]},
        "add_checked_bags": {**reservation, "bags": 1},
        "update_passengers": {**reservation, "passengers": [MAYA]},
        "cancel_reservation": {"reservation_id": to_cancel["reservation_id"],
                               "reason": "change_of_plans"},
        "issue_compensation": {**reservation, "amount": 50},
    }
    declared = {tool["name"]: tool for tool in tools.TOOLS}
    for name, arguments in calls.items():
        validate_json_schema_value(arguments, declared[name]["parameters"], f"{name} params")
        answer = desk_module.HANDLERS[name](booking, customer["customer_id"], arguments)
        validate_json_schema_value(answer, declared[name]["result"], f"{name} result")
        if name in ("search_flights", "get_flight_status", "list_airports"):
            continue
        with pytest.raises(booking_module.Refusal) as refused:
            desk_module.HANDLERS[name](booking, "nobody_0000", arguments)
        validate_json_schema_value(refused.value.as_result(), declared[name]["result"],
                                   f"{name} refusal")


def test_a_tool_that_fails_unexpectedly_answers_the_model_an_internal_error(booking):
    class Broken:
        def now(self):
            return booking.now()

        def profile(self, customer_id):
            raise ZeroDivisionError("a fault inside the booking system")

    model = ScriptedModel(said(None, ("get_profile", {})),
                          said("I could not look you up just now."))

    reply = _desk(Broken(), model).reply("session-1", "maya_okafor_0001", "Hi.")

    assert reply.text == "I could not look you up just now."
    error = json.loads(model.handed[1][0][-1]["content"])["error"]
    assert error["code"] == "internal_error" and "ZeroDivisionError" not in error["message"]


class FailingModel(ScriptedModel):
    """A scripted model that fails where its script says ``None``."""

    def __call__(self, messages, tools):
        if self.script[0] is None:
            self.script.pop(0)
            self.handed.append((json.loads(json.dumps(messages)), tools))
            raise TimeoutError("the model did not answer")
        return super().__call__(messages, tools)


def test_a_turn_that_fails_after_acting_answers_a_5xx_and_keeps_what_it_did(booking):
    customer = a_customer(booking)
    made = _book(booking, customer, [_on(_direct(booking, "MIA", "LAX", "2024-05-22"))])
    cancel = ("cancel_reservation", {"reservation_id": made["reservation_id"],
                                     "reason": "change_of_plans"})
    model = FailingModel(said(None, cancel), None, said("Your reservation is cancelled."))
    client = _client(booking, model)
    session = _signed_in(customer)

    failed = client.post("/v1/chat", headers=session, json={"message": "Yes, cancel it."})

    assert failed.status_code == 502
    assert (failed.json()["reply"], failed.json()["done"]) == (desk_module.APOLOGY, False)
    assert failed.json()["error"]["code"] == "reply_failed"
    client.post("/v1/chat", headers=session, json={"message": "Did it go through?"})
    remembered = model.handed[-1][0]
    assert [message["role"] for message in remembered[1:]] == [
        "user", "assistant", "tool", "assistant", "user"]
    assert json.loads(remembered[3]["content"])["status"] == "cancelled"


def test_a_turn_that_fails_after_a_transfer_does_not_ask_the_customer_again(booking):
    handed_over = ("transfer_to_human_agent", {"summary": "Wants a person."})
    model = FailingModel(said(None, handed_over), None)
    client = _client(booking, model)

    failed = client.post("/v1/chat", headers=_signed_in(a_customer(booking)),
                         json={"message": "Let me speak to a person."})

    assert failed.status_code == 502
    assert failed.json()["reply"] == desk_module.APOLOGY_AFTER_TRANSFER
    assert failed.json()["done"] is True


def test_a_failure_inside_the_booking_system_is_not_blamed_on_the_arguments(booking):
    class Broken:
        def now(self):
            return booking.now()

        def profile(self, customer_id):
            raise ValueError("a fault inside the booking system")

    model = ScriptedModel(
        said(None, ("get_profile", {}), ("get_profile", {"customer": "maya_okafor_0001"})),
        said("Something went wrong."))

    _desk(Broken(), model).reply("session-1", "maya_okafor_0001", "Hi.")

    inside, misfit = [json.loads(message["content"])["error"]
                      for message in model.handed[1][0] if message["role"] == "tool"]
    assert inside["code"] == "internal_error" and "fault" not in inside["message"]
    assert misfit["code"] == "invalid_arguments"


def test_the_model_is_reached_through_openrouter_by_its_openrouter_name(monkeypatch):
    openai = pytest.importorskip("openai")
    clients = []

    class Client:
        def __init__(self, **settings):
            self.settings, self.sent = settings, []
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
            clients.append(self)

        def create(self, **request):
            self.sent.append(request)
            message = SimpleNamespace(content="Hello.", tool_calls=None)
            return SimpleNamespace(choices=[SimpleNamespace(message=message)],
                                   usage=SimpleNamespace(prompt_tokens=12, completion_tokens=3))

    monkeypatch.setattr(openai, "OpenAI", Client)
    complete = desk_module.openrouter_completion("openrouter/deepseek/deepseek-v4.1-flash",
                                                 "a-key")
    said = complete([{"role": "user", "content": "Hi."}], [{"type": "function"}])

    [client] = clients
    assert client.settings == {"api_key": "a-key", "base_url": "https://openrouter.ai/api/v1",
                               "timeout": 60, "max_retries": 0}
    assert client.sent == [{"model": "deepseek/deepseek-v4.1-flash",
                            "messages": [{"role": "user", "content": "Hi."}],
                            "tools": [{"type": "function"}]}]
    assert said == {"content": "Hello.", "tool_calls": [],
                    "usage": {"input_tokens": 12, "output_tokens": 3}}
