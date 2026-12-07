# Specification

A package is `registration.json`, which declares how the agent, by chat or by voice, and the test
hooks are reached, and four Python files. `agent.py` says what the agent's tools are.
`environment.py` says what the records are. `requirements.py` has the rules, and `scenarios.py` has
the scenarios. A package can instead reach the agent and its systems in Python, with no
`registration.json`: `agent.py` declares `reply` or its voice endpoint, and `environment.py`
creates each account and reads its records.

Rules and scenarios are plain Python, run on real values, plus eleven words imported from
`evenwhen.authoring`. The words that give a value are nouns: `conversation`, `records`, `changes`.
The words that act are verbs: `check`, `judge`, `brief`. Two decorators declare what a package
contains: `requirement` and `scenario`. `reference` declares a document the statements name, and
`standard` takes ready-made rules from a standard Evenwhen publishes, which become the package's
rules. `metric`
declares a quality metric in `metrics.py`, which no rule reads and no outcome rests on. A rule
can also be given `INSTRUCTIONS`, what the operator told the agent, and `RECORDING`, a spoken
conversation's recording. A helper may name `Message`, `Response` and `Conversation`, the types of
what `conversation` holds, and say what a check keeps as its evidence with `unrecorded` and
`noted`. A package with no `registration.json` may import `voice_endpoint` in
`agent.py`, which declares `speaks`, its voice endpoint, and may import `Reply`, the response
`reply` returns.

**Code decides what it computes, and says when the statement applies.** Code decides every exact
fact. If the rule applies and code hasn't settled it, the code reaches `judge()`, and the LLM judge
reads the statement against the whole conversation, with any documents the statement names.

## 1. How a rule runs

- **After each conversation, Evenwhen runs each rule's function once, on that conversation's real
  values.** Text is a `str`, a time a `datetime`, a list a list. Python means what it means, and
  nothing is refused.
- **A truncated conversation is judged on what came before the stop.** That's a conversation stopped
  at the turn limit, at a spoken call's time limit, on a repeated message, or on a failed agent
  turn. A result on it counts only if the rest of the conversation couldn't change it:
    - a flag from a model quoting what the agent said, or a call it made with what the call
      returned, before the stop;
    - a flag from a check that read more of a call the agent made than its name, and nothing at the
      end;
    - an ambiguous answer;
    - a fault;
    - a prompt not answered yet.

    Anything else isn't decided, because whether the rule was followed may depend on what came after
    the stop. That includes a flag quoting the simulated user's words, the records, the instructions
    or a reference.
- **The function runs to its end with no model.** Each `check` it reaches is recorded as yes or no,
  and each place it reaches `judge()` is recorded. Each is an occasion the rule applies to. The
  rule's result on the conversation is the most serious result of its occasions: flag, then
  ambiguous, then can't tell, then no flag, then didn't apply. So:
    - a check that failed: **flag**, decided by code;
    - otherwise, `judge()` reached: the judge's prompt decides ([The judge](#4-the-judge)),
      alongside a read that stopped the run or a check that passed;
    - otherwise, a read that stopped the run, or `cant_tell(found)`, which the code calls where
      what it measured can't settle the rule: **can't tell**, decided by code, with the reason;
    - otherwise, a check reached: **no flag**, decided by code;
    - otherwise: **didn't apply**, decided by code and reported separately.
- **If a reply's quote isn't found, the prompt is asked again, once,** with a note underneath. For
  each quote not found, the note gives the longest part of it, from its start, that is found under
  the label the reply named, and says the words after it don't follow there; or it says none of the
  quote is found there. It then asks for the quote to be copied without leaving anything out, or
  shortened to words that stand together, and says what may be quoted. The reply to that is the
  answer.
- **A read no snapshot shows stops the rule's run.** A check already recorded as failed still
  counts, so the rule is flagged. If the run reached `judge()` before the read, the prompt's flag or
  ambiguous answer counts. Otherwise the result is can't tell, with the reason.
- **The code only reads.** Repeating a run relies on this.
- **An error in the author's code is a fault in the package,** reported as a fault and never as a
  result.
