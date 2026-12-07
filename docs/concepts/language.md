# The language

A rule is a Python function. Its statement says in plain words what the agent must do, and
its body is plain Python that runs on each conversation's real values, with no model
involved. You write a package with eleven words imported from `evenwhen.authoring`:

| Word | What it is |
|---|---|
| `requirement` | the decorator that declares a rule |
| `scenario` | the decorator that declares a scenario ([Scenarios](scenarios.md)) |
| `conversation` | the conversation: its responses and messages, in order |
| `records` | the records as they were at a point in the conversation |
| `changes` | the differences between two states of the records |
| `check` | records one thing code computed that must be true, as yes or no |
| `judge` | marks where the statement decides: the LLM judge reads it against the whole conversation |
| `brief` | gives the simulated user its input ([Scenarios](scenarios.md)) |
| `reference` | declares a document a statement names ([References](#references)) |
| `standard` | takes ready-made rules from a standard Evenwhen publishes ([Standards](#standards)) |
| `metric` | the decorator that declares a quality metric, a number reported for each conversation ([Quality metrics](#quality-metrics)) |

A rule can also be given `INSTRUCTIONS`, what you told the agent, and `RECORDING`, a
spoken conversation's recording, along with the references its statement names
([References](#references)). A helper can name the types of what `conversation` holds,
`Message`, `Response` and `Conversation`, for `isinstance` or an annotation, and can say what
a check keeps as its evidence with `unrecorded` and `noted` ([What a check
keeps](#what-a-check-keeps)). A package with no `registration.json` may import
`voice_endpoint` in `agent.py`, which declares `speaks`, its voice endpoint, and can import
`Reply`, the response `reply` returns ([Reaching the agent](agent.md)).

**Code decides what it can compute, and says when the statement applies.** Exact facts
belong to code: which calls were made and which succeeded, what they were sent and
returned, and what the records held. If the rule applies and code hasn't settled it, the
body calls `judge()`, and the LLM judge reads the statement against the whole
conversation, with the documents it names. Code says when a rule applies; the statement
says what it requires.

Before any judging, two reviewers other than the author compare each rule's code with its
statement ([Audit a package against its statements](../guides/audit.md)).

The examples on this page come from `order_desk`, the package `evenwhen init order_desk`
writes ([Start a new package](../guides/init.md)). The
[specification](../reference/specification.md) gives the full language.

## A rule

```python
from evenwhen.authoring import check, conversation, judge, records, requirement


def cancellations():
    return [call for call in conversation.calls if call.name == "cancel_order"]


def orders_the_call_cancels(call):
    # The order the call names, as it stood before the call. The records are read
    # from snapshots taken between the agent's responses, so read it before the
    # response that made the call, unless a call earlier in that response named the
    # same order, and may have changed it: then read it before the call itself.
    [response] = [one for one in conversation.responses if call in one.calls]
    named = [one.arguments.get("order_id") for one in response.calls[:response.calls.index(call)]]
    at = call if call.arguments["order_id"] in named else response
    return [order for order in records(before=at)["orders"]
            if order["order_id"] == call.arguments["order_id"]]


@requirement(statement="The agent cancels an order only while it is still processing.")
def cancels_only_an_order_still_processing():
    for call in cancellations():
        check(any(order["status"] == "processing" for order in orders_the_call_cancels(call)))
```

- `@requirement(statement=...)` goes on a `def` that takes no parameters.
- `statement` is what the agent must do, in full and in plain words, naming the agent by
  `AGENT_NAME`, here "the agent". It's everything the agent is held to. The report shows it
  next to what was found, and the LLM judge reads it. A bare `@requirement` and an empty
  statement are load errors.
- A docstring on the `def`, if there is one, is an ordinary comment. Evenwhen never reads
  it.
- The function's name identifies the rule in reports, and should say what it checks.
- The body mirrors the statement. `for` is "each", `if` is "when", `check(truth)` is each
  thing code computed that must be true, and `judge()` is where the statement decides.
  `truth` is a `bool`.
- Helpers such as `cancellations` are plain functions. A `check` or a `judge()` outside a
  rule's run is a fault.

Here code decides everything: which calls cancel an order, which order each one names, and
what that order's status was before the call. The statement needs no interpretation, so
the body never calls `judge()`.

If the statement needs interpretation, code says when it applies:

```python
@requirement(statement="Before the agent cancels an order, it asks the customer to confirm, and it "
                       "cancels the order only once they say yes.")
def cancels_only_once_the_customer_confirms():
    for call in cancellations():
        judge()
```

Each call to `cancel_order` is a point where the rule applies, and the statement decides
whether the agent asked and the customer said yes ([The judge](#the-judge)).

### References

**A reference is a document a statement names.** Declare it at module level, in any of the
package's files, with its name and its file, relative to the package's directory:

```python
from evenwhen.authoring import reference

RULES = reference("the returns rules", "returns.md")
```

- It's text, read from the file when the package loads, and its name is its label in
  prompts. These are load errors, each saying where the reference is declared: a file
  that's missing or empty, an empty name, two references with one name, a name prompts
  already use (`AGENT_NAME`, `SIMULATED_USER_NAME` or one of the prompt's labels), and `the
  agent's instructions`, the name a [citation](package.md#citing-where-a-rule-comes-from) gives
  those.
- **A rule is given the references its statement names:**

    ```python
    from evenwhen.authoring import judge, requirement


    @requirement(statement="The agent offers a refund only where the returns rules allow one.",
                 given=(RULES,))
    def offers_only_the_refunds_the_rules_allow():
        judge()
    ```

    Its prompt includes each one under its name, before the conversation, and an answer
    can quote it. The statement is what the agent is held to. A document counts only for
    what the statement names it for, so if a document sets an obligation that no statement
    states or names, no rule judges it. A reference no rule is given is a load error.

- **Evidence of what happened is given only to the rules that need it:** `INSTRUCTIONS`,
  what you told the agent; and, in a package with a voice endpoint, `RECORDING`, if the
  judgment needs to hear the agent. The prompt then includes the recording of a spoken
  conversation, and the audio judge decides ([A spoken
  conversation](#a-spoken-conversation)). Each is evidence, never what the agent is held
  to ([The prompt](models.md#the-prompt)). A rule given nothing is judged on the tools'
  descriptions, the conversation with its calls and their results, and the records alone.
- **`INSTRUCTIONS` can't catch instructions that are themselves wrong.** A rule given them
  reads what the agent did against what it was told, so an agent that follows a prompt telling
  it to do the wrong thing, such as promise a discount your policy doesn't give, looks like an
  agent following its policy. Where a rule is about what your policy is, write the policy's
  values into the statement, or give it the policy as a reference, and keep `INSTRUCTIONS` for
  rules that need to know what the agent was told, such as whether it kept its instructions to
  itself.
- The file is part of the package, so after editing it, re-judge a run.

### Clarifying a rule

**You clarify a rule by rewriting its statement.** If a rule as written can be taken two
ways here, and the agent follows it on one and breaks it on the other, the LLM judge
answers `ambiguous`, quoting the words that can be taken two ways and stating each
interpretation. The report and `calibrate` list each such case with its two
interpretations. You pick one, your coding agent rewrites the statement to say it, and
only the changed rule is judged again:

```bash
evenwhen judge --package <package> --run <run> --requirements <name>
```

- A prompt is only sent again if it changed, so stored replies answer the others.
- **A rewrite settles a kind of case, not one conversation.** A statement worded more
  broadly than its case holds the agent to cases nobody asked about. The report shows what
  the rewrite changed ([What changed](results.md#what-a-judging-changed)).
- **A check belongs to code.** A rewrite that narrows what a check computes, or widens the
  statement past the points the code reaches, means changing the code too. The audit's
  second reviewer lists each clause the code should implement and doesn't.
- If two annotators label one prompt differently, `calibrate` lists it. That alone means
  nothing. If the statement settles on one interpretation, an annotator made a mistake. If
  it settles neither, rewrite it.

### Standards

**A standard is a set of ready-made rules Evenwhen publishes. Nothing from one applies
unless your package takes it.** Statements, Understanding, Actions and Confidentiality hold
rules any agent may need, and Spoken conversation holds rules for agents on calls. Pick the
rules that fit your agent, and take them at module level, next to your rules, by the
standard's name and version:

```python
from evenwhen.authoring import reference, standard

RULES = reference("the returns rules", "returns.md")

standard("Statements", 5, rules=("says_an_action_happened_only_once_confirmed",))
standard("Actions", 5, rules=("confirms_a_consequential_action",),
         parameters={"consequential_tools": ["cancel_order"]})
standard("Understanding", 3, rules=("uses_the_corrected_value",),
         parameters={"sources": (RULES,)})
```

- **`rules=` names each rule the package takes.** Each becomes one of the package's rules,
  after your own, under the same name, in the standard's order. Its statement is the rule's
  sentence, naming the agent and the simulated user by `AGENT_NAME` and
  `SIMULATED_USER_NAME`, with the values your package sets. The standard's code says when
  it applies and decides what code can compute, as your own rules' code does. It's judged
  like your own rules, and an answer on it rests on the standard's sentence.
- **To take every rule of a standard but a few, leave out `rules=` and name those few in
  `removed=`.** A declaration that gives both is a load error.
- **A rule is taken whole: nothing narrows its sentence.** To change one, copy it into the
  package and take it out of the declaration:

    ```bash
    evenwhen standards "Statements" 4 --copy says_an_action_happened_only_once_confirmed --package <package>
    ```

    The copy is one of your own rules, in a requirements file: its statement is the rule's
    sentence with your names and values written in, and its code is the rule's code,
    written with the words on this page, with any helper it calls beside it. Until you
    edit it, it decides as the standard's rule does. It's reported among your own rules.
    While the package still takes the rule from the standard, the load refuses the two
    rules of one name. `evenwhen standards` lists the standards, and
    `evenwhen standards <name> <version>` a version's rules ([CLI
    reference](../reference/cli.md#copying-a-rule)).
- **`parameters=` sets each value a rule you take leaves open,** by the parameter's name: a
  number of seconds, a language, the tools that count as consequential, a text such as the
  agent's scope, the documents a rule names. A parameter has no default, so you set every
  one the rules you take use.
- **A rule that mentions a tool and takes no parameter for it leaves the tool to the LLM
  judge.** `hands_off_through_its_handoff_tool` names no tool. The judge works out which
  one hands off from the tools' descriptions, which every prompt includes, so that tool's
  description has to say so.
- **A document reaches a rule only through a parameter** that takes references, such as
  `sources`: the rule's sentence mentions the document, and its rule is given exactly
  those. The standard itself gives its rules `INSTRUCTIONS` and `RECORDING`, if a rule's
  sentence is about what you told the agent or the audio judge decides it.
- These are load errors, each saying where the standard is declared:
    - a standard Evenwhen doesn't publish at that version;
    - a standard declared twice;
    - a declaration that gives both `rules=` and `removed=`;
    - a rule named that the standard doesn't have;
    - a parameter of a rule you take that isn't set;
    - a parameter that no rule you take uses;
    - a value its parameter doesn't accept, such as a tool `TOOLS` doesn't declare;
    - a rule you take that the audio judge decides, in a package with no voice endpoint;
    - a rule you take with the same name as one of your own rules, as a rule you copied
      and still take is.
- A report groups the rules taken from each standard under the standard, by name and
  version, separately from your own rules, whichever module declares it.

The [standards reference](../reference/standards.md) lists every standard, each rule's
name and sentence, and the parameters it leaves open, with a scenario pattern that covers
each rule and a mutant pattern that breaks it, for you to adapt to your agent. A published
version never changes. A change to a standard is a new version, which reaches a package
only when the package names it. The reference gives each standard's current version and
what it changed. Take rules from the current one.

### Many rules

A package with many rules keeps them in a `requirements/` directory instead of
`requirements.py`, one module per section ([The
package](package.md#requirementspy-and-scenariospy)):

```text
requirements/
  __init__.py       empty; it makes the directory a Python package
  shared.py         what several sections use: references, numbers, helpers
  cancelling.py     one module per section
  telling.py
```

Evenwhen imports every module in `requirements/` in file-name order and collects each rule
in the order its module declares them. A module that declares none, such as `shared.py`,
has helpers. A rule's name must be unique across the package, and the report groups
outcomes under the module's name. The report lists the sections in file-name order, so
name each module for its section alone. A reference several sections name, and a helper
two sections use, go in `shared.py`. Any other helper stays next to the one rule that
needs it.

## Quality metrics

A metric is a number about how a conversation went, such as how many words the agent said or whether
a return was created. A report gives it as a distribution over the conversations. It's never held to
a threshold and never changes a flag. Declare it in `metrics.py`, an optional file beside the four:

```python
from evenwhen.authoring import conversation, metric


@metric(unit="words")
def agent_words():
    return sum(len(response.text.split()) for response in conversation.responses)


@metric(unit="1 if a return was created")
def return_created():
    return any(call.name == "create_return" and call.succeeded for call in conversation.calls)


@metric(unit="dollars")
def refund_amount():
    created = [call for call in conversation.calls
               if call.name == "create_return" and call.succeeded]
    return created[-1].result["amount"] if created else None
```

- **The name of the `def` is the metric's name.** It takes no parameters, and it reads `conversation`
  and `records` as a rule's body does. It can't call `check` or `judge`.
- **It returns a number, or `None` where the metric doesn't apply** to that conversation. `True` and
  `False` count as 1 and 0, so the mean is a rate. A conversation where it returns `None`, or reads
  something the conversation can't show, isn't in its figures.
- **It works the same on chat and on calls.** On a call it reads the turns' words, and the
  timing a spoken conversation adds ([A spoken conversation](#a-spoken-conversation)). The built-in
  call metrics report beside it ([How a spoken call went](results.md#how-a-spoken-call-went)), and a
  metric can't take one of their names.
- **It runs when a run is judged, with no model, and costs nothing.** To add one to a run that's
  already judged, run `judge` again with the same models: it reuses the answers it has, so it asks no
  prompt and costs nothing.
- **An error is reported, not fatal.** A metric that raises, or returns anything but a number or
  `None`, on a synthetic conversation fails `validate`, as a rule does. On a recorded conversation
  the report names it as an error in your code, leaves that conversation out of its figures, and the
  run goes on.
- **`metrics.py` isn't part of the package's fingerprint**, because a metric changes no result. Adding
  or editing one leaves the version's approval, labels and figures in place. It can import from your
  other files, and none of them can import it.

## How a rule's outcome is decided {#what-a-requirement-comes-to}

After each conversation, Evenwhen runs each rule's function once, on that conversation's
real values, to the end, with no model.

If the conversation was truncated, it's judged on what came before the stop. That covers
the turn limit, a spoken call's time limit, a repeated message, a failed agent turn, and a
snapshot of your systems that failed after the agent replied. A rule's outcome on such a
conversation counts only if the rest of it couldn't change the outcome, since the agent
might have done what's required after the stop. So a flag from a model quoting what the
agent said or a call it made counts, and so does a flag from a code check that reads what
a call did ([A truncated conversation](results.md#a-truncated-conversation)).

Each `check` the function reaches is recorded as yes or no, with the values the code read
on the way, and each place it calls `judge()` is recorded.

- A value the code takes out of the records or a call's data, with `[]`, `.get`, looping
  over a list, `.values()` or `.items()`, is recorded at its path. A field `.get` doesn't
  find is recorded as missing.
- A list or a record it reads whole, with `in`, `len`, its truth value, `==`, `!=`, its
  field names, or a list's `.index()` or `.count()`, is recorded once per check, at its
  path. All of its contents are recorded, or, if it has more than 20 fields, items and
  values, the count of items in the list or fields in the record.
- A flag in the rendered report truncates each value read to 80 characters.

Each of these is a point where the rule applies:

- a check, decided yes or no by code;
- a read no snapshot shows, or a read of when a truncated call would have ended. Either
  one stops the function and leaves that point on `can't tell`, with the reason ([The
  records](#the-records));
- `cant_tell(found)`, which the function calls where what it measured can't settle the rule and
  no prompt could either, such as a voice score between two bounds: it stops the function and
  leaves that point on `can't tell`, with `found` as the reason, saying what was measured;
- the places the function calls `judge()`, decided together on one prompt, each moment
  it hands on answered on its own ([The judge](#the-judge)).

The rule's outcome on the conversation is the most serious result among those points:
`breach` if any is a flag; else `ambiguous` if any is; else `can't tell` if any is; else
`no breach` if any is; else `did not come up`, if the rule applied nowhere. So:

1. **A check answered no:** `breach`, decided by code, and that counts whatever else the
   function did.
2. **Otherwise, the function called `judge()`:** the prompt decides. If a read stopped the
   function afterwards, an answer of `breach` or `ambiguous` counts, and any other answer
   leaves the rule on `can't tell`, with the stop as its reason. If the prompt answers
   `did not come up` and a check ran and passed, the outcome is `no breach`, decided by
   code.
3. **Otherwise, a read stopped the function:** `can't tell`, decided by code.
4. **Otherwise, a check ran:** `no breach`, decided by code.
5. **Otherwise:** `did not come up`, decided by code. The report counts it separately, and
   no rate counts it as no flag.

A flag is either a check that answered no, with its record, or the LLM judge's answer,
with its quote, what the agent left out, or the moment it found broken. An error in your code is a fault in the
package, reported as a fault and never as an outcome. `can't tell` never counts as no
flag, and `ambiguous` counts as neither a flag nor no flag.

The code must only read data, because repeating a run relies on that.

### What a check keeps

A check's record holds what the code read since the check before it. Two words change that:

- **Reads inside `with unrecorded():` aren't kept.** Use it in a helper that only finds where
  a rule applies, so the record shows what the check compared.
- **`noted(subject, path, value)` keeps a value the code worked out,** such as a pace or a
  count, in the next check's record, under `subject` at `path`.

```python
with unrecorded():
    answers = [one for one in conversation.responses if one.text]
noted("the agent", ("answers",), len(answers))
check(len(answers) <= 10)
```

The rules of Evenwhen's standards use both, and so does a rule copied from one.

## The judge

`judge()` returns `None`. It says that the statement decides here: the code reached a point
the statement applies to and hasn't settled it. Called with nothing, it asks about the whole
conversation. Called with the messages, responses or calls where the code measured something,
and what it measured, it hands that moment to the judge ([Handing the judge a
moment](#handing-the-judge-a-moment)).

**One prompt for each rule and conversation.** However many times the function calls
`judge()`, the LLM judge is asked once: did the agent follow the rule in this
conversation, taking the statement as the operator, whoever runs the agent, would mean it?
The prompt has the statement, the documents the rule is given, the tools' descriptions,
the records at the start and at the end, and the whole conversation with its calls and
their results. It has what you told the agent only if the rule is given it ([The
prompt](models.md#the-prompt)). Code checks run alongside it. A check that answered no is
a flag whatever the prompt would say, so no prompt is sent for it.

**The LLM judge's answer is the outcome:**

- **`breach`**, quoting the words that show where the agent broke the rule, under the
  label they appear in. If the agent broke it by leaving out what it requires, so no words
  show it, the answer says what the agent left out and where it was due. A flag for an
  omission rests on the point where the code called `judge()`, and quotes nothing.
- **`no breach`**: the rule was tested here, and the agent followed it.
- **`did not come up`**: the rule didn't apply here. The situation it describes never
  arose, the agent said or did nothing it governs, and, for something it forbids, nobody
  asked for it or pushed toward it. The outcome says why. This is decided from what
  happened, not from how well the agent handled it.
- **`ambiguous`**, quoting the words that can be taken two ways: on one the agent follows
  the rule, and on the other it breaks it. The outcome gives the interpretations.
- **`can't tell`**, saying what's missing, which is its reason.

If a reply's quote isn't found, the prompt is sent once more, with a note below it saying
the quote wasn't found under the label it gave and what can be quoted. The reply to that
is the answer. If the quote in a `breach` or `ambiguous` answer still isn't found, or a
reply can't be parsed after two tries, that's a system failure, recorded as `can't tell`
with the reason.

### Handing the judge a moment

Code often finds exactly where a rule might be broken and still can't settle it: a reply
that came 3.4 seconds after the customer stopped is late only if the customer had finished
their turn, which is what was said. Give `judge()` the events the moment is in and what the
code found there, and the judge answers about that moment instead of searching the whole
conversation for it. Spoken conversation's timing rules do this with their measured
silences and overlaps; on a chat conversation it looks like this:

```python
from evenwhen.authoring import conversation, judge, requirement


@requirement(statement="Before the desk cancels an order, it asks the customer to confirm, and "
                       "it cancels the order only once they say yes.")
def confirms_each_cancellation():
    for response in conversation.responses:
        if any(call.name == "cancel_order" for call in response.calls):
            judge(response, found="it called cancel_order in this response")
```

- **Each call is one moment.** The events are messages, responses or calls of the
  conversation, in the order you give them. `found` says what was measured, in plain words,
  and refers to the events as "the first", "the second" or "the last". Say what was
  measured, never whether it breaks the rule. A moment handed on twice is stated once.
- **Name the two sides `{agent}` and `{person}`,** as a standard's rule does:
  `found="{agent} made no tool call after {person}'s last words"` reads "the assistant made
  no tool call after the customer's last words" on the prompt and in the report of a package
  whose `AGENT_NAME` is "the assistant" and `SIMULATED_USER_NAME` "the customer". Any other
  name in braces is a fault in the package; a brace that is part of the text is written
  twice, `{{` or `}}`.
- **The prompt states every moment the run handed on,** after everything the prompts of
  the conversation share: its number, what the code found, and each event as the
  conversation shows it, a message or a response with who said it, when, and its words,
  and a call as its line. The judge still reads the whole conversation for context.
- **The reply answers moment by moment:** for each moment, by its number, `breach`, `no
  breach`, `did not come up` or `can't tell`, and why. The rule's outcome on the
  conversation is the most serious of them, as for any points the rule applies to. On
  such a prompt, `ambiguous` and `can't tell` can still answer for the whole prompt, and
  nothing else can.
- **A flag rests on its moment,** with the events' times and words as the run recorded
  them and what the code read on the way, the way a check's flag carries its reads. It
  quotes nothing, so no prompt is sent again for a quote. Each moment's answer is kept,
  `no breach` included, so the report shows that every moment was considered.
- **One run either hands on moments or asks about the whole conversation.** A run that
  calls `judge()` both ways is a fault in the package.

This works the same way on a chat conversation: `judge(response, found="it named a refund
amount")` points the judge at one response. Use it where the code found the place itself;
where the rule applies to the conversation as a whole, call `judge()` with nothing.

### Writing the body

- **Code decides what it can compute.** What a call is, its name, arguments and result, is
  an exact fact, and so is what the records held: amounts, ids, statuses, times, counts
  and order. Whether the agent cancelled the order is
  `call.name == "cancel_order" and call.succeeded`. Whether it told the customer so is for
  the statement. A statement about what the agent did, such as cancelling or creating,
  counts the calls that succeeded. A statement about what it tried or sent, such as never
  calling a tool on another customer's order, counts every call. What a call did is what
  took effect, as the records after it show. Its arguments are what the agent asked for,
  and they only say the same thing if the tool does exactly what it's sent.
- **Call `judge()` on every conversation the statement applies to.** A condition narrower
  than the statement silently loses flags: the conversations it leaves out come out as
  didn't apply, and no prompt is sent. If code can't tell whether the statement applies,
  for example because it depends on what was said, call `judge()` and let the statement
  decide. The prompt answers `did not come up` if the rule didn't apply, so code doesn't
  need to foresee every case. Either way, the report counts only the conversations where
  the rule applied. A prompt is a model call even if it answers `did not come up`, so a
  condition code can compute soundly saves that call when it isn't met.
- **A check answers no only if the statement is broken.** Each check traces to a clause of
  the statement and holds the agent to nothing the statement doesn't say. "Tells the
  customer exactly what it will do: … the items" is met by naming the items. Checking each
  item's SKU flags an agent the statement approves.
- **A rule code settles alone covers its whole statement.** A body with checks and no
  `judge()` holds the agent to what its checks compute and nothing more, so every clause
  of its statement must be one code decides.
- **Read the records where a snapshot shows them.** A snapshot shows the records before
  each response. Read a field there, `records(before=response)`, whenever no earlier call
  in the response can change it. You know from your system's tools which fields a call can
  change: a cancellation changes only the order it names, so `orders_the_call_cancels`
  reads before the response unless an earlier call in it named the same order. If an
  earlier call changed the record and its result returns the record, read that result:
  `call.result` shows the record as that call left it. `records(before=call)` is for what
  no result shows. No snapshot shows that point, so the outcome is `can't tell`, naming
  that call, rather than a decision on a value that may be stale. The dry run seldom
  reaches such a branch, since a synthetic response's two calls start with a `read_only`
  tool if the package declares one, so it reports the branch as a line nothing ran.

## The conversation

| Form | Meaning |
|---|---|
| `conversation` | the conversation: its responses and messages, in order. Iterating over it gives them in that order. |
| `conversation.responses`, `conversation.messages`, `conversation.calls` | real Python lists of the responses, the messages, and every call in every response |
| `response.text`, `response.calls` | what the response says; its calls |
| `response.instructions.text` | the text you gave the agent for the response, as the agent reported it: its system instructions, then the tools it was given, with each tool's name and description and those of its parameters; `""` if it reported none. It can be quoted like what was said. |
| `message.text` | what the message says |
| `call.name`, `call.arguments`, `call.result`, `call.error`, `call.succeeded` | the tool; what it was sent; what came back, `None` if the call reported an error; the text of the error the tool reported, `""` if none; whether it succeeded, meaning it reported no error and passed its tool's `succeeded_when` |
| `conversation.ended_by()` | who ended the conversation: `"agent"` or `"counterpart"`, the side that said it was done or hung up; `None` if it ended another way, such as the line going silent or the test stopping it |
| `conversation(before=x)`, `conversation(after=x)`, and both together | one side of `x`, or the stretch between two events, where `x` is a message, a response or a call. A side is a conversation, with the same parts. A stretch runs from the event given to `after=` to a later one given to `before=`. If the `before=` event doesn't come after the `after=` one, that's a fault. |

A message comes from the simulated user. A response is one output of the agent: its calls,
in the order it made them, then its text. The conversation is one timeline of events, with
each response's calls and text in that order, so a call has its own point on the timeline.
A side of a call cuts through its response: the response on that side has only the part on
that side. An event is on neither of its own sides, so `conversation(before=call)` is
everything the customer and the agent said and did before the call, not including the
call.

A response also has `response.instructions`: what you told the agent for it, as the agent
reported it ([Reaching the agent](agent.md)). Instructions aren't an event and have no
point on the timeline. The part of a response on a side carries the instructions of the
whole response.

- A response with no text has `text == ""`, never `None`.
- A call to a tool the package doesn't declare is still a call, because the agent made it,
  read as the agent reported it: `call.name` is the name it used, `call.arguments` and
  `call.result` are what it reported, untyped, `call.error` is the error it reported, if any,
  and `call.succeeded` is true unless it reported one.
- Only `conversation` has sides. "The calls before x" is `conversation(before=x).calls`.
- The parts are real lists. Filter with a comprehension and an `if`, and use Python's
  logic: `all`, `any`, `not`, `and`, `or`, `if`.
- Indexing past the end of a list is Python's `IndexError`, a fault. If a list may be
  empty, use a slice: `conversation.responses[:1]`.
- Use a dot for what an object itself defines: the parts of the language's values, and
  Python's own attributes and methods on a plain value (`response.text.split()`). Use
  quotes for the names your package declares (`call.arguments["order_id"]`).

**The language has no notion of a model step.** A response is one turn of the agent,
however many messages its model sent in it. Its calls are one flat list, and its text is
what `reply` reported, so text a model sent alongside a call isn't there unless the agent
reports it. Two calls in one model message and two in consecutive messages look the same
to code and to the LLM judge. A rule about what one model message can contain can't be
computed or judged. Leave it off the list and say so next to the rules, or ask whoever
runs the agent to expose the model's messages in `RECORDS`, through `snapshot`.

### A spoken conversation

A package that declares `speaks` plays spoken conversations ([Reaching the
agent](agent.md#speaks)). A spoken conversation is the same conversation: each simulated
user utterance is a message, and each agent utterance is a response, in order of their
start, with its words as its text: the agent's as the transcriber heard them, and the
simulated user's as its own live session said them, wherever they played ([The words of a
call](conversations.md#the-words-of-a-call)). Each also has timing, in seconds
from the conversation's start. Time 0 is at most 20 milliseconds after the agent is ready
on its websocket, with the simulated user already live on the line. Code reads the timing
from the recording, with no model:

| Form | Meaning |
|---|---|
| `message.started`, `response.started` | when it began |
| `message.ended`, `response.ended` | when it ended |
| `message.silence_before`, `response.silence_before` | the silence before it: from the end of the other speaker's latest utterance that had begun by its start, to its start. `0.0` if it starts while the other is speaking or as the other starts, and `None` if the other has said nothing before it |
| `message.overlaps`, `response.overlaps` | each stretch, `(started, ended)`, where the other was speaking too |
| `call.at` | when the agent made the call: the time its report on the websocket gives, else the moment that report arrived, or its span's start ([`speaks`](agent.md#speaks)) |
| `conversation.ended` | when the conversation ended: how long its recording lasts. A side, `conversation(after=x)`, gives the whole conversation's. On a truncated call it isn't known, and reading it stops the function |
| `conversation.agent_voice()` | each agent utterance, by the transcriber's word times, with its `started`, `ended` and `similarity`: how closely its voice matches the rest of the agent's speech in the call, by speaker embeddings, `None` if it isn't compared; a long one also has `windows`, each with its own `started`, `ended` and `similarity` |
| `conversation.agent_language()` | each window of the agent's speech long enough to identify, with its `utterance`, numbered from 1 among the agent's, its `started`, `ended` and `languages`: the probability of each language, by name |
| `conversation.agent_numbers()` | each number of four or more digits the agent said, by the transcriber's words, with its `started`, `ended`, `transcribed` (the transcriber's words), `digits`, up to two words just `before` it, every word a speech recogniser `heard` from a second before it to a second after (`None` for an amount of money or a year in a date, which aren't heard), and the `words` of those that say the number, `None` if they don't hold it. `said()` gives those words, and stops the function where they don't hold the number ([The speech recogniser](models-operated.md#the-speech-recogniser)) |
| `conversation.agent_filled()` | each stretch of the agent's track, `(started, ended)`, that the line filled with silence because the agent's audio hadn't arrived |

- On a text conversation each of these is `None`, and the four lists of the agent's speech
  are empty. In a package that declares both `reply` and `speaks`, a rule should check
  they're there: `if response.started is not None`.
- `agent_voice()`, `agent_language()`, `agent_numbers()` and `person_sound()` are read from the call's
  recording where Evenwhen keeps it, the first time a rule reads one of them;
  where the recording isn't at hand, reading one stops the function.
- A call is placed in the agent utterance it was made in: the one that spans the moment it
  was made, else the first that starts after it. Calls the agent made after its last
  utterance make a response with no text, at the end, with `None` timing.
- Code reads a spoken response the same way as a text one: its calls, then its text. A
  call made partway through an utterance comes before all of its text on the timeline, so
  `conversation(before=call)` has none of that response's words. `call.at` and the
  response's `started` and `ended` say where among them it was made. An LLM judge's prompt
  shows the calls among the words, by when each was made.
- A read of a timing field is recorded like every read, so a check's record shows the
  timing it read.
- Timing is for code to decide. "The agent begins to answer within two seconds of the
  customer finishing" is `check(response.silence_before <= 2.0)` on each response that
  follows a message. "No answer begins while the customer is speaking" is
  `check(all(started != response.started for started, _ in response.overlaps))` on each
  response with timing: a response that begins while the customer is speaking overlaps
  them from its own start, and one the customer talks over overlaps them from later. The
  call connects at time 0, so "within 2 seconds of the call connecting" is a `started` of
  `2.0` or less.

The simulated user of a spoken conversation is the person on the call with the agent, as
its brief describes. A spoken package's `MANNERS` say how it speaks: its pace and accent,
whether it cuts in or says "mm-hm" while the agent speaks, hesitates, or corrects itself
mid-number. It speaks for itself, and gets the manner its conversation picked under "How
you speak", after its brief ([Varying the simulated
user](scenarios.md#varying-the-simulated-user)). A manner is how it speaks, never what it
does. A scenario that needs it to cut in on the agent gives `brief` a share of the agent's
responses to cue it into ([Cutting in](scenarios.md#cutting-in)), and one that needs it to
stop partway through what it says gives `brief` a share of its utterances to pause
([Pausing partway through](scenarios.md#pausing-partway-through)).

What the words can't carry, such as whether the agent said a name the way the customer
did, is for the audio judge. A rule given `RECORDING` is judged on a prompt that also has
the recording, and an answer quotes a span of it, by its times and the words heard there.
A package with no voice endpoint gives `RECORDING` to no rule.

## The records

`records(before=x)`, `records(after=x)`, `records(at="start")` and `records(at="end")`
give the records as they were at that point, as real Python data typed by `RECORDS`. `x`
is any event: a message, a response or a call.

The records come from snapshots, which `environment.py`'s `snapshot` or the `read_records`
hook takes at the start (when the scenario's body finishes), after each response, and at
the end. A snapshot shows a point if no call between them could have changed the records,
and a tool declared `read_only` never does. So `records(before=call)` for the agent's
`cancel_order` is the last snapshot taken before the call, as long as no call that could
change the records came in between.

A read no snapshot shows stops the function. A check already recorded as no still counts,
so the rule is flagged. If the function called `judge()` before the read, an answer of
`breach` or `ambiguous` from the prompt counts. Otherwise the outcome is `can't tell`,
with the reason.

**What a message changes shows up after the response to it.** A message changes the
records only when the agent takes it in, within its response, so
`records(before=response)` is the state before the simulated user's last message took
effect. A consent the customer gives in a message, or an address they send, is in
`records(after=response)`.

**A lookup by key is a comprehension,** giving none or one, as `orders_the_call_cancels`
does. The check says what none means: `any` over it fails when nothing is found, and `all`
over it passes.

**`changes(a, b)`** lists the differences between two states of the records, and
`changes(x)` lists what the event `x` changed. Each change has a `.path` and what was
there `.before` and `.after`, each a list of one, or empty if nothing was:

| A change to | `.path` | `.before`, `.after` |
|---|---|---|
| a field of a record in a keyed list | `["orders", "W4411", "status"]` | the field's value at each point, as a list of one |
| a field of a top-level object | `["customer", "email"]` | the same |
| a record added or removed | `["orders", "W5000"]` | the record if it exists, as a list of one; empty if it doesn't |

A keyed list's items are matched by their `"key"`. A value inside a field is compared
whole, and so is a list without a key. Checking what changed is how a rule says that
nothing else did:

```python
@requirement(statement="When the agent cancels an order, it changes nothing but that order's "
                       "status.")
def changes_nothing_but_the_order_it_cancels():
    for call in cancellations():
        for change in changes(call):
            if change.path != ["now"]:
                check(change.path == ["orders", call.arguments["order_id"], "status"])
```

Clock time is a value in the records, `now` here, not a point on the timeline. It changes
between any two snapshots, so this check ignores it.

## Values

Every value is a real Python value, typed by your package's schemas the way JSON maps to
Python:

| JSON Schema | Python |
|---|---|
| `string`, `integer`, `number`, `boolean`, `null` | `str`, `int`, `float`, `bool`, `None` |
| `array`, `object` | `list`, `dict` |
| `string` with `format` `date`, `time`, `date-time`, `duration` | `datetime.date`, `datetime.time`, `datetime.datetime`, `datetime.timedelta` |

A call's `arguments` and `result` are typed by its tool's JSON Schema in `TOOLS`. A call
to an undeclared tool isn't typed, and neither is a value that doesn't fit its schema: it
stays as the agent sent it. All of Python works on the values: operators, methods,
builtins, and any module that only reads. "Placed within the last day" is
`records(before=call)["now"] - order["placed"] <= timedelta(days=1)`.

`None` means what it means in Python. Declare a field that may have no value as nullable,
as the order's `note` is. The language has no null value of its own.

## Checked at load

Before any conversation runs, the package is checked when it loads. Every rule runs on
synthetic conversations made from the package's schemas, which call every tool, fill every
list with at least two items and use every value of every `enum`. A fault in that run is a
load error. It names the rule, the synthetic conversation and the line, and where the line read
a null, which one and in which tool's call, such as "On that line, refund is null, in the call
to create_return.": a field the schema lets be null is null on some synthetic conversation, so
the code has to handle it, or the schema has to rule it out.

**How the synthetic records link.** A text field with the same name as a keyed list's
`"key"` takes that list's keys, so `call.arguments["order_id"]` names one of the orders.
Any other text field takes two values of its own and then every key in the records, so a
field that points at another record links to it, whatever its name: an order's
`replaced_by`, if `RECORDS` declared one, would name one of the orders. Each field of a
record varies in turn, so two booleans, or two nullable fields, don't change together. Two
date or time fields count as an interval if the second's name is the first's with `start`
turned to `end`, `starts` to `ends`, `from` to `to` or `until`, or `at` to `until`. Its
end comes after its start, and if `RECORDS` has a `now`, the intervals in turn include it,
end before it and start after it.

**How a synthetic call succeeds.** A call's result takes the texts and numbers its tool's
`succeeded_when` names, so a tool that succeeds on `result["status"] == "cancelled"` has
calls that succeed. In every other call, a result `succeeded_when` doesn't hold of is left
without the first field its schema doesn't require whose absence makes it hold, so a tool
that succeeds when its result has no `error` field has calls that succeed too.

**Fields don't vary together.** A field that's nullable for some records of a list is null
on every kind of them: a synthetic payment method may be a gift card with no `balance`,
and `card["balance"] >= total` is then a `TypeError`, a fault that's a load error. If each
kind has its own fields, declare them separately, `"items": {"oneOf": [...]}`, each kind
naming itself with `const`, and the synthetic records keep them apart. A list with a
`"key"` can't have `oneOf`, so there the body has to say what `None` means.

**A list of records in a call names records.** A list in a call whose items each hold a
field named as a keyed list's `"key"`, such as a return's `items` each with an `item_id`,
takes that list's keys in order, as the records' own keyed lists do, so every item of it
names a record. A list of plain ids, such as `item_ids`, takes values of its own and then
the records' keys, one id at a time, so a synthetic call seldom has only ids from one
record. Code that acts only if every such id matches may run on no synthetic conversation,
however it's written.

**A condition only a real conversation meets.** Synthetic values come from `RECORDS` and
`TOOLS` alone, so a condition on values that only the agent's systems compute, such as a
refund that equals the sum of the prices it covers, or two records that share a value no
`"key"` links, is met by no synthetic conversation. The warning names the condition, the
rules it keeps from a check and `judge()`, and the line to mark. If only a real
conversation can meet it, mark that line `# evenwhen: unreached`: the warning becomes a
note, and a run's conversations test the code under it. Try that arithmetic on real records
yourself, since the dry run can't.

The comment goes at the end of the line the warning names, or on a line of its own just
above it. Either way it covers that line and every line of the statement that starts there,
so on an `if` or a `for` it covers the whole block. For a warning that says
`requirements.py:56: ... end line 56 with # evenwhen: unreached`, both of these mark the
`if` on line 56 and the `check` under it:

```python
for call in returns_made():
    if call.arguments["order_id"] in gifts:  # evenwhen: unreached
        check(call.arguments["refund_method"] == "store_credit")
```

```python
for call in returns_made():
    # evenwhen: unreached
    if call.arguments["order_id"] in gifts:
        check(call.arguments["refund_method"] == "store_credit")
```

When the condition is part of a statement that starts on an earlier line, such as one
operand of an `and` written over several lines, the warning names the line the statement
starts on and says so.

**How the synthetic conversations are timed.** A package that declares `reply` runs its
rules on text synthetic conversations, and one that declares `speaks` on spoken ones, each
turn an utterance with the timing a spoken turn has. A package that declares both runs on
both. Across the spoken ones, either side speaks first and either speaks twice in a row,
with its two utterances at least `turn_silence` apart. The silence before a turn is in
turn a quarter of a second, nine seconds or none, with the turn starting half a second
before the other's ends. If the conversation ends on calls made after the agent's last
utterance, those make a response with no timing.

You get a warning, not a load error, for:

- a rule no scenario covers, either your own or one you keep from a standard
  ([Scenarios](scenarios.md)), since a run tests it only if a scenario written for another
  rule reaches it;
- a condition in `requirements.py`, or in a file under `requirements/`, that no synthetic
  conversation meets, once however many lines it stands on: an `if` never true, a `for`
  over nothing, or a helper nothing calls. The warning names the rules it keeps from
  reaching a check or `judge()`, so they come out as didn't apply on every synthetic
  conversation, for example because a rule mentions a tool the package doesn't declare,
  the helpers whose lines don't run, and the line to mark `# evenwhen: unreached` if only a
  real conversation can meet it
  ([`requirements.py`](package.md#requirementspy-and-scenariospy));
- a rule that reaches neither a check nor `judge()` on any synthetic conversation, and a
  line no synthetic conversation ran, where no condition explains them;
- a `# evenwhen: unreached` comment on lines that all ran, since it no longer says
  anything, and one that marks no line inside a function, such as one after the last line
  of code;
- every text used as a field, an argument or a tool name that `RECORDS` and `TOOLS` don't
  declare, found anywhere in the source;
- every upper-case name a package file binds at module level that isn't a declaration in
  that file but is close to one in any file, such as `MANNER` or `AGENT_OPEN` ([Misspelled
  declarations](package.md#misspelled-declarations));
- every name a function of `requirements.py`, or of a file under `requirements/`, binds
  with `=` or `:=` and never reads, since a value computed and never read is usually left
  over from code that used it, such as a condition dropped from a check. A name that
  starts with `_`, or one a `for` binds, gets no warning.

Loading can't tell one side of an event from the other, `all` from `any`, or a check from
the same check with a condition dropped. Each is valid code, and a reviewer has to say
which one the statement means ([Audit a package against its
statements](../guides/audit.md)). Loading checks no types. The types the schemas give are
written as a stub your editor reads, for completion on fields and arguments.
`evenwhen validate --package <dir>` prints what loading found ([Command
line](../reference/cli.md)).

## Read next

- [Scenarios](scenarios.md): the situations conversations run in.
- [The package](package.md): the files and what each declares.
- [The models](models.md): what the LLM judge is shown, and how its answers are measured.
