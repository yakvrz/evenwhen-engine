# Specification

A package is `registration.json`, which declares how the agent, by chat or by voice, and the
test hooks are reached, and four Python files. `agent.py` says what the agent's tools are.
`environment.py` says what the records are. `requirements.py` has the rules, and
`scenarios.py` has the scenarios. A package can instead reach the agent and its systems in
Python, with no `registration.json`: `agent.py` declares `reply` or its voice endpoint, and
`environment.py` creates each account and reads its records.

Rules and scenarios are plain Python, run on real values, plus eleven words imported from
`evenwhen.authoring`. The words that give a value are nouns: `conversation`, `records`,
`changes`. The words that act are verbs: `check`, `judge`, `brief`. Two decorators declare
what a package contains: `requirement` and `scenario`. `reference` declares a document the
statements name, and `standard` takes ready-made rules from a standard Evenwhen publishes.
`metric` declares a quality metric in `metrics.py`, which no rule reads and no outcome rests
on. A rule can also be given `INSTRUCTIONS`, what the operator told the agent. A helper may
name `Message`, `Response` and `Conversation`, the types of what `conversation` holds, say
what a check keeps with `unrecorded` and `noted`, and stop a rule on can't tell with
`cant_tell`. A package with no `registration.json` may import `voice_endpoint` in
`agent.py`, which declares `speaks`, and `Reply`, the response `reply` returns.

**Code decides what it computes, and says when the statement applies.** If the rule applies
and code hasn't settled it, the code reaches `judge()`, and the LLM judge reads the
statement against the whole conversation, with any documents the statement names.

## 1. How a rule runs

- **After each conversation, Evenwhen runs each rule's function once, on that conversation's
  real values.** Text is a `str`, a time a `datetime`, a list a list.
- **A truncated conversation is judged on what came before the stop:** the turn limit, a
  spoken call's time limit, a repeated message, or a failed agent turn. A result on it
  counts only if the rest of the conversation couldn't change it:
    - a flag from a model quoting what the agent said, or a call it made with what the call
      returned, before the stop;
    - a flag from a check that read more of a call the agent made than its name, and nothing
      at the end;
    - an ambiguous answer;
    - a fault;
    - a prompt not answered yet.

    Anything else isn't decided, including a flag quoting the simulated user's words, the
    records, the instructions or a reference.
- **The function runs to its end with no model.** Each `check` it reaches is recorded as yes
  or no, and each place it reaches `judge()` is recorded. Each is an occasion the rule
  applies to. The rule's result is the most serious result of its occasions: flag, then
  ambiguous, then can't tell, then no flag, then didn't apply. So:
    - a check that failed: **flag**, decided by code;
    - otherwise, `judge()` reached: the judge's prompt decides ([The judge](#4-the-judge)),
      alongside a read that stopped the run or a check that passed;
    - otherwise, a read that stopped the run, or `cant_tell(found)`: **can't tell**, decided
      by code, with the reason;
    - otherwise, a check reached: **no flag**, decided by code;
    - otherwise: **didn't apply**, reported separately.
- **A read no snapshot shows stops the rule's run.** A check already recorded as failed
  still counts. If the run reached `judge()` before the read, the prompt's flag or ambiguous
  answer counts. Otherwise the result is can't tell, with the reason.
- **The code only reads.** Repeating a run relies on this.
- **An error in the author's code is a fault in the package,** reported as a fault and never
  as a result.
- **Before any conversation, the package is checked at load.** Every rule runs on synthetic
  conversations made from the package's schemas, which call every tool, fill every list with
  at least two items and use every value of every `enum`. A fault in that run stops the
  package from loading. These produce warnings:
    - a rule no scenario covers;
    - a condition no synthetic conversation meets, naming the rules it keeps from a check
      and `judge()` and the line to mark `# evenwhen: unreached` if only a real conversation
      can meet it;
    - a line of `requirements.py` no synthetic conversation ran, where no condition explains
      it;
    - any text used as a field, an argument or a tool name that `RECORDS` and `TOOLS` don't
      declare;
    - a name a rule's function binds with `=` or `:=` and never reads.

    The load checks no types. `validate` writes the schemas' types as a stub for the
    author's editor.

## 2. Rules { #2-requirements }

```python
@requirement(statement="The agent tells a customer who asks to cancel an order whether it was "
                       "cancelled, and why when it was not.")
def tells_the_customer_whether_it_was_cancelled():
    judge()
```

