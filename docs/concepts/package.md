# The package

A package is what you write to test an agent: `registration.json` and four Python files.

- `registration.json` declares the agent's chat endpoint and the test hooks
  ([`registration.json`](agent.md#registrationjson)), so you don't need Python to connect
  to the agent.
- `agent.py` says what its tools are.
- `environment.py` says what the records are.
- `requirements.py` has the rules. A package with many rules can use a `requirements/`
  directory instead.
- `scenarios.py` has the scenarios.

Next to them are the files of its references, the documents its rules' statements name.

```text
order_desk/
  registration.json   the agent's chat endpoint, and the test hooks
  agent.py            TOOLS, AGENT_NAME, SIMULATED_USER_NAME
  environment.py      RECORDS
  requirements.py     the @requirement functions and their helpers
  scenarios.py        the @scenario functions, each with its parameters, MANNERS
```

A voice agent is registered the same way, its `registration.json` naming its websocket
([A voice agent](agent.md#a-voice-agent)). A package can instead reach the agent and its
systems in Python, with no `registration.json`: `agent.py` declares its voice endpoint, and
`environment.py` makes each account and reads its records ([`speaks`](agent.md#speaks)).

```text
order_desk/
  agent.py            speaks, TOOLS, AGENT_NAME, SIMULATED_USER_NAME, AGENT_OPENS
  environment.py      RECORDS, create_account, the setup operations, snapshot
  requirements.py     the @requirement functions and their helpers
  scenarios.py        the @scenario functions and their shared situations, MANNERS
```

Your own systems aren't in the package. Until they're connected, mocks can live next to
it. `evenwhen init` writes them to `order_desk-mocks/`: a staging API, the test hooks and
a chat service acting as the agent ([Start a new package](../guides/init.md)).

Evenwhen also writes files into the package's directory. `run` and `judge` append each answer
of the LLM judge and the second pass to `labels.jsonl`, and each sample a second pass draws to
`samples.jsonl`. `calibrate` writes `judging_error.json`, and `causes.json` when you record a
cause, and `approve` writes `approvals.json`. None of them is part of the package's fingerprint,
so they don't change its version, but `labels.jsonl` and `samples.jsonl` change under git after
every run. Commit them with the package: `calibrate`, `approve` and later reports read them.

## `agent.py`

- `TOOLS` gives each tool's `description`, and its `arguments` and `result` in JSON
  Schema. Add `succeeded_when` (a named function of the result) if reporting no error
  isn't enough to count as success, and `read_only` on a tool that never changes the
  records. A `title` in a result's schema works the same way as one in `RECORDS`. For a
  tool the conversation called, the prompt shows the `description` and the `enum` a field
  of `arguments` or `result` declares, at any depth, as what its values mean ([The
  prompt](models.md#the-prompt)).
- `AGENT_NAME` and `SIMULATED_USER_NAME` are the words your texts use for the agent and
  the simulated user: the statements, the references, the briefs and the prompts.
- `AGENT_OPENS = True` means the agent speaks first, and its first request carries no
  message. Without it, the simulated user speaks first.
- `speaks`, in a package with no `registration.json`, is the agent's voice endpoint, and
  `reply`, next to it, runs written conversations ([Reaching the agent](agent.md#reply)).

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

`cancel_order`'s result says how the cancellation went, so its `succeeded_when` checks it:
a call succeeded if it reported no error and its outcome is `cancelled`. `look_up_order`
is `read_only`: a snapshot taken before it still shows the records after it.

## `environment.py`

- `RECORDS` is the JSON Schema of the records. Put `"key"` on a list if `changes` should
  match its items. Put a `title` on each kind of thing the LLM judge may be given, so it's
  labelled by its kind. The label ("the" and the title) can't be `AGENT_NAME` or
  `SIMULATED_USER_NAME`, ignoring case and spacing, or the package fails to load. Put
  `format` on dates and times, and use nullable types if a field may have no value.
- In a package with no `registration.json`, `create_account` makes a fresh account and returns the
  package's handle on it, the operations a scenario's body uses to set up an account each
  return what they made in the shape `RECORDS` gives it, and `snapshot(account)` reads the
  records. With a registration, the hooks do this.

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
that field. The order's title makes it "the order" when a brief gets it in a list. The
customer's title makes it "the profile", since "the customer" is the simulated user's
name. In a package with no `registration.json`, `create_account(session_id, seed)`,
setup operations such as `place_order(account, status)`, and `snapshot(account)` reach
your staging systems ([Reaching the agent](agent.md#environmentpy)).

## `requirements.py` and `scenarios.py`

`requirements.py` has the `@requirement` functions and their helpers ([The
language](language.md)). `scenarios.py` has the `@scenario` functions and their shared
situations, plus `MANNERS` if the simulated user's way of writing varies from conversation
to conversation, with one manner picked for each
([Scenarios](scenarios.md#varying-the-simulated-user)). Both can import from the package's
own `agent.py` and `environment.py`, such as `TOOLS` or a setup operation such as
`place_order`. A scenario must be declared in `scenarios.py`
itself. One imported from another file fails to load, since Evenwhen checks scenarios from
the source of `scenarios.py` alone ([Checked from its
source](scenarios.md#checked-from-its-source)).

A package with many rules keeps them in a `requirements/` directory instead of
`requirements.py`, never both. It has an empty `__init__.py`, which makes the directory a
regular package so a `requirements` module installed elsewhere can't take its place; one
module per section; and a module for what several sections share, which declares no rules:

```text
order_desk/
  agent.py, environment.py, scenarios.py     as above
  requirements/
    __init__.py       empty
    shared.py         references and helpers several sections use
    cancelling.py     one module per section
    telling.py
```

Evenwhen imports `requirements/`, then each module in it in file-name order, and collects
each rule in the order its module declares it. A rule's section is its module's name, and
the report groups rules by section. These are load errors, each with a message saying
which: a rule declared in `__init__.py`, a `requirements/` with no `__init__.py`, both
forms at once, and one name declared in two modules. A section imports `shared.py` at the
top, `from requirements.shared import cancellations`.

Files under `requirements/` only affect judging. After editing one, re-judge a run, and
two runs against the same agent can still be compared conversation by conversation. A
helper module next to `agent.py` is part of what plays the conversations, so if two runs'
packages differ there, they can't be compared that way.

A reference is a document a rule's statement names. Declare it at module level in any of
the files, `RULES = reference("the returns rules", "returns.md")`. It's read from its
file, relative to the package's directory, including `../`, when the package loads
([References](language.md#references)). Evenwhen collects every reference once, in the
order of the files and their declarations. The package fails to load, with an error saying
where the reference is declared, if the file is missing or empty, the name is empty, two
references share a name, or the name is one the prompts already use. Like the rules, a
reference's file only affects judging.

A standard Evenwhen publishes is a set of ready-made rules, and nothing from one applies
unless the package takes it. To take some of its rules, declare it at module level next to
your rules, naming them,
`standard("Statements", 5, rules=("says_an_action_happened_only_once_confirmed",))`. Each
rule taken becomes one of the package's rules, after your own, with the standard as its
section. To change one, copy it into the package with
`evenwhen standards <name> <version> --copy <rule> --package <package>`: it becomes one of
your own rules, and you take it out of the declaration
([Standards](language.md#standards)).

The files are imported together: `environment.py` first, then `agent.py`,
`requirements.py` or `requirements/`, and `scenarios.py`, so a later file can import an
earlier one. The package's own modules, meaning these four and any other module in its
directory or a subdirectory, can be imported while the package loads and never afterwards.
A subdirectory with no `__init__.py` that has the same name as a module outside the
package, such as `logging`, isn't part of the package, since importing that name gets the
outside module. Import the package's own modules at the top of a file. An import of one
inside a function, which would only run when the function is called, is a load error.
Loading a package runs its rules on synthetic conversations and never runs a scenario's
body ([Checked at load](language.md#checked-at-load)).

Every command that loads the package warns about each condition in `requirements.py`, or
in a file under `requirements/`, that no synthetic conversation meets, with the lines it
stands on, the rules it keeps from a check and `judge()`, and the line to mark. If you know
the synthetic conversations can't reach a line, mark it with a comment. You can do that
whether or not real conversations reach it, because the comment only says the dry run
can't test that line. A call's `order_id` on a synthetic conversation always names one
of the orders ([How the synthetic records link](language.md#checked-at-load)), so the last
line here never runs on one:

```python
def the_order_the_call_cancels(call):
    for order in records(before=call)["orders"]:
        if order["order_id"] == call.arguments["order_id"]:
            return order
    return None  # evenwhen: unreached
```

The comment goes at the end of the line, or on a line of its own just above it. It covers
that line and every line of each statement that begins on it, so on an `if`, a `for` or a
`def` it covers the whole block, and it moves with the code. Evenwhen
doesn't list the lines it covers. It says in one line how many unrun lines are marked this
way, since the dry run tests none of them, and names each rule that reaches neither a check
nor `judge()` once all its unrun lines are marked, in place of a warning. You get a warning
if every line a comment covers did run, so you can remove a mark that no longer says
anything, and if a comment marks no line inside a function.

## Concrete rules first

Write concrete rules first: one for each thing the agent must do, with its condition in code where
code can see it, such as a call to one tool. Then add one or two catch-all rules as a safety net. A
catch-all, such as "only says what it was given", holds the agent to something in everything it says,
so its code has no condition beyond the agent having said something. It finds what no concrete rule
was written for. But its flags can be about anything, they rise the more the agent says, and a
concrete rule tells you far more about a flag than a catch-all can. When a catch-all keeps flagging
one topic, that's the concrete rule to add.

`validate` notes each rule with no condition in code. That's right for a catch-all, and for a rule
only the conversation's words can trigger, which the judge reads on every conversation and answers
"did not come up" where it doesn't apply. Each of these costs a judge call on every conversation.
The report marks the ones that also applied to nearly every conversation ([The
report](results.md#the-report)).

## Misspelled declarations

Evenwhen warns about an upper-case name a package file binds at module level if it isn't a
declaration in that file but is close to one in any file, because a misspelled declaration
is never read:

```text
`MANNER` in scenarios.py isn't declared in scenarios.py. Did you mean `MANNERS`, which scenarios.py declares?
```

A name the file imports, such as `TOOLS` in `requirements.py`, isn't its own binding, and
a constant that isn't close to any declaration never gets a warning.

## The package's identity

A package's fingerprint is its name plus the fingerprints of:

- every one of its own modules imported while loading: the four files, and any module in
  the package's directory or a subdirectory that they import;
- each reference's file, wherever it is;
- each tool `TOOLS` declares, using everything it declares except `succeeded_when`;
- each standard it takes rules from, using its name, its version and the sha256 of its text and code
  ([Standards](../reference/standards.md)).

`metrics.py` isn't part of it either, because a metric changes no result ([Quality
metrics](language.md#quality-metrics)). A report records that file's own sha256. Any other file the
package reads by its own means, such as a module loaded by path, isn't part of its identity. What ends up in `TOOLS` counts wherever it was read from, and
nothing else in that file does. A standard's rules run Evenwhen's code, not yours, so a
package is a different version if a standard it takes rules from has different code, even if its own
files haven't changed.

A run records the fingerprint, with each rule's name, statement and section, each
scenario's name, situation and source, the manners, and each reference's name, file and
text, so a report says which package it was judged under ([What a run says](results.md)).

## Citing where a rule comes from

A rule can carry a citation: the document and the passage it comes from. Citations are
optional, and go in `citations.json` next to the package's files, keyed by the rule's
name, for your own rules and the rules you take from a standard:

```json
{
  "schema": "evenwhen.citations.v2",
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

The document is the name of a reference the package declares with `reference()`, or `the agent's
instructions`. The passage is the document's own words, copied as they're written: one or more
whole sentences, list items, headings or table rows, without list markers or heading marks.
Line breaks and runs of spaces don't matter. A passage that's only part of a sentence isn't one.

Loading the package checks each citation of a reference against the reference's text, and refuses
a citation of a document the package doesn't declare, a citation of a name that isn't one of the
package's rules, and a passage that isn't in its reference that way. The agent's instructions come
from the agent as it runs, so `run` and `judge` check those citations against the instructions the
agent's turns recorded, and warn once for each passage none of them has.

The results report and the export show a citation next to its rule. It's not part of what
the rule is, so adding or changing one doesn't change the rule's digest or the package's
fingerprint, and the LLM judge never sees it. Answers, labels, approvals and measured
figures all stay with the version.

A report copies the citations as they are when it's written. To show one you added after a
run, run `evenwhen judge` on that run again. Its stored answers cover every prompt, so it
calls no model and costs nothing.

Evenwhen doesn't track how much of a document your rules cover.

## Read next

- [The language](language.md)
- [Scenarios](scenarios.md)
- [Reaching the agent](agent.md)
