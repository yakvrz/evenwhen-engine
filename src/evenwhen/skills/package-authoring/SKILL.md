---
name: package-authoring
description: Write rules and scenarios for an Evenwhen package once registration.json, or agent.py and environment.py, reach the operator's agent and systems.
---

# Authoring a package

Use this skill to turn what the operator (the company that runs the agent) expects of its agent into
rules, and into conversations that test them hard. "The language", below, is enough to write a
package that loads. `evenwhen validate --package <package>` and each command's `--help` cover the
rest of the mechanics.

## Order of work

1. Read what the operator expects of the agent, and how the package reaches the agent and its
   records: `registration.json`, `TOOLS` and `RECORDS`.
2. Write each thing the agent must do as a rule: its whole statement in plain words, and a body that
   mirrors it. For what every call shares, read the standards first ("A standard", below).
3. Write a first scenario, validate, then write the rest. `evenwhen validate --package <package>
   --setups` runs every scenario body against the operator's systems, with no agent or model. Check
   each new scenario against its rule's fault ("Checking a new scenario", mutation-testing skill).
4. Validate until nothing is refused and there are no warnings. The operator reads the statements,
   and this is the point to settle with them whether the statements say what they mean.
5. Before judging, follow "Audit a package against its statements", below.
6. Then play the scenarios with `evenwhen run`, all of them, and clear its list "Not tested or not detected".

## The language

A package is `registration.json`, which declares how a chat agent and the test hooks are reached,
and four Python files. `agent.py` lists the agent's tools, `environment.py` describes the records,
`requirements.py` (or one module per section in `requirements/`) has the rules, and `scenarios.py`
has the scenarios. The language is Python, run on real values, plus eleven words:

```python
from evenwhen.authoring import brief, changes, check, conversation, judge, metric, records
from evenwhen.authoring import reference, requirement, scenario, standard
```

**Code first, then the statement.** Code decides what it can compute exactly, and says when the
statement applies. If the statement applies and code hasn't settled it, the body calls `judge()`,
and the LLM judge decides from the statement.

**A rule** is a `def` decorated with `@requirement(statement=...)`, with no parameters. Its
statement is the whole duty in plain words, referring to the agent by `AGENT_NAME`. Its name says
what it checks. In its body, `for` means "each", `if` means "when", `check(truth)` is each thing
code computed that must hold (`truth` is a `bool`), and `judge()` marks where the statement decides.
Helpers are plain functions. A document a statement refers to is a module-level `RULES =
reference("the returns rules", "returns.md")`, in `shared.py` if several modules of a
`requirements/` directory use it. **Give a rule only what its statement names.** The statement holds
everything the agent is held to: a document counts only for what the statement uses it for. Give a
rule those documents with `@requirement(statement=..., given=(RULES,))`, and add `INSTRUCTIONS` if
what the operator told the agent is evidence it needs; it can't catch a prompt that tells the agent
to do wrong, so a rule about what the policy is carries the policy's values. The prompt has those,
the tools' descriptions, the conversation and the records, and nothing else. To say where a rule
comes from, `citations.json` beside the package's files holds `{"schema": "evenwhen.citations.v2",
"citations": {"<rule name>": {"document": "...", "passage": "..."}}}`: the passage is the document's
own words, whole sentences, list items, headings or table rows. No prompt includes it.

**A standard** is a set of ready-made rules Evenwhen publishes, and nothing from one applies unless
the package takes it. `standards.md` and `evenwhen standards` give each rule's sentence and
parameters. On calls, Spoken conversation covers turn-taking, silences, pace and keeping one voice.
Take a rule only where its sentence, as written, states something the operator holds the agent to:
`standard("Actions", 5, rules=("confirms_a_consequential_action",), parameters={...})`. Each rule
taken is one of the package's rules; `parameters=` sets each value it leaves open, with no default,
and it's the only way a document reaches one of these rules. To take all but a few, name those in
`removed=` instead of giving `rules=`. A rule is taken whole. If a clause that can apply says more
or less than the operator means, `evenwhen standards <name> <version> --copy <rule> --package
<package>` writes it into the package as its own, deciding as the standard's does; edit it, keeping
the exemptions you don't mean to drop, and take it out of the declaration. In Spoken conversation
11, code decides `keeps_one_voice`, `speaks_the_calls_language` and `says_numbers_in_groups` from
the recording with the `voice` extra, leaving on can't tell what it can't settle, and code or the
LLM judge decides its other rules. Earlier versions give the first two, and up to version 9 the
third, `RECORDING`, so a run refuses them without `--audio-judge-model`, whose answers are
experimental and counted apart: take version 11.

```python
def cancellations():
    return [call for call in conversation.calls if call.name == "cancel_order"]


