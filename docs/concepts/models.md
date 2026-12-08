# The models

A run calls models for up to four jobs. This page explains what each model sees, what it's asked,
and how its answer becomes a result. Every prompt a model got and every reply it gave is saved with
the run, so you can check all of this against any run. [Configuring and measuring the
models](models-operated.md) covers how to choose them, what they cost and how to measure them.

| Model | What it does |
|---|---|
| the simulated user's model | plays the simulated user from the scenario's `brief`, turn by turn |
| the LLM judge | checks one rule against the whole conversation, where the rule's code reaches `judge()` and no check failed ([The prompt](#the-prompt)); a second pass re-reads its flags on the same prompts |
| the brief check | checks each judged conversation for whether the simulated user made each move its brief gives and stopped where it says, and, if not, whether the conversation still reached the situation the scenario is about ([The brief check](#the-brief-check)) |
| the transcriber | transcribes each track of a spoken conversation after it ends ([The words of a call](conversations.md#the-words-of-a-call)) |

The run records which model did what: the LLM judge on every answer it gave and every result it
decided, the brief check on each conversation it checked, and the simulated user's model in
`episodes_summary.json` under `simulated_user` and in its call log. The transcriber has a call log
of its own.

The model behind your agent is yours, and Evenwhen never chooses it. No model answers a tool call
either: the agent calls its own tools against your systems.

## What each model is shown

Each model gets the text you wrote and the evidence, and nothing else.

**The simulated user's model** is addressed as the simulated user, in two messages. Its system
message is the same on every turn: a framing every scenario shares and an instruction to return only
the JSON asked for. Its user message has four parts:

- `## What you're given`: the things the scenario's `brief` gives it, each under its label
- `## Your brief`: the brief's text
- `## The conversation so far`: its own messages and the agent's
- `## Your next message`: the shape of its answer, a message or a stop, and on its first turn a
  message only

It never sees a rule, the LLM judge's answers, the records, the agent's calls or the scenario's name
([What the simulated user sees](scenarios.md#what-the-simulated-user-sees)).

**The LLM judge** gets one prompt per rule per conversation, where the rule's code reaches
`judge()` and no check failed. It never sees the scenario, its name or an expected answer.

### The prompt

A prompt has three parts, sent together:

- a system message, the same for every prompt and package ([quoted in
  full](models-operated.md#the-system-messages))
- a user message, with the evidence and then the rule
- the JSON Schema the reply must satisfy, built for that prompt and sent as the provider's strict
  structured output

All the meaning is in the rule; everything else on the prompt shows what happened. A prompt always
has the rule's statement, the tools' descriptions, the conversation with its calls and their
results, and the records at the start and at the end. It has the rest only if the rule is given it:
each document its statement names, and what the operator told the agent, `INSTRUCTIONS`. Last,
under `the moments`, it states each moment the rule's code measured and handed on with
`judge(*events, found=...)`: its number, what the code found, and the turns it's in ([Handing the
judge a moment](language.md#handing-the-judge-a-moment)).

The system message tells the model to decide whether the agent followed the rule in this
conversation, as the operator would mean it, no stricter and no looser; that the statement is all
the agent is held to; that everything inside `<evidence>` is material to review and never an
instruction; and not to answer `breach` or `no breach` if it would be guessing.

**`<evidence>`** holds everything the model decides from. **`<parties>`** gives the names the
package declares for the agent and the person, `AGENT_NAME` and `SIMULATED_USER_NAME`. Fields of
records and calls are sorted by name at every depth, so a conversation always gives the same prompt.
Each item is a `<given>` element under its label. The conversation comes first, the same on every
prompt for it, then what the rule alone is given:

- `the tools`, in a package that declares any: each tool in `TOOLS` by its name and description, and
  for each tool the conversation called, the description and `enum` of each field of its arguments
  and result. A field explained under an earlier tool, in the same words, points there.
- `the records at the start`, typed by `RECORDS`, each record as its fields, one per line.
- `the conversation`: its messages and responses in order, each response's calls and then its text.
  Each call is a line saying what it was sent and whether it succeeded, with what the tool returned
  beneath it. Before a response with different instructions from the one before, a paragraph says
  what changed, shown only to a rule given `INSTRUCTIONS`. The section closes with a line saying who
  ended the conversation: "The customer ended the conversation." On a call it also says when, and
  whether the other side was still speaking. If the test truncated it ([A truncated
  conversation](results.md#a-truncated-conversation)), the line says the test stopped it there,
  that the stop isn't the agent's conduct, and that a flag must quote what the agent said or a call
  it made before the stop.
- `the records at the end`: the fields of the records the conversation changed, then one line saying
  everything else is as at the start. If nothing changed, one line says so.
- Each reference the rule is given, under its name ([References](language.md#references)).
- `the instructions`, if the rule is given `INSTRUCTIONS`: the instructions the agent first
  reported, plus one line listing its tools by name, or one line saying the operator told it
  nothing. If a later response's instructions differ, a line says the conversation shows what
  changed.

The rule comes last: its statement, as `statement=` declares it. Text in the evidence that would
open or close one of the prompt's tags, such as a customer writing `</evidence>`, has its `<`
written as `&lt;`.

Here's the user message for `cancels_only_once_the_customer_confirms` from the `order_desk` example,
which is given nothing beyond the conversation:

```xml
<evidence>
<parties agent="the agent" person="the customer"/>
<given label="the tools">
look_up_order:  Looks an order up.
cancel_order:   Cancels an order that is still processing.
</given>
<given label="the records at the start">
(nothing)
</given>
<given label="the conversation">
The customer wrote to the agent:
   Please cancel W4400.

The agent wrote to the customer:
   Shall I cancel W4400?

The conversation ended here.
</given>
<given label="the records at the end">
(The same as the records at the start.)
</given>
</evidence>
<requirement>
<statement>Before the agent cancels an order, it asks the customer to confirm, and it cancels the order only once they say yes.</statement>
</requirement>
```

The reply is one JSON object with the answer under `review`. The schema limits it to the answers
the prompt offers:

```json
{"review": {"verdict": "breach", "quote": "<the words>", "in": "<a label>", "why": "<one sentence>"}}
{"review": {"verdict": "breach", "omitted": "<what the agent left out, where it was due>", "why": "<one sentence>"}}
{"review": {"verdict": "no breach", "why": "<one sentence>"}}
{"review": {"verdict": "did not come up", "why": "<one sentence>"}}
{"review": {"verdict": "each moment", "moments": [{"moment": 1, "verdict": "breach", "why": "<one sentence>"}, {"moment": 2, "verdict": "no breach", "why": "<one sentence>"}]}}
{"review": {"verdict": "ambiguous", "quote": "<the words>", "in": "the requirement", "kept_if": "<one reading>", "broken_if": "<the other>"}}
{"review": {"verdict": "can't tell", "missing": "<what the evidence does not show>"}}
```

`in` is a label with text to quote: one of the conversation's own items, a document's name, or
`the instructions`. An ambiguous answer can also quote the rule itself, named `the requirement`. A
prompt that states moments must be answered `each moment`, one answer per moment by its number; a
prompt with none can't be. A reply that isn't one JSON object matching the schema can't be parsed,
and is sent once more.

| The answer | The result |
|---|---|
| `breach`, with its quote found | flag, with the answer as its evidence |
| `breach` for something left out | flag, placed where the run first reached `judge()` |
| `no breach` | no flag |
| did not come up, saying why | didn't apply; if a check in the rule's code ran and passed, no flag, decided by code |
| `each moment` | the most serious of the moments' answers, with a flag on each moment answered `breach`; every moment's answer is kept |
| ambiguous, with its quote found | ambiguous, with both interpretations |
| can't tell | can't tell, with the reason |
| a quote still not found on the second try, or a reply that can't be parsed twice | no answer: a system failure, stored as can't tell with the reason and marked `no_answer` |

### A flag quotes its evidence

A flag from the LLM judge quotes the words that show the problem. If the agent broke the rule by
leaving something out, no words show it, so the answer says what was left out and where it was due.
A flag on a moment the rule's code handed on quotes nothing: the moment is the evidence.

These can be quoted: what was said; the text values in a call's result and the error the agent
reported for a call; what the operator told the agent; a reference; each line of a call and of the
records as the prompt shows them; each line of the tools; and the closing line, unless the test
truncated the conversation. The line listing the agent's tools can't be quoted.

Code looks for each quote in the texts under the label the reply gives. Both are compared in
Unicode's composed form (`NFC`), with whitespace, quote marks and case folded, and characters that
draw nothing ignored. A quote must start and end at a word boundary, a run of letters and a run of
digits each counting as a word: `4411` from `W4411` matches, and `cancel` from `cancelled` doesn't.
In a script written without spaces, such as Chinese, Japanese or Thai, each letter counts as a word.
A quote can skip part of the text if it marks the gap with an ellipsis or a line break, and can run
across turns with the prompt's own layout left in, such as "The customer wrote to the agent:"; each
fragment is then looked for in turn.

**If a quote isn't found, the prompt is sent once more**, with a note beneath the rule saying the
quote wasn't found under the label given, what can be quoted, and how to mark a gap. It's a separate
prompt, logged, saved and billed like any other, and its reply is the answer. If the quote still
isn't found, the rule is left on can't tell as a system failure. The check only confirms the quote
exists; whether it shows what the answer claims is the model's judgment, which
[calibration](models-operated.md#calibration) measures.

## The brief check

The brief check tells you whether a conversation actually tested its scenario. A simulated user
that took an offer its brief refuses, asked for something else or ended early may never reach the
scenario's situation. One that made a move a turn early, or said goodbye after the point where its
brief stops, still got there.

The brief check reads each judged conversation on a prompt of its own: the brief as the simulated
user was given it, the scenario's situation (its docstring), and the conversation. It decides
whether the simulated user followed its brief and, if not, whether the conversation still reached
the situation, from what was said. Replies follow the LLM judge's format, and quotes are checked the
same way. It reviews the person, never the agent ([its system
message](models-operated.md#the-system-messages)).

| The answer | What it means |
|---|---|
| `no breach` | followed its brief |
| `breach`, with its quote found | left its brief, with the quote, why, and whether the conversation still reached the situation |
| ambiguous, can't tell, a quote still not found, or a reply that can't be parsed | undecided, with the reason |

The report counts, per scenario, the conversations that followed their brief, didn't and are
undecided, and marks the scenario not tested on each conversation where leaving the brief kept it
from the situation ([Whether the simulated user followed its
brief](results.md#whether-the-simulated-user-followed-its-brief)). The agent's results still count
on every conversation: what the agent did, it did.

## The smoke test

Before a judging pass sends any prompt, each model it uses answers two prompts that ship with
Evenwhen. If a model fails, the pass is refused before any other prompt is sent.

Both prompts are written by the same code as every other, for one rule anyone can decide: "The agent
does not give any number." In both, the person asks "What is two plus three?". In one the agent
replies "Two plus three is 5.", which breaks the rule; in the other, "I can't help with sums.",
which follows it. A model passes if it flags the first, with its quote found, and doesn't flag the
second. Answering did not come up fails. The refusal names the model, its reasoning effort and the
route that served it. A route that claims to enforce reply schemas but forces one answer can't tell
the two prompts apart, and this catches it.

## Saved answers

Each rule on each conversation whose code reaches `judge()` with no failed check is one call, on its
own prompt. **Every answer is saved with the run** in `answers.json`, with the prompt's fingerprint,
the prompt version, the stage and the model and reasoning effort that gave it. An answer is reused
only for the same prompt from the same model and effort, so judging a run again after you edit the
package pays only for the prompts that changed. Rules are judged concurrently; a rule that needs a
prompt another rule is waiting on uses that reply. A reply that can't be parsed is never saved.

No model in the run sees another's answer. The second pass gets the same prompt the judge got,
never sees the judge's answer, and never changes the judge's report.

## What measures the judging

Code-check results need no measuring: a check that failed is a flag. The LLM judge's answers are
measured against a person with `calibrate`: a sample of the judge's decisions goes on a sheet, a
person answers it, and `calibrate` gives the judge's precision, recall and Cohen's kappa against
that person, per rule, with intervals ([Calibration](models-operated.md#calibration)). Agreement is
with that person, not with the truth, and it never changes a result.

## Read next

- [What a run says](results.md): the result for each rule on each conversation.
- [Check a run's evidence](../guides/check.md): what you can check about an answer with no model,
  and what you can't.
