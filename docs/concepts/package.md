# The package

A package is what you write to test an agent: `registration.json` and four Python files.

```text
order_desk/
  registration.json   the agent's endpoint, and the test hooks
  agent.py            TOOLS, AGENT_NAME, SIMULATED_USER_NAME
  environment.py      RECORDS
  requirements.py     the @requirement functions and their helpers
  scenarios.py        the @scenario functions, each with its parameters, MANNERS
```

- `registration.json` declares the agent's chat or voice endpoint and the test hooks
  ([`registration.json`](agent.md#registrationjson)), so you don't need Python to connect
  to the agent.
- `agent.py` says what its tools are.
- `environment.py` says what the records are.
- `requirements.py` has the rules. A package with many rules can use a `requirements/`
  directory instead.
- `scenarios.py` has the scenarios.
- Optional: `metrics.py` ([Quality metrics](language.md#quality-metrics)),
  `citations.json` ([Citing where a rule comes from](#citing-where-a-rule-comes-from)),
  and the files of the references its statements name.

A package can instead reach the agent and its systems in Python, with no
`registration.json`, as `evenwhen init --agent` and `evenwhen init --kit` write it:
`agent.py` declares `reply` or its voice endpoint, and `environment.py` makes each account
and reads its records, or returns `{}` if no rule reads any ([Reaching the
agent](agent.md)):

```text
order_desk/
  agent.py            reply or speaks, TOOLS, AGENT_NAME, SIMULATED_USER_NAME, AGENT_OPENS
  environment.py      RECORDS, create_account, the setup operations, snapshot
  requirements.py     the @requirement functions and their helpers
  scenarios.py        the @scenario functions and their shared situations, MANNERS
```

Your own systems aren't in the package. Until they're connected, mocks can live next to
it: `evenwhen init` writes a staging API, the test hooks and a chat service acting as the
agent to `order_desk-mocks/` ([Start a new package](../guides/init.md)).

Evenwhen writes one thing into the package's directory: `validate` writes the schemas'
types as a stub for your editor, under `typings/`. It isn't part of the package's
fingerprint. Everything a run produces goes into the run's own directory.

## `agent.py`

- `TOOLS` gives each tool's `description`, and its `arguments` and `result` in JSON
  Schema. Add `succeeded_when` (a named function of the result) if reporting no error
  isn't enough to count as success, and `read_only` on a tool that never changes the
  records. For a tool the conversation called, the prompt shows the `description` and the
  `enum` a field declares, at any depth, as what its values mean ([The
  prompt](models.md#the-prompt)). `evenwhen tools` writes `TOOLS` from a file of
  function-calling schemas or an MCP server's tool list.
- `AGENT_NAME` and `SIMULATED_USER_NAME` are the words your texts use for the agent and
  the simulated user: the statements, the references, the briefs and the prompts.
- `AGENT_OPENS = True` means the agent speaks first. Without it, the simulated user does.
- In a package with no `registration.json`, `reply` runs text conversations and `speaks`
  is the agent's voice endpoint ([Reaching the agent](agent.md#reply)).

```python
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

A `cancel_order` call succeeded if it reported no error and its outcome is `cancelled`.
`look_up_order` is `read_only`, so a snapshot taken before it still shows the records after
it.

## `environment.py`

- `RECORDS` is the JSON Schema of the records. Put `"key"` on a list if `changes` should
  match its items. Put a `title` on each kind of thing the LLM judge may be given, so it's
  labelled by its kind; the label ("the" and the title) can't be `AGENT_NAME` or
  `SIMULATED_USER_NAME`. Put `format` on dates and times, and use nullable types where a
  field may have no value.
- In a package with no `registration.json`, `create_account(session_id, seed)` makes a
  fresh account and returns the package's handle on it, setup operations such as
  `place_order(account, status)` return what they made in the shape `RECORDS` gives it, and
  `snapshot(account)` reads the records ([Reaching the agent](agent.md#environmentpy)).
  With a registration, the hooks do this.

```python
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

The orders are keyed by `order_id`, so `changes` matches an order across two snapshots by
that field. The order's title makes it "the order" in a brief's list. The customer's title
is "profile", since "the customer" is the simulated user's name.

## `requirements.py` and `scenarios.py`

`requirements.py` has the `@requirement` functions and their helpers ([The
language](language.md)). `scenarios.py` has the `@scenario` functions, their shared
situations, and `MANNERS` ([Scenarios](scenarios.md#varying-the-simulated-user)). Both can
import from the package's own `agent.py` and `environment.py`. A scenario must be declared
in `scenarios.py` itself ([Checked from its source](scenarios.md#checked-from-its-source)).

A package with many rules keeps them in a `requirements/` directory instead, never both: an
empty `__init__.py`, one module per section, and a module for what several sections share,
which declares no rules:

```text
order_desk/
  agent.py, environment.py, scenarios.py     as above
  requirements/
    __init__.py       empty
    shared.py         references and helpers several sections use
    cancelling.py     one module per section
    telling.py
```

Evenwhen imports each module in file-name order and collects each rule in the order its
module declares it. A rule's section is its module's name. These are load errors: a rule
declared in `__init__.py`, a `requirements/` with no `__init__.py`, both forms at once, and
one name declared in two modules. A section imports the shared module as
`from requirements.shared import cancellations`.

Files under `requirements/`, like `requirements.py` and the references, only affect
judging: after editing one, judge the run again. A helper module next to `agent.py` is part
of what plays the conversations.

A reference is a document a rule's statement names, declared at module level in any of the
files: `RULES = reference("the returns rules", "returns.md")`. Its path is relative to the
package's directory, and may use `../` ([References](language.md#references)).

A standard's rules are taken at module level next to your own:
`standard("Statements", 1, rules=("says_an_action_happened_only_once_confirmed",))`. To
change one, copy it into the package with
`evenwhen standards <name> <version> --copy <rule> --package <package>` and take it out of
the declaration ([Standards](language.md#standards)).

The files are imported in this order: `environment.py`, `agent.py`, `requirements.py` or
`requirements/`, `scenarios.py`, then `metrics.py`, so a later file can import an earlier
one. The package's own modules can be imported while the package loads and never after:
import them at the top of a file, since an import inside a function is a load error.
Loading runs the rules on synthetic conversations and never runs a scenario's body
([Checked at load](language.md#checked-at-load)).

A line the synthetic conversations can't reach can be marked with a comment, so the load
notes it instead of warning. A call's `order_id` on a synthetic conversation always names
one of the orders, so the last line here never runs on one:

```python
def the_order_the_call_cancels(call):
    for order in records(before=call)["orders"]:
        if order["order_id"] == call.arguments["order_id"]:
            return order
    return None  # evenwhen: unreached
```

The load says how many unrun lines are marked this way, and warns about a mark on lines
that all ran.

## Concrete rules first

Write concrete rules first: one for each thing the agent must do, with its condition in
code where code can see it, such as a call to one tool. Then add one or two catch-all rules
as a safety net. A catch-all, such as "only says what it was given", holds the agent to
something in everything it says, so it finds what no concrete rule was written for. But its
flags can be about anything, they rise the more the agent says, and a concrete rule tells
you far more about a flag. When a catch-all keeps flagging one topic, add that concrete
rule.

`validate` notes each rule with no condition in code. That's right for a catch-all, and for
a rule only the conversation's words can trigger, but each costs a judge call on every
conversation. The report marks the ones that also applied to nearly every conversation
([The report](results.md#the-report)).

## Misspelled declarations

Evenwhen warns about an upper-case name a package file binds at module level if it isn't a
declaration in that file but is close to one in any file, because a misspelled declaration
is never read:

```text
`MANNER` in scenarios.py isn't declared in scenarios.py. Did you mean `MANNERS`, which scenarios.py declares?
```

A name the file imports isn't its own binding, and a constant that isn't close to any
declaration never gets a warning.

## The package's identity

A package's fingerprint is its name plus the fingerprints of:

- every one of its own modules imported while loading, `metrics.py` aside;
- each reference's file, wherever it is;
- each tool `TOOLS` declares, everything but `succeeded_when`;
- each standard it takes rules from: its name, its version and the sha256 of its text and
  code ([Standards](../reference/standards.md)).

`registration.json`, `citations.json` and `metrics.py` aren't part of it, because none of
them changes a result; a report records `metrics.py`'s own sha256. A standard's rules run
Evenwhen's code, so a package is a different version if a standard it takes rules from has
different code, even if its own files haven't changed.

A run records the fingerprint, with each rule's name, statement and section, each
scenario's name, situation and source, the manners, and each reference's name, file and
text, so a report says which package it was judged under ([What a run says](results.md)).

## Citing where a rule comes from

A rule can carry a citation: the document and the passage it comes from. Citations are
optional, and go in `citations.json` next to the package's files, keyed by the rule's name,
for your own rules and the rules you take from a standard:

```json
{
  "schema": "evenwhen.citations.v1",
  "citations": {
    "cancels_only_an_order_still_processing": {
      "document": "the returns rules",
      "passage": "An order can be cancelled until it ships."
    },
    "never_asks_for_a_password": {
      "document": "the agent's instructions",
      "passage": "Never ask the customer for a password."
    }
  }
}
```

The document is the name of a reference the package declares, or `the agent's
instructions`. The passage is the document's own words: one or more whole sentences, list
items, headings or table rows, without list markers or heading marks. Line breaks and runs
of spaces don't matter.

Loading the package checks each citation of a reference against the reference's text, and
refuses a citation of an undeclared document, of a name that isn't one of the package's
rules, or of a passage the reference doesn't hold. The agent's instructions come from the
agent as it runs, so `run` and `judge` check those citations against the instructions the
agent reported, and warn once for each passage none of them has.

The report shows a citation next to its rule. The LLM judge never sees it, and it isn't
part of the package's fingerprint. A report copies the citations as they are when it's
written; to show one added after a run, run `evenwhen judge` on that run again, which calls
no model since its stored answers cover every prompt.

## Read next

- [The language](language.md)
- [Scenarios](scenarios.md)
- [Reaching the agent](agent.md)