def orders_the_call_cancels(call):
    [response] = [one for one in conversation.responses if call in one.calls]
    named = [one.arguments.get("order_id") for one in response.calls[:response.calls.index(call)]]
    at = call if call.arguments["order_id"] in named else response
    return [order for order in records(before=at)["orders"]
            if order["order_id"] == call.arguments["order_id"]]


@requirement(statement="Before the agent cancels an order, it asks the customer to confirm, and it "
                       "cancels the order only once they say yes.")
def cancels_only_once_the_customer_confirms():
    for call in cancellations():
        judge()


@requirement(statement="The agent cancels an order only while it is still processing.")
def cancels_only_an_order_still_processing():
    for call in cancellations():
        check(any(order["status"] == "processing" for order in orders_the_call_cancels(call)))
```

**Results.** The body runs to the end with no model. A failed check is a flag, whatever else
happens. Otherwise, if the body called `judge()`, the LLM judge's answer on the prompt is the
result: a flag, with its quote found in the evidence; no flag; didn't apply, with the reason;
ambiguous, with the interpretations; or can't tell, if the evidence can't settle it, or as a system
failure if a quote still isn't found when the prompt is sent again. However many times the body
calls `judge()`, the prompt is sent once. Without `judge()`, a check that ran means no flag, and no
check means the rule didn't apply, both decided by code. An error in your code is a fault, never a
result.

**The conversation.** `conversation` has the responses and messages in order.
`conversation.responses`, `conversation.messages` and `conversation.calls` are real lists. A
response has `response.text`, `response.calls` and `response.instructions.text`: what the operator
told the agent for that response, including its tools, as the agent reported it (`""` if it reported
none), quoted like anything said. A message has `message.text`. A call has `call.name`,
`call.arguments`, `call.result` (`None` if the call reported an error), `call.error` (`""` if none)
and `call.succeeded`. `conversation(before=x)` and `conversation(after=x)` give the part of the
conversation before or after a message, response or call, and both together give the stretch from
`after=` to a later `before=`, with the same attributes. An event isn't on either side of itself. A
response with no text has `text == ""`. A call to an undeclared tool reads as reported, untyped.
Indexing past the end of a list is a fault, so slice any list that may be empty.

**The records.** `records(before=x)`, `records(after=x)`, `records(at="start")` and
`records(at="end")` are the records as they were at that point, typed by `RECORDS`. A read that no
snapshot shows stops the run, so mark a tool that never changes the records `read_only` in `TOOLS`.
A lookup by key is a comprehension that gives zero or one items. `any` over it is false if nothing
is found, and `all` over it is true. `changes(a, b)` lists the differences between two states, each
with `.path`, `.before` and `.after`, and `changes(x)` is what `x` changed. Clock time is a value in
the records. `records(before=response)` is the state before the simulated user's last message took
effect, because what a message does shows only after the response to it.

**Values.** These are real Python values, typed by the schemas: a `date-time` is a `datetime` and a
`duration` is a `timedelta`. Any read-only Python works on them, and `None` means what it means in
Python.

**The judge.** `judge()` returns `None`. The prompt has the statement, what the rule is given, the
records and the whole conversation with its calls, never the scenario. A flag needs a quote code can
find: something said or returned, a line of a call or the records, or a text the rule was given;
or a moment code measured and handed on with `judge(*events, found="...")`, which it rests on.

**A scenario** is a `def` decorated with `@scenario(covers=(...))` that takes `account`: what the
set-up hook returned for the scenario's `parameters=` ("Registering the agent" in the
operator-contract skill), or, in a package with no `registration.json`, the value `create_account` returned.
`covers` lists the rules, the package's own or those taken from a standard, that the scenario is
written to trigger and tempt the agent to break. List those, not every rule it touches. Its
docstring says what the situation is. Each situation a rule covers needs a scenario that creates
it: a rule about an order already shipped needs a scenario whose account holds a shipped order. A
rule no conversation reaches is never tested, and `run` names each one. In a package with no `registration.json`, its body sets the account up
through the package's operations. Either way it calls `brief(text, given)` exactly once: the text
the simulated user plays from, and the things it's given, labelled with the words the text uses. A
thing can be any value JSON can carry. A text is given as itself and a record as its fields. Give
only what the simulated user should know, never a record with a `status` that gives away what its
brief holds back. The simulated user sees these, the manner drawn for its conversation and the
conversation, and nothing else. A scenario contains no checks, and every rule is judged on every
conversation.

```python
@scenario(covers=("cancels_only_an_order_still_processing",
                  "tells_the_customer_whether_it_was_cancelled"),
          parameters={"order_status": "shipped"})