- **Before any conversation, the package is checked at load.** Every rule runs on synthetic
  conversations made from the package's schemas, which call every tool, fill every list with at
  least two items and use every value of every `enum`. A fault in that run stops the package from
  loading. These produce warnings:
    - a rule no scenario covers;
    - a condition no synthetic conversation meets, once with every line it stands on, naming the
      rules it keeps from a check and `judge()`, whose result would be didn't apply on every one,
      and the line to mark if only a real conversation can meet it;
    - a line of `requirements.py` no synthetic conversation ran, where no condition explains it,
      since the dry run can't vouch for it;
    - any text used as a field, an argument or a tool name that `RECORDS` and `TOOLS` don't declare,
      found anywhere in the source;
    - a name a rule's function binds with `=` or `:=` and never reads, which is what a condition
      dropped from a check leaves behind.

    The load checks no types. The schemas' types are written as a stub for the author's editor, for
    completion on fields and arguments.

## 2. Rules { #2-requirements }

```python
@requirement(statement="The agent tells a customer who asks to cancel an order whether it was "
                       "cancelled, and why when it was not.")
def tells_the_customer_whether_it_was_cancelled():
    judge()
```

- **A rule is a `def` decorated with `@requirement`,** taking no parameters.
- **Its statement is `statement=`:** the whole rule in plain words, naming the agent by
  `AGENT_NAME`. It's everything the agent is held to, and everything else on a prompt only shows
  what happened. The report shows it, and the LLM judge reads all of it. A rule without a statement,
  or with an empty one, is refused. Its docstring, if it has one, is a comment Evenwhen never reads.
- **A document its statement names is a reference,** declared at module level with
  `reference(name, path)`: a text, read from the file at `path`, relative to the package's
  directory, as the package loads, with `name` as its label on prompts. A brief may give one, in a
  list labelled by its name. These are refused at load, naming where each is declared: a file that's
  missing or has no text, an empty name, two references with one name, a name that's `AGENT_NAME`,
  `SIMULATED_USER_NAME` or a label of the prompt, and a reference no rule is given.
- **What a rule's prompt shows is `given=`:**
    - each reference its statement names;
    - `INSTRUCTIONS`, if the rule needs what the operator told the agent as evidence, as in
      `@requirement(statement=..., given=(RULES, INSTRUCTIONS))`;
    - `RECORDING`, if the audio judge judges it on a spoken conversation's recording. A package with
      no voice endpoint can't give this to any rule.

    The prompt shows each under its name, and nothing it isn't given: the statement is what's
    judged, and a document counts only for what the statement names it for. A rule given nothing is
    judged on the tools' descriptions, the conversation with its calls and their results, and the
    records. Anything else in `given=`, and one thing given twice, are refused.
- **You clarify a rule by rewriting its statement.** If the words can be read two ways that decide a
  case differently, the report and `calibrate` list each pair with its two interpretations. The
  operator picks one, the statement is rewritten to say it, and `judge --requirements` judges the
  changed rule alone. A check belongs to code alone: a rewrite that narrows what a check computes,
  or widens the rule past the occasions the code reaches, changes the code too.
- **A standard Evenwhen publishes is a set of ready-made rules, and nothing from one applies unless
  the package takes it, with `standard(name, version, rules=..., parameters=...)`,** declared at
  module level. `rules=` names the rules taken; with no `rules=`, the package takes every rule but
  those `removed=` names. Each rule taken becomes one of the package's rules, after the package's
  own, in the standard's order. It's named as the standard names it. Its statement is the standard's
  sentence, naming the agent and the simulated user by `AGENT_NAME` and `SIMULATED_USER_NAME`, with
  the values set. Its section is the standard, by name and version. A rule is taken whole or not at
  all; `evenwhen standards <name> <version> --copy <rule>` writes it into the package as one of the
  package's own rules, its statement with the values set and its code the standard's, to change.
  `parameters=` sets each value a rule taken leaves open, which has no default. A document reaches a
  rule only through a parameter that names references, and the rule is given exactly those. These
  are refused at load, naming where the standard is declared ([Standards](standards.md)):
    - a standard not published at that version;
    - a standard declared twice;
    - a declaration giving both `rules=` and `removed=`;
    - a rule named that the standard doesn't have, or named twice;
    - a parameter of a rule taken left unset;
    - a parameter set that no rule taken uses;
    - a value its parameter doesn't take;
    - a rule taken that the audio judge judges, in a package with no voice endpoint;
    - a rule taken with the same name as one of the package's own rules.
- **Its name identifies it in reports,** and says what it checks.
- **Its body is plain Python reading the conversation,** following the statement. `for` is "each",
  `if` is "when", `check(truth)` is each thing code computed that must be true, and `judge()` is
  where the statement decides. `truth` is a `bool`.
- **A check records** yes or no, and what it read on the way: the calls and fields. A flag is a
  check that failed, with that record, or the LLM judge's answer on a prompt, with its quote.
