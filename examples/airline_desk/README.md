# An airline's support desk

An airline's customer support service, laid out as the airline's own
repository: `app/` holds its booking system, its support agent, and the back
office its staff and test fixtures use. It stands in for an operator's
production system.

The support policy, the flight schedule and the tools' descriptions are
adapted from τ²-bench's airline domain (see `NOTICE`).

## The service

`python -m app` runs one process, with everything the airline's support desk
is made of:

- **The booking system** (`app/booking.py`): flights, customers,
  reservations and support cases in a SQLite database, created from the
  schedule in `app/seed/`. It enforces what belongs to the ticket and the
  payment: a role on a flight that is on sale, one cabin across a
  reservation, a route a change keeps, the payment methods on a customer's
  profile and their limits.
  What depends on the conversation — the customer's reason for cancelling,
  whether they asked for compensation, what they agreed to — is the policy's.
  The database's clock is fixed at the moment the seed schedule describes, so
  every flight's status holds against it.
- **The support agent** (`app/desk.py`): a chat model in a tool-calling loop,
  reached through OpenRouter's OpenAI-compatible API with the `openai` SDK. Its
  system prompt says who it is and how it works, and holds the support policy,
  `app/policy.md`. Its tools are declared once,
  in `app/tools.py`, each with its parameters and its result, as data alone;
  `app/desk.py` binds each to the booking system call that does its work, in
  the same process. It keeps each conversation under the session id the
  website sends, and every tool acts on the account of the customer signed
  in to it: the agent never asks who the customer is, and finds a
  reservation they describe among the ones their profile lists in brief
  (`get_profile`). A transfer to a human agent opens a support case with the
  agent's summary, and ends the conversation: no tool acts in it after the
  transfer, and once that turn ends the case holds the whole conversation.
- **The chat route** the airline's website calls for a customer it has
  signed in: `POST /v1/chat` with the session id in `X-Session-Id`, the
  customer's id in `X-Customer-Id` (set by the website's gateway) and
  `{"message": "..."}`, answered with `{"reply": "...", "done": false}`. A
  request with no customer, or one the airline does not know, answers 401; a
  session belongs to the customer of its first message, and another
  customer's message in it answers 403. Once the agent has handed the
  customer to a human agent, `done` is true, and a further message answers
  409. A reply that fails part way keeps what the agent did in the
  conversation and answers 502, its body carrying an apology for the website
  to show; the failure is logged, and no error text reaches the chat.
- **The back office**, under `/admin`, behind a bearer token: create a test
  customer tagged with a session id, set their membership and payment methods,
  write reservations as test data needs them (on any flight and date, in any
  status, booked at any moment), read a customer's whole record (their
  profile, reservations and support cases), list flights with their status,
  and delete a session's customers together.
  `app/server.py` lists the routes.
- **Tracing** with the OpenTelemetry SDK (`app/tracing.py`). Where
  `OTEL_EXPORTER_OTLP_ENDPOINT` is set, the SDK's OTLP/HTTP exporter sends
  every reply's spans there: the incoming `traceparent` is extracted with
  OpenTelemetry's propagator, and each model call and each tool call is a span
  under OpenTelemetry's GenAI conventions, a model call's carrying the
  messages it was sent, the system prompt first, as its input, and a tool
  call's its arguments and its result. The spans of a reply are flushed before the reply
  is sent, so they have reached the collector by the time the caller reads the
  answer.

## Running it

Install Evenwhen with the example's extra, which adds the `openai` SDK and the
OpenTelemetry SDK with its OTLP/HTTP exporter; Evenwhen itself needs none
of them:

```sh
pip install -e '.[airline-desk]'
```

The service reads its settings from the environment, and never from a `.env`
file. It does not start without a model, the model's key and an admin token:

| Variable | What it holds |
| --- | --- |
| `AIRLINE_DESK_MODEL` | the support agent's model, as OpenRouter names it, such as `openrouter/deepseek/deepseek-v4.1-flash` (or `--model`) |
| `AIRLINE_DESK_MODEL_KEY` | the model's key (or name another variable with `--key-env`) |
| `AIRLINE_ADMIN_TOKEN` | the token the back office admits |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | where spans are exported; unset, none are |

From this directory, create a staging database and serve it:

```sh
cd examples/airline_desk
mkdir -p .evenwhen
python -m app --create .evenwhen/staging.db
export AIRLINE_DESK_MODEL=openrouter/deepseek/deepseek-v4.1-flash
export AIRLINE_DESK_MODEL_KEY=<the model's key>
export AIRLINE_ADMIN_TOKEN=<a token you choose>
python -m app --database .evenwhen/staging.db --port 8397
```

## Its evaluation package

`evals/` is the Evenwhen package that evaluates the support agent: 68
requirements, one for each duty of the support policy, and 50 scenarios.
`agent.py` reaches the chat route at `AIRLINE_DESK_URL`, and `environment.py`
makes each conversation's customer and reads their records through the back office
at `AIRLINE_ADMIN_URL` with the token in `AIRLINE_ADMIN_TOKEN`. From this
directory, `validate` needs nothing running:

```sh
evenwhen validate --package evals
```

`evenwhen run` plays its scenarios against the support agent and judges
them; a run needs the service.

The app's tests are in the repository's suite, under `tests/example_app/`,
and need no key and no network: the booking system's operations and the back
office's routes.
