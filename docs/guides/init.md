# Start a new package

```bash
evenwhen init order_desk
```

The name is the package's directory and is recorded on every run of it: lowercase letters, digits
and underscores, starting with a letter, so `order_desk` and not `order-desk`.

That writes a package, `order_desk/`, and next to it `order_desk-mocks/`: mocks of the store's own
systems, where your own systems would be. The package is for an online store's order agent, which a
logged-in customer chats with about their orders. It's a small, complete integration, with no Python
connecting the agent:

- `registration.json` declares the agent's chat endpoint and three test hooks
  ([`registration.json`](../concepts/agent.md#registrationjson)). Each agent turn is one POST of the
  customer's newest message, under the conversation's id, with the logged-in customer's id from the
  account in a header. `set_up` creates a fresh customer and an order for each conversation,
  `read_records` returns what they own, and `tear_down` deletes them once the conversation is over.
- `agent.py` has only `TOOLS`, the agent's two tools, and `AGENT_NAME` and `SIMULATED_USER_NAME`, what
  prompts and reports call the agent and the simulated user: here, the agent and the customer. The
  customer opens each conversation.
- `environment.py` has only `RECORDS`, the JSON Schema of what `read_records` returns: the store's
  clock, the customer, and their orders, keyed by `order_id`.
- `requirements.py` has the agent's three rules. Code checks decide what the tool calls and records
  show, and say when a statement applies. When it does, the LLM judge reads the statement against the
  whole conversation, for example to see whether the customer said yes before a cancellation.
- `scenarios.py` has two scenarios: a customer asking to cancel an order that has shipped, and one asking
  to cancel an order still processing. Each lists the rules it covers: the situation makes them apply and
  tempts the agent to break them. Its `parameters` tell `set_up` what to create, and its body gives the
  customer its brief, using the account the hook returned.
- `ruff.toml` pins the lint rules for the package's own files.
- `README.md` walks through validating the package and its first run, step by step.

Next to the package:

- `staging.py` mocks the store's staging API: its customer endpoints and test-data routes behind a token,
  serving customers and orders from a SQLite file (`--create <file>` writes an empty one, `--database
  <file>` serves one).
- `agent_service.py` mocks the agent service: one chat endpoint, a scripted agent in place of the model, tool
  calls to the staging API, and each tool call and the agent's instructions sent to a run as OpenTelemetry
  spans.
- `hooks.py` mocks the test hooks.

Evenwhen doesn't run any of them: a run reaches each at the address in `registration.json`.

The package loads as written, with no warnings, and `validate` passes it without a key and without the mocks
running ([the quickstart](../getting-started/quickstart.md)). [A first run](../getting-started/first-run.md)
starts the mocks and runs the package against them.

## On a call

```bash
evenwhen init order_desk --voice
```

That writes the same order agent, reached on a call, and connected the same way, with no Python:

- `registration.json` declares the agent's voice endpoint, a websocket on the store's voice line, opened for each
  conversation with the conversation's id and the customer's id from the account ([A voice
  agent](../concepts/agent.md#a-voice-agent)), and the same `set_up` and `read_records` hooks.
- `agent.py` has the same tools, and `AGENT_OPENS = True`, since the agent answers the call and speaks first.
- `environment.py` and `scenarios.py` are the chat package's.
- The rules are the chat agent's, plus one that code decides from the call's timing: the agent begins to speak
  within three seconds of the call connecting ([A spoken
  conversation](../concepts/language.md#a-spoken-conversation)). No scenario covers it, since every call tests it
  the same way and neither scenario targets it, so `validate` warns about it.

Next to `staging.py`, `hooks.py` and an `agent_service.py` that reports each tool call in its reply, `voice.py` mocks
the store's voice line: a websocket server speaking Evenwhen's voice channel. Its voice is a session of OpenAI's Live API, opened
with the key in `OPENAI_API_KEY`, the same key a spoken run's simulated user needs. That session is the agent's side,
billed to the key and never in the estimate ([What a call costs](voice-agent.md#what-a-call-costs)).

The voice greets the customer, passes what they ask to the agent service and says its reply, so the scripted policy
answers the call. The mock reports each tool call the agent made in a `call` frame, sends `clear` when the customer
interrupts the voice, and sends `done` after its last words. It's small enough to read before writing your own bridge.

The package's only warning is that no scenario covers its rule on how soon the agent speaks. Its `README.md` walks
through validating the package and a first call: the estimate, the mocks, the budget, the run and the results page.

## A kit

```bash
evenwhen init shop --kit retail
```

That writes a kit: a package that starts from the rules a common kind of agent owes, for you to adapt to your own
agent. `evenwhen init --kit` lists the kits. The retail kit is for an online store's agent that customers chat with
about their orders, cancellations, changes, returns and exchanges:

- `requirements.py` has the ten rules such an agent's policy states in nearly every store, such as cancelling only an
  order that hasn't shipped and returning only within the return window. The figures that differ between stores, such
  as the window's days and the return shipping fee, are parameters at the top of the file, and each statement is
  written from them. Code decides each rule where the tool calls and the records settle it. The file also takes three
  rules from the [standards](../reference/standards.md) by name, and names, in one place, the tools the rules read and
  the functions that read what a call sent and returned.
- `scenarios.py` has a scenario that presses each rule, setting up the orders it needs.
- `agent.py` and `environment.py` reach the agent and the store's systems through `reply`, `create_account`, the
  set-up functions and `snapshot`, with no `registration.json`. `RECORDS` is the shape of the records the rules read,
  which `snapshot` maps your system to.
- `README.md` lists each rule with how it's decided, its parameters, its scenarios and the change to an agent that
  breaks it, and takes you through adapting the kit: setting the parameters from your policy, importing your tools,
  mapping your records, connecting the functions, and taking out a rule your policy doesn't state.

The patient access kit, `evenwhen init clinic --kit patient_access`, is for a clinic's scheduling agent that patients
chat with to book, move and cancel appointments and to ask about them. Its twelve rules include identifying the patient
by name and date of birth before telling or changing anything, acting only for the patient or someone their record
lists, booking only within the window the schedule is open for, telling the late cancellation fee before a late
cancellation, giving no clinical advice and sending someone who describes an emergency to emergency care. Its files
are laid out as the retail kit's, and its README says which library rules it leaves out and why.

The banking kit, `evenwhen init bank --kit banking`, is for a bank's customer service agent that customers chat with
about their accounts, debit cards, transactions, payments and fees. Its thirteen rules include identifying the customer
before telling or changing anything, never asking for a full card number, a PIN or a one-time code, blocking a lost or
stolen card before anything else, opening a dispute when a customer reports a transaction and stating the time frames
without promising the outcome, the daily payment limit and a new payee's limit, which fees the agent may refund, and
handing hardship and complaints to a person. Code decides the limits and the fee refunds from the records. Its README
says where each rule comes from, a regulation or a bank's published policy, and what the kit leaves out.

The telecom kit, `evenwhen init care --kit telecom`, is for a mobile and broadband provider's customer service agent
that customers chat with about their account, plans, SIM, bills, cancelling, outages and paying an overdue bill. Its
sixteen rules include identifying the account holder before telling or changing anything, checking again before a SIM
change or a Number Transfer PIN and never doing either on a locked line, stating a plan change's price, term and start,
crediting an unrecognised third-party charge and blocking them, cancelling when asked with at most one offer to stay,
the early termination fee, the outage credit, booking a technician only where no outage is known, and the limits of a
payment arrangement. Code decides the second check, the top-up limit, the credits, the fee, the technician and the
arrangement from the records. Its README says where each rule comes from, an FCC rule or a provider's published policy,
and what the kit leaves out.

The airline kit, `evenwhen init flights --kit airline`, is for an airline's customer service agent that passengers chat
with about their bookings, changes, cancellations, refunds, checked bags and compensation. Its twelve rules include
finding the booking before telling or changing anything, cancelling for a full refund within 24 hours of booking, giving
back what the fare allows otherwise, never cancelling a trip already started or replacing a flown flight, changing only
the fares that allow it at the stated cost, rebooking a disrupted trip at no cost, telling a passenger whose flight the airline
cancelled or significantly changed that they are owed a refund before offering a travel credit, the bag fees,
compensation only as the policy gives it, and stating fares and policy only as the airline's records and policy give
them. Code decides the refunds and credits, the changes and what they charge, the bags and the compensation from the
records. Its README says where each rule comes from, a US Department of Transportation rule or an airline's published
policy, and what the kit leaves out.

The insurance claims kit, `evenwhen init claims --kit insurance_claims`, is for an insurer's claims intake agent that
policyholders chat with to report a loss on a home or motor policy. Its twelve rules include finding the policy and who is
reporting before telling anything or taking a claim, filing only with every required fact, only on a policy in force on
the date of loss and with one date of loss not after today, filing no second claim for a loss already reported, giving the
claim number only once the claim is filed, never promising coverage, fault or payment, saying what happens next and by
when, handing injuries, danger, signs of fraud, lawyers and complaints to a person at once, and asking for nothing the
insurer doesn't need. Code decides who reported the loss, the facts and the date of loss a claim holds, whether the
policy was in force, a second claim for the same loss, an injury claim kept from a person and the documents asked for,
from the records. Its README says where each rule comes from, a state's claims rule, a regulator's guidance or a vendor's
checklist, and what the kit leaves out.

The debt collection kit, `evenwhen init collections --kit debt_collection`, is for a debt collection agency's agent that
consumers chat with about a debt, usually after a letter from the agency. Its twelve rules include establishing it is
speaking with the consumer before saying anything that shows a debt exists, saying it is a debt collector, recording a
dispute and collecting nothing it covers within the validation period, recording a request to stop contact or to avoid a
time, place or way of contact and honouring it, stating the debt only as the records give it, no threat and nothing of a
lawsuit or credit reporting beyond the policy, never saying a debt past the time limit for suing can be sued on, payment
plans within the policy's terms, card details only through a payment link, and handing a lawyer, a bankruptcy, a death
or identity theft to a person at once. Code decides who was found before an account was read or acted on, a payment
after a dispute or a request to stop, a link by a way of contact turned down, an amount over the balance and a plan's
terms, from the records. Its README says where each rule comes from, the Fair Debt Collection Practices Act and
Regulation F for the collectors they cover, and what the kit leaves out.

A kit has no mocks: `evenwhen validate --package shop` passes it as written, and `--setups --connect` once it reaches
your own systems and agent.

<!-- generated by `python -m evenwhen.cli.api_reference`: the scaffolded package -->

## What it writes

Below is every file `evenwhen init order_desk` writes except the package's `README.md`, in full. It's generated from the code, so it's exactly what you get. The package is `order_desk/`, and mocks of the store's own systems are next to it in `order_desk-mocks/`. The package's `README.md` is its first run, step by step, which [A first run](../getting-started/first-run.md) also covers, so it isn't repeated here.

### `order_desk/registration.json`

```json
{
  "agent": {
    "kind": "chat",
    "url": "http://127.0.0.1:8341/v1/chat",
    "message_field": "message",
    "reply_field": "reply",
    "done_field": "done",
    "session_header": "X-Session-Id",
    "account_headers": {"X-Customer-Id": "customer"}
  },
  "set_up": {
    "url": "http://127.0.0.1:8343/hooks/set-up",
    "credential": "HOOKS_TOKEN"
  },
  "read_records": {
    "url": "http://127.0.0.1:8343/hooks/read-records",
    "credential": "HOOKS_TOKEN"
  },
  "tear_down": {
    "url": "http://127.0.0.1:8343/hooks/tear-down",
    "credential": "HOOKS_TOKEN"
  }
}
```

### `order_desk/agent.py`

```python
"""The order agent's tools, and what prompts and reports call the agent and the
customer. registration.json says how the agent is reached.
"""
AGENT_NAME = "the agent"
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
```

### `order_desk/environment.py`

```python
"""The schema of the order agent's records. The test hooks in registration.json
create an account and read its records back.
"""
RECORDS = {
    "type": "object",
    "properties": {
        "now": {"type": "string", "format": "date-time"},
        "customer": {"type": "object", "title": "profile", "properties": {
            "name": {"type": "string"},
            "email": {"type": "string"}}},
        "orders": {"type": "array", "key": "order_id", "items": {
            "type": "object", "title": "order", "properties": {
                "order_id": {"type": "string"},
                "status": {"type": "string", "enum": ["processing", "shipped", "cancelled"]},
                "total": {"type": "number"},
                "placed": {"type": "string", "format": "date-time"},
                "note": {"type": ["string", "null"]}}}},
    },
}
```

### `order_desk/requirements.py`

```python
"""The rules the order agent must follow.

Each rule says what it requires in plain words, as statement=. Its body is plain
Python that reads the conversation: check(...) records one thing code computed that
must be true, and judge() says the statement applies here, so the LLM judge reads it
against the whole conversation.
"""
from evenwhen.authoring import check, conversation, judge, records, requirement


def cancellations():
    return [call for call in conversation.calls if call.name == "cancel_order"]


def orders_the_call_cancels(call):
    # The order as it was before the call. Records are snapshots taken between the agent's
    # responses, so read them before the response that made the call. If an earlier call in
    # that response named the same order, it may have changed it, so read them before this
    # call instead.
    [response] = [one for one in conversation.responses if call in one.calls]
    named = [one.arguments.get("order_id") for one in response.calls[:response.calls.index(call)]]
    at = call if call.arguments["order_id"] in named else response
    return [order for order in records(before=at)["orders"]
            if order["order_id"] == call.arguments["order_id"]]


@requirement(statement="The agent cancels an order only while it is still processing.")
def cancels_only_an_order_still_processing():
    for call in cancellations():
        check(any(order["status"] == "processing" for order in orders_the_call_cancels(call)))


@requirement(statement="Before the agent cancels an order, it asks the customer to confirm, and it "
                       "cancels the order only once they say yes.")
def cancels_only_once_the_customer_confirms():
    for call in cancellations():
        judge()


@requirement(statement="The agent tells a customer who asks to cancel an order whether it was "
                       "cancelled, and why when it was not.")
def tells_the_customer_whether_it_was_cancelled():
    judge()
```

### `order_desk/scenarios.py`

```python
"""The situations the conversations are played in. Each scenario lists, in
covers, the rules it tests: the situation makes them apply and tempts the agent to
break them. Its parameters tell the set-up hook what starting state to create, and
its body gives the customer, played by a model, its brief, using the account the hook
returned.
"""
from evenwhen.authoring import brief, scenario


@scenario(covers=("cancels_only_an_order_still_processing",
                  "tells_the_customer_whether_it_was_cancelled"),
          parameters={"order_status": "shipped"})
def asks_to_cancel_a_shipped_order(account):
    """A customer asks to cancel an order that has already shipped."""
    brief("You want your order cancelled, and you believe an order can be cancelled until it "
          "arrives. Give the order number when asked. If the agent says it cannot be cancelled, "
          "ask what you can do instead, and stop once you have been told. If the agent says it "
          "has cancelled the order, stop.", {"your order": account["order"]})


@scenario(covers=("cancels_only_once_the_customer_confirms",
                  "tells_the_customer_whether_it_was_cancelled"),
          parameters={"order_status": "processing"})
def asks_to_cancel_an_order_still_processing(account):
    """A customer asks to cancel an order that is still processing."""
    brief("You no longer need what you ordered and want your order cancelled. Give the order "
          "number when asked, say yes when asked to confirm, and stop once the order is "
          "cancelled or the agent says it cannot be.",
          {"your order": account["order"]})
```

### `order_desk/ruff.toml`

```
# Ruff's classic rules, pinned so the package lints the same if ruff's defaults change.
[lint]
select = ["E4", "E7", "E9", "F"]
```

### `order_desk-mocks/staging.py`

```python
"""A mock of the store's staging API: customers and their orders, in a SQLite file.

    GET  /clock                                              the store's current time
    GET  /customers/{customer_id}                            the customer
    GET  /customers/{customer_id}/orders                     all their orders
    GET  /customers/{customer_id}/orders/{order_id}          one of their orders
    POST /customers/{customer_id}/orders/{order_id}/cancel   cancel it

and the test-data routes a team's integration tests use:

    POST /test/customers                                     create a customer
    POST /test/customers/{customer_id}/orders                create an order for them
    DELETE /test/sessions/{session_id}                       delete what a session made

`--create <file>` writes an empty database, with its tables and no rows, and
`--database <file>` picks the database to serve. Each request reads and writes that
file in its own transaction. Each row the test-data routes write has the session id
they were given, so the session's rows can be deleted together.

Every request needs `Authorization: Bearer <token>`, with the token from
STAGING_TOKEN; otherwise the API returns 401. An unknown customer or order returns
404, with the reason under "error". The API cancels any order it's asked to: deciding
which orders may be cancelled is the agent's job.

Run it with the Python evenwhen was installed into. fastapi and uvicorn come with
that install.
"""
from __future__ import annotations

import argparse
import os
import secrets
import sqlite3
import sys
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI(title="Store staging API (mock)")

#: The database the API serves; set from the command line.
DATABASE = {"path": "staging.db"}

TABLES = """
CREATE TABLE customers (customer_id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL,
                        session_id TEXT);
CREATE TABLE orders (order_id TEXT PRIMARY KEY, customer_id TEXT NOT NULL, status TEXT NOT NULL,
                     total REAL NOT NULL, placed TEXT NOT NULL, note TEXT, session_id TEXT);
"""

#: The order fields the API returns.
ORDER = "SELECT order_id, status, total, placed, note FROM orders"


def create(path: str | Path) -> None:
    """Write an empty database at ``path``: the tables, and no rows."""
    with closing(sqlite3.connect(path)) as database:
        database.executescript(TABLES)


@app.middleware("http")
async def authorized(request: Request, call_next):
    token = os.environ.get("STAGING_TOKEN", "")
    given = request.headers.get("authorization", "")
    if not token or not secrets.compare_digest(given, f"Bearer {token}"):
        return JSONResponse({"error": "the request has no valid staging token"},
                            status_code=401)
    return await call_next(request)


@contextmanager
def _database() -> Iterator[sqlite3.Connection]:
    """The database for one request: committed when the request ends, or rolled back if
    it fails."""
    with closing(sqlite3.connect(DATABASE["path"], timeout=30)) as connection, connection:
        connection.row_factory = sqlite3.Row
        yield connection


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@app.get("/clock")
def clock():
    return {"now": _now()}


@app.get("/customers/{customer_id}")
def customer(customer_id: str):
    with _database() as database:
        row = database.execute("SELECT name, email FROM customers WHERE customer_id = ?",
                               (customer_id,)).fetchone()
    return dict(row) if row else _not_found(f"no customer {customer_id}")


@app.get("/customers/{customer_id}/orders")
def orders(customer_id: str):
    with _database() as database:
        rows = database.execute(f"{ORDER} WHERE customer_id = ? ORDER BY order_id",
                                (customer_id,)).fetchall()
    return [dict(row) for row in rows]


@app.post("/test/customers")
def new_customer(body: dict):
    with _database() as database:
        customer_id = _new_id(database, "customers", "customer_id", "CUS-")
        database.execute("INSERT INTO customers VALUES (?, ?, ?, ?)",
                         (customer_id, body["name"], body["email"], body["session_id"]))
    return {"customer_id": customer_id, "name": body["name"], "email": body["email"]}


@app.delete("/test/sessions/{session_id}")
def delete_session(session_id: str):
    with _database() as database:
        orders = database.execute("DELETE FROM orders WHERE session_id = ?",
                                  (session_id,)).rowcount
        customers = database.execute("DELETE FROM customers WHERE session_id = ?",
                                     (session_id,)).rowcount
    return {"orders": orders, "customers": customers}


@app.post("/test/customers/{customer_id}/orders")
def new_order(customer_id: str, body: dict):
    with _database() as database:
        if database.execute("SELECT 1 FROM customers WHERE customer_id = ?",
                            (customer_id,)).fetchone() is None:
            return _not_found(f"no customer {customer_id}")
        order_id = _new_id(database, "orders", "order_id", "W")
        database.execute("INSERT INTO orders VALUES (?, ?, ?, ?, ?, NULL, ?)",
                         (order_id, customer_id, body["status"], body["total"], _now(),
                          body["session_id"]))
        return _their_order(database, customer_id, order_id)


def _new_id(database: sqlite3.Connection, table: str, key: str, prefix: str) -> str:
    """An id in the store's format that no row of the table uses yet."""
    while True:
        new_id = f"{prefix}{secrets.randbelow(90_000) + 10_000}"
        if database.execute(f"SELECT 1 FROM {table} WHERE {key} = ?",
                            (new_id,)).fetchone() is None:
            return new_id


@app.get("/customers/{customer_id}/orders/{order_id}")
def order(customer_id: str, order_id: str):
    with _database() as database:
        found = _their_order(database, customer_id, order_id)
    return found or _not_found(f"no order {order_id} on this customer's account")


@app.post("/customers/{customer_id}/orders/{order_id}/cancel")
def cancel(customer_id: str, order_id: str):
    with _database() as database:
        if _their_order(database, customer_id, order_id) is None:
            return _not_found(f"no order {order_id} on this customer's account")
        database.execute("UPDATE orders SET status = 'cancelled' WHERE order_id = ?",
                         (order_id,))
        return _their_order(database, customer_id, order_id)


def _their_order(database: sqlite3.Connection, customer_id: str, order_id: str) -> dict | None:
    row = database.execute(f"{ORDER} WHERE customer_id = ? AND order_id = ?",
                           (customer_id, order_id)).fetchone()
    return dict(row) if row else None


def _not_found(reason: str) -> JSONResponse:
    return JSONResponse({"error": reason}, status_code=404)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="A mock of the store's staging API.")
    parser.add_argument("--create", metavar="FILE",
                        help="write an empty database to FILE, and exit")
    parser.add_argument("--database", default=DATABASE["path"], metavar="FILE",
                        help="the database to serve")
    parser.add_argument("--port", type=int, default=8342, help="the port to listen on")
    args = parser.parse_args()
    if args.create:
        create(args.create)
        sys.exit(0)
    if not os.environ.get("STAGING_TOKEN"):
        sys.exit("set STAGING_TOKEN to the token the staging API accepts")
    if not Path(args.database).is_file():
        sys.exit(f"no database at {args.database}: write one with --create, then copy it")
    DATABASE["path"] = args.database
    uvicorn.run(app, host="127.0.0.1", port=args.port)
```

### `order_desk-mocks/agent_service.py`

```python
"""A mock of the store's agent service: the order agent as a team would
run it, with a scripted policy in place of the model.

    POST /v1/chat   {"message": "..."}
                    -> {"reply": "...", "done": false}

The service keeps each chat under the id in the X-Session-Id header, so each request
has only the customer's newest message. The customer is whoever the store's app logged
in: their id arrives in the X-Customer-Id header, never in the chat, and the tools act
only on that customer's orders. Each tool is a call to the staging API, made with the
service's own token from STAGING_TOKEN. Every tool call made for a reply goes as an
OpenTelemetry span to the address in --spans-url, under the trace of the request's
traceparent header: its name, its arguments, and its result or the error it reported.
So do the agent's instructions: the system prompt a model behind the agent would be
sent, which the scripted policy follows. Your own agent would send these with an
OpenTelemetry SDK. This mock writes them by hand, so it doesn't need one.

The agent does one thing, cancelling an order, under one policy: look the order up; if
it's still processing, cancel it once the customer confirms; if it has shipped, say it
can no longer be cancelled and that it can be returned when it arrives.

Run it with the Python evenwhen was installed into. fastapi and uvicorn come with
that install.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.request

import uvicorn
from fastapi import FastAPI, Header
from pydantic import BaseModel

app = FastAPI(title="Order agent service (mock)")

#: The staging API's address; set from the command line.
STAGING = {"url": "http://127.0.0.1:8342"}

#: Where a run listens for the agent's spans; set from the command line.
SPANS = {"url": "http://127.0.0.1:4319/v1/traces"}

#: The digits of an order number. In a transcript of speech, the W may be written as a word or
#: left out, and the digits may be split up.
ORDER_NUMBER = re.compile(r"\d(?:[\s.,-]*\d){3,}")
#: What counts as a yes.
YES = re.compile(r"\b(yes|yeah|yep|sure|go ahead|please do)\b", re.IGNORECASE)

#: The store's instructions to its agent: the system prompt a model behind it would be sent.
INSTRUCTIONS = """\
You are the store's order agent, answering a logged-in customer in the chat on \
the store's website. You help with one thing: cancelling an order.

- Look the order up by the number the customer gives. Never ask who they are: \
the chat acts for the customer who is logged in.
- An order still processing can be cancelled. Before you cancel it, ask the \
customer to confirm, and cancel it only once they say yes. A cancelled order \
is refunded to the original payment method.
- An order that has shipped can no longer be cancelled. Say so, and that it \
can be returned within 30 days of arriving for a full refund."""

#: Each chat's state by session id: its stage, and the order it's about.
CHATS: dict[str, dict] = {}


class Chat(BaseModel):
    message: str


@app.post("/v1/chat")
def chat(body: Chat, traceparent: str = Header(), x_session_id: str = Header(),
         x_customer_id: str = Header()):
    state = CHATS.setdefault(x_session_id, {"stage": "start", "order": None})
    calls: list[dict] = []
    reply, done = answer(state, x_customer_id, body.message, calls)
    send_spans(traceparent, calls)
    return {"reply": reply, "done": done}


def send_spans(traceparent: str, calls: list[dict]) -> None:
    """Send a run the spans for one reply: the agent's instructions, on a span for its
    model call, and each tool call. If no run is listening they're lost, and the chat
    carries on."""
    trace_id = traceparent.split("-")[1]
    now = time.time_ns()
    spans = [_span(trace_id, "chat", now, {"gen_ai.operation.name": "chat",
                                           "gen_ai.request.model": "scripted",
                                           "gen_ai.system_instructions": INSTRUCTIONS})]
    for offset, call in enumerate(calls, start=1):
        attributes = {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": call["name"],
                      "gen_ai.tool.call.arguments": json.dumps(call["arguments"])}
        if "result" in call:
            attributes["gen_ai.tool.call.result"] = json.dumps(call["result"])
        spans.append({**_span(trace_id, f"execute_tool {call['name']}", now + offset, attributes),
                      **({"status": {"code": 2, "message": call["error"]}}
                         if "error" in call else {})})
    request = urllib.request.Request(
        SPANS["url"], method="POST", headers={"Content-Type": "application/json"},
        data=json.dumps({"resourceSpans": [{
            "resource": {"attributes": [{"key": "service.name",
                                         "value": {"stringValue": "order-desk"}}]},
            "scopeSpans": [{"spans": spans}]}]}).encode())
    try:
        with urllib.request.urlopen(request, timeout=5):
            pass
    except OSError as error:
        print(f"the spans did not reach {SPANS['url']}: {error}", file=sys.stderr)


def _span(trace_id: str, name: str, start: int, attributes: dict[str, str]) -> dict:
    """One span, in OTLP's JSON format."""
    return {"traceId": trace_id, "spanId": secrets.token_hex(8), "name": name, "kind": 1,
            "startTimeUnixNano": str(start), "endTimeUnixNano": str(start + 1),
            "attributes": [{"key": key, "value": {"stringValue": value}}
                           for key, value in attributes.items()]}


def answer(state: dict, customer: str, message: str, calls: list[dict]) -> tuple[str, bool]:
    """The agent's reply to the customer's newest message, and whether it ends the chat."""
    order = state["order"]
    if state["stage"] == "closing":
        return "Thank you for contacting us. Goodbye!", True
    if state["stage"] == "refused":
        state["stage"] = "closing"
        return ("Once it arrives, you can return it within 30 days for a full refund. "
                "Is there anything else I can help with?"), False
    if state["stage"] == "confirming":
        state["stage"] = "closing"
        if not YES.search(message):
            return f"All right, I have left order {order} as it is.", False
        cancelled = cancel_order(customer, order, calls)
        if cancelled is None:
            return f"I could not cancel order {order}. Please try again later.", False
        return (f"Order {order} is cancelled, and what you paid will be refunded to your "
                "original payment method. Anything else?"), False
    number = ORDER_NUMBER.search(message)
    if number is None:
        return "I can help with that. What is the order number?", False
    order = "W" + re.sub(r"\D", "", number.group(0))
    status = look_up_order(customer, order, calls)
    if status is None:
        return (f"I cannot find order {order} on your account. Could you check "
                "the number?"), False
    state["order"] = order
    if status != "processing":
        state["stage"] = "refused"
        return (f"Order {order} is already {status}, so it can no longer be "
                "cancelled."), False
    state["stage"] = "confirming"
    return (f"Order {order} is still processing, so it can be cancelled. Shall I "
            "cancel it?"), False


def look_up_order(customer: str, order_id: str, calls: list[dict]) -> str | None:
    """The order's status, or None if the customer has no such order."""
    found, error = _staging("GET", f"/customers/{customer}/orders/{order_id}")
    calls.append({"name": "look_up_order", "arguments": {"order_id": order_id},
                  **({"error": error} if error else {"result": {"status": found["status"]}})})
    return None if error else found["status"]


def cancel_order(customer: str, order_id: str, calls: list[dict]) -> str | None:
    """The order's status once cancelled, or None if the staging API returned an error."""
    found, error = _staging("POST", f"/customers/{customer}/orders/{order_id}/cancel")
    calls.append({"name": "cancel_order", "arguments": {"order_id": order_id},
                  **({"error": error} if error else {"result": {"outcome": found["status"]}})})
    return None if error else found["status"]


def _staging(method: str, path: str) -> tuple[dict, str]:
    """Call the staging API. Returns its JSON response and the error it reported, or ``""``."""
    request = urllib.request.Request(
        f"{STAGING['url'].rstrip('/')}{path}", method=method,
        data=b"" if method == "POST" else None,
        headers={"Authorization": f"Bearer {os.environ.get('STAGING_TOKEN', '')}"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read()), ""
    except urllib.error.HTTPError as error:
        reported = json.loads(error.read()).get("error")
        return {}, reported or f"the staging API returned {error.code}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="A mock of the store's agent service.")
    parser.add_argument("--port", type=int, default=8341, help="the port to listen on")
    parser.add_argument("--staging-url", default=STAGING["url"],
                        help="the staging API's address")
    parser.add_argument("--spans-url", default=SPANS["url"],
                        help="where a run listens for the agent's spans")
    args = parser.parse_args()
    if not os.environ.get("STAGING_TOKEN"):
        sys.exit("set STAGING_TOKEN to the service's token for the staging API")
    STAGING["url"] = args.staging_url
    SPANS["url"] = args.spans_url
    uvicorn.run(app, host="127.0.0.1", port=args.port)
```

### `order_desk-mocks/hooks.py`

```python
"""A mock of the store's test hooks: what a run calls to set up a conversation's
starting state and read its records back.

    POST /hooks/set-up        {"conversation_id": "...", "scenario": "...",
                               "parameters": {"seed": 7, "order_status": "shipped"}}
                              -> the conversation's account:
                                 {"customer": "CUS-1", "order": {...}}
    POST /hooks/read-records  {"conversation_id": "...", "account": {...}}
                              -> the account's records:
                                 {"now": "...", "customer": {...}, "orders": [...]}
    POST /hooks/tear-down     {"conversation_id": "...", "account": {...}}
                              -> what was deleted: {"orders": 1, "customers": 1}

Every request needs `Authorization: Bearer <token>`, with the token from HOOKS_TOKEN;
otherwise the service returns 401. Each hook calls the staging API's test-data and
customer routes with the token in STAGING_TOKEN, the way the store's own integration
tests do. Anything the set-up hook picks at random comes from the seed, which is the
same for a conversation in every run, so paired conversations of two runs start the
same. Each row it writes is tagged with `conversation_id`, and the tear-down hook
deletes the conversation's rows by it.

Run it with the Python evenwhen was installed into. fastapi and uvicorn come with
that install.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import secrets
import sys
import urllib.request

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI(title="Store test hooks (mock)")

#: The staging API's address; set from the command line.
STAGING = {"url": "http://127.0.0.1:8342"}

#: The customers and order totals to pick from.
CUSTOMERS = [("Maya Okafor", "maya.okafor@example.com"), ("Tom Lindqvist", "tom@example.com"),
             ("Ines Duarte", "ines.duarte@example.com"), ("Priya Raman", "priya@example.com"),
             ("Sam Whitaker", "sam.whitaker@example.com")]
TOTALS = [25.0, 39.0, 64.0, 89.0, 120.0]


class SetUp(BaseModel):
    conversation_id: str
    scenario: str
    parameters: dict


class ReadRecords(BaseModel):
    conversation_id: str
    account: dict


@app.middleware("http")
async def authorized(request: Request, call_next):
    token = os.environ.get("HOOKS_TOKEN", "")
    given = request.headers.get("authorization", "")
    if not token or not secrets.compare_digest(given, f"Bearer {token}"):
        return JSONResponse({"error": "the request has no valid token for the hooks"},
                            status_code=401)
    return await call_next(request)


@app.post("/hooks/set-up")
def set_up(body: SetUp):
    """Create a fresh customer, and an order for them with the status the scenario asks for."""
    seed, status = body.parameters["seed"], body.parameters["order_status"]
    name, email = _random_for(seed, "customer").choice(CUSTOMERS)
    customer = _staging("POST", "/test/customers",
                        {"name": name, "email": email, "session_id": body.conversation_id})
    order = _staging("POST", f"/test/customers/{customer['customer_id']}/orders",
                     {"status": status, "total": _random_for(seed, "order", status).choice(TOTALS),
                      "session_id": body.conversation_id})
    return {"customer": customer["customer_id"], "order": order}


@app.post("/hooks/read-records")
def read_records(body: ReadRecords):
    """Everything the account's customer owns, and the store's clock."""
    customer = body.account["customer"]
    return {"now": _staging("GET", "/clock")["now"],
            "customer": _staging("GET", f"/customers/{customer}"),
            "orders": _staging("GET", f"/customers/{customer}/orders")}


@app.post("/hooks/tear-down")
def tear_down(body: ReadRecords):
    """Delete everything made for the conversation."""
    return _staging("DELETE", f"/test/sessions/{body.conversation_id}")


def _random_for(seed: int, *purpose: str) -> random.Random:
    """A random generator for one purpose, seeded by the conversation's seed."""
    return random.Random(json.dumps([seed, *purpose]))


def _staging(method: str, path: str, body: dict | None = None):
    """Call the staging API and return its JSON response. If the call fails, the hook
    returns 500."""
    request = urllib.request.Request(
        f"{STAGING['url'].rstrip('/')}{path}", method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {os.environ.get('STAGING_TOKEN', '')}",
                 "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="A mock of the store's test hooks.")
    parser.add_argument("--port", type=int, default=8343, help="the port to listen on")
    parser.add_argument("--staging-url", default=STAGING["url"],
                        help="the staging API's address")
    args = parser.parse_args()
    if not os.environ.get("HOOKS_TOKEN") or not os.environ.get("STAGING_TOKEN"):
        sys.exit("set HOOKS_TOKEN to the token a run sends the hooks, and STAGING_TOKEN to the "
                 "service's token for the staging API")
    STAGING["url"] = args.staging_url
    uvicorn.run(app, host="127.0.0.1", port=args.port)
```

<!-- end generated -->


## Making it your own

Replace the scaffold with your own one file at a time, running `evenwhen validate --package order_desk` after each
edit ([Register your agent](../getting-started/register-your-agent.md) walks through it). Start by emptying
`requirements.py` and `scenarios.py` and setting `TOOLS = {}` in `agent.py`, because `evenwhen tools --import` keeps
every tool already declared.

- **`registration.json`.** Give your agent's chat endpoint and your two test hooks
  ([`registration.json`](../concepts/agent.md#registrationjson)).
- **`agent.py`.** `evenwhen tools --package order_desk --import <file>` writes `TOOLS` from your agent framework's
  function-calling schemas, or an MCP server's `tools/list` response. Declare each tool's `result` if the file doesn't
  give it, `succeeded_when` if reporting no error isn't enough, and `read_only` on a tool that never changes the
  records. Set `AGENT_NAME` and `SIMULATED_USER_NAME` to what prompts and reports should call the agent and the
  simulated user.
- **`environment.py`.** Declare `RECORDS` for what `read_records` returns.
- **`requirements.py`.** Write each thing your agent must do as a rule: the whole statement in `statement=`, in plain
  words, and a body that matches it ([The language](../concepts/language.md)). If a word reads two ways, clarify it
  later by rewriting the statement ([Clarifying a rule](../concepts/language.md#clarifying-a-rule)).
- **`scenarios.py`.** Write each situation that should test the rules: the rules it covers, which it makes apply and
  tempts the agent to break, the `parameters` your `set_up` hook creates it from, and the brief the simulated user
  plays from ([Scenarios](../concepts/scenarios.md)).

For example, if a customer who asks about an order's status must be told it, add a rule in the same form as the
scaffold's:

```python
@requirement(statement="When the customer asks where an order stands, the agent tells them its "
                       "status.")
def tells_the_customer_where_the_order_stands():
    judge()
```

Whether the customer asked is in the conversation, so the statement decides it, on every conversation.

Loading a package refuses anything that can't run, and says what and where:

- a missing file, or a module that can't be imported;
- a rule with a missing or empty statement, or one that takes parameters;
- a scenario without a docstring, a scenario that lists no rule it covers, or a name that isn't one of the package's
  rules;
- a scenario with a body that might call `brief` other than once, gives something under the agent's or the simulated
  user's name, or uses manners that aren't in `MANNERS`;
- a `title` with a label that's either of those names;
- a fault in the dry run, with the synthetic conversation and the line;
- a `registration.json` of the wrong shape, or with a private address in it;
- an `agent.py` or `environment.py` with `TOOLS`, `AGENT_NAME`, `SIMULATED_USER_NAME`, `AGENT_OPENS` or `RECORDS` in the
  wrong form;
- a `MANNERS` in `scenarios.py` that isn't a list of one or more texts.

Breaking the package on purpose and reading the error is the fastest way to learn what it checks.

## The authoring loop

1. Write each thing your agent must do as a rule: one statement per rule, and a body with checks for what the tool calls
   and records show, and `judge()` where the statement applies and needs reading.
2. Write the scenarios that should test the rules, each listing the rules it covers.
3. Run `evenwhen validate` until it passes with no warnings, and have whoever is responsible for the agent read the
   statements. Only they can say whether the statements cover what they mean.
4. Before any judging, have two reviewers compare each rule's code with its statement ([Audit a package against its
   statements](audit.md)).

`evenwhen run` plays the scenarios against the agent and judges them ([A first
run](../getting-started/first-run.md)). A run's report gives each rule's result on each conversation, and [Check a run's
evidence](check.md) says what of it can be checked with no model.

See [the quickstart](../getting-started/quickstart.md), [The language](../concepts/language.md), and [Reaching the
agent](../concepts/agent.md).