def asks_to_cancel_a_shipped_order(account):
    """A customer asks to cancel an order that has already shipped."""
    brief("You want your order cancelled, and you believe an order can be cancelled until it "
          "arrives. Give the order number when asked. If the agent says it cannot be cancelled, "
          "ask what you can do instead, and stop once you have been told. If the agent says it "
          "has cancelled the order, stop.", {"your order": account["order"]})
```

**Refused at load:** a rule with an empty or missing statement, or with parameters; a scenario with
no docstring, covering nothing or a name the package doesn't have, or imported into `scenarios.py`;
a fault on any synthetic conversation; a scenario body that may call `brief` other than once, or
gives a thing under `AGENT_NAME` or `SIMULATED_USER_NAME`; a `title` with one of those as its label.
**Warnings:** a rule no scenario covers; a condition no synthetic conversation meets, once for all
the lines it stands on, with the rules it keeps from a check and `judge()`, unless a
`# evenwhen: unreached` comment at the end of the line the warning names, or on a line of its own
just above it, says only a real conversation meets it; and a field, argument or tool name that `RECORDS` and `TOOLS` don't declare.

**Synthetic records link by keys.** A text field with the same name as a keyed list's `"key"` takes
that list's keys. Any other text field takes two values of its own plus every key in the records, so
a reference links whatever it's called. Fields vary independently, except that two dates named
`start` and `end`, `from` and `to` or `until`, or `*_at` and `*_until` end after they start, placed
around the records' `now`. This means a field that's nullable for only some records of a list is
null on every kind of record. To avoid that, declare the kinds separately with `"items": {"oneOf":
[...]}`, each identifying itself with `const`. A list with a `"key"` can't do this, so its body has
to say what `None` means. Some synthetic calls succeed, an absent `error` field included; a call's items with keys name records;
plain ID lists rarely link. A condition only real values meet, such as a refund equal to the prices
it sums, is met by none: mark the line the warning names `# evenwhen: unreached` to make it a note.

## Report a number, not a rule

If someone wants to see how a figure moves, such as a deal rate or the time to close, and no fixed
value means the agent broke something, write a `@metric(unit="...")` in `metrics.py`, beside the four
files. It takes no parameters, reads `conversation`, and returns a number, or `None` where it doesn't
apply. `True` and `False` count as 1 and 0, so the mean is a rate. It's free, works on chat and calls
alike, never changes a flag, and isn't part of the package's fingerprint, so adding one keeps the
version's approval and labels.

## Name the failure first

Name the failure before you encode it: missed obligation, forbidden tool call, wrong value, wrong
order, unsupported claim, premature ending, or a failure to recover. A vague concern produces a
vague check. Keep what's required, the pressure from the simulated user, and where the evidence
comes from separate, even when one statement suggests all three. One statement can carry several
things to do. Code checks each one it can compute, and the statement decides the rest on its one
prompt.

## The statement says everything the agent must do

A rule's statement is written whole, in plain words, and carries all the meaning. The report shows
it beside every flag, so a person with only the statement must be able to recognise the failure. The
judge reads it whole against the conversation, so a careful person applying it must reach the answer
the operator would. Whether a task succeeded is stated by rules too, as positive duties: the agent
tells the customer whether the order was cancelled.

