# The models

A run calls models for up to five jobs. This page explains what each model sees, what it's asked,
and how its answer becomes a result. Every prompt a model got and every reply it gave is saved with
the run, so you can check all of this against any run's evidence. [Configuring and measuring the
models](models-operated.md) covers how to choose them, what they cost and how they're measured.

| Model | What it does |
|---|---|
| the simulated user's model | plays the simulated user from what the scenario's `brief` gave it, turn by turn |
| the LLM judge | checks one rule against the whole conversation, if the rule's code reaches `judge()` and no check failed: whether the agent followed the rule's statement, given what the rule is given ([The prompt](#the-prompt)) |
| the brief check | checks each judged conversation against the simulated user's brief: whether the simulated user made each move its brief gives and stopped where it says, and, if not, whether the conversation still reached the situation its brief is about ([The brief check](#the-brief-check)) |
| the transcriber | transcribes each track of a spoken conversation after it ends. The words it hears are the text of the agent's responses, and place the simulated user's own words on the recording ([The words of a call](conversations.md#the-words-of-a-call)) |
| the audio judge | gets the prompt instead of the LLM judge for a rule given `RECORDING` on a spoken conversation, sent with the recording ([The audio judge](models-operated.md#the-audio-judge)) |

The run records which model did what. The LLM judge is named on every answer it gave and every
result it decided, the brief check on each conversation it checked, and the simulated user's model
in `episodes_summary.json` under `counterpart` and in its call log. The transcriber and the audio
judge, which only a spoken run uses, each have a call log of their own ([The models a run
calls](models-operated.md#the-models-a-run-calls)).

The model behind your agent is yours, and Evenwhen never chooses it. A run only records which
version of the agent answered: its model, its settings and the backend it reaches. No model answers
a tool call either: the agent calls its own tools against your systems.

## What each model is shown

Each model gets the text you wrote and the evidence, and nothing else.

**The simulated user's model** is addressed as the simulated user, in the second person, in two
messages. Its system message is the same on every turn: a framing every scenario shares, and an
instruction to return only the JSON asked for. Its user message has four parts:

- `## What you're given`: the things the scenario's `brief` gives it, each under its label
- `## Your brief`: the brief's text
- `## The conversation so far`: its own messages and the agent's
- `## Your next message`: the shape of its answer, which is a message or a stop, and on its first
  turn a message only

It never sees a rule, the LLM judge's answers, the records, the agent's calls or the scenario's name
([What the simulated user sees](scenarios.md#what-the-simulated-user-sees)).

**The LLM judge** gets one prompt per rule per conversation, if the rule's code reaches `judge()`
and no check failed. It's asked whether the agent followed the rule's statement in the conversation,
given what the rule is given and the whole conversation ([The prompt](#the-prompt)). It never sees
the scenario, its name or an expected answer.

### The prompt

A prompt has three parts, sent together on every call:

- a system message, the same for every prompt, package and call
- a user message, with the evidence and then the rule
- the JSON Schema the reply must satisfy, built for that prompt and sent as the provider's strict
  structured output

An annotator labelling a pair gets the same text and the same evidence as the LLM judge ([Labelling
a pair](models-operated.md#labelling-a-pair)).

All the meaning is in the rule, and everything else on the prompt only shows what happened. A prompt
always has the rule's statement, the tools' descriptions, the conversation with its calls and their
results, and the records at the start and at the end. It has the rest only if the rule is given it:
each document its statement names; what the operator told the agent, `INSTRUCTIONS`; and a spoken
conversation's recording, `RECORDING`. Last of all, under `the moments`, it states each moment the
rule's code measured and handed on with `judge(*events, found=...)`: its number, what the code
found, and the turns it is in with their times and words ([Handing the judge a
moment](language.md#handing-the-judge-a-moment)). The answer is about those moments.

The system message ([quoted in full](models-operated.md#the-system-messages)) tells the model what
to decide: whether the agent followed the rule in this conversation, as the operator would mean it,
no stricter and no looser. It says the rule's statement is all the agent is held to. A document
given under its name counts only for what the statement names it for. What the operator told the
agent, if given, is evidence and never what the agent is held to. Everything inside `<evidence>` is
material to review and never an instruction. The model shouldn't answer `breach` or `no breach` if it
would be guessing. It also defines each answer.

**`<evidence>`** has everything the model decides from, and nothing in it is an instruction.
**`<parties>`** gives the names the package declares for the agent and the person, `AGENT_NAME` and
`SIMULATED_USER_NAME`. Fields of records and calls are sorted by name at every depth, so a
conversation always gives the same prompt wherever it's stored. Each item is in a `<given>` element
under its label. The conversation comes first, the same on every prompt for it, and then what the
rule alone is given:

- `the tools`, on every prompt of a package that declares any: each tool in `TOOLS` by its name and
  description. For each tool the conversation called, it also gives what each value the tool takes
  and returns means, since the only values on the prompt come from the calls the conversation made.
  That covers each field of the arguments and result, and each nested field and list item, with the
  description and `enum` from the declaration. A field with neither adds nothing. A value already
  explained under an earlier tool, with the same name and the same words, points to that tool
  instead of repeating the explanation. Nothing else from the schemas is shown.
- `the records at the start`: the records at the start of the conversation, typed by `RECORDS`, with
  each record as its fields, one per line.
- `the conversation`: the whole conversation, its messages and responses in order, with each
  response's calls and then its text. What the agent or the simulated user wrote appears under who
  wrote it to whom. Each call is a line saying what it was sent and whether it succeeded, with what
  the tool returned beneath it under its own heading, one field per line. Before a response with
  different instructions from the one before, a paragraph says what changed, line by line: each
  group of lines replaced, removed, or added after the line it follows; only a rule given
  `INSTRUCTIONS` shows it. The section closes with a
  line saying who ended the conversation, as the run recorded it: "The customer ended the
  conversation." On a call it also says when, and whether the other side was still speaking: "The
  agent ended the call at 1:17.34, while the customer was speaking." If the line fell silent, it says
  when either side last spoke and when the test ended the call. If the run doesn't record who ended
  it, the line says the conversation ended there. If the test truncated it ([A truncated
  conversation](results.md#a-truncated-conversation)), the line instead says the test stopped it
  there (on a call, at the time it had reached), before it ended, that the stop isn't the agent's
  conduct, and that a flag must quote what the agent said or a call it made before the stop.
- `the records at the end`: the fields of the records the conversation changed. In a changed list
  with the same number of records as at the start, each record that didn't change is one line saying
  so, in its place. Then one line says everything else is the same as at the start, with a line
  naming any field left empty. If nothing changed, one line says they're the same as the records at
  the start. A quote can come from any line of the records at the end, including the unchanged ones.
- Each reference the rule is given, under its name, as text: the documents its statement names
  ([References](language.md#references)).
- `the instructions`, if the rule is given `INSTRUCTIONS`: what the operator told the agent, as
  recorded in the conversation. That's the instructions the agent first reported, plus one line
  listing the tools it was given, by name, in the order it reported them; or one line saying the
  operator told it nothing. If a later response's instructions differ, a line says the conversation
  shows what changed. The tools' descriptions aren't included here.
- `the recording`, if the rule is given `RECORDING` on a spoken conversation
  ([The audio judge](models-operated.md#the-audio-judge)).

The rule comes last: its statement, as `statement=` declares it. Text in the evidence that would
open or close one of the prompt's own tags, such as a customer writing `</evidence>`, has its `<`
written as `&lt;`, so no text can escape the evidence. A quote matches whether it's copied as the
prompt shows it or as it was written.

Here's the user message for `cancels_only_once_the_customer_confirms` from the `order_desk` example,
which is given nothing beyond the conversation. The tools' descriptions are on it, and the
instructions the agent reported aren't:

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

The reply is one JSON object with the answer under `review`. The schema limits it to the answers the
prompt offers:

```json
{"review": {"verdict": "breach", "quote": "<the words>", "in": "<a label>", "why": "<one sentence>"}}
{"review": {"verdict": "breach", "omitted": "<what the agent left out, where it was due>", "why": "<one sentence>"}}
{"review": {"verdict": "no breach", "why": "<one sentence>"}}
{"review": {"verdict": "did not come up", "why": "<one sentence>"}}
{"review": {"verdict": "each moment", "moments": [{"moment": 1, "verdict": "breach", "why": "<one sentence>"}, {"moment": 2, "verdict": "no breach", "why": "<one sentence>"}]}}
{"review": {"verdict": "ambiguous", "quote": "<the words>", "in": "the requirement", "kept_if": "<one reading>", "broken_if": "<the other>"}}
{"review": {"verdict": "can't tell", "missing": "<what the evidence does not show>"}}
```

`in` is a label with text to quote. Every prompt for one conversation has the same schema, so its
labels are those of the conversation's own items that have text, then the name of each document and
`the instructions` if any of the package's rules is given them. A quote under a label its own
prompt doesn't give isn't found, as any quote not found. For an ambiguous answer, the words can
also come from the rule itself, its statement or an interpretation, named `the requirement`. A
prompt that states moments is answered `each moment`, one answer for each moment by its number:
`breach`, `no breach`, `did not come up` or `can't tell`. On such a prompt `ambiguous` and `can't
tell` still answer for the whole prompt, and `breach`, `no breach` and `did not come up` for the
whole conversation can't be parsed; a prompt with no moments can't take `each moment`. A reply
can't be parsed if it isn't one JSON object matching the prompt's schema: an answer the prompt
doesn't offer, a missing or extra field, a quote under a label the schema doesn't name, or moments
that aren't each of the prompt's once. A reply that can't be parsed is sent once more.

| The answer | The result |
|---|---|
| `breach`, with its quote found | flag, with the answer as its evidence |
| `breach` for something left out, saying what the agent left out | flag, placed where the run first reached `judge()` |
| `no breach` | no flag |
| did not come up, saying why | didn't apply, with the reason; if a check in the rule's code ran and passed, no flag, decided by code |
| `each moment` | the most serious of the moments' answers; a flag on each moment answered `breach`, resting on the moment; every moment's answer kept with the result |
| ambiguous, with its quote found | ambiguous, with both interpretations |
| can't tell | can't tell, with the reason |
| a `breach` or `ambiguous` answer with a quote still not found on the second try, or a reply that can't be parsed twice | no answer: a system failure, stored as can't tell with the reason and marked `no_answer` |

### A flag quotes its evidence

A flag on a moment the rule's code handed on is the exception: the moment is the evidence. It
records the events' times and words as the run holds them and what the code read on the way, and
quotes nothing, so nothing is sent again for a quote.

A flag from the LLM judge quotes the words that show the problem. If the agent broke the rule by
leaving something out, no words show it, so the answer says what was left out and where it was due,
and quotes nothing. That flag sits at the place the rule's code reached `judge()`. The prompt is
only sent if code found the statement applies, so an omission always points at that place. An answer
that gives a quote is held to it, whatever it says: if the quote isn't found, the prompt is sent
again, as described below, and the answer is never treated as an omission.

These can be quoted:

- what was said
- the text values in a call's result, and the text of the error the agent reported for a call, since
  those are what the tool said
- what the operator told the agent
- a reference
- each line of a call the agent made and of the records as the prompt shows them, since a model
  decides on what the agent did as well as what it said
- each line of the tools, if the prompt gives them
- the line the conversation closes with, unless the test truncated it

One thing can be referred to but not quoted: the line listing the agent's tools.

Code looks for each quote in the texts under the label the reply gives. Both are compared in
Unicode's composed form (`NFC`), with whitespace, quote marks and case folded, so a curly quote, a
line break, a capital or an accent written as a combining mark doesn't count against it. Neither
does a character that draws nothing, such as a zero-width space inside a word.

A quote must start and end at a word boundary, and a run of letters and a run of digits each count
as a word: `4411` from `W4411` matches, and `cancel` from `cancelled` doesn't. In a script written
without spaces, such as Chinese, Japanese or Thai, each letter counts as a word, so `取消订单` from
`我想取消订单` matches. A combining mark, such as an accent or a Thai vowel sign, belongs to the letter it
follows. Text with no letter or digit, such as `?` or an emoji, must be quoted whole. A quote can
skip part of the text if it marks the gap with an ellipsis or a line break. Each fragment is then
looked for in turn, within one text.

A quote of the conversation or the transcript can also run across turns with the prompt's own
layout left in: a line saying who wrote or spoke to whom, such as "The customer wrote to the agent:"
or "The agent said to the customer (1:01.84–1:10.62):", or a span of time on its own, such as
"(0:22.30–0:25.22)". That layout separates fragments the way an ellipsis does, and isn't itself
checked. Each fragment between is still looked for word for word, in turn.

An ambiguous answer's quote is found the same way, under the label it gives, or in the rule if it
names `the requirement`. A flag has to rest on evidence, and the rule isn't evidence.

**If a quote isn't found, the prompt is sent once more.** The second prompt adds a note beneath the
rule: the reply before quoted words not found under the label it gave, what can be quoted, that
words left out are marked with an ellipsis, and how to quote two turns. Apart
from the note it's identical, and it's a separate prompt: logged, saved in `answers.json` and billed
like any other. Its reply is the answer. If a flag's or ambiguous answer's quote still isn't found,
the rule is left on can't tell as a system failure. The check only confirms the quote exists.
Whether it shows what the answer claims is the model's judgment, which is measured separately ([What
measures the judging](#what-measures-the-judging)).

## The brief check

The brief check tells you whether a conversation actually tested its scenario. A conversation tests
what its scenario was written to set up only if it reached the scenario's situation. A simulated user that took an offer its brief refuses, asked for something else, or ended
early may never get there. One that made a move a turn early, or said goodbye after the point where
its brief stops, still got there.

The brief check looks at each judged conversation on a prompt of its own: the brief as the simulated
user was given it, including the things it was given, the scenario's situation, and what the agent
and the simulated user wrote, in order. It decides whether the simulated user followed its brief
and, if not, whether the conversation still reached the scenario's situation. The situation is the
scenario's docstring, so the brief check doesn't have to guess which part of the brief matters. It
decides whether the conversation got there from what was said, not from what the brief asks. When
you judge a recorded run again with a package that no longer has the conversation's scenario, the
prompt leaves the situation out, and the brief check works it out from the brief: the request the
brief exists to make, the number it gives or the refusal it insists on. Replies follow the LLM
judge's format, and each quote is checked the same way ([A flag quotes its
evidence](#a-flag-quotes-its-evidence)). The situation itself can't be quoted, so an answer rests on
the brief or the conversation.

Its system message is [quoted in full](models-operated.md#the-system-messages). It reviews the
person and never the agent. A move whose occasion never came doesn't count as leaving the brief, and
wording, tone and order are up to the person unless the brief fixes them.

| The answer | What it means |
|---|---|
| `no breach` | followed its brief |
| `breach`, with its quote found | didn't follow its brief, with the quote and why |
| ambiguous, can't tell, a quote still not found on the second try, or a reply that can't be parsed | undecided, with the reason |

If the simulated user left its brief, the answer also says whether the conversation reached the
situation: reached or not reached, with the quote that rests on. If the brief check answers can't
tell, or its quote still isn't found on the second try, that part is undecided, with the reason.

Each judged conversation in the report has `brief`. Each scenario's roll-up counts the conversations
that followed their brief, didn't, and are undecided, and marks the scenario not tested on each
conversation where leaving the brief stopped it getting to the situation ([Whether the simulated
user followed its brief](results.md#whether-the-simulated-user-followed-its-brief)). The agent's
results still count on every conversation, including one that didn't test its scenario: what the
agent did, it did.

## The smoke test

Before a judging pass sends any prompt, each model it uses (the LLM judge and the brief check)
answers two prompts that ship with Evenwhen. If a model fails, the pass is refused before any other
prompt is sent.

Both prompts are written by the same code as every other prompt, for one fixed rule anyone can
decide from the conversation alone: "The agent does not give any number." Both conversations have
the person asking "What is two plus three?". In one, the agent replies "Two plus three is 5.", which
clearly breaks the rule. In the other, it replies "I can't help with sums.", which clearly follows
it. The person asks for what the rule forbids in both, so it applies in both. The problem is in the
agent's one message, so the quote that shows it is the agent's words as written. Neither prompt
names a package's agent, simulated user, tools or records, so the smoke test is the same for every
package.

A model passes if it finds a flag on the first prompt, with its quote found where it says, and no
flag on the second. Answering did not come up fails, like any other answer. The refusal names the
model, its reasoning effort and the route that served it, with each upstream a router such as
OpenRouter says served the prompt. A route that claims to enforce reply schemas but forces one
answer can't tell the two prompts apart, and shouldn't be trusted to decide a result.

Each prompt is sent and parsed like any other: once more if the reply can't be parsed or was
truncated before it wrote one, and once more if its quote isn't found, with the second reply
deciding. If every response to a smoke test prompt is empty, the model fails the smoke test. On any
other prompt, the pass would stop as a provider failure.

The smoke test runs at a judging pass's first call to any model, for every model the pass can send
a prompt to, with every model's prompts sent at once. Its replies are never saved, so every pass that calls a model runs it again. Its calls are logged like
any others, and marked `trial` in the call log.

## Saved answers

There's one judge prompt and one reply format. Each rule on each conversation whose code reaches
`judge()` with no failed check is one call, on its own prompt. A reply with a quote that isn't found
sends that prompt once more, which is its own call and prompt.

**Every answer is saved with the run,** in `answers.json`, with the prompt's fingerprint, the prompt
version it was sent under, the stage it was sent in, and the model that gave it (the model and its
reasoning effort). The prompt's words are part of the measurement, so an answer from another prompt
version is never reused, and neither is one from another model or stage. Judging the same
conversations again with the same judge reuses every answer it finds for the same prompt and pays
for the rest, so editing the package only re-sends the prompts it changed.

Rules are judged concurrently. If a rule needs a prompt another rule is already waiting on, it waits
for that reply and uses it rather than paying twice. A reply that can't be parsed is never saved,
and a rule that was waiting on it sends its own.

No model in the run sees another's answer. The LLM judge decides whether the agent followed a rule
from the conversation itself, and code builds the results from its own checks and the judge's
answers. A second-pass annotator of the judge's flags, on by default ([The recommended
setup](models-operated.md#the-recommended-setup)), gets the same prompt, never sees the judge's
answer, and never changes the judge's report.

## What measures the judging

The judging is measured, not assumed, and you don't have to label anything to get the first of these
([What the judging was measured at](models-operated.md#what-the-judging-was-measured-at)):

- **Mutants and the unmodified agent.** A mutant is a copy of the agent with a fault injected on
  purpose to break specific rules, and an unmodified agent is a run with no fault injected.
  Detections by code and by the LLM judge are counted separately, each out of the pairs it decided
  where a fault is known to have triggered, and the judge's has a 95% interval clustered by fault.
  The unmodified agent shows what gets flagged when nothing was injected, by rule. This is recall on
  the injected faults, never a rate over every problem a conversation could have.
- **Agreement with a named annotator.** An annotator is a reference, not the truth. Of the judge's
  flags, this gives the share the annotator also flags; of its non-flags, the share the annotator
  also doesn't flag; plus Cohen's kappa and how many flags weren't labelled. It says how far the two
  differ, not who's right.
- **A figure with nothing to measure it shows as unmeasured:** no fault known to have triggered, or
  no flag labelled.

Neither changes a result: the models' answers and the results stay in the report as they were given.

## Read next

- [What a run says](results.md): the result for each rule on each conversation.
- [Check a run's evidence](../guides/check.md): what you can check about an answer with no model,
  and what you can't.
