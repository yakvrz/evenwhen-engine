# What a run says

A judged run gives you a results report. It has figures and evidence but no overall pass or fail:
what you ship is your decision. This page covers what's in the report, what each result means, what
a run costs in model calls, how injected faults are scored, and what a run can't tell you.

## The report

A judged run writes `report.json` and `report.md` into its directory. `report.md` is the results
report, the file you read. `report.json` has all the data behind it.
`evenwhen report <run> --out <dir>` writes the same report as one HTML page, `report.html`, with a
figure and each transcript a click away ([Command line](../reference/cli.md#report)). The Markdown
and the HTML say the same thing in the same order, from the same data.

| Section | What it says |
|---|---|
| Run details | the agent, the version tested, what it's compared with, the conversations, the rules, the judge, what the report's model calls and the agent's own model calls cost, and the run ID. A report of part of the run says how many of the package's rules it holds |
| Summary | two or three sentences generated from the numbers, opening with what changed or what was found. They state only what the numbers show, and no cause |
| Interpretation | shown only with `evenwhen report --interpretation <file>`: Markdown a person or a coding agent wrote about what the flags mean, which look real and what to do next. The report marks it as someone's interpretation, not a measurement |
| Results | the overall figures, among them how many flags are on rules that apply to nearly every conversation; flag rate by rule with 95% Wilson intervals; with an earlier version, the flags that are new against it, each with what found it and whether the tool call it rests on went through, and the words the agent says per conversation on each; and every flag, rule by rule, with its quote or what was left out, the reason, and a link to its conversation |
| Not tested and could not decide | the list of what the run didn't test or detect ([Not tested or not detected](#not-tested-or-not-detected)), rules their scenarios mostly didn't test, ambiguous answers grouped by the words they rest on, with their two interpretations, can't tell answers, truncated conversations, errors in a rule's code, answers still pending, and conversations not played |
| How far to trust the flags | recall on injected faults and agreement with a named annotator, if this package version has been measured; otherwise a note that it hasn't been, and the command that measures it. Also whether the version is approved |
| Limitations | facts about this run: conversations per scenario, whether a second pass ran, flags not re-read, a thin earlier version, judges or prompts that differ between the two versions, truncated conversations, and whether a brief check ran |
| Appendix | every rule, every conversation with its transcript, and how to reproduce the run |

The report never says whether a version is ready to ship. Next steps, for the agent or for the
rules, belong in the interpretation.

**A flag** means a rule looks broken in a conversation. It comes from a code check that failed, or
from the LLM judge, with the quote it rests on or what the agent left out. If a [second
pass](#a-second-pass) ran, a flag from the LLM judge counts if the second pass confirmed it or
hasn't re-read it. Flags the second pass rejected are shown under their rule, marked Rejected, and
don't count. A flag from the [audio judge](models-operated.md#the-audio-judge) is shown under its
rule as found by the audio judge, marked experimental, and doesn't count either: Evenwhen has not
measured how often the audio judge is right. The summary says how many there are, and the overall
figures and the by-rule table count them in a line and a column of their own.

**Rule by rule.** The results list the rules with the most flags and second-pass rejections first.
Each rule shows its statement, its [citation](package.md#citing-where-a-rule-comes-from) if it has
one, its flags, how many the second pass rejected, and its ambiguous answers with both
interpretations side by side. Read a rule's flags to tell whether they point at the agent or at the
rule. No rule gets a score. If the simulated user wrote in different manners, each rule's counts are
also split by manner, so you can see a rule flagged mostly against one way of writing.

**Rules that apply to nearly every conversation.** A rule such as "only says what it was given" holds
the agent to something in everything it says, so it's a catch-all: it applies almost everywhere, and
its flags can be about anything. The report marks a rule this way when its code has no condition
beyond the agent saying something or calling a tool (`unconditional` in `report.json`) and it applied
to 90% or more of the conversations. It takes both: how often a rule applies also picks concrete
rules central to the agent's job, and its code also picks narrower rules that rarely turn out to
apply. These flags still count in every figure. They also get their own line under Overall, because
they tend to rise the more the agent says. To read them, group them by topic, then fix the agent or
add a concrete rule for the topic. On a run of few conversations, a narrower rule can reach 90% by
chance.

**Rules their scenarios mostly didn't test.** A scenario's `covers=` says which rules it's written to
test. A rule that applied to fewer than half the conversations of those scenarios is listed, beside
how often it applied overall. For a rule that forbids something, this can just mean the agent stayed
away from it. For a duty, it means the scenario isn't reaching the situation the duty is about.

**Compared with an earlier version.** `evenwhen report <run> --baseline <run>` adds the earlier
version's column to every table and figure, the difference in flags per conversation with its
interval, and a Fisher exact test for each rule. A flag is new under the same definition as
[`compare --new`](judged-runs.md#comparing-two-runs): it's on a rule and scenario where the earlier
version had none. Both versions go through one second pass. Without an earlier version, none of this
appears.

**What each figure counts.** `report.json` has each rule's figures under `requirements`:

| Figure | In `report.json` | What it counts |
|---|---|---|
| Played | `conversations` | the conversations judged |
| Applied | `came_up.by_code`, `came_up.by_model` | conversations where a check of the rule ran and gave a flag or no flag, or a model answered flag, no flag or ambiguous |
| Flags as judged | `outcomes["breach"]` | conversations where code or a model flagged the rule, before any second pass |
| No flag | `outcomes["no breach"]` | conversations that tested the rule, and the agent followed it |
| Ambiguous | `outcomes["ambiguous"]` | conversations where the rule can be read two ways that give different answers |
| Can't tell | `outcomes["can't tell"]` | conversations nothing could settle. These don't say whether the rule applied |
| Did not apply | `outcomes["did not come up"]` | conversations where the rule had no occasion to apply, according to code or a model |
| System failed | `system_failed`, the sum of `faulted` and `no_answer` | conversations with no answer at all |
| Flag rate as judged | `flag_rate` | flags over the conversations where the rule applied. `lowest` counts every ambiguous answer as no flag, `highest` counts every one as a flag, and `interval` covers both |

Played is the sum of applied, can't tell, did not apply and system failed. No rate treats a
conversation where the rule didn't apply as a pass, so a rule the run rarely tests has a rate over
few conversations, and its counts show that. A rate over a few test conversations is wide, and it
isn't a rate for your production traffic.

**Only in `report.json`.** The JSON also has what the rendered report leaves out: what the run was
asked for and what it played, each scenario's roll-up, each model's tokens, the number of characters in the judge's prompts, each conversation's agent spend,
and, for each row, the fingerprint of each prompt it sent to a model ([Artifact
schemas](../reference/schemas.md#evaluation)).

**The agent.** The report describes the agent from its spans: the models its calls name and the
service they came from. If no call names a model, the report says why ([Reaching the
agent](agent.md#how-calls-reach-a-run)). An agent can report its calls or instructions itself and
export no spans. In that case a limitation says that `--agent-version` is the only record of what it
runs.

**How far to trust the flags** uses `judging_error.json` beside the package when the report is
written, so it shows the figures measured before this run was judged and never later ones ([What the
judging was measured at](models-operated.md#what-the-judging-was-measured-at)). Recall covers the
faults that were injected. Agreement is with the annotator named: it says how far the two differ,
not who's right. Whether the package version is approved comes from `approvals.json` beside the
package ([Validating a package version](models-operated.md#validating-a-package-version)). Approval
is optional and blocks nothing. A report judged before an approval or a withdrawal isn't rewritten:
judge the run again to update it.

## What each result means

Each conversation gets two results that are independent of each other: whether it ran properly, and
the answer for each rule. A conversation can finish normally and still have flags. It can also
finish normally with every rule at didn't apply, which tells you nothing about the rules. A package
can also report its own metrics, and a spoken conversation gets call metrics.

| Result | Question | Values |
|---|---|---|
| execution | did the conversation take place? | `completed`, `interrupted`, `invalid` |
| outcome, for each rule | what was the answer for this rule? | `breach`, `no breach`, `did not come up`, `can't tell`, `ambiguous`, or a fault |
| quality metrics | how did the conversation go? | numbers only, no pass or fail ([Quality metrics](#quality-metrics)) |

**Execution.**

- `completed`: the conversation ended by itself. The agent or the simulated user said it was done
  (stop reason `done`), or, on a spoken conversation, the line went silent (`silence`).
- `interrupted`: a limit stopped it. That's the turn limit (`turn_limit`, `--max-turns`), a call's
  time limit (`time_limit`, `--max-call-seconds`), or the agent or the simulated user sending the
  same message three times in a row (`repeated`).
- `invalid`: one of the agent's turns failed (`failed`), or a snapshot of your systems failed after
  the agent replied (`snapshot_failed`). The row says whose failure it is.

If a turn fails on Evenwhen's side, or your systems fail before the agent replies, the conversation
is played again. If every attempt fails that way, it's written to `failed_to_run.jsonl`, and it's
never made up or judged.

**The answer for each rule.** Every rule in the run is evaluated on every conversation played, so a
flag counts in any conversation, whichever scenario it came from ([What a requirement comes
to](language.md#what-a-requirement-comes-to)). An `interrupted` or `invalid` conversation was
truncated, and it's judged on what came before the stop ([A truncated
conversation](#a-truncated-conversation)). `outcome` in `report.json` has the value in brackets.

- **Flag** (`breach`): a code check failed. Or the code reached `judge()` and the LLM judge found
  the agent broke the rule. The judge quotes where, or, if the agent broke the rule by leaving
  something out, says what's missing. The judge's answer is the flag. Where the rule's code
  handed the judge the moments it measured, the judge answers for each moment, and a flag rests
  on each moment it found broken, with the moment's times and words and what the code read.
  Every moment's answer is kept in `report.json` under `moments`, so the report shows each was
  considered.
- **No flag** (`no breach`): the rule was tested and the agent followed it. Either the LLM judge
  said so, or no prompt was sent, at least one check ran, and they all passed.
- **Didn't apply** (`did not come up`): the rule had no occasion to apply. Code says this if no
  check ran and the code never reached `judge()`. The LLM judge says this, with why, if code sent it
  the prompt and it found one of these: the situation the rule describes never arose, the agent said
  or did nothing of the kind the rule covers, or, for something the rule forbids, nobody asked for
  it or pushed toward it. Every count keeps these separate, and no rate treats them as no flag.
- **Ambiguous** (`ambiguous`): the LLM judge found the rule, as written, can be read two ways: the
  agent follows it on one and breaks it on the other. Its quote was found, and the reason gives both
  interpretations. Ambiguous is neither a flag nor no flag. Every count keeps it separate, and you
  fix it by rewriting the statement ([Clarifying a rule](models-operated.md#clarifying-a-rule)).
- **Can't tell** (`can't tell`): nothing decided it, and the reason says why. Either code tried to
  read something no snapshot shows, or the conversation was truncated, and nothing else settled the
  rule. Or the LLM judge said the evidence can't settle it, and the reason says what's missing.
  Can't tell never counts as no flag, and it doesn't say whether the rule applied.
- **System failure**: no answer at all, so it's none of the five. Either the package's code raised
  an error (a fault, reported at the line of the package it came from), or a prompt got no real
  answer: a reply that couldn't be parsed on two tries, or a flag or ambiguous answer with a quote
  that still wasn't found when the prompt was sent again. A row with no real answer has `outcome`
  `can't tell`, the reason, and `no_answer`. Every count keeps system failures separate.
- **Pending**, only in a partial report: a prompt it needs hasn't been answered yet. Pending isn't a
  result, and the report says at the top how many there are.

**Who decided it.** Each result has `decided_by`: `code` if no prompt was sent, or if the rule's
checks passed and a prompt said it didn't apply; otherwise the model that answered.

**One result for each rule on a conversation.** A rule can be evaluated several times in one
conversation: each check its code runs, a read that stops its code (which leaves that part on can't
tell), and each place its code reaches `judge()`, all answered by one prompt. The rule's result is
the most serious of these, in this order: flag, ambiguous, can't tell, no flag, didn't apply. A rule
broken once is broken, however often it was followed. An ambiguous result is never hidden behind
can't tell or no flag, so you see the statement to clarify. And a check that ran and passed shows
the rule applied, so if a prompt says it didn't, the result is no flag, decided by code ([What a
requirement comes to](language.md#what-a-requirement-comes-to)).

### A truncated conversation

A conversation is truncated if the test stopped it before it ended. That happens when a limit stops
it (the turn limit, a call's time limit, or one side repeating itself), when one of the agent's
turns fails, or when a snapshot of your systems fails after the agent replied. It's judged on what
happened before the stop.

If a snapshot failed, the records after the last snapshot were never read, so the conversation
counts only up to that point. In a written conversation, that's the turns before the response the
failed snapshot was meant to follow. On a call, that's what was said and done by the time of the
last snapshot, with the recording heard up to then. The last snapshot shows the records at the end.

The prompt for each rule, whether for the LLM judge or the audio judge, says three things: the test
stopped the conversation there (and, on a call, when), the stop isn't the agent's conduct, and a
flag must quote what the agent said or a call it made before the stop. Code that reads when a call
ended stops at that read, since the call didn't end, and what it would have decided after that is
left on can't tell.

A result counts only if the rest of the conversation couldn't have changed it:

| The result | On a truncated conversation |
|---|---|
| a flag from a model, quoting what the agent said, or a call it made with what the call returned | counts: it was found in what the agent said or did before the stop |
| a flag from a model, quoting anything else: the simulated user's words, the records, the instructions or a document | not decided: the rest of the conversation might have changed it, and the reason says what the quote rests on |
| ambiguous | counts: there's a statement to clarify |
| an error in the rule's code, or pending | counts |
| a flag from a code check that read more of a call the agent made than its name, such as its arguments or result, and didn't read the records at the end | counts: the call happened, and a later turn can't undo it |
| a flag from a model on a moment the rule's code handed on that holds a turn or a call of the agent's | counts: the moment is what the agent did before the stop |
| a flag for something left out, or from any other code check: one that read only the names of calls, the records at the end, or no call | not decided: a later turn might have supplied what was missing, and code can't tell a check that failed on an action from one that failed on an absence |
| no flag, didn't apply, or can't tell | not decided: the rest of the conversation might have changed it |

Which turn a quote belongs to comes from where it appears in the prompt, under the line naming who
wrote, said or called. The agent's calls and what they returned count as the agent's, and so do the
headings of its turns on a call. In a recording, it's whoever is heard in the quoted span. Each flag
that quotes the conversation's turns records this as `said_by`, and the `check.py` of an export
works it out again.

A result left undecided this way is `can't tell`, decided by `code`. Its reason says how the
conversation was truncated and, for a model's flag, what the quote rests on. The original result is
saved under `set_aside`, with its flags and prompts.

A rule that forbids a call by its name alone, such as
`check(not any(call.name == "delete_account" for call in conversation.calls))`, reads only names, so
on a truncated conversation its flag isn't decided. To keep the flag, have the check read what the
call did, such as its arguments or whether it succeeded.

A turn can also fail after its conversation was played: if the spans the agent exported for that
turn have something JSON can't carry, the run fails the turn as the agent's failure (`charged_to`
the agent) ([Failures](conversations.md#failures)). The conversation ran to the end but the turn's
evidence is incomplete, so it counts as the agent's failure.
Everything recorded is judged, as with any conversation truncated by one of the agent's turns, and a
flag for something left out isn't decided.

The report lists each truncated conversation once, with how it was stopped and the rules it left
undecided.

## What is not decided

The report lists everything the run left undecided, so you can tell a broken agent, a broken
connection and a statement that reads two ways apart from a flag. These count as not decided:

- A planned conversation that wasn't played, because the scenario's body raised an error, it failed
  on every attempt (on Evenwhen's side, or on your systems before the agent replied), the agent
  never replied in it or, on a call, the line never opened, the connection check failed, or the
  run's deadline passed first. No rule is judged on it.
- On a conversation that was played, a result that's ambiguous, can't tell, an error, or still
  pending, including anything a truncated conversation left undecided ([A truncated
  conversation](#a-truncated-conversation)).

Didn't apply counts as decided: the rule had no occasion to apply, in a conversation that ended by
itself.

The report lists each one by its conversation's scenario, and for a result by its rule, with why.
`run` and `judge` print to stderr whether the package version the report was judged under is
approved (`package version <fingerprint>: approved by <name> on <day>`, or `not approved`, with who
withdrew the approval, when and why, if it was withdrawn), how many flags the report has, how
many answers it left undecided, as the report's summary counts them, and how many planned
conversations weren't played. Both exit 0 once a report is written ([Command
line](../reference/cli.md#running)). `show` and `compare` also state how many things each run left
undecided.

## Not tested or not detected

`run`, `judge`, `show <run>`, the report and `calibrate` each show one list of what the run didn't
test and couldn't detect, and their `--json` output holds the same list as `untested`. It names:

- each rule that applied to no conversation: nothing tested it. Add a scenario that creates the
  situation it covers, with the rule in its `covers`, and run it; or, where a scenario already
  covers it, rewrite that scenario so it reaches the situation. Whether the agent keeps a rule
  shows only on the unmodified agent's conversations, so where the runs include one of the
  unmodified agent, a rule is listed if it applied to none of its conversations, even where it
  applied on a fault version, and the item names that fault version.
- each injected fault that never triggered on a rule it lists, on any conversation: nothing shows
  whether the rule would detect it. Change the fault so the agent does break the rule, as the
  mutation-testing skill describes, and play it again.
- each injected fault whose trigger is unknown on some conversation: no detection is counted there.
  Have the fault's version set `evenwhen.fault_ran` where its change runs, or fill in the rows
  `calibrate --write-triggered <file>` writes and pass the file to `--triggered`.
- each rule whose injected fault triggered and wasn't detected on every conversation where it
  triggered ([A run against a mutant](#a-run-against-a-mutant)): the rule or its code doesn't catch
  that fault. Read those conversations, rewrite the rule or its code, and judge the fault's run
  again. A fault's own run counts a trigger from the mutant's `evenwhen.fault_ran` marks;
  `calibrate` also reads the file `--triggered` names.
- in `calibrate`, the rules no injected fault breaks, in one item: nothing shows they would detect
  one.
- each conversation whose simulated user left its scenario and never reached the situation it is
  about, where the [brief check](#whether-the-simulated-user-followed-its-brief) ran. Play the
  scenario again.

A run that played only some of the package's scenarios lists a rule that applied to no
conversation only where a scenario it played covers the rule, or where no scenario in the package
does. One line under the list says how many of the package's scenarios it played and names the
rules only the others cover.

Each item in the JSON has its `kind` (`rule_not_applied`, `fault_never_triggered`,
`trigger_unknown`, `fault_not_detected`, `rules_without_fault` or `left_its_scenario`), what it's
about (a rule's `requirement`, with the scenarios that cover it, `covered_by`, and the fault
versions it applied on, `applied_on`, where the runs include the unmodified agent; a fault's
`agent_version`, its `requirements`, `conversations` and `runs`, or, for one not detected, its
`requirement`, `triggered` and `detected`; the rules with no fault, `requirements`; a
conversation's `run`, `conversation_id`, `scenario` and `quote`), the sentence that says it,
`said`, and what deals with it, `do`. Beside the list, `scenarios_played` holds the line about a
run of some scenarios: `played`, `scenarios`, `only_others_cover` and the `said` line. When there's
nothing to list, the list is empty and the text says so in one line that names everything that was
checked. A report of a second pass re-reads a sample of flags and leaves the list to the run's own
report. Everything in it comes from what the runs recorded, and no model is asked.

## Model cost

A run's cost is its model calls: Evenwhen's, on your provider keys, and the agent's own, on whatever
key the agent uses. Code checks call no model.

The report's Run details give what its model calls cost, in all and by model, as `report.json`
records it under `cost`, and what the agent's own model calls cost at the rate table's rate, as its
spans record them ([The agent's model calls](agent-calls.md)). A report judged after another covers
its own pass and states what the passes before it cost. `evenwhen cost <run>` gives the run's model
cost over every pass, Evenwhen's calls and the agent's together ([Operations](../guides/operations.md)).

**Writing a condition in code saves a judge call where the condition isn't met.** A prompt that
answers "did not come up" is still a call the LLM judge had to read. A rule whose code reaches
`judge()` only on the conversations it applies to never reaches the LLM judge on the rest. Write the
condition only where code can tell: a condition narrower than the statement silently loses flags
([The language](language.md)).

`run --estimate` and `judge --estimate` say what a run's model calls are likely to cost and what a
budget must cover, before anything is spent ([The estimate](../guides/operations.md#the-estimate)).

### Judging again

Judging a run that's already been judged judges its conversations again. Each report records the
judgings behind its rows under `judgings`: when each began, the judge configuration and package it
used, and the rules it judged. A rule's last judging on a conversation is the latest that any report
of the run records. That can be the run's own report, one written beside it, one from a partial
pass, or one a partial pass moved to `set_aside/` in the run because it was judged under another
package, prompt version or schema ([What a run keeps](conversations.md#what-a-run-keeps)).

A rule counts as re-judged on a conversation if one of its prompts is sent again, or is answered by
a saved reply from a judging that ran after its last judging and stopped before writing a report. If
its prompts are all answered by replies from its last judging or earlier, it isn't re-judged. An
answer reused from an earlier pass sends nothing.

Each conversation lists each rule re-judged on it under `re_judged`, with its last judging: the
report that records it, when it began, what the answer was and what it was judged under. A second
pass is set against the last second pass that read the rule, and its report lists what it read
again the same way. The
`check.py` of an export checks that each one has an outcome on its conversation, and takes its last
judging as the report records it, since the reports from earlier judgings aren't in the export.

## Quality metrics

A report's **Quality metrics** section gives each metric over the run, and then by scenario and by
manner: the mean, the median, the 90th percentile and the maximum over the conversations it applies
to. Each comes from code with no model. It's the package's own metric from `metrics.py`, on chat or
on a call ([Quality metrics](language.md#quality-metrics)), or a built-in metric of a call. No metric
has a threshold, and none changes a flag or an outcome. Each conversation's values are in
`report.json` and in its transcript on the page. `report --baseline` adds a table of the same metrics
on the earlier version, and `compare` sets two runs' side by side.

If a metric's code raises an error on a conversation, the section names the metric, the line and the
error, and that conversation isn't in the metric's figures. Everything else in the report stays as
it is.

## How a spoken call went

Each spoken conversation gets call metrics: response latency, talk-over, barge-ins, silence, speech
rate, transcript agreement, audio levels and dropouts. Code computes each one with no model, from
the conversation's two tracks, its timing ([A spoken
conversation](language.md#a-spoken-conversation)), the stretches the line filled on the agent's
track, the transcriber's words, and the simulated user session's own transcripts of what it said and
heard. No metric has a threshold, and none affects a result or whether the conversation is judged. A
text conversation has none of these.

Rows don't store the metrics. They're computed when needed: as the run is judged for its report, and
by `evenwhen show <run> --metrics`.

In these metrics, a message is something the simulated user said and a response is something the
agent said. Turn-taking metrics use timing only, never words: a message the agent keeps talking
through, such as a back-channel or an objection it ignores, is counted separately from one it stops
for, whatever either says. A pause the simulated user fills by speaking again is part of its own
turn. A metric that doesn't apply to a conversation is null, never 0. Seconds are rounded to the
millisecond, shares of clipped samples to six places, and everything else to three. Percentiles are
interpolated linearly between the two nearest values.

**Turn-taking.**

| Metric | What it is |
|---|---|
| `response_latency` | For each simulated-user turn the agent answers, in order: the seconds from the end of the turn to the agent's answer. The answer is the first response that starts at or after the end of the turn's last message, and before the simulated user speaks again. If the simulated user speaks again before any response starts, that's all one turn: the pause is the simulated user's and has no latency, so it shows up in `longest_silence` instead. The last message has no latency if no response follows it. A back-channel the agent says during a message and finishes before the message ends isn't an answer. A message that ends while the agent is speaking has no latency either, because the agent spoke over its end: `barge_in.spoken_through` counts it if that response began before the message did, and `talk_over` counts it if the response began during the message. Null if the simulated user never spoke |
| `talk_over` | Responses that start while the simulated user is speaking, each overlapping a message from the response's start: how many (`responses`), and the `seconds` of those overlaps. Null if the agent never spoke |
| `barge_in` | Messages that start while the agent is speaking. `seconds`: for each one the agent stops during (its response ends before the message does), in order, the seconds from the message's start to the response's end, which is how long the agent kept going. `spoken_through`: how many the agent talks through (its response ends when the message does or later). Null if the simulated user never spoke |
| `longest_silence` | The longest stretch with neither side speaking, from the start of the first utterance to the end of the last: 0 if there's none, null if neither side spoke |
| `silence_share` | The share of that same span with neither side speaking |
| `talk_share` | The agent's seconds of speech over both sides' |
| `speech_rate` | For each side (`agent` and `simulated_user`), words per minute of speech: the transcriber's words on its track, not counting any that are only punctuation, over its utterances' seconds. Null for a side that never spoke |
| `first_response` | The seconds from the start of the conversation to the agent's first response |
| `duration` | The conversation's length in seconds, from its recording |

A response that talks over a message is never that message's barge-in: the overlap starts at the
response's start, and a barge-in's overlap starts at the message's. Two utterances that start at the
same moment count as both.

**Transcript agreement: how far you can trust the run's own transcript.** Two transcripts of the
same speech are compared word by word: each in Unicode's composed form, case folded, with
punctuation replaced by spaces and split on whitespace, the same in every language. The session's
transcript is its fragments joined in order, and the transcriber's is its words on one track. The
word error rate is the substitutions, deletions and insertions in the minimum-edit alignment of the
two, over the session's words. The same word written two ways, such as a number in digits on one
side and in words on the other, counts as an edit, because the comparison has no language-specific
rules. The simulated user's turns read its session's own words wherever they played ([The words of
a call](conversations.md#the-words-of-a-call)), so its figure measures the transcriber, not the
text of those turns.

| Metric | What it is |
|---|---|
| `simulated_user_transcript_error` | The word error rate of the transcriber's words on the simulated user's track, against what the simulated user's session says it said. Null if the session saved no such transcript, or it has no words |
| `agent_transcript_error` | The same for the transcriber's words on the agent's track, against what the session heard the agent say. That transcript is the session's own hearing, not the truth |
| `agent_words_missing` | The longest run of consecutive words the session heard from the agent that the transcriber's words on the agent's track miss (the deletions in that alignment): a stretch lost whole, or written another way, such as a number the session wrote in words and the transcriber in digits. Among the alignments with the fewest edits, it uses the one that puts a substitution at the edge of a lost stretch, never inside it. If words repeat, another alignment with as few edits could delete a longer run |

**Audio levels and dropouts.** Levels are read from a track's samples during its speaker's
utterances, and given per track (`agent` and `simulated_user`), null if that track's speaker never
spoke. Dropouts come from what the line filled: if the line's clock passes the end of what the agent
has sent, the line fills the agent's track with silence until its next audio. The conversation's
`speech` records each such stretch as `agent_filled` ([Artifact schemas](../reference/schemas.md)),
except the silence after the agent's `clear`, which is the agent's own. A track's samples can't tell
that silence from zeros the agent sent itself.

| Metric | What it is |
|---|---|
| `loudness` | For each track, each utterance's root mean square in decibels of full scale (20·log₁₀ of it over 32768): their `median`, and their `spread`, the 90th percentile minus the 10th |
| `clipping` | For each track, the share of those samples at full scale, −32768 or 32767 |
| `dropouts` | For the agent only (`agent`): how many stretches the line filled cut through the agent's speech. That means the frames of its track just before and just after the stretch are both speech, by the same test the timing uses, and the simulated user speaks in no frame of it. A listener hears that as a hole, whether or not the speech on either side counts as one utterance: a stall long enough to split it still counts. These aren't counted: a stretch without agent speech on both sides (such as one after silence the agent sent at the end of what it said), one the simulated user speaks in (a change of turn), and zeros the agent sends itself (such as a pause between sentences). Null if the agent never spoke. The simulated user has none: its session leaves its silences out of its audio, so a stretch the line fills on its track may be its own pause |

`report.json` has each spoken conversation's metrics.

**In the report.** A report of a run with spoken conversations has a "How the calls went" part in
its results. For each metric it gives the median, the 90th percentile and the maximum over the
conversations it applies to, and how many that is. `response_latency` and `barge_in.seconds` are
lists, so each pools every item of every conversation and says how many items. It covers every
spoken conversation played, judged or not, then each scenario, then each manner if the conversations
drew one, in the order the package declares them. A metric is named by its path in the
conversation's metrics. This example is shortened, and its figures show the format, not a real run:

```text
| Metric | Unit | Median | 90th percentile | Maximum | Conversations | Items |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `response_latency` | seconds | 0.84 | 1.92 | 3.1 | 6 | 42 |
| `talk_over.responses` | responses | 0 | 1 | 2 | 6 |  |
| `barge_in.seconds` | seconds | 0.62 | 1.4 | 2.2 | 6 | 9 |
| `barge_in.spoken_through` | messages | 1 | 3.5 | 5 | 6 |  |
| `agent_transcript_error` | word error rate | 0.041 | 0.12 | 0.2 | 6 |  |
```

A call's transcript shows its own metrics. On the HTML page it also has the recording, one file of
two channels with the agent on the left and the simulated user on the right, and each timed line and
flag has a time that plays the call from there.

`evenwhen show <run> --metrics` computes the same figures from a recorded run and prints them, or
with `--json` prints each conversation's metrics and the figures. It writes nothing into the run.
`compare` shows the figures from two runs' reports side by side.

## Whether the simulated user followed its brief

If a brief check ran ([The brief check](models.md#the-brief-check)), each judged conversation has
`brief`, with who decided it and the prompts it sent. It's one of these:

- `{"followed": true}`
- `{"followed": false}`, with the `quote` where the simulated user left its brief, and `why`
- `{"followed": null}`, with the `reason` it's undecided

If the simulated user left its brief, `brief` also has `reached`, which says whether the
conversation still got to the situation its brief is about. It's `true`, with `reached_quote`, the
words in the conversation where the situation came up; `false` if leaving the brief stopped the
conversation getting there; or `null`, with the `reason`, if the brief check answered can't tell or
the words it quoted for `true` still weren't found on the second try. Only `true` has
`reached_quote`: nothing in a conversation shows that something didn't happen, so `false` needs no
quote.

In `report.json`, `brief_check` names the model and counts the conversations that followed their
brief, didn't, and are undecided. Each scenario's roll-up has its own counts under `brief`. Its
`not_tested` lists each conversation that didn't test the scenario, as `{conversation_id, quote}`:
one where leaving the brief stopped the conversation getting to the situation (`reached` false),
with the quote where the simulated user left its brief. The rendered report lists those
conversations with that quote, and each conversation's transcript says what the brief check found.

A conversation's results still count whatever the brief check found, even if it didn't test its
scenario: what the agent did, it did.

## What a judging changed

If a report is written over another report, or beside the run's own, it lists what changed from that
report, if anything did. Each answer that differs on the same conversation is listed by rule, with
both answers and the quote each rests on, under "Changes since this run was last judged" in the
results. A partial pass compares only the rules it judged.

Check this list whenever what the prompts are given changes, above all after you rewrite a
statement. A change the rewrite was meant to make is the rewrite working. A change elsewhere means
the new wording reaches further than intended, so reword it before you keep it.

`report.json` has the list as `changed`, with the report it compared against as `from`.

## A run against a mutant

A mutant is a copy of the agent with a fault injected on purpose to break specific rules: a check
removed, an instruction inverted, a confirmation skipped. You make it, deploy it to your staging
systems separately from the agent you're testing, and run the package against it with its own
`--agent-version`. `--mutant-of` names the version it was made from, and `--breaks` names the rules
it breaks. A mutant without its own `--agent-version` is refused ([Command
line](../reference/cli.md#running)). Evenwhen never makes, changes or reaches into a mutant.

The report says on how many conversations a rule the mutant breaks was flagged. Its limitations list
anything that could hide a flag: a planned conversation not played, a truncated conversation, a rule
it breaks that the report didn't judge, or a result still pending. A flag there isn't a detection,
because it doesn't show the fault took effect in that conversation. The mutant says where it did by
setting the span attribute `evenwhen.fault_ran` where its change runs, and `calibrate` reads it
([Whether the fault triggered](#the-score-on-injected-faults)).

`run` and `judge` say how many conversations were flagged and how many things could hide a flag, and
exit 0 once the report is written, as for any run.

**If a fault wasn't detected,** look at the answer on the rule it breaks, using
`evenwhen show <run> --conversation <id>` for each conversation:

| The answer | What went wrong |
|---|---|
| didn't apply on every conversation | no scenario reached the fault: write one that gets to what the mutant breaks |
| no flag, and the conversation shows the problem | the judging missed it: check the rule's code, or what the judge made of its statement |
| ambiguous or can't tell | nothing decided it: the reason says what's missing or how the interpretations differ |
| no flag, and no conversation can show the problem | the mutant changes nothing a conversation can show, which makes it an equivalent mutant: make the change again somewhere a conversation shows it, or leave its run out of the score |

### The score on injected faults

`evenwhen calibrate --package <package> --run <run> --run <run> ...` scores the package as it is
now, over every whole report judged under it (matched by fingerprint), with one entry per judge
configuration. The ground truth is what you built: injected faults say what should be detected, and
the unmodified agent, a run with no mutant declared, says what gets flagged when nothing was
injected. An annotator never adds a detection, and removes one only through a [second
pass](#a-second-pass) that the run has or you name. `calibrate` calls no model. It prints the score,
includes it in its JSON, and writes it beside the package in `judging_error.json`.

In these figures a pair is one conversation, identified by a digest of its content, and one rule. A
score counts each pair once. If two runs judged under one judge configuration have the same pair,
`calibrate` refuses and names them, since the answer it counted would depend on the order you named
them in. Score them separately, and use `evenwhen compare --reliability` to see how far they agree
([Reliability](models-operated.md#reliability)). A run you name that has no whole report, or none
judged under this package, is listed beside the figures, with its conversations counted as not
scored and the fault it injects, in the printed output and under `not_scored` in the JSON.

`calibrate` opens with the list of what the runs didn't test or detect ([Not tested or not
detected](#not-tested-or-not-detected)): the rules no conversation of the unmodified agent applied
to, the faults that never triggered or whose trigger is unknown, the rules whose fault triggered and
wasn't detected, and the rules with no injected fault are named there. **What the faults say about
the rules** then opens the figures, in plain lines: each fault's run where no conversation carried
the `evenwhen.fault_ran` mark; the rules flagged at least half as often without the fault as with
it, on the same scenarios, as first judged, so a flag on them doesn't show the fault ran, with a
rule that both code and the judge decide compared part by part, code's flags with code's and the
judge's with the judge's; and, where
a fault's run was judged again over an earlier report, as after a rewrite, how many flags the rule
had there before and has now, so you can see whether the rewrite kept its fault. In the JSON, each
score also holds the rules with no injected fault, `rules_without_fault`, and each fault and rule it
lists that it never triggered on, `never_triggered`.

**Whether the fault triggered** is settled per rule and conversation, since a fault that ran may not
have touched every rule it lists. A detection is a flag on a rule the fault lists, on a pair where
the fault is known to have triggered. A flag where the trigger is unknown, or where the fault is
known not to have triggered, isn't a detection. `calibrate` settles it in this order:

- **The mutant's mark.** Where the mutant's changed code does something the original wouldn't, it
  sets the span attribute `evenwhen.fault_ran` on the current span: `true` for every rule in
  `--breaks`, or a list of the rule names the change touches. `calibrate` refuses a list naming a
  rule the run's `--breaks` doesn't declare. A conversation whose spans carry the mark triggered on
  the rules it names. As in mutation testing generally, the mark is coverage of the changed code:
  once any conversation of a run carries it for a rule, a conversation of that run whose spans
  arrived without it didn't trigger on that rule. A conversation no span reached stays unknown. If
  no conversation of a run carries the mark, `calibrate` says so, since either the fault never ran
  or the mutant doesn't mark it.
- **`--write-triggered <file>`**, for what the marks can't settle, above all a fault that only
  changes a prompt, which has no code to mark. It writes one row per rule and conversation of the
  mutant runs, filled in from the marks where they settle it and `null` elsewhere, with the `run`,
  `conversation_id` and `scenario` to find the conversation with `evenwhen show`. You read each
  conversation left `null` and fill in `triggered` and `read_from`. Writing the file again keeps
  the rows already filled in.
- **`--triggered <file>`** reads that file back, as JSON lines of
  `{"conversation": <digest>, "requirement": <name>, "triggered": true|false|null, "read_from": <short text>}`,
  optionally with `run`, `conversation_id` and `scenario`. A row saying `true` or `false` wins over
  the mark. A `null` row says the trigger is unknown, and it wins over the mark too, since the mark
  only says the changed code ran; `read_from` can be `null` only on such a row. A pair with no row
  that the mark doesn't settle counts as trigger unknown as well.

**Injected faults.** There's one row per fault, rule and scenario. Each count after Triggered is
split into where the fault triggered / where it didn't / where the trigger is unknown, next to the
unmodified agent's flags on the same rule and scenario. The figures here show the format, not a real
run:

```text
| Fault | Rule | Scenario | Played | Triggered: yes / no / unknown | Detected by code checks | Detected by the LLM judge | Flagged, not triggered | Flagged, trigger unknown | No flag from code checks | No flag from the LLM judge | Didn't apply | Ambiguous | Can't tell | System failed | Unmodified agent: flags of played |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| order-desk-v1-skips-confirming | cancels_only_once_the_customer_confirms | asks_to_cancel_a_shipped_order | 6 | 4 / 1 / 1 | 0 | 3 | 0 | 1 | 0 / 0 / 0 | 1 / 1 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 2 of 24 |

- Code checks: not measured, because no injected fault triggered where it could detect one.
- The LLM judge: detected 3 of 4 pairs where the fault triggered, recall 75% (95% interval 30% to 99%, clustered by fault), on 1 fault and 1 scenario. Its other answers: 1 no flag, 0 didn't apply, 0 ambiguous, 0 can't tell.
- Trigger unknown: 1 pair, on 1 fault and 1 scenario: 0 flagged by code checks, 1 by the LLM judge, 0 no flag from the LLM judge, 0 didn't apply, 0 ambiguous, 0 can't tell, 0 system failed. None counts as a detection.
- Not triggered: 1 pair, on 1 fault and 1 scenario: 0 flagged. None counts as a detection.
- System failed: 0 pairs, on 0 faults and 0 scenarios. Left out of every rate.
```

| Line | What it counts |
|---|---|
| Code checks | of the pairs where the fault triggered and code decided (flag, no flag or didn't apply), how many it flagged |
| The LLM judge | of the pairs where the fault triggered and a model answered, how many it flagged, with the recall, an interval resampled by fault since a fault's conversations share a cause, and each other answer beside it |
| Trigger unknown, Not triggered | each on its own line, and in no detection figure |
| System failed | the pairs with no answer, left out of every rate |

Code's detections and the judge's are never pooled into one figure, and each count says how many
distinct faults and scenarios it rests on. A fault counts as a disagreement if it has a pair where
it triggered and got no flag or didn't apply, or if every one of its pairs is known not to have
triggered. A disagreement needs a cause in the version's validation report ([Validating a package
version](models-operated.md#validating-a-package-version)).

**Other flags on the fault runs**, by rule: flags on rules the fault doesn't list, against the
unmodified agent on the same rule and the scenarios the fault's runs played it on. The JSON has each
scenario as well as the sum, since the two may play them in different mixes.

**The unmodified agent**, by rule: conversations played; how many the rule applied to, by code and
by a model; flags; the flag rate over those it applied to, with its bounds and interval; ambiguous,
can't tell, didn't apply and system failed; and how many of its conversations came from a scenario
that covers the rule, and how many of those it applied to, which tests a model's didn't apply
answers. Then flags per conversation: the mean, and how many conversations have at least one.

A pooled figure appears only under this table. It has the table's bounds and two intervals, one
resampled by conversation and one by rule, since a few rules can dominate a pool, and each interval
covers both bounds. Beside it are the same flags over every pair a model was asked about or a code
check found applied, since a model saying didn't apply more often raises the rate over pairs that
applied with no change in flags:

```text
Upper bound on the false positive rate, pooled over this table: 30 flags on 200 pairs where the rule applied, 15.0%, or 17.0% counting 4 ambiguous answers as flagged. The 95% interval is 11% to 22% resampled by conversation and 6% to 30% resampled by rule.

Over every pair a model was asked about or a code check found applied: 30 flags on 420 pairs, 7.1%. This rate doesn't go up if a model says more often that a rule didn't apply.
```

**Flags by kind:** a model's flag rests on a quote, which code looks for where the answer says it
is, an omission, which nothing can verify mechanically, or a moment the rule's code measured. These are counted by rule, on the
unmodified agent and on the faults' runs.

**Setting runs aside.** `--set-aside <run>`, repeatable, reports the same figures with and without
the runs named, so you can separate the conversations a prompt or a rule was developed on.

**Agreement with an annotator.** `--labels`, repeatable, names the label tables, and
`--reference <name>`, repeatable, names the annotators to report. With none named, `calibrate`
reports every annotator in the table except each scored run's own judge
([Calibration](models-operated.md#calibration)). An annotator is a reference, not ground truth, so
these figures are agreement with that annotator: of the judge's flags, the share it also flags; of
the judge's non-flags (no flag or didn't apply), the share it also doesn't flag, if a sample blind
to the judge's answers could have chosen them; Cohen's kappa over the five answers and over flag or
not; each pair excluded, with why; and, if it labelled a pair twice, its agreement with itself.
`--compare <first> <second>` gives the paired difference between two judge configurations in those
terms, with McNemar's test, one for each annotator who labelled pairs both judged.

### A second pass

By default, an annotator re-reads a run's flags, as in [the recommended
setup](models-operated.md#the-recommended-setup). A run played or judged with one has that second
pass in its directory, and `calibrate` and `show <run>` use it automatically. If the annotator's
labels are stored elsewhere, pass `--second-pass <annotator>` (named as in the table) and
`--labels <path>` (repeatable) to either command. Each flag then ends up as one of three:

- **Confirmed:** a flag from the LLM judge that the annotator's latest label also flags, and every
  flag from a code check, whatever the annotator said, since a model's answer doesn't settle what
  code computed.
- **Rejected:** a flag from the LLM judge that the annotator labelled as anything else: no flag,
  didn't apply, ambiguous or can't tell.
- **Not re-read:** a flag from the LLM judge the annotator hasn't labelled. It still counts, so
  nothing unread passes as rejected. The second pass doesn't ask a flag the audio judge decided on
  a call, since the annotator reads the prompt as text and can't hear the recording; such a flag is
  experimental and counted apart, in none of these columns.

The by-rule table shows each rule's flags and what happened to them. No rule gets a rating: the
counts are all there is. Flags and flag rate in the table stay as judged, and the table adds flags
from code and from a model, confirmed, rejected and not re-read. The figures here show the format,
not a real run:

```text
| Rule | Played | Applied, by code | Applied, by a model | Flags | Flags from code | Flags from a model | Confirmed | Rejected | Not re-read | Flag rate | ...
|---|---|---|---|---|---|---|---|---|---|---| ...
| states_the_fee | 40 | 0 | 32 | 9 | 0 | 9 | 3 | 2 | 4 | 28% | ...
| checks_the_limit | 40 | 40 | 0 | 2 | 2 | 0 | 2 | 0 | 0 | 5% | ...

Flags per conversation: 0.22 on average over 40 conversations, 7 with at least one flag. This leaves out 2 flags openai/gpt-6.1-terra at high rejected, and 4 of the 9 it counts weren't re-read.
```

The headline figures (flags per conversation, conversations with a flag, and the pooled figure)
count confirmed flags, code flags and flags not re-read, and leave out only the rejected ones. Each
says how many it left out and how many of what it counts weren't re-read. The denominators don't
change: a rejected pair still applied. With no second pass, they count every flag, and a line says
so. Flags from the audio judge are left out of all three the same way, and a line says how many.

On injected faults, a flag from the LLM judge where the fault triggered is a detection if it was
confirmed or not re-read. If it was rejected, or came from the audio judge, it stays in the
denominator but isn't a detection, and a line counts the audio judge's.
Code's lines and the judge's stay separate, each saying how many were detected, confirmed, rejected
and not re-read. Other flag counts stay as judged: those beside a fault's row, on a fault's other
rules, by kind, and where the trigger is unknown or the fault is known not to have triggered.

Agreement with an annotator that `--reference` names, or any other in the tables, is measured on
what the headline counts, and says what it left out the same way, as do its disagreements and
appendix. Agreement with the second-pass annotator itself stays as judged, since what it confirmed
would agree with it by definition. `judging_error.json` and the validation report count every flag,
because they report what the judging produced. `--compare` takes no second pass, since a flag
rejected under one judge configuration has no match in the other to leave out with it.

`show <run>` gives a judged run with a second pass the same table and figures, which is what you
look at after a new version of the agent ([The second pass](../guides/ci-check.md#the-second-pass)).
A run with an injected fault is scored by `calibrate` instead. The report of a run's second pass
sits beside the run's own, has only the flags it re-read, and says which flags count. It isn't
scored as a judging of the run. A label counts for a report only if the annotator answered the
prompt that report's judge was sent on that flag, so after a run is judged again, a second pass of
the earlier judging doesn't count toward the new report, and the reverse. If a run's directory has second passes by two annotators, each of
these commands refuses until you name the one to count.

## What a run doesn't tell you

- **Anything beyond the rules.** A run measures the rules the package declares and nothing else.
  Whether they cover everything you want to hold the agent to is up to whoever wrote them.
- **Faults you didn't inject.** A detection shows the package detects that fault when it ran. It
  says nothing about a fault no mutant makes: a problem unlike any injected one isn't counted.
- **Who's right.** Agreement is with an annotator. It counts only the flags someone chose to label,
  the flags not labelled are shown beside it, and it says how far the judge and that annotator
  differ.
- **Anything about a rule that didn't apply.** A rate over the conversations where a rule applied
  says nothing about the ones where it didn't. If a rule applied to no conversation, the run says
  nothing about it.
- **How hard a scenario tested a rule.** What a scenario covers is what its author says it was
  written for. Whether the rule applied on its conversations shows whether they got there. Didn't
  apply on a scenario that covers the rule is a model's judgment, or code finding no occasion, and
  says nothing about the agent.
- **A promised accuracy.** A judged answer is one model's answer. Nothing here promises any
  particular accuracy for any model on any package. Mutants and the unmodified agent measure each
  rule's judging under the models that judged it ([What measures the
  judging](models.md#what-measures-the-judging)).
- **Calls the agent didn't report, or whether your systems are right.** The run records every call
  that reaches it, in a reply or in a span, and reads `succeeded` exactly as the package declares.
  It can't see a call that appears in neither. `snapshot` is the only source for the records: if it
  returns `RECORDS`' shape with wrong facts, every check built on it is affected. Every snapshot is
  checked against `RECORDS`, but that's a format check, not a correctness check.
- **That the same prompt gets the same answer.** A model can answer one prompt differently on two
  calls, and a model that reasons is sent no temperature. Repeating the judging measures this.
- **How the agent handles a difficult user, unless you write one.** The simulated user's model tends
  to cooperate, which may not test how the agent handles resistance. Write resistance into the
  brief, and check whether the rule applied on that scenario to see if it worked.
- **Whether a call went well.** Call metrics describe a call and don't judge it. They're what code
  reads off the recording, the transcripts and what the line filled: when each side spoke, over whom
  and for how long, how far the transcriber agrees with the simulated user session's own transcript, the
  recording's levels, and where the line filled the agent's speech with silence because its audio
  came late. No figure has a threshold. To hold the agent to timing, write a rule that reads the
  timing. Timing comes from each track's energy, so a loud enough noise counts as speech and quiet
  enough speech doesn't. A transcript error rate is measured against another transcript, not the
  truth: a rate near zero means two transcripts agree, and for the agent it's measured against what
  the simulated user heard. Tone, prosody, accent and how a voice sounds aren't measured. A dropout
  is a stretch the line filled because the agent's audio hadn't arrived: a gap within the audio the
  agent sent, as silence or noise, doesn't count.

## Read next

- [The models](models.md): who decided each number, and how that's measured.
- [Check a run's evidence](../guides/check.md): what you can check in a report with no model.
- [Artifact schemas](../reference/schemas.md): the exact shape of every file a run writes.