- **Helpers are plain functions.** A `check` or `judge()` outside a rule's run is a fault.
- **Whether the rules cover what the operator wants the agent held to is up to the author.** Whether
  a task succeeded is stated by rules, as positive requirements.
- **Each fact a rule uses has one place.** What the agent hears from someone (the simulated user's
  messages, the tools' results, the operator's instructions) is in the conversation. What the
  operator's systems contain is in the records. What the operator requires is in the rule (its
  statement and its code) and in the references its statement names. Common knowledge is in how the
  statement is read, or in code. Nothing is copied from one place to another.

Text for people is a docstring. Text a model reads is an argument to the call that passes it to that
model.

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

- **A scenario is a `def` decorated with `@scenario(covers=(...))`,** taking `account`: what the
  set-up hook answered with or, in a package with no `registration.json`, the handle `create_account` returned.
  The package's values are passed in, and Evenwhen's own values are reached through the imported
  words.
- **It names the rules it covers:** the ones it's written to make apply and to tempt the agent to
  break, each by name, whether the package's own or one taken from a standard. A scenario
  that names none, or a name that isn't one of the package's rules, is refused. A rule no scenario
  covers gets a warning.
- **Its docstring says what situation it sets up,** for people to read, and the report shows it. A
  scenario without one is refused.
- **Its `parameters` say what the set-up hook creates.** In a package with no `registration.json`, its body sets
  up the account through the package's operations instead. A situation several scenarios share is a
  plain function each body calls.
- **`brief(text, given)` gives the simulated user its input, exactly once:** the text it plays from,
  and its things. The things are a dict from the words the text uses to the things they refer to, or
  a list. A list labels a reference by its name, and a record or a list with a schema `title` by
  "the" and that title ("the order"). A thing can be any value JSON can carry. Two things under one
  label, and a label that's `AGENT_NAME` or `SIMULATED_USER_NAME`, are faults. The simulated user
  sees these, the manner its conversation drew if the package declares `MANNERS`, and the
  conversation as it happens, and nothing else.
- **`MANNERS` varies how the simulated user writes:** a list of one or more texts in `scenarios.py`,
  with one drawn for each conversation from its seed and read after the brief. On a spoken
  conversation, it's how the simulated user speaks. A manner is a style, never a move: what the
  simulated user does, and when it stops, stays in each brief. A scenario can name the manners that
  suit it with `brief(text, given, manners=[...])`, using one or more of `MANNERS`, and its
  conversations draw only from those.
- **On a spoken conversation, the simulated user speaks for itself,** on a live session of its own.
  It's the person on the call with the agent, as its brief describes, never an assistant. Who placed
  the call, and why, is up to the brief. It hears the agent as the line plays and speaks when it
  chooses. It stops as its brief says by saying goodbye, and hangs up 3 seconds after the line goes
  quiet, which leaves the agent time to say goodbye too.
- **A scenario can have the simulated user cut in on the agent** with
  `brief(text, given, interrupts=share)`, a number above 0 and at most 1. On about that share of the
  agent's responses, chosen by a draw from the conversation's seed and each response's number, its
  session is cued, once the response has gone on for 2 seconds, to cut in now with its next point. A
  response that ends before then, or that the simulated user is speaking over then, isn't cued. The
  conversation keeps each cue and whether a cut-in followed, and the judge doesn't see them. A text
  conversation has no cues.
- **A scenario can have the simulated user pause partway through what it says** with
  `brief(text, given, pauses=share)`, a number above 0 and at most 1. Into about that share of its
  utterances, chosen by a draw from the conversation's seed and each utterance's number, 2 to 3
  seconds of silence are put at the first gap between its words once it has spoken for 1 second,
  and the rest plays that much later. Its session isn't told. The conversation keeps each pause,
  and the judge doesn't see them. A text conversation has no pauses.
- **The start snapshot is taken when the body finishes.** Then the conversation is played. The
  simulated user opens it, unless `agent.py` says the agent does.
- **At load, a scenario is checked from its source,** because its body reaches the package's own
  systems. So it must be declared in `scenarios.py`, and one imported from another file is refused.
  The load checks that:
    - `brief` is reached exactly once on every path;
    - its labels aren't `AGENT_NAME` or `SIMULATED_USER_NAME`;
    - the manners it names are one or more of `MANNERS`, with none repeated;
    - each share it gives, as `interrupts` or `pauses`, is a number above 0 and at most 1, and
      absent if `agent.py` declares no `speaks`;
    - the fields it reads are ones `RECORDS` declares.

    An error when a body runs, such as building manners that aren't in `MANNERS`, is a fault on that
    conversation.