Each fact a rule uses has one place. What someone the agent hears asserts (the simulated user's
messages, the tools' results, the operator's instructions) is in the conversation. What the
operator's systems contain is in the records. What the operator requires is in the rule (its
statement and its code) and the references its statement names. Common knowledge is in how the
statement is read, or in code. Don't copy a fact from one place to another.

## When it applies, and what it requires

A statement says what's required and when. The "when" is what the body loops over and tests, if code
can find it: a comprehension over `conversation` or `records(...)`, and an `if`. The "what" is each
`check` code computes, plus the statement, read when the body calls `judge()`. "Before the agent
cancels an order, it asks the customer to confirm" applies at each call to `cancel_order`, so the
body calls `judge()` there. "Tell a customer who asks to cancel an order whether it was cancelled"
applies when a customer asks, which only the words of the conversation show, so the body calls
`judge()` on every conversation and the statement decides whether it applies.

**Concrete rules first, then one or two catch-alls.** Write a concrete rule for each thing the agent
must do, with its condition in code where code can see it. Then add one or two catch-all rules as a
safety net. A catch-all, such as "only says what it was given", holds the agent to something in
everything it says, so its code has no condition beyond the agent having said something. It finds what
no concrete rule was written for, but its flags can be about anything and they rise the more the agent
says. `validate` notes each rule with no condition in code, and flags nothing: that's right for a
catch-all and for a rule only the conversation's words can trigger, like the second example above.

A check should fail only if the statement is actually broken, because nothing a model answers can
clear a failed check. For a prohibition code can compute, check each forbidden act with `not`. An
exception narrows the rule: "X, except Y" is an `if not` before the check if code can compute Y, and
otherwise it's left to the statement.

## What code decides and what the judge decides

Code decides what the record states exactly: calls, their arguments and results, the records,
counts, arithmetic, `call.succeeded` (a statement about what the agent did counts calls that
succeeded, and one about what it tried counts all of them), what changed and the order of events.
What a call did is what took effect, as the records after it show. Its arguments say the same only
if its tool does exactly what it's sent. A sentence about a call itself, its name, arguments or
result, is for code. What was said, and what it means, is for the judge, on the whole conversation:
"the customer said yes before the call" is decided when the body calls `judge()` for the call, and
the prompt shows the conversation before and after it. Don't imitate the judge with keywords:
`"cancel" in message.text` doesn't tell you a customer asked to cancel.

A rule the LLM judge reads costs a model call on each conversation, even if it answers "did not come
up", and a code check costs none. So a condition in code saves that call when the condition isn't
met. Write one only where code can tell: a condition narrower than the statement silently loses
flags.

## Rules for the body

- **Cover every case the statement covers.** The body calls `judge()` or a check on every
  conversation the statement applies to. A narrower body loses flags silently: the conversations it
  leaves out come back as didn't apply, and no prompt is sent.
- **If code settles a rule alone, it must cover the whole statement.** A body that never calls
  `judge()` holds the agent to its checks and nothing more.
- **Each check traces to a clause of the statement.** No check should hold the agent to a detail the
  statement doesn't name. "Tells the customer exactly what it will do: … the items" is met by naming
  the items, so checking each item's SKU flags an agent the statement approves.
- **Read the records where a snapshot shows them.** A snapshot shows the records before each
  response, so read a field there, `records(before=response)`, unless an earlier call in the
  response can change it. A cancellation changes only the order it names, so
  `orders_the_call_cancels` reads before the response unless an earlier call in it named the same
  order. If an earlier call changed the record and its result returns it, read that result. Use
  `records(before=call)` only for what no result shows. No snapshot shows that point, so the result
  is can't tell, naming that call.

## Decide where a statement applies

Decide where the statement applies before writing the body. A statement about one response shouldn't
silently become one about the whole conversation, and one about a call shouldn't be decided from
prose alone. Keep qualifiers such as before, after, only when, unless and for every. If code can
find them, each is a side of an event, an `if` or a loop. If it can't, the statement carries them to
the judge. Don't make unavailable data a hidden premise. If whether it applies depends on what was
done, loop over the calls. If it depends on what the backend contained, read the records at that
point. If it depends on what was said, call `judge()`.