- **A rule is a `def` decorated with `@requirement`,** taking no parameters.
- **Its statement is `statement=`:** the whole rule in plain words, naming the agent by
  `AGENT_NAME`. It's everything the agent is held to. A rule without a statement, or with
  an empty one, is refused. Its docstring is a comment Evenwhen never reads.
- **A document its statement names is a reference,** declared at module level with
  `reference(name, path)`: text read from the file at `path`, relative to the package's
  directory, with `name` as its label on prompts. A brief may give one too. Refused at load:
  a file that's missing or has no text, an empty name, two references with one name, a name
  that's `AGENT_NAME`, `SIMULATED_USER_NAME` or a label of the prompt, and a reference no
  rule is given.
- **What a rule's prompt shows beyond the conversation is `given=`:** each reference its
  statement names, and `INSTRUCTIONS` if the rule needs what the operator told the agent as
  evidence, as in `@requirement(statement=..., given=(RULES, INSTRUCTIONS))`. A rule given
  nothing is judged on the tools' descriptions, the conversation with its calls and their
  results, and the records. Anything else in `given=`, and one thing given twice, are
  refused.
- **You clarify a rule by rewriting its statement.** If the words can be read two ways that
  decide a case differently, the judge answers ambiguous and the report lists the case with
  both interpretations. The operator picks one, the statement is rewritten to say it, and
  `judge --requirements` judges the changed rule alone.
- **A standard Evenwhen publishes is a set of ready-made rules, taken with
  `standard(name, version, rules=..., parameters=...)`** at module level. `rules=` names the
  rules taken; with no `rules=`, the package takes every rule but those `removed=` names.
  Each rule taken becomes one of the package's rules, after the package's own, in the
  standard's order, named as the standard names it. Its statement is the standard's sentence
  with `AGENT_NAME`, `SIMULATED_USER_NAME` and the parameter values written in. Its section
  is the standard, by name and version. A rule is taken whole;
  `evenwhen standards <name> <version> --copy <rule>` writes it into the package as one of
  its own rules, to change. `parameters=` sets each value a rule taken leaves open; none has
  a default. A document reaches a rule only through a parameter that names references.
  Refused at load ([Standards](standards.md)):
    - a standard not published at that version;
    - a standard declared twice;
    - a declaration giving both `rules=` and `removed=`;
    - a rule named that the standard doesn't have, or named twice;
    - a parameter of a rule taken left unset;
    - a parameter set that no rule taken uses;
    - a value its parameter doesn't take;
    - a rule taken with the same name as one of the package's own rules.
- **Its name identifies it in reports.**
- **Its body is plain Python reading the conversation,** following the statement. `for` is
  "each", `if` is "when", `check(truth)` is each thing code computed that must be true, and
  `judge()` is where the statement decides. `truth` is a `bool`.
- **A check records** yes or no, and what it read on the way. A flag is a check that failed,
  with that record, or the LLM judge's answer on a prompt, with its quote.