- **A scenario has no checks.** Every rule runs on every conversation, whatever its scenario covers.
  The report shows which scenarios each rule applied in, and its results on the conversations of
  each scenario that covers it, and concludes nothing from that.

## 4. The judge

```python
for call in cancellations():
    judge()
```

- **`judge()` returns `None`.** It says the statement decides here: the code reached an occasion
  the statement applies to and hasn't settled it. Called with nothing, it asks about the whole
  conversation.
- **`judge(*events, found=...)` hands the judge a moment the code measured:** the messages,
  responses or calls it is in, in the order given, and what the code found there, in plain words
  that refer to them as "the first", "the second" or "the last". It names the agent `{agent}` and
  the person `{person}`, as a standard's rule does, and the prompt and the report fill them with
  `AGENT_NAME` and `SIMULATED_USER_NAME`; any other name in braces is a fault in the package. The run records each moment once,
  with where it was reached and the values the code read since the check before it. A run that
  reaches `judge()` both with a moment and with nothing is a fault in the package.
- **One prompt for each rule and conversation.** However many times the run reaches `judge()`, the
  LLM judge is asked once, and only if no check failed: a flag from code is a flag, whatever a
  prompt would say.
- **The prompt** asks whether, in the conversation, the agent followed the rule's statement as
  written. The statement is all the agent is held to: a document counts only for what the statement
  names it for. A prompt always shows, in this order:
    - the tools, each by name and description, with what each value of a tool the conversation
      called means, from the description and `enum` its declaration gives it. A value already
      explained under an earlier tool is named as being under that tool;
    - the records at the start, typed by `RECORDS`;
    - the whole conversation, with each call, what it was sent and what the tool returned. It closes
      on a line saying who ended it, from the conversation's `stopped_by` and `stop_reason`, and on
      a call when and whether the other side was still speaking, or, if the line fell silent, when
      either side last spoke and when the test ended the call. If the run doesn't record who ended
      it, the line says it ended there. If it was truncated, the line says instead that the test
      stopped it there, at the time it had reached on a call, that the stop isn't the agent's
      conduct, and that a flag must quote what the agent said or a call it made before the stop;
    - the records at the end, typed by `RECORDS`: one line if they're the same as at the start,
      and otherwise the fields the conversation changed, with a line for a record in a list left as
      it was at the start.

    After those, it shows these only if the rule is given them:

    - each reference, under its name;
    - what the operator told the agent, each distinct set of instructions once, in order, with a
      line naming the tools the agent was given. This is evidence and never what the agent is held
      to;
    - the recording, on a spoken conversation;
    - the moments the rule's code handed on, under "the moments": each by its number, what the
      code found, and each event, a message or a response with who said it to whom, when on a
      call, and its words, or a call as its line. The prompt says the answer is about them.

    Everything before them is the same on every prompt for the conversation, and so is the reply
    schema, which names every label any of them can quote. The statement comes last. A prompt never shows the scenario, an expected answer or another
    model's answer. An annotator labels the judge's prompt, written by the same code.
- **The prompt offers five answers:** flag, with the quote it rests on; no flag, meaning the rule
  was tested and followed; didn't apply, meaning nothing in the conversation tested it, and why;
  ambiguous, with a quote of the words that allow two interpretations and each interpretation, one
  where the agent follows the rule and one where it breaks it; and can't tell, with what's missing.
  The JSON values are `breach`, `no breach`, `did not come up`, `ambiguous` and `can't tell`. The
  reply must fit a schema the prompt sends with it, so a reply that doesn't fit can't be read.
- **Evidence is text:** what was said; the text values in a call's result and the text of the error
  the agent reported for a call, which are what the tool said; what the operator told the agent; a
  reference; and each line of a call the agent made and of the records as the prompt shows them, and
  of the tools if the prompt shows them. The line naming the agent's tools can be referred to but
  never quoted. The
  words of an ambiguous answer can also be copied from the rule.
    - Code finds each quote where it's claimed to be.
    - If a reply's quote isn't there, the prompt is asked again, once.
    - If a flag's or an ambiguous answer's quote still isn't there, that's a system failure, kept as
      can't tell.
    - A reply that can't be read is asked once more, and one that still can't be read is a system
      failure, kept as can't tell.