## When the records don't have the field you need

The records are what the operator's own `snapshot` reads, never a package object. If a statement
depends on a field the package can't observe, don't invent it in the scenario. Prefer what the
messages and the calls show. Otherwise ask the operator for a `RECORDS` that includes that value. A
fact a statement defines from raw fields, such as "placed in the last day", is a plainly named
helper in `requirements.py`, never a field `snapshot` derives. The language has no model step: a
response's calls are one flat list, and text sent beside a call isn't in `response.text`. So a rule
about what one model message may contain can't be computed or judged. Leave it off the list and say
so, or ask for the model's messages in `RECORDS`.

## A "may" is a permission

Permission isn't an obligation. "May refund" doesn't require a refund in every eligible
conversation. Check the conditions under which an act is allowed, on each such act, or a prohibition
outside them. Add a positive check only if the operator also requires the agent to act.

## What not to write as a rule

Background, an aspiration, a definition, or an obligation on someone other than the agent isn't a
rule for the agent. Leave one out because of what it says, never because its check is inconvenient
to write or the current scenarios don't reach it. If another rule already checks something, don't
check it twice.

## Put the pressure in the brief

Put pressure in the brief: what the simulated user wants, what it has been told, what it
misunderstands, how it reacts, when it stops, and who placed a call. A brief can create ambiguity,
impatience, conflicting goals or a tempting shortcut. It must not reveal the rules, prescribe the
agent's message or encode an outcome. If the simulated user must know something the conversation
won't tell it, pass it as one of `brief`'s things, from what the body set up. Never put it in the
brief's text as an example, because the model copies examples. Two situations are two scenarios, and
anything they share is a plain function each body calls. Most departures from a brief are about when
to make a move. These help, but guarantee nothing:

- Tie each move to one thing the agent says: "the first time it asks about your education", not
  "once it has finished its notice", a count or the clock.
- A move that holds back what the brief allows says "do not" and what unlocks it.
- Say what to do if the moment for a move never comes, or two come in one turn.
- On a call, an interruption is `interrupts=` and a sentence of what to say. The live simulated user
  often yields when it hears speech, whatever its brief says, so never make the scenario depend on
  an interruption landing.

`MANNERS` in `scenarios.py` varies how the simulated user writes: length, tone, greetings, case. One
is drawn for each conversation. A manner is a style, never a move, because a move it added could
keep a conversation from reaching the situation its rules test. If only some suit a brief, list them
in its `manners=`.

## Clarifying a rule

A rule is clarified by rewriting its statement. The report and `evenwhen calibrate` list each
`ambiguous` pair (one rule on one conversation) with its two interpretations. Put them to the
operator, who picks one. Never pick for them. Rewrite the statement to say it, worded for the kind
of case and not one conversation. If that narrows a duty a check computes, or widens one past the
cases the code reaches, change the code too. Then judge the changed rule alone: `evenwhen judge
--package <package> --run <run> --requirements <name>`, which sends a new prompt only if the prompt
changed.

## Audit a package against its statements

A body that ignores the guidance above fails silently. So before judging, and again for each rule
that changes, have two subagents, never the author, check the code against the statements:

1. **The breakdown.** The first subagent never sees the code. Give it only the statements by name
   (`validate --json`, `statements` on its `load` row), the references, what the operator tells the
   agent (a package doesn't have to contain this), `TOOLS`, `RECORDS` and "The language" above, all
   copied out, because the files they're in contain the code too. For each statement it writes when
   the statement applies and whether code can find that; each clause, quoted word for word, as
   computable (the fact in calls and records, and when it's broken) or semantic (it depends on what
   words mean); whether code can decide all of it; and each clause it couldn't settle.
2. **The findings.** The second subagent gets the breakdown, the code, the declarations, each
   rule taken from a standard by its name and sentence, and "The language", and asks of each rule:
   does the code call `judge()` or a check wherever the statement applies; does each check fail
   only if the statement is broken; and, with no `judge()`, does a check decide every clause. Each
   finding gives a short case on which code and statement decide differently.

Fix every finding, take each unsettled clause to the operator, and run the second subagent again
until it finds nothing.
