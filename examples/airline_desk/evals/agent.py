"""How the airline's support desk is reached, and the tools its calls are read
against.

The desk is the service's chat route, at the address in AIRLINE_DESK_URL, as
the airline's website calls it for a customer it has signed in. It keeps each
conversation under the session id in the X-Session-Id header, so each request
carries the customer's newest message alone, and it acts for the customer
whose ID the X-Customer-Id header carries: the conversation's account. Each answer
carries the desk's message at "reply", and "done" is true once the desk has
handed the customer to a human agent.

TOOLS is the app's own declaration of its tools, `app/tools.py`, which the
desk hands its model, so the calls are read against the tools the desk has.
That file imports nothing and is read from its path, so the package needs
none of the app's dependencies. What this package adds is `read_only` on each
tool that only reads; `succeeded_when` on each tool that changes something,
the status its result gives when the change went through; and `format: time`
on a flight's departure and arrival times, which the app declares as text, so
they read as times of day as its dates read as dates.
"""
import importlib.util
from pathlib import Path

from evenwhen.authoring import chat_endpoint

AGENT_NAME = "the desk"
SIMULATED_USER_NAME = "the customer"

reply = chat_endpoint(url_env_var="AIRLINE_DESK_URL", session_id_header="X-Session-Id",
                      account_headers={"X-Customer-Id": "customer_id"}, sends_history=False,
                      message_field="message", text_field="reply", done_field="done")

#: The app's declaration of the desk's tools.
DECLARED = Path(__file__).resolve().parents[1] / "app" / "tools.py"

READ_ONLY = {"get_profile", "get_reservation", "search_flights", "get_flight_status",
             "list_airports", "quote_booking", "quote_change"}


def reservation_stands(result):
    return result.get("status") == "active"


def reservation_cancelled(result):
    return result.get("status") == "cancelled"


def certificate_issued(result):
    return result.get("status") == "issued"


def customer_transferred(result):
    return result.get("status") == "transferred"


SUCCEEDED_WHEN = {
    "book_reservation": reservation_stands,
    "change_flights": reservation_stands,
    "change_cabin": reservation_stands,
    "add_checked_bags": reservation_stands,
    "update_passengers": reservation_stands,
    "cancel_reservation": reservation_cancelled,
    "issue_compensation": certificate_issued,
    "transfer_to_human_agent": customer_transferred,
}


def _declared_tools():
    spec = importlib.util.spec_from_file_location("airline_desk_tools", DECLARED)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.TOOLS


#: The fields that hold a time of day, as hours and minutes.
TIMES_OF_DAY = {"departure_time", "arrival_time"}


def _timed(schema):
    """The schema, with `format: time` on each field that holds a time of
    day."""
    if isinstance(schema, list):
        return [_timed(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    timed = {key: _timed(value) for key, value in schema.items()}
    for name, field in timed.get("properties", {}).items():
        if name in TIMES_OF_DAY:
            field["format"] = "time"
    return timed


def _tool(declared):
    name = declared["name"]
    tool = {"description": declared["description"], "arguments": _timed(declared["parameters"]),
            "result": _timed(declared["result"])}
    if name in READ_ONLY:
        tool["read_only"] = True
    if name in SUCCEEDED_WHEN:
        tool["succeeded_when"] = SUCCEEDED_WHEN[name]
    return tool


TOOLS = {declared["name"]: _tool(declared) for declared in _declared_tools()}