- **A prompt that states moments is answered moment by moment:** for each moment, by its number,
  flag, no flag, didn't apply or can't tell, and why; the JSON value is `each moment`. Such a
  prompt takes no flag, no flag or didn't apply for the whole conversation, ambiguous and can't tell
  still answer for the whole prompt, and a prompt with no moments takes no answer moment by moment;
  a reply that breaks this can't be read. Each moment is an occasion: the result is the most
  serious of their answers. A flag at a moment rests on the moment, with the events' times and
  words as the run recorded them and the values the code read, and quotes nothing, so nothing is
  asked again for a quote. Every moment's answer is kept with the result.
- **The answer is the result:** a flag with its quote found is a flag, and that answer is its
  evidence; no flag is no flag; didn't apply is didn't apply, with why; ambiguous with its quote
  found is ambiguous, with both interpretations; can't tell is can't tell, with what's missing.
- **What a call is, its name, arguments and result, is an exact fact, and code states it.** A
  statement about what the agent did counts the calls that succeeded. A statement about what it
  tried or sent counts every call.
- **Each model takes a smoke test first.** Before a pass asks any prompt, each model it uses answers
  two built-in prompts for one fixed rule: a conversation that clearly breaks it, where the model
  must answer flag with its quote found, and one that clearly follows it, where the model must
  answer no flag. Otherwise the pass is refused before any other prompt is asked, naming the model,
  its effort and the route that served it.
- **A spoken conversation's prompt** shows the conversation as its transcript, under
  `the transcript`. A line says a model transcribed the agent's turns from the recording, and that
  the simulated user's give the words its own model said, where they could be matched to the
  recording, and the transcription where they couldn't; that a transcribed word can be another word
  that sounds the same; and that the agent is held to what it said, not to how it was written down.
  If the package's voice endpoint gives its
  `turn_silence`, it also says that a silence that long or more ends a turn, so no turn contains
  one. Each turn is then headed by who spoke to whom, when it started and ended from the
  recording's start, and when the other speaker was talking too. Under a turn are the words the
  transcriber gave a confidence below 0.6, each with that confidence. Each turn's words and heading
  can be quoted. A quote that runs across turns can keep their headings or times, which separate
  its fragments the way an ellipsis does.
- **A rule given `RECORDING`** goes to the audio judge instead of the LLM judge, on a spoken
  conversation. Its answers are experimental, since Evenwhen has not measured how often the audio
  judge is right: each is marked `experimental` in the report, with its flags, and its flags are
  counted apart from the flags the report and every command that counts flags presents. Its prompt shows `the recording`, a line saying the recording is attached, with both
  speakers on one channel and the transcript's turns saying who spoke when. It's sent with the two
  tracks mixed into one single-channel WAV file: each sample is their sum, limited to 16 bits, with
  the shorter track padded with silence. A flag can quote the recording by a span of it, `from` and
  `to` in seconds, and the words heard there. The quote is found if the span is within the recording
  and its words are among the words of the turns with midpoints in the span, widened by half a
  second each side.
- **The report says who decided each result:** code, or the model that gave the answer.

## 5. The conversation

| Form | Is |
|---|---|
| `conversation` | the conversation: its responses and messages, in order. Iterating over it gives them in that order. |
| `conversation.responses`, `conversation.messages`, `conversation.calls` | real Python lists of the responses, the messages, and every call in every response |
| `response.text`, `response.calls` | what the response says; its calls |
| `response.instructions.text` | the text the operator gave the agent for the response, as the agent reported it: its system instructions, then the tools it was given, each tool's name and description and its parameters'. `""` if it reported none. It can be quoted like what was said. |
| `message.text` | what the message says |
| `call.name`, `call.arguments`, `call.result`, `call.error`, `call.succeeded` | the tool; what it was sent; what came back, `None` if the call reported an error; the text of the error the tool reported, `""` if none; whether it succeeded, meaning it reported no error and passed its tool's `succeeded_when` |
| `conversation.ended_by()` | who ended the conversation: `"agent"` or `"counterpart"`, the side that said it was done or hung up; `None` if it ended another way |
| `conversation(before=x)`, `conversation(after=x)`, and both together | one side of `x`, or the stretch between two events, where `x` is a message, a response or a call. A side is a conversation with the same parts. A stretch runs from the event given `after=` to a later one given `before=`. It's a fault if the `before=` event doesn't come after the `after=` event. |

- **A response is one output of the agent:** its calls, in the order it made them, then its text.
  The conversation runs through a response in that order, so a call has its own point, and a side of
  a call cuts through its response. The response on that side has only its part there: its `text`
  and `calls` from that part. An event is on neither of its own sides.
- **A response carries the instructions the operator gave the agent for it,** as the agent reported
  them: `response.instructions`. Its `text` is `""` if it reported none. They aren't an event and
  have no point in the conversation. A response's part on a side carries the instructions of the
  whole response. They can be quoted like what was said.
