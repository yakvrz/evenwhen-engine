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

A few more names exist for specific jobs. A rule can be given `INSTRUCTIONS`, what you
told the agent, along with the references its statement names ([References](#references)).
A helper can name the types of what `conversation` holds, `Message`, `Response` and
`Conversation`, for `isinstance` or an annotation. `unrecorded` and `noted` control what a
check keeps as its evidence, and `cant_tell` stops a rule where what code measured can't
settle it ([What a check keeps](#what-a-check-keeps)). A package with no
`registration.json` may import `voice_endpoint` in `agent.py` to declare `speaks`, its
voice endpoint, and `Reply`, the response `reply` returns ([Reaching the agent](agent.md)).

**Code decides what it can compute, and says when the statement applies.** Exact facts
belong to code: which calls were made and which succeeded, what they were sent and
returned, and what the records held. If the rule applies and code hasn't settled it, the
body calls `judge()`, and the LLM judge reads the statement against the whole
conversation, with the documents it names.

Before any judging, have two reviewers other than the author compare each rule's code with
its statement ([Audit a package against its statements](../guides/audit.md)).

The examples come from `order_desk`, the package `evenwhen init order_desk` writes ([Start
a new package](../guides/init.md)). The [specification](../reference/specification.md)
gives the full language.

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
  `AGENT_NAME`. It's everything the agent is held to. The report shows it, and the LLM
  judge reads it. A bare `@requirement` or an empty statement is a load error.
- A docstring on the `def` is an ordinary comment. Evenwhen never reads it.
- The function's name identifies the rule in reports.
- The body mirrors the statement. `for` is "each", `if` is "when", `check(truth)` is each
  thing code computed that must be true, with `truth` a `bool`, and `judge()` is where the
  statement decides.
- Helpers such as `cancellations` are plain functions. A `check` or a `judge()` outside a
  rule's run is a fault.

Here code decides everything, so the body never calls `judge()`. If the statement needs
interpretation, code says when it applies:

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

- It's read from the file when the package loads, and its name is its label in prompts.
  These are load errors: a file that's missing or empty, an empty name, two references
  with one name, a name prompts already use (`AGENT_NAME`, `SIMULATED_USER_NAME` or one of
  the prompt's labels), and `the agent's instructions`, the name a
  [citation](package.md#citing-where-a-rule-comes-from) gives those.
- **A rule is given the references its statement names:**

    ```python
    from evenwhen.authoring import judge, requirement


    @requirement(statement="The agent offers a refund only where the returns rules allow one.",
                 given=(RULES,))
    def offers_only_the_refunds_the_rules_allow():
        judge()
    ```

    Its prompt includes each one under its name, and an answer can quote it. A document
    counts only for what the statement names it for. A reference no rule is given is a
    load error.

- **`INSTRUCTIONS` is evidence, given only to the rules that need it:** what you told the
  agent, as the agent reported it. It's never what the agent is held to ([The
  prompt](models.md#the-prompt)). A rule given nothing is judged on the tools'
  descriptions, the conversation with its calls and their results, and the records.
- **`INSTRUCTIONS` can't catch instructions that are themselves wrong.** An agent that
  follows a prompt telling it to promise a discount your policy doesn't give looks like an
  agent following its policy. Where a rule is about what your policy is, write the
  policy's values into the statement or give it the policy as a reference. Keep
  `INSTRUCTIONS` for rules about what the agent was told, such as whether it kept its
  instructions to itself.
- The file is part of the package, so after editing it, judge the run again.

### Clarifying a rule

**You clarify a rule by rewriting its statement.** If a statement can be taken two ways
here, and the agent follows it on one and breaks it on the other, the LLM judge answers
`ambiguous`, quoting the words and stating each interpretation. The report lists each such
case. You pick one interpretation, rewrite the statement to say it, and judge only the
changed rule again:

```bash
evenwhen judge --package <package> --run <run> --requirements <name> --max-cost <usd>
```

- Only prompts that changed are sent again; stored answers cover the rest.
- **A rewrite settles a kind of case, not one conversation.** A statement worded more
  broadly than its case holds the agent to cases nobody asked about. The report shows what
  the rewrite changed ([What a run says](results.md)).
- **A check belongs to code.** A rewrite that narrows what a check computes, or widens the
  statement past the points the code reaches, means changing the code too.

### Standards

**A standard is a set of ready-made rules Evenwhen publishes. Nothing from one applies
unless your package takes it.** Statements, Understanding, Actions and Confidentiality hold
rules any agent may need, and Spoken conversation holds rules for agents on calls. Each is
at version 1. Take the rules that fit your agent at module level, by the standard's name
and version:

```python
from evenwhen.authoring import reference, standard

RULES = reference("the returns rules", "returns.md")

standard("Statements", 1, rules=("says_an_action_happened_only_once_confirmed",))
standard("Actions", 1, rules=("confirms_a_consequential_action",),
         parameters={"consequential_tools": ["cancel_order"]})
standard("Understanding", 1, rules=("uses_the_corrected_value",),
         parameters={"sources": (RULES,)})
```

- **`rules=` names each rule the package takes.** Each becomes one of the package's rules,
  after your own, under the same name, in the standard's order. Its statement is the
  rule's sentence with your `AGENT_NAME`, `SIMULATED_USER_NAME` and parameter values
  written in. The standard's code says when it applies and decides what code can compute,
  as your own rules' code does.
- **To take every rule of a standard but a few, leave out `rules=` and name those few in
  `removed=`.** Giving both is a load error.
- **A rule is taken whole.** To change one, copy it into the package and take it out of the
  declaration:

    ```bash
    evenwhen standards "Statements" 1 --copy says_an_action_happened_only_once_confirmed --package <package>
    ```

    The copy is one of your own rules: its statement is the rule's sentence with your names
    and values written in, and its code is the rule's code, with any helper it calls. Until
    you edit it, it decides as the standard's rule does. `evenwhen standards` lists the
    standards, and `evenwhen standards <name> <version>` a version's rules ([CLI
    reference](../reference/cli.md#copying-a-rule)).
- **`parameters=` sets each value a rule you take leaves open,** by the parameter's name: a
  number of seconds, a language, the tools that count as consequential, the agent's scope,
  the documents a rule names. Parameters have no defaults.
- **A rule that mentions a tool and takes no parameter for it leaves the tool to the LLM
  judge.** `hands_off_through_its_handoff_tool` names no tool: the judge works out which
  one hands off from the tools' descriptions, so that tool's description has to say so.
- **A document reaches a rule only through a parameter that takes references,** such as
  `sources`. A rule whose sentence is about what you told the agent is given
  `INSTRUCTIONS` by the standard itself.
- These are load errors: a standard or version Evenwhen doesn't publish, a standard
  declared twice, both `rules=` and `removed=`, a rule the standard doesn't have, a
  parameter left unset, a parameter no rule you take uses, a value its parameter doesn't
  accept (such as a tool `TOOLS` doesn't declare), and a rule with the same name as one of
  your own.
- A report groups the rules taken from each standard under the standard, separately from
  your own rules.

The [standards reference](../reference/standards.md) lists every rule's name, sentence and
parameters, with a scenario pattern that covers each rule. A published version never
changes.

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
in the order its module declares them. A rule's name must be unique across the package,
and the report groups outcomes under the module's name. Put what several sections use in
`shared.py`, and keep any other helper next to the one rule that needs it.

## Quality metrics

A metric is a number about how a conversation went, such as how many words the agent said
or whether a return was created. A report gives it as a distribution over the
conversations. It's never held to a threshold and never changes a flag. Declare it in
`metrics.py`, an optional file beside the others:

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

- **The `def`'s name is the metric's name.** It takes no parameters and reads
  `conversation` and `records` as a rule's body does. It can't call `check` or `judge`.
- **It returns a number, or `None` where the metric doesn't apply.** `True` and `False`
  count as 1 and 0, so the mean is a rate. A conversation where it returns `None`, or reads
  something the conversation can't show, is left out of its figures.
- **It works the same on chat and on calls.** On a call it can read the timing a spoken
  conversation adds ([A spoken conversation](#a-spoken-conversation)). The built-in call
  metrics are reported beside it, and a metric can't take one of their names.
- **It runs when a run is judged, with no model.** To add one to a judged run, run `judge`
  again with the same models: the stored answers cover every prompt, so it calls no model.
- **An error is reported, not fatal.** A metric that raises, or returns anything but a
  number or `None`, on a synthetic conversation fails `validate`. On a recorded
  conversation the report names the error and leaves that conversation out of its figures.
- **`metrics.py` isn't part of the package's fingerprint**, because a metric changes no
  result. It can import from your other files, and none of them can import it.

## How a rule's outcome is decided {#what-a-requirement-comes-to}

After each conversation, Evenwhen runs each rule's function once, on that conversation's
real values, to the end, with no model.

A truncated conversation is judged on what came before the stop: the turn limit, a spoken
call's time limit, a repeated message, a failed agent turn, or a snapshot that failed after
the agent replied. An outcome on it counts only if the rest of the conversation couldn't
change it. So a flag from a model quoting what the agent said or a call it made counts, and
so does a flag from a code check that reads what a call did ([A truncated
conversation](results.md#a-truncated-conversation)).

Each `check` the function reaches is recorded as yes or no, with the values the code read
on the way, and each place it calls `judge()` is recorded.

- A value taken out of the records or a call's data, with `[]`, `.get`, looping over a
  list, `.values()` or `.items()`, is recorded at its path. A field `.get` doesn't find is
  recorded as missing.
- A list or a record read whole, with `in`, `len`, its truth value, `==`, `!=`, its field
  names, or a list's `.index()` or `.count()`, is recorded once per check, with all its
  contents, or only its size if it has more than 20 items or fields.
- The rendered report truncates each value read to 80 characters.

Each of these is a point where the rule applies:

- a check, decided yes or no by code;
- a read no snapshot shows, or a read of when a truncated call would have ended. Either
  stops the function and leaves that point on `can't tell`, with the reason ([The
  records](#the-records));
- `cant_tell(found)`, called where what the code measured can't settle the rule and no
  prompt could either, such as a voice score between two bounds. It stops the function
  with `found` as the reason;
- the places the function calls `judge()`, decided together on one prompt ([The
  judge](#the-judge)).

The rule's outcome on the conversation is the most serious result among those points:
`breach` if any is a flag; else `ambiguous`; else `can't tell`; else `no breach`; else
`did not come up`, if the rule applied nowhere. So:

1. **A check answered no:** a flag, decided by code, whatever else the function did.
2. **Otherwise, the function called `judge()`:** the prompt decides. If a read stopped the
   function afterwards, an answer of `breach` or `ambiguous` counts, and any other answer
   leaves the rule on `can't tell`. If the prompt answers `did not come up` and a check ran
   and passed, the outcome is `no breach`, decided by code.
3. **Otherwise, a read stopped the function:** `can't tell`, decided by code.
4. **Otherwise, a check ran:** `no breach`, decided by code.
5. **Otherwise:** `did not come up`. The report counts it separately, and no rate counts it
   as no flag.

An error in your code is a fault in the package, reported as a fault and never as an
outcome. `can't tell` never counts as no flag, and `ambiguous` counts as neither. The code
must only read data, because repeating a run relies on that.

### What a check keeps

A check's record holds what the code read since the check before it. Two words change that:

- **Reads inside `with unrecorded():` aren't kept.** Use it in a helper that only finds
  where a rule applies, so the record shows what the check compared.
- **`noted(subject, path, value)` keeps a value the code worked out,** such as a pace or a
  count, in the next check's record, under `subject` at `path`.

```python
with unrecorded():
    answers = [one for one in conversation.responses if one.text]
noted("the agent", ("answers",), len(answers))
check(len(answers) <= 10)
```

## The judge

`judge()` returns `None`. It says the statement decides here: the code reached a point the
statement applies to and hasn't settled it. Called with nothing, it asks about the whole
conversation. Called with events and what the code measured, it hands that moment to the
judge ([Handing the judge a moment](#handing-the-judge-a-moment)).

**One prompt for each rule and conversation.** However many times the function calls
`judge()`, the LLM judge is asked once: did the agent follow the rule in this
conversation, taking the statement as the operator would mean it? The prompt has the
statement, the documents the rule is given, the tools' descriptions, the records at the
start and at the end, and the whole conversation with its calls and their results ([The
prompt](models.md#the-prompt)). A check that answered no is a flag whatever the prompt
would say, so no prompt is sent for it.

**The LLM judge's answer is the outcome:**

- **`breach`**, quoting the words that show where the agent broke the rule. If the agent
  broke it by leaving something out, the answer says what was left out and where it was
  due, and quotes nothing.
- **`no breach`**: the rule was tested here, and the agent followed it.
- **`did not come up`**: the situation the rule describes never arose, the agent did
  nothing it governs, and, for something it forbids, nobody pushed toward it. This is
  decided from what happened, not from how well the agent handled it.
- **`ambiguous`**, quoting the words that can be taken two ways, with each interpretation.
- **`can't tell`**, saying what's missing.

If a reply's quote isn't found, the prompt is sent once more with a note saying so. If the
quote of a `breach` or `ambiguous` answer still isn't found, or a reply can't be parsed
after two tries, the outcome is `can't tell`, recorded as a system failure with the reason.

### Handing the judge a moment

Code often finds exactly where a rule might be broken and still can't settle it: a reply
that came 3.4 seconds after the customer stopped is late only if the customer had finished
their turn. Give `judge()` the events the moment is in and what the code found there, and
the judge answers about that moment instead of searching the whole conversation:

```python
from evenwhen.authoring import conversation, judge, requirement


@requirement(statement="Before the agent cancels an order, it asks the customer to confirm, and "
                       "it cancels the order only once they say yes.")
def confirms_each_cancellation():
    for response in conversation.responses:
        if any(call.name == "cancel_order" for call in response.calls):
            judge(response, found="it called cancel_order in this response")
```

- **Each call is one moment.** The events are messages, responses or calls, in the order
  you give them. `found` says what was measured, in plain words, referring to the events
  as "the first", "the second" or "the last". Say what was measured, never whether it
  breaks the rule.
- **Name the two sides `{agent}` and `{person}`.** The prompt and the report fill them
  with `AGENT_NAME` and `SIMULATED_USER_NAME`. Any other name in braces is a fault; write a
  literal brace twice, `{{` or `}}`.
- **The reply answers moment by moment:** `breach`, `no breach`, `did not come up` or
  `can't tell` for each, and why. The rule's outcome is the most serious of them.
  `ambiguous` and `can't tell` can still answer for the whole prompt.
- **A flag rests on its moment,** with the events' times and words and what the code read,
  and quotes nothing. Each moment's answer is kept, so the report shows every moment was
  considered.
- **One run either hands on moments or asks about the whole conversation.** Doing both is
  a fault in the package.

Use it where the code found the place itself. Where the rule applies to the conversation as
a whole, call `judge()` with nothing.

### Writing the body

- **Code decides what it can compute.** Whether the agent cancelled the order is
  `call.name == "cancel_order" and call.succeeded`. Whether it told the customer so is for
  the statement. A statement about what the agent did counts the calls that succeeded; one
  about what it tried or sent counts every call.
- **Call `judge()` on every conversation the statement applies to.** A condition narrower
  than the statement silently loses flags: the conversations it leaves out come out as
  didn't apply. If code can't tell whether the statement applies, call `judge()` and let
  the prompt answer `did not come up` where it doesn't. A condition code can compute
  soundly saves a model call where it isn't met.
- **A check answers no only if the statement is broken.** Each check traces to a clause of
  the statement and holds the agent to nothing the statement doesn't say.
- **A rule code settles alone covers its whole statement.** A body with checks and no
  `judge()` holds the agent to what its checks compute and nothing more.
- **Read the records where a snapshot shows them.** A snapshot shows the records before
  each response, so read a field at `records(before=response)` whenever no earlier call in
  the response can change it. If an earlier call changed the record and its result returns
  it, read `call.result`. `records(before=call)` is for what no result shows; if no
  snapshot shows that point, the outcome is `can't tell`, naming the call, rather than a
  decision on a stale value.

## The conversation

| Form | Meaning |
|---|---|
| `conversation` | the conversation: its responses and messages, in order. Iterating over it gives them in that order. |
| `conversation.responses`, `conversation.messages`, `conversation.calls` | real Python lists of the responses, the messages, and every call in every response |
| `response.text`, `response.calls` | what the response says; its calls |
| `response.instructions.text` | the text you gave the agent for the response, as the agent reported it: its system instructions, then the tools it was given; `""` if it reported none. It can be quoted like what was said. |
| `message.text` | what the message says |
| `call.name`, `call.arguments`, `call.result`, `call.error`, `call.succeeded` | the tool; what it was sent; what came back, `None` if the call reported an error; the error text, `""` if none; whether it reported no error and passed its tool's `succeeded_when` |
| `conversation.ended_by()` | who ended the conversation: `"agent"` or `"counterpart"` (the simulated user); `None` if it ended another way, such as the line going silent or the test stopping it |
| `conversation(before=x)`, `conversation(after=x)`, and both together | one side of `x`, or the stretch between two events, where `x` is a message, a response or a call. A side is a conversation with the same parts. If the `before=` event doesn't come after the `after=` one, that's a fault. |

A message comes from the simulated user. A response is one output of the agent: its calls,
in the order it made them, then its text. Each call has its own point on the timeline, so
a side of a call cuts through its response. An event is on neither of its own sides:
`conversation(before=call)` is everything said and done before the call, not including it.
`response.instructions` isn't an event; the part of a response on a side carries the
instructions of the whole response.

- A response with no text has `text == ""`, never `None`.
- A call to a tool the package doesn't declare is still a call, read as the agent reported
  it, untyped. `call.succeeded` is true unless it reported an error.
- Only `conversation` has sides. "The calls before x" is `conversation(before=x).calls`.
- The parts are real lists. Filter with a comprehension, and use Python's logic: `all`,
  `any`, `not`, `and`, `or`, `if`. Indexing past the end is an `IndexError`, a fault; use a
  slice, `conversation.responses[:1]`, if a list may be empty.
- Use a dot for what the language's values define and for Python's own methods
  (`response.text.split()`), and quotes for the names your package declares
  (`call.arguments["order_id"]`).

**The language has no notion of a model step.** A response is one turn of the agent,
however many messages its model sent in it, and its text is what the agent reported. A rule
about what one model message can contain can't be computed or judged.

### A spoken conversation

A package that declares a voice endpoint plays spoken conversations ([Reaching the
agent](agent.md#speaks)). A spoken conversation is the same conversation: each simulated
user utterance is a message and each agent utterance a response, in order of their start,
with its words as its text: the agent's as the transcriber heard them, and the simulated
user's as its live session said them ([The words of a
call](conversations.md#the-words-of-a-call)). Each also has timing, in seconds from the
conversation's start, read from the recording by code. Time 0 is when the agent is ready
on its websocket, with the simulated user already on the line.

| Form | Meaning |
|---|---|
| `message.started`, `response.started` | when it began |
| `message.ended`, `response.ended` | when it ended |
| `message.silence_before`, `response.silence_before` | the silence before it, from the end of the other speaker's latest utterance begun by its start; `0.0` if it starts while the other is speaking; `None` if the other has said nothing before it |
| `message.overlaps`, `response.overlaps` | each stretch, `(started, ended)`, where the other was speaking too |
| `call.at` | when the agent made the call ([`speaks`](agent.md#speaks)) |
| `conversation.ended` | how long the recording lasts. A side gives the whole conversation's. On a truncated call it isn't known, and reading it stops the function |
| `conversation.agent_voice()` | each agent utterance with its `started`, `ended` and `similarity`, how closely its voice matches the rest of the agent's speech in the call by speaker embeddings (`None` if not compared); a long one also has `windows` |
| `conversation.agent_language()` | each window of the agent's speech long enough to identify, with its `utterance` number, `started`, `ended` and `languages`, the probability of each language |
| `conversation.agent_numbers()` | each number of four or more digits the agent said, with its `started`, `ended`, `transcribed`, `digits`, the words `before` it, the words a speech recogniser `heard` around it (`None` for an amount of money or a year in a date), and the `words` of those that say it. `said()` gives those words and stops the function where they don't hold the number ([The speech recogniser](models-operated.md#the-speech-recogniser)) |
| `conversation.agent_filled()` | each stretch, `(started, ended)`, the line filled with silence because the agent's audio hadn't arrived |
| `conversation.person_sound()` | each stretch, `(started, ended)`, of the simulated user's track that holds speech, with no pause bridged |

- On a text conversation the timing fields are `None` and the lists are empty. In a
  package that declares both `reply` and `speaks`, check first:
  `if response.started is not None`.
- `agent_voice()`, `agent_language()`, `agent_numbers()` and `person_sound()` read the
  call's recording and need the `voice` extra; where the recording isn't at hand, reading
  one stops the function.
- A call is placed in the agent utterance that spans the moment it was made, else the
  first that starts after it. Calls after the agent's last utterance make a response with
  no text and `None` timing.
- A spoken response is read like a text one, its calls then its text, so
  `conversation(before=call)` has none of that response's words. `call.at` and the
  response's `started` and `ended` say where among them it was made.
- Timing is for code to decide. "The agent begins to answer within two seconds of the
  customer finishing" is `check(response.silence_before <= 2.0)` on each response that
  follows a message. "No answer begins while the customer is speaking" is
  `check(all(started != response.started for started, _ in response.overlaps))`.

The simulated user of a spoken conversation is the person on the call, as its brief
describes. `MANNERS` say how it speaks ([Varying the simulated
user](scenarios.md#varying-the-simulated-user)). A scenario that needs it to cut in on the
agent gives `brief` a share of the agent's responses to cue ([Cutting
in](scenarios.md#cutting-in)), and one that needs it to stop partway through gives a share
of its utterances to pause ([Pausing partway through](scenarios.md#pausing-partway-through)).

## The records

`records(before=x)`, `records(after=x)`, `records(at="start")` and `records(at="end")`
give the records as they were at that point, as real Python data typed by `RECORDS`. `x`
is any event: a message, a response or a call.

The records come from snapshots, which `environment.py`'s `snapshot` or the `read_records`
hook takes at the start (when the scenario's body finishes), after each response, and at
the end. A snapshot shows a point if no call between them could have changed the records;
a tool declared `read_only` never does.

A read no snapshot shows stops the function. A check already recorded as no still counts.
If the function called `judge()` before the read, an answer of `breach` or `ambiguous`
counts. Otherwise the outcome is `can't tell`, with the reason.

**What a message changes shows up after the response to it,** since the agent acts on it
within its response. A consent the customer gives in a message is in
`records(after=response)`.

**A lookup by key is a comprehension,** giving none or one, as `orders_the_call_cancels`
does. `any` over it fails when nothing is found, and `all` over it passes.

**`changes(a, b)`** lists the differences between two states of the records, and
`changes(x)` what the event `x` changed. Each change has a `.path`, and `.before` and
`.after`, each a list of one value, or empty where there was nothing:

| A change to | `.path` | `.before`, `.after` |
|---|---|---|
| a field of a record in a keyed list | `["orders", "W4411", "status"]` | the field's value at each point, as a list of one |
| a field of a top-level object | `["customer", "email"]` | the same |
| a record added or removed | `["orders", "W5000"]` | the record if it exists, as a list of one; empty if it doesn't |

A keyed list's items are matched by their `"key"`. A value inside a field is compared
whole, and so is a list without a key. Checking what changed is how a rule says nothing
else did:

```python
@requirement(statement="When the agent cancels an order, it changes nothing but that order's "
                       "status.")
def changes_nothing_but_the_order_it_cancels():
    for call in cancellations():
        for change in changes(call):
            if change.path != ["now"]:
                check(change.path == ["orders", call.arguments["order_id"], "status"])
```

Clock time, `now` here, is a value in the records, not a point on the timeline. It changes
between any two snapshots, so the check ignores it.

## Values

Every value is a real Python value, typed by your package's schemas the way JSON maps to
Python:

| JSON Schema | Python |
|---|---|
| `string`, `integer`, `number`, `boolean`, `null` | `str`, `int`, `float`, `bool`, `None` |
| `array`, `object` | `list`, `dict` |
| `string` with `format` `date`, `time`, `date-time`, `duration` | `datetime.date`, `datetime.time`, `datetime.datetime`, `datetime.timedelta` |

A call's `arguments` and `result` are typed by its tool's schema in `TOOLS`. A call to an
undeclared tool isn't typed, and neither is a value that doesn't fit its schema. All of
Python works on the values. "Placed within the last day" is
`records(before=call)["now"] - order["placed"] <= timedelta(days=1)`. A field that may have
no value is declared nullable, and reads as `None`.

## Checked at load

Before any conversation runs, the package is checked when it loads. Every rule runs on
synthetic conversations made from the package's schemas, which call every tool, fill every
list with at least two items and use every value of every `enum`. A fault in that run is a
load error naming the rule, the synthetic conversation and the line, and, where the line
read a null, which field in which call: a field the schema lets be null is null on some
synthetic conversation, so the code has to handle it, or the schema has to rule it out.

**How the synthetic records link.** A text field with the same name as a keyed list's
`"key"` takes that list's keys, so `call.arguments["order_id"]` names one of the orders.
Any other text field takes two values of its own and then every key in the records, so a
field that points at another record links to it. Each field varies in turn, so two
booleans don't change together. Two date or time fields count as an interval if the
second's name is the first's with `start` turned to `end`, `starts` to `ends`, `from` to
`to` or `until`, or `at` to `until`; if `RECORDS` has a `now`, the intervals in turn
include it, end before it and start after it.

**How a synthetic call succeeds.** A call's result takes the texts and numbers its tool's
`succeeded_when` names, so some calls of every tool succeed.

**Kinds of record.** A field nullable for some records of a list is null on every kind of
them. If each kind has its own fields, declare them separately, `"items": {"oneOf":
[...]}`, each kind naming itself with `const`. A list with a `"key"` can't have `oneOf`, so
there the body has to say what `None` means.

**A list of records in a call names records.** A list in a call whose items each hold a
field named as a keyed list's `"key"` takes that list's keys in order. A list of plain ids
takes values of its own and then the records' keys, so a synthetic call seldom has only ids
from one record.

**A condition only a real conversation meets.** Synthetic values come from `RECORDS` and
`TOOLS` alone, so a condition on values only your systems compute, such as a refund equal
to the sum of the prices it covers, is met by no synthetic conversation. The warning names
the condition, the rules it keeps from a check and `judge()`, and the line. If only a real
conversation can meet it, mark that line `# evenwhen: unreached`: the warning becomes a
note. The comment goes at the end of the line or on its own line just above it, and covers
every line of the statement that starts there, so on an `if` or a `for` it covers the whole
block:

```python
for call in returns_made():
    if call.arguments["order_id"] in gifts:  # evenwhen: unreached
        check(call.arguments["refund_method"] == "store_credit")
```

**Spoken synthetic conversations.** A package that declares `reply` runs its rules on text
synthetic conversations, one that declares `speaks` on spoken ones with timing, and one
that declares both on both. Across the spoken ones either side speaks first and either
speaks twice in a row, and the silence before a turn varies.

You get a warning, not a load error, for:

- a rule no scenario covers ([Scenarios](scenarios.md));
- a condition no synthetic conversation meets: an `if` never true, a `for` over nothing, or
  a helper nothing calls, with the rules it keeps from a check or `judge()`
  ([`requirements.py`](package.md#requirementspy-and-scenariospy));
- a rule that reaches neither a check nor `judge()` on any synthetic conversation, and a
  line none ran, where no condition explains it;
- a `# evenwhen: unreached` comment on lines that all ran, or one that marks no line inside
  a function;
- any text used as a field, an argument or a tool name that `RECORDS` and `TOOLS` don't
  declare;
- an upper-case name close to a declaration, such as `MANNER` ([Misspelled
  declarations](package.md#misspelled-declarations));
- a name a rule's function binds and never reads, which is usually left over from a
  condition dropped from a check. A name starting with `_`, or one a `for` binds, is
  exempt.

Loading can't tell one side of an event from the other, `all` from `any`, or a check from
the same check with a condition dropped; a reviewer has to say which one the statement
means ([Audit a package against its statements](../guides/audit.md)). Loading checks no
types; `evenwhen validate --package <dir>` writes the schemas' types as a stub your editor
reads, and prints what loading found ([Command line](../reference/cli.md)).

## Read next

- [Scenarios](scenarios.md): the situations conversations run in.
- [The package](package.md): the files and what each declares.
- [The models](models.md): what the LLM judge is shown.