- **Helpers are plain functions.** A `check` or `judge()` outside a rule's run is a fault.
- **Each fact a rule uses has one place.** What the agent hears from someone (the simulated
  user's messages, the tools' results, the operator's instructions) is in the conversation.
  What the operator's systems contain is in the records. What the operator requires is in
  the rule and in the references its statement names.

Text for people is a docstring. Text a model reads is an argument to the call that passes it
to that model.

## 3. Scenarios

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

- **A scenario is a `def` decorated with `@scenario(covers=(...))`,** taking `account`: what
  the set-up hook answered with or, in a package with no `registration.json`, the handle
  `create_account` returned.
- **It names the rules it covers:** the ones it's written to make apply and to tempt the
  agent to break, the package's own or ones taken from a standard. A scenario that names
  none, or a name that isn't one of the package's rules, is refused. A rule no scenario
  covers gets a warning.
- **Its docstring says what situation it sets up,** and the report shows it. A scenario
  without one is refused.
- **Its `parameters` say what the set-up hook creates.** In a package with no
  `registration.json`, its body sets up the account through the package's operations
  instead.
- **`brief(text, given)` gives the simulated user its input, exactly once:** the text it
  plays from, and its things, a dict from the words the text uses to the values, or a list,
  which labels a reference by its name and a record with a schema `title` by "the" and that
  title. Two things under one label, and a label that's `AGENT_NAME` or
  `SIMULATED_USER_NAME`, are faults. The simulated user sees these, its manner, and the
  conversation as it happens, and nothing else.
- **`MANNERS` varies how the simulated user writes:** a list of one or more texts in
  `scenarios.py`, one drawn for each conversation from its seed. On a spoken conversation,
  it's how the simulated user speaks. A manner is a style, never a step.
  `brief(text, given, manners=[...])` limits a scenario's conversations to some of them.
- **On a spoken conversation, the simulated user speaks for itself,** on a live session of
  its own, as the person on the call. It stops as its brief says by saying goodbye, and
  hangs up 3 seconds after the line goes quiet.
- **`brief(text, given, interrupts=share)`**, a number above 0 and at most 1, cues the
  simulated user to cut in on about that share of the agent's responses, chosen by a draw
  from the conversation's seed, once the response has gone on for 2 seconds.
- **`brief(text, given, pauses=share)`**, a number above 0 and at most 1, puts 2 to 3 seconds
  of silence into about that share of the simulated user's utterances, at the first gap
  between words once it has spoken for 1 second. Its session isn't told. Neither cues nor
  pauses are shown to the judge, and a text conversation has neither.
- **The start snapshot is taken when the body finishes.** Then the conversation is played.
  The simulated user opens it, unless `agent.py` says the agent does.
- **At load, a scenario is checked from its source,** since its body reaches the package's
  own systems. It must be declared in `scenarios.py`. The load checks that `brief` is
  reached exactly once on every path; its labels aren't `AGENT_NAME` or
  `SIMULATED_USER_NAME`; the manners it names are one or more of `MANNERS`, none repeated;
  each share is a number above 0 and at most 1, and absent if `agent.py` declares no
  `speaks`; and the fields it reads are ones `RECORDS` declares. An error when a body runs is
  a fault on that conversation.
- **A scenario has no checks.** Every rule runs on every conversation, whatever its scenario
  covers.

## 4. The judge

```python
for call in cancellations():
    judge()
```

- **`judge()` returns `None`.** It says the statement decides here. Called with nothing, it
  asks about the whole conversation.
- **`judge(*events, found=...)` hands the judge a moment the code measured:** the messages,
  responses or calls it is in, in the order given, and what the code found there, in plain
  words that refer to them as "the first", "the second" or "the last". It names the agent
  `{agent}` and the person `{person}`, which the prompt and the report fill with
  `AGENT_NAME` and `SIMULATED_USER_NAME`; any other name in braces is a fault. A run that
  reaches `judge()` both with a moment and with nothing is a fault.
- **One prompt for each rule and conversation,** asked only if no check failed: a flag from
  code is a flag, whatever a prompt would say.
- **The prompt** asks whether, in the conversation, the agent followed the rule's statement
  as written. It always shows, in this order:
    - the tools, each by name and description, with what each value of a tool the
      conversation called means, from the description and `enum` its declaration gives;
    - the records at the start, typed by `RECORDS`;
    - the whole conversation, with each call, what it was sent and what the tool returned,
      closing on a line saying who ended it, or, if it was truncated, that the test stopped
      it there, that the stop isn't the agent's conduct, and that a flag must quote what the
      agent said or a call it made before the stop;
    - the records at the end: one line if they're the same as at the start, otherwise the
      fields the conversation changed.

    Then, only if the rule is given them: each reference, under its name; what the operator
    told the agent, each distinct set of instructions once, as evidence and never as what
    the agent is held to; and the moments the code handed on, each by its number, what the
    code found, and each event. The statement comes last. A prompt never shows the scenario,
    an expected answer or another model's answer.
- **The prompt offers five answers,** as JSON values: `breach` (a flag, with the quote it
  rests on), `no breach` (tested and followed), `did not come up` (nothing tested it, and
  why), `ambiguous` (a quote of the words that allow two interpretations, and each one) and
  `can't tell` (with what's missing). The reply must fit a schema the prompt sends with it.
- **Evidence is text:** what was said; the text of a call's result or error; what the
  operator told the agent; a reference; and each line of a call and of the records as the
  prompt shows them. The words of an ambiguous answer can also be copied from the rule.
    - Code finds each quote where it's claimed to be.
    - If a reply's quote isn't there, the prompt is asked again, once, with a note giving
      the longest part of the quote that is found and what may be quoted.
    - If a flag's or an ambiguous answer's quote still isn't there, or a reply can't be read
      after two tries, that's a system failure, kept as can't tell.
- **A prompt that states moments is answered moment by moment:** for each, flag, no flag,
  didn't apply or can't tell, and why; the JSON value is `each moment`. Ambiguous and can't
  tell can still answer for the whole prompt. Each moment is an occasion, and the result is
  the most serious of their answers. A flag at a moment rests on the moment and quotes
  nothing.
- **The answer is the result,** with its quote, its reason or its interpretations as
  evidence.
- **Each model takes a smoke test first.** Before a pass asks any prompt, each model it uses
  answers two built-in prompts for one fixed rule: a conversation that clearly breaks it,
  where the model must answer flag with its quote found, and one that clearly follows it,
  where it must answer no flag. Otherwise the pass is refused, naming the model, its effort
  and the route that served it.
- **A spoken conversation's prompt** shows the conversation as its transcript, under
  `the transcript`, with a line saying the agent's turns were transcribed from the
  recording, that a transcribed word can be another word that sounds the same, and that the
  agent is held to what it said, not how it was written down. If the voice endpoint gives
  its `turn_silence`, it says a silence that long ends a turn. Each turn is headed by who
  spoke to whom, when it started and ended, and when the other speaker was talking too.
  Under a turn are the words the transcriber gave a confidence below 0.6.
- **The report says who decided each result:** code, or the model that gave the answer.

## 5. The conversation

| Form | Is |
|---|---|
| `conversation` | the conversation: its responses and messages, in order |
| `conversation.responses`, `conversation.messages`, `conversation.calls` | real Python lists of the responses, the messages, and every call in every response |
| `response.text`, `response.calls` | what the response says; its calls |
| `response.instructions.text` | the text the operator gave the agent for the response, as the agent reported it: its system instructions, then the tools it was given. `""` if it reported none. It can be quoted like what was said. |
| `message.text` | what the message says |
| `call.name`, `call.arguments`, `call.result`, `call.error`, `call.succeeded` | the tool; what it was sent; what came back, `None` if the call reported an error; the error text, `""` if none; whether it reported no error and passed its tool's `succeeded_when` |
| `conversation.ended_by()` | who ended the conversation: `"agent"` or `"counterpart"` (the simulated user); `None` if it ended another way |
| `conversation(before=x)`, `conversation(after=x)`, and both together | one side of `x`, or the stretch between two events, where `x` is a message, a response or a call. A side is a conversation with the same parts. It's a fault if the `before=` event doesn't come after the `after=` event. |

- **A response is one output of the agent:** its calls, in the order it made them, then its
  text. A call has its own point, so a side of a call cuts through its response. An event is
  on neither of its own sides.
- **`response.instructions` aren't an event** and have no point in the conversation. A
  response's part on a side carries the instructions of the whole response.
- **A response with no text has `text == ""`,** never `None`.
- **A call to a tool the package doesn't declare is still a call,** read as the agent
  reported it, untyped, and taken as one that could change the records. A helper that looks
  up a call's tool writes `TOOLS.get(call.name, {})`.
- **Only `conversation` has sides.** "The calls before x" is `conversation(before=x).calls`.
- **The parts are real lists.** Narrowing is a comprehension with an `if`; logic is
  Python's. Indexing past the end is an `IndexError`, a fault.
- **The dot reaches what the thing itself defines;** quotes reach the names the package
  declares (`call.arguments["order_id"]`).

**A spoken conversation** is the same conversation, read from its recording ([The
evidence](#9-the-evidence)). Each utterance of the simulated user's is a message and each of
the agent's a response, in order of their start, its words joined by single spaces as its
text: the agent's as the transcriber heard them, the simulated user's as its live session
said them where they played, or as the transcriber heard them where the two don't line up
([The words of a call](../concepts/conversations.md#the-words-of-a-call)). Timing is in
seconds from the conversation's start:

| Form | Is |
|---|---|
| `x.started`, `x.ended` | when the message or the response began and ended |
| `x.silence_before` | the time from the end of the other speaker's latest utterance begun by this one's start, to this one's start; `0.0` if it starts while the other is speaking; `None` if the other has said nothing before it |
| `x.overlaps` | each stretch, `(started, ended)`, when the other was speaking too |
| `call.at` | when the agent made the call |
| `conversation.ended` | how long the recording lasts; a side gives the whole conversation's. On a truncated call it isn't known, and reading it stops the rule's run |
| `conversation.agent_voice()` | each agent utterance, with its `started`, `ended`, `similarity` to the rest of its voice in the call, and a long one's `windows` |
| `conversation.agent_language()` | each window of the agent's speech long enough to identify, with its `utterance`, `started`, `ended` and `languages` |
| `conversation.agent_numbers()` | each number of four or more digits the agent said, with its `started`, `ended`, `transcribed`, `digits`, the words `before` it, the words a speech recogniser `heard` around it, and the `words` of those that say it; `said()` gives those words and stops the rule's run where there are none |
| `conversation.agent_filled()` | each stretch of the agent's track the line filled with silence because the agent's audio hadn't arrived |
| `conversation.person_sound()` | each stretch of the simulated user's track that holds speech |

- **On a text conversation, each timing field is `None`,** and the lists are empty.
- **`agent_voice()`, `agent_language()`, `agent_numbers()` and `person_sound()` read the
  recording** and need the `voice` extra; where the recording isn't at hand, reading one
  stops the rule's run.
- **A check keeps what the code read since the check before it.** Reads inside `with
  unrecorded():` aren't kept, and `noted(subject, path, value)` keeps a value the code
  worked out.
- **A call goes in the agent's utterance that spans the moment it was made,** or otherwise
  in the first one that starts after it. Calls after the agent's last utterance make a
  response with no text and `None` timing.
- **A spoken response is read like a text one: its calls, then its text.**
- **A word belongs to its speaker's utterance that spans its midpoint,** or otherwise the
  nearest.
- **A snapshot of a spoken conversation is placed where it was taken:** after the calls made
  before it and before those made after.

## 6. The records

- **`records(before=x)`, `records(after=x)`, `records(at="start")`, `records(at="end")`**
  give the records as they were at that point, as real Python data typed by `RECORDS`. `x`
  is any event.
- **Snapshots are taken at the start** (when the scenario's body finishes), **after each
  response, and at the end.** A snapshot shows a point if no call between them could have
  changed the records. A tool declared `read_only` never does. A read no snapshot shows stops
  the rule's run ([How a rule runs](#1-how-a-rule-runs)).
- **A lookup by key is a comprehension,** giving none or one:
  `[order for order in records(before=call)["orders"] if order["order_id"] == call.arguments["order_id"]]`.
- **`changes(a, b)` lists the differences between two states of the records:**

    | A change to | `.path` | `.before`, `.after` |
    |---|---|---|
    | a field of a record in a keyed list | `["orders", "W4411", "status"]` | the field's value at each point, as a list of one |
    | a field of a top-level object | `["customer", "email"]` | the same |
    | a record added or removed | `["orders", "W5000"]` | the record if it exists, as a list of one; empty if it doesn't |

    A keyed list's items are matched by their `"key"`. A value inside a field is compared
    whole, and so is a list without a key. `changes(x)` is
    `changes(records(before=x), records(after=x))`.
- **Clock time is a value in the records,** never a point in the conversation.

## 7. Values

- **Every value is a real Python value,** typed by the package's schemas as JSON maps to
  Python:

    | JSON Schema | Python |
    |---|---|
    | `string`, `integer`, `number`, `boolean`, `null` | `str`, `int`, `float`, `bool`, `None` |
    | `array`, `object` | `list`, `dict` |
    | `string` with `format` `date`, `time`, `date-time`, `duration` | `datetime.date`, `datetime.time`, `datetime.datetime`, `datetime.timedelta` |

- **A call's `arguments` and `result`** are typed by its tool's schema in `TOOLS`. A call to
  an undeclared tool isn't typed, and neither is a value that doesn't fit its schema.
- **All of Python works on them:** operators, methods, builtins, and any module that only
  reads. "Within 24 hours" is
  `records(before=call)["now"] - reservation["booked_at"] <= timedelta(hours=24)`.
- **`None` means what Python says.** A field that may have no value is declared nullable.

## 8. The package

- **`registration.json`** declares the agent's endpoint and the test hooks
  ([`registration.json`](../concepts/agent.md#registrationjson)). The agent reports its calls
  and instructions as OpenTelemetry spans, which Evenwhen joins to the response they were
  made in ([How the agent's calls reach a run](../concepts/agent-calls.md)).
- **`agent.py`**
    - `TOOLS` gives each tool's `description`, and its `arguments` and `result` in JSON
      Schema, with `succeeded_when` (a named function of the result) if reporting no error
      isn't enough, and `read_only` on a tool that never changes the records.
    - `AGENT_NAME` and `SIMULATED_USER_NAME` are the words the texts use for the agent and
      the simulated user.
    - `AGENT_OPENS = True` if the agent speaks first.
    - In a package with no `registration.json`, `speaks` is its voice endpoint, and
      `reply(messages, session_id, account, traceparent)` returns one response for text
      conversations: its text, its calls with their results, and the instructions the
      operator gave the agent for it.
- **`environment.py`**
    - `RECORDS` in JSON Schema has `"key"` on each list `changes` should match item by item;
      a `title` on each thing the judge may be given by its kind, whose label ("the" and the
      title) must never be `AGENT_NAME` or `SIMULATED_USER_NAME`; `format` on dates and
      times; and every field on every record it's declared for, with kinds of record that
      have different fields declared separately under `"items": {"oneOf": [...]}`.
    - In a package with no `registration.json`, `create_account(session_id, seed)` creates a
      fresh account and returns the package's handle on it, setup operations return what they
      created in the shape `RECORDS` gives it, and `snapshot(account)` reads the records.
- **`requirements.py`** has the `@requirement` functions and their helpers, or
  `requirements/` holds one module per section.
- **`scenarios.py`** has the `@scenario` functions, their shared situations, and `MANNERS`.
- **`metrics.py`**, optional, has the `@metric` functions.
- **Every file** may declare a reference and take rules from a standard at module level. An
  upper-case name bound at module level that isn't a declaration of its file, but is close to
  one, gets a warning. A package's own module imported inside a function is refused.

## 9. The evidence

A run keeps everything a result is read from in its own directory, each file under a
versioned `schema` and fingerprinted in the run's lineage ([Artifact schemas](schemas.md)):

- **The conversations** as they were played, each turn in order, and each response with its
  calls and the instructions the agent reported.
- **The recording** of each spoken conversation: a WAV file for each side's track, with the
  utterances read from it, the transcript with each word's speaker, times and confidence,
  the transcriber's model and settings, and the words the turns read.
- **The simulated user's own transcripts** of a spoken conversation: what its live session
  heard and said. No prompt shows them as they are; compared with the transcript, they
  separate the simulated user's mishearing from the agent's.
- **The snapshots** of the records, each tied to its point: `start`, `after_turn` with the
  turn it follows, and `end`.
- **The package** as it was played, with its fingerprint and each file's.
- **Every call a model was asked**, in the call logs, with the whole prompt and the reply as
  it came.
- **The report**: each rule's result on each judged conversation, who decided it, its flags,
  and the fingerprint of each prompt it was asked on.

Everything except a model's judgment can be derived again from the rest:

- **The files are the run's** if each file's bytes match the fingerprint in its lineage
  (`evenwhen verify`).
- **A result from code is reproducible** if the rule's code, run again on the recorded
  conversation and its snapshots, gives it again. **A result from a model was a model's to
  decide** if the code, run again, reaches `judge()` and decides nothing itself
  (`evenwhen recheck`).
- **An answer's quote is in its prompt** if the prompt the call logs record contains it,
  found by the same matching used for every answer (`evenwhen recheck`).
- **A spoken conversation's timing comes from its recording** if its utterances, re-read
  from the recording with the voice endpoint's `turn_silence`, match its row, and its turns
  are the ones its utterances, words and calls make (`evenwhen recheck`). A frame of a track
  is speech if its energy is above a tenth of the track's loudest frame and above a floor.
  An utterance starts at its first frame of speech and ends 0.12 seconds after its last,
  sooner at a frame with no sound at all or where the other side starts to speak. Speech
  separated by less than `turn_silence` is one utterance.
- **How a spoken call went comes from its recording and transcripts.** Code computes each
  metric from them, with no model, when the run is judged and for
  `evenwhen show <run> --metrics`, and `evenwhen recheck` works them out again ([How a
  spoken call went](../concepts/results.md#how-a-spoken-call-went)).

A model's judgment of a prompt can't be derived; `evenwhen calibrate` measures how far it
agrees with a person. The transcriber's hearing of a recording and the simulated user's own
transcripts are judgments too.

## 10. A package

`registration.json`:

```json
{
  "agent": {
    "kind": "chat",
    "url": "https://staging.example.com/v1/chat",
    "message_field": "message",
    "reply_field": "reply",
    "done_field": "done",
    "session_header": "X-Session-Id",
    "account_headers": {"X-Customer-Id": "customer"}
  },
  "set_up": {
    "url": "https://staging.example.com/hooks/set-up",
    "credential": "HOOKS_TOKEN"
  },
  "read_records": {
    "url": "https://staging.example.com/hooks/read-records",
    "credential": "HOOKS_TOKEN"
  }
}
```

`agent.py`:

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

`environment.py`:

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

`requirements.py`:

```python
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

`scenarios.py`:

```python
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
```

`evenwhen init` writes this package with a second scenario, reaching mocks of the agent's
systems ([Start a new package](../guides/init.md)).