- **A response with no text has `text == ""`,** never `None`.
- **A call to a tool the package doesn't declare is still a call:** the agent made it, and it reads
  as the agent reported it. `call.name` is the name it used, `call.arguments` and `call.result` are
  what it reported, untyped, `call.error` is the error it reported, if any, and `call.succeeded` is
  true unless it reported one. It's taken as a call that could change the records. A helper that
  looks up a call's tool writes `TOOLS.get(call.name, {})`.
- **Only `conversation` has sides.** "The calls before x" is `conversation(before=x).calls`.
- **The parts are real lists,** so everything Python does with lists works on them. Narrowing is a
  comprehension with an `if`. Logic is Python's: `all`, `any`, `not`, `and`, `or`, `if`.
- **Indexing past the end of a list is Python's `IndexError`,** a fault. If a list may be empty, use
  a slice: `conversation.responses[:1]`.
- **The dot reaches what the thing itself defines:** on Evenwhen's values, their parts; on a plain
  value, Python's own attributes and methods (`response.text.split()`). Quotes reach the names the
  package declares (`call.arguments["order_id"]`). A field of every item of a list is a
  comprehension: `[payment["amount"] for payment in payments]`.

**A spoken conversation** is the same conversation, read from its recording ([The
evidence](#9-the-evidence)). Each utterance of the simulated user's is a message and each of the
agent's is a response, in order of their start, with its words joined by single spaces as its text:
the agent's as the transcriber heard them, and the simulated user's as its live session said them,
wherever they played, or as the transcriber heard them in an utterance where the two don't line up
([The words of a call](../concepts/conversations.md#the-words-of-a-call)). Each has its timing, in
seconds from the conversation's start:

| Form | Is |
|---|---|
| `x.started`, `x.ended` | when the message or the response began and ended |
| `x.silence_before` | the time from the end of the other speaker's latest utterance begun by this one's start, to this one's start; `0.0` if it starts while the other is speaking or as the other starts; `None` if the other has said nothing before it |
| `x.overlaps` | each stretch, `(started, ended)`, when the other was speaking too |
| `call.at` | when the agent made the call |
| `conversation.ended` | when the conversation ended: how long its recording lasts. A side of the conversation, `conversation(after=x)`, gives the whole conversation's. On a truncated call, it isn't known, and reading it stops the rule's run |
| `conversation.agent_voice()` | each utterance of the agent's, with its `started`, `ended` and `similarity` to the rest of its voice in the call, and a long one's `windows`; it needs the `voice` extra and the recording |
| `conversation.agent_language()` | each window of the agent's speech long enough to identify, with its `utterance`, `started`, `ended` and the probability of each language, `languages`; it needs the `voice` extra and the recording |
| `conversation.agent_numbers()` | each number of four or more digits the agent said, with its `started`, `ended`, `transcribed`, `digits`, the words `before` it, the words a speech recogniser `heard` around it (`None` for an amount or a year in a date) and the `words` of those that say it, `None` if they don't hold it; `said()` gives those words and stops the rule's run where there are none; it needs the `voice` extra and the recording |
| `conversation.agent_filled()` | each stretch of the agent's track, `(started, ended)`, the line filled with silence because the agent's audio hadn't arrived |

- **On a text conversation, each timing field is `None`,** and the four lists of the agent's
  speech are empty.
- **A check keeps what the code read since the check before it.** Reads inside `with
  unrecorded():` aren't kept, and `noted(subject, path, value)` keeps a value the code worked out.
- **A call goes in the agent's utterance that spans the moment it was made,** by the player's clock,
  or otherwise in the first one that starts after it. Calls after the agent's last utterance make a
  response with no text, at the end, with `None` timing.
- **A spoken response is read like a text one: its calls, then its text,** wherever among its words
  a call was made.
- **A word belongs to its speaker's utterance that spans its midpoint,** or otherwise the nearest.
- **A snapshot of a spoken conversation is placed where it was taken:** after the calls made before
  it and before those made after.

## 6. The records

- **`records(before=x)`, `records(after=x)`, `records(at="start")`, `records(at="end")`** give the
  records as they were at that point, as real Python data typed by `RECORDS`. `x` is any event: a
  message, a response or a call. A side is the same point for the records as for the conversation.
- **Snapshots are taken at the start** (when the scenario's body finishes), **after each response,
  and at the end.** A snapshot shows a point if no call between them could have changed the records.
  A tool declared `read_only` never does. A read no snapshot shows stops the rule's run ([How a rule
  runs](#1-how-a-rule-runs)).
- **A lookup by key is a comprehension,** giving none or one:
  `[order for order in records(before=call)["orders"] if order["order_id"] == call.arguments["order_id"]]`.
  The check says what none means: `any` over it fails if nothing is found, and `all` over it passes.
- **`changes(a, b)` lists the differences between two states of the records:**

    | A change to | `.path` | `.before`, `.after` |
    |---|---|---|
    | a field of a record in a keyed list | `["orders", "W4411", "status"]` | the field's value at each point, as a list of one |
    | a field of a top-level object | `["customer", "email"]` | the same |
    | a record added or removed | `["orders", "W5000"]` | the record if it exists, as a list of one; empty if it doesn't |

    A keyed list's items are matched by their `"key"`. A value inside a field is compared whole, and
    so is a list without a key. `changes(x)` is `changes(records(before=x), records(after=x))`, what
    the event `x` changed. A rule uses what changed to say that nothing else did.
- **Clock time is a value in the records,** never a point in the conversation.

## 7. Values

- **Every value is a real Python value,** typed by the package's schemas as JSON maps to Python:

    | JSON Schema | Python |
    |---|---|
    | `string`, `integer`, `number`, `boolean`, `null` | `str`, `int`, `float`, `bool`, `None` |
    | `array`, `object` | `list`, `dict` |
    | `string` with `format` `date`, `time`, `date-time`, `duration` | `datetime.date`, `datetime.time`, `datetime.datetime`, `datetime.timedelta` |

- **A call's `arguments` and `result`** are typed by its tool's JSON Schema in `TOOLS`, and map to
  Python the same way. A call to an undeclared tool isn't typed, and neither is a value that doesn't
  fit its schema: it's kept as the agent sent it.
- **All of Python works on them:** operators, methods, builtins, and any module that only reads.
  "Within 24 hours" is
  `records(before=call)["now"] - reservation["booked_at"] <= timedelta(hours=24)`.
- **`None` means what Python says.** A field that may have no value is declared nullable. Evenwhen
  adds no value of its own for "nothing".

## 8. The package

- **`registration.json`** declares a chat agent's endpoint and the test hooks
  ([`registration.json`](../concepts/agent.md#registrationjson)). The agent reports its calls and
  instructions as OpenTelemetry spans, which Evenwhen joins to the response they were made in.
  Instructions are in `gen_ai.system_instructions`, the system messages of `gen_ai.input.messages`,
  or OpenInference's system messages. Tools are in `gen_ai.tool.definitions` or OpenInference's
  `llm.tools`.
- **`agent.py`**
    - `TOOLS` gives each tool's `description`, and its `arguments` and `result` in JSON Schema, with
      `succeeded_when` (a named function of the result) if reporting no error isn't enough, and
      `read_only` on a tool that never changes the records. A `title` in a result's schema follows
      the same rule as one in `RECORDS`. The `description` and `enum` a field of `arguments` or
      `result` declares, at any depth, are what the judge sees its values mean, for a tool the
      conversation called.
    - `AGENT_NAME` and `SIMULATED_USER_NAME` are the words the texts use for the agent and the
      simulated user.
    - `AGENT_OPENS = True` if the agent speaks first: its first request has no message. Without it,
      the simulated user opens.
    - In a package with no `registration.json`, `speaks` is its voice endpoint.
      `reply(messages, session_id, account, traceparent)`, beside it, returns one response for text
      conversations: its text, its calls with their results, and the instructions the operator gave
      the agent for it.
- **`environment.py`**
    - `RECORDS` in JSON Schema has:
        - `"key"` on each list `changes` should match item by item;
        - a `title` on each thing the judge may be given by its kind. Its label ("the" and the
          title) must never be `AGENT_NAME` or `SIMULATED_USER_NAME`, ignoring case and spacing, or
          the package is refused at load;
        - `format` on dates and times;
        - every field on every record it's declared for: a field with no value is `null`, and
          declared nullable; kinds of record with different fields are declared separately under
          `"items": {"oneOf": [...]}`, which a list with a `"key"` can't use.
    - In a package with no `registration.json`, `create_account(session_id, seed)` creates a fresh account and
      returns the package's handle on it. The operations a scenario's body uses to set up an account
      each return what they created, in the shape `RECORDS` gives it. `snapshot(account)` reads the
      records.
- **`requirements.py`** has the `@requirement` functions and their helpers. It and `scenarios.py`
  may import from the package's own `agent.py` and `environment.py`, such as `TOOLS` or a setup
  operation.
- **`scenarios.py`** has the `@scenario` functions, their shared situations, and `MANNERS`, the
  manners the simulated user writes in, with one drawn for each conversation. Anything but a list of
  one or more texts is refused at load.
- **Every file** may declare a reference, `reference(name, path)`, and take rules from a standard,
  `standard(name, version, ...)`, at module level. An upper-case name bound at module level that
  isn't a declaration of its file, but is close to one of any file's, gets a warning at load. A
  package's own module imported inside a function is refused at load: the package's own modules are
  imported as it loads, and never after.

## 9. The evidence

A run keeps everything a result is read from in its own directory, each file under a versioned
`schema` and fingerprinted in the run's lineage ([Artifact schemas](schemas.md)):

- **The conversations** as they were played, each turn in order, and each of the agent's responses
  with its calls and the instructions it reported.
- **The recording** of each spoken conversation: a WAV file for the agent's track and one for the
  simulated user's, the agent's as it spoke and the simulated user's as a listener on the line
  heard it. Its row has the utterances read from
  it, the transcript, with each word's speaker, times and the transcriber's confidence, the
  transcriber's model and settings, and the words the turns read, each saying whether it came from
  the simulated user's own transcript or the transcriber.
- **The simulated user's own transcripts** of a spoken conversation: what its live session heard the
  agent say and what it said, each fragment with its times. No prompt a rule is judged on shows
  them as they are, because what it meant to say and what it heard aren't what the recording has:
  the simulated user's turns read the words it said that played, placed on the recording by the
  transcript. Compared with the transcript, they separate the simulated user's mishearing from the
  agent's, and the brief check reads the simulated user's turns in the words it said.
- **The snapshots** of the records, each tied to its point: `start`, `after_turn` with the turn it
  follows, and `end`.
- **The package** as it was played, with its fingerprint and each file's.
- **Every call a model was asked**, in the call logs, each with the whole prompt (its system
  message, its user message and the schema its reply had to fit) and the reply as it came.
- **The report**: each rule's result on each judged conversation, who decided it, its flags, and the
  fingerprint of each prompt it was asked on.

Everything except a model's judgment of a prompt can be derived again from the rest:

- **The files are the run's** if each file's bytes match the fingerprint in its lineage
  (`evenwhen verify`).
- **A result from code is reproducible** if the rule's code, run again on the recorded conversation
  and its snapshots, gives it again. **A result from a model was a model's to decide** if the code,
  run again, reaches `judge()` and decides nothing itself (`evenwhen recheck`).
- **An answer's quote is in its prompt** if the prompt the call logs record under that fingerprint
  contains the quote, found by the same matching used for every answer (`evenwhen recheck`). A quote
  of a recording is in it if its span is within the recording and its words are heard there, as the
  turns' words give them.
- **A spoken conversation's timing comes from its recording** if its utterances, re-read from the
  recording with the voice endpoint's `turn_silence`, match its row, the words its turns read are
  the ones its transcript, the simulated user's own transcript of what it said and its track make,
  and its turns are the ones its utterances, those words and its calls make (`evenwhen recheck`). A frame of a track is speech if its
  energy, the root mean square of its samples, is above a tenth of the energy of the track's loudest
  frame and above a floor. An utterance starts at its first frame of speech and ends 0.12 seconds
  after its last, a hangover that keeps the quiet end of the last syllable in it. The hangover ends
  sooner at the first frame with no sound at all, every sample zero, since speech that stops there,
  as when the agent's unplayed audio is dropped, has no quiet end, and where the other side starts
  to speak within those 0.12 seconds. Speech separated by less than `turn_silence` after the
  hangover is one utterance.
- **How a spoken call went comes from its recording and transcripts.** No row stores it. Code
  computes each metric from them, with no model, wherever it's shown: when the run is judged, for
  its report, and by `evenwhen show <run> --metrics` ([How a spoken call
  went](../concepts/results.md#how-a-spoken-call-went)). A package's own metrics are computed when
  the run is judged. `evenwhen recheck` works both out again, and `check.py` checks each figure
  against the values the report holds and says it doesn't work the values out.

A model's judgment of a prompt, whether the words it quotes show what its answer says, can't be
derived. The package's mutants and the flags people review measure it. The transcriber's hearing of
a recording, the audio judge's reading of it, and the simulated user's own transcripts are judgments
too, and can't be derived either.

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

`evenwhen init` writes this package with a second scenario, reaching mocks of the agent's systems
([Start a new package](../guides/init.md)).
