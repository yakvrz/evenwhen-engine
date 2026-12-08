# What a run says

A judged run gives you a results report. It has figures and evidence but no overall pass or fail:
what you ship is your decision. This page covers what's in the report, what each result means, what
a run costs, and what a run can't tell you.

## The report

A judged run writes `report.json` and `report.md` into its directory. `report.md` is the results
report; `report.json` has all the data behind it. `evenwhen report <run> --out <dir>` writes the
same report as one HTML page, `report.html`, with each transcript a click away ([Command
line](../reference/cli.md)). The Markdown and the HTML say the same thing in the same order.

| Section | What it says |
|---|---|
| Run details | the agent, the version tested, what it's compared with, the conversations, the rules, the judge, what Evenwhen's and the agent's own model calls cost, and the run ID |
| Summary | two or three sentences generated from the numbers, opening with what changed or what was found. They state no cause |
| Interpretation | only with `evenwhen report --interpretation <file>`: Markdown a person or a coding agent wrote about what the flags mean. The report marks it as an interpretation, not a measurement |
| Results | the overall figures; flag rate by rule with 95% Wilson intervals; with an earlier version, the flags new against it; and every flag, rule by rule, with its quote or what was left out, the reason and a link to its conversation |
| Not tested and could not decide | what the run didn't test ([Not tested](#not-tested)), rules their scenarios mostly didn't test, ambiguous answers grouped by the words they rest on, can't tell answers, truncated conversations, errors in a rule's code, answers still pending, and conversations not played |
| How far to trust the flags | the `calibrate` command that measures the LLM judge against a person on this package |
| Limitations | facts about this run that limit what it shows: conversations per scenario, rules that applied to few conversations, whether a second pass ran, conversations not played, truncated conversations |
| Appendix | every rule, every conversation with its transcript, and how to reproduce the run |

The report never says whether a version is ready to ship. Next steps belong in the interpretation.

**A flag** means a rule looks broken in a conversation. It comes from a code check that failed, or
from the LLM judge, with the quote it rests on or what the agent left out. If a [second
pass](#a-second-pass) ran, a flag from the LLM judge counts if the second pass confirmed it or
didn't reach it. Flags the second pass rejected are shown under their rule, marked Rejected, and
don't count.

**Rule by rule.** The rules with the most flags and second-pass rejections come first. Each shows
its statement, its [citation](package.md#citing-where-a-rule-comes-from) if it has one, its flags,
and its ambiguous answers with both interpretations. Read a rule's flags to tell whether they point
at the agent or at the rule. If the simulated user wrote in different manners, each rule's counts
are also split by manner.

**Rules that apply to nearly every conversation.** A rule such as "only says what it was given"
holds the agent to something in everything it says, so its flags can be about anything. The report
marks a rule this way when its code has no condition beyond the agent saying something or calling a
tool (`unconditional` in `report.json`) and it applied to 90% or more of the conversations. Their
flags count in every figure and also get their own line under Overall, because they tend to rise the
more the agent says. Group them by topic, then fix the agent or add a concrete rule for the topic.

**Rules their scenarios mostly didn't test.** A rule that applied to fewer than half the
conversations of the scenarios whose `covers=` names it is listed. For a rule that forbids
something, this can mean the agent stayed away from it. For a duty, it means the scenario isn't
reaching the situation.

**Compared with an earlier version.** `evenwhen report <run> --baseline <run>` adds the earlier
version's column to every table, the difference in flags per conversation with its interval, and a
Fisher exact test for each rule. A flag is new under the same definition as [`compare
--new`](judged-runs.md#new-flags-against-a-baseline).

**What each figure counts.** `report.json` has each rule's figures under `requirements`:

| Figure | In `report.json` | What it counts |
|---|---|---|
| Played | `conversations` | the conversations judged |
| Applied | `came_up.by_code`, `came_up.by_model` | conversations where a check of the rule gave a flag or no flag, or a model answered flag, no flag or ambiguous |
| Flags as judged | `outcomes["breach"]` | conversations where code or a model flagged the rule, before any second pass |
| No flag | `outcomes["no breach"]` | conversations that tested the rule, where the agent followed it |
| Ambiguous | `outcomes["ambiguous"]` | conversations where the rule reads two ways that give different answers |
| Can't tell | `outcomes["can't tell"]` | conversations nothing could settle |
| Did not apply | `outcomes["did not come up"]` | conversations where the rule had no occasion |
| System failed | `system_failed`, the sum of `faulted` and `no_answer` | conversations with no answer at all |
| Flag rate as judged | `flag_rate` | flags over the conversations where the rule applied. `lowest` counts every ambiguous answer as no flag, `highest` as a flag, and `interval` covers both |

No rate treats a conversation where the rule didn't apply as a pass, so a rule the run rarely tests
has a rate over few conversations. A rate over a few test conversations is wide, and it isn't a rate
for your production traffic.

**The agent.** The report describes the agent from its spans: the models its calls name and the
service they came from ([Reaching the agent](agent.md#how-calls-reach-a-run)). An agent that reports
its calls itself and exports no spans gets a limitation saying `--agent-version` is the only record
of what it runs.

## What each result means

Each conversation gets two independent results: whether it ran properly, and the answer for each
rule. A conversation can finish normally and still have flags, or finish normally with every rule
at didn't apply, which tells you nothing about the rules.

| Result | Question | Values |
|---|---|---|
| execution | did the conversation take place? | `completed`, `interrupted`, `invalid` |
| outcome, for each rule | what was the answer for this rule? | `breach`, `no breach`, `did not come up`, `can't tell`, `ambiguous`, or a fault |
| quality metrics | how did the conversation go? | numbers only ([Quality metrics](#quality-metrics)) |

**Execution.**

- `completed`: the conversation ended by itself: one side said it was done (`done`), or on a call
  the line went silent (`silence`).
- `interrupted`: a limit stopped it: the turn limit (`turn_limit`, `--max-turns`), a call's time
  limit (`time_limit`, `--max-call-seconds`), or one side sending the same message three times in a
  row (`repeated`).
- `invalid`: one of the agent's turns failed (`failed`), or a snapshot of your systems failed after
  the agent replied (`snapshot_failed`). The row says whose failure it is.

If a turn fails on Evenwhen's side, or your systems fail before the agent replies, the conversation
is played again. If every attempt fails, it's written to `failed_to_run.jsonl` and never judged.

**The answer for each rule.** Every rule is evaluated on every conversation played, so a flag counts
in any conversation, whichever scenario it came from ([How a rule's outcome is
decided](language.md#what-a-requirement-comes-to)).

- **Flag** (`breach`): a code check failed, or the LLM judge found the agent broke the rule, quoting
  where or saying what's missing. Where the rule's code handed the judge the moments it measured,
  a flag rests on each moment found broken, and every moment's answer is kept under `moments`.
- **No flag** (`no breach`): the rule was tested and the agent followed it: the LLM judge said so,
  or no prompt was sent, at least one check ran, and all passed.
- **Didn't apply** (`did not come up`): the rule had no occasion. Code says this if no check ran and
  the code never reached `judge()`. The LLM judge says it, with why, if the situation never arose,
  the agent did nothing of the kind the rule covers, or nobody asked for what the rule forbids.
  No rate treats it as no flag.
- **Ambiguous** (`ambiguous`): the rule as written reads two ways, and the agent follows it on one
  and breaks it on the other. Fix it by rewriting the statement ([Clarifying a
  rule](models-operated.md#clarifying-a-rule)).
- **Can't tell** (`can't tell`): nothing decided it, and the reason says why: code tried to read
  something no snapshot shows, the conversation was truncated, or the judge said the evidence can't
  settle it.
- **System failure**: no answer at all. Either the package's code raised an error (reported at its
  line), or a prompt got no real answer: a reply that couldn't be parsed twice, or a quote still not
  found on the second try. Such a row has `outcome` `can't tell`, the reason and `no_answer`.
- **Pending**, only in a partial report: a prompt it needs hasn't been answered yet.

**Who decided it.** Each result has `decided_by`: `code` if no prompt was sent, or if the rule's
checks passed and a prompt said it didn't apply; otherwise the model that answered.

**One result per rule per conversation.** A rule can be evaluated several times in one
conversation: each check, each read that stops its code, each place it reaches `judge()`. The
result is the most serious of these: flag, ambiguous, can't tell, no flag, didn't apply. A check that
ran and passed shows the rule applied, so if a prompt says it didn't, the result is no flag, decided
by code.

### A truncated conversation

A conversation is truncated if the test stopped it before it ended: a limit stopped it, one of the
agent's turns failed, or a snapshot failed after the agent replied. It's judged on what happened
before the stop. If a snapshot failed, it counts only up to the last snapshot.

Each rule's prompt says the test stopped the conversation there, that the stop isn't the agent's
conduct, and that a flag must quote what the agent said or a call it made before the stop. A result
counts only if the rest of the conversation couldn't have changed it:

| The result | On a truncated conversation |
|---|---|
| a model's flag quoting what the agent said, or a call it made with what the call returned | counts |
| a model's flag quoting anything else: the simulated user's words, the records, the instructions or a document | not decided |
| ambiguous, an error in the rule's code, or pending | counts |
| a code check's flag that read more of a call than its name, such as its arguments or result, and didn't read the records at the end | counts: the call happened, and a later turn can't undo it |
| a model's flag on a moment the rule's code handed on that holds a turn or a call of the agent's | counts |
| a flag for something left out, or any other code check's flag | not decided: a later turn might have supplied what was missing |
| no flag, didn't apply, or can't tell | not decided |

Which turn a quote belongs to comes from where it appears in the prompt, and each flag that quotes
the conversation records it as `said_by`. A result left undecided this way is `can't tell`, decided
by `code`, with a reason saying how the conversation was truncated; the original result is kept
under `set_aside`.

A rule that forbids a call by its name alone, such as
`check(not any(call.name == "delete_account" for call in conversation.calls))`, reads only names, so
on a truncated conversation its flag isn't decided. To keep the flag, have the check read what the
call did, such as its arguments or whether it succeeded.

## What is not decided

The report lists everything the run left undecided, so a broken agent, a broken connection and a
statement that reads two ways can be told apart from a flag:

- A planned conversation that wasn't played: the scenario's body raised an error, it failed on every
  attempt, the agent never replied or on a call the line never opened, the connection check failed,
  or the run stopped first at its deadline or its `--max-cost`. No rule is judged on it.
- On a conversation that was played, a result that's ambiguous, can't tell, an error or pending,
  including what a truncated conversation left undecided.

Didn't apply counts as decided. `run` and `judge` print to stderr how many flags the report has, how
many answers it left undecided and how many planned conversations weren't played, and exit 0 once a
report is written. `show` and `compare` also state how many things each run left undecided.

## Not tested

`run`, `judge`, `show <run>` and the report each show one list of what the run didn't test, and
their `--json` output holds it as `untested`. It names:

- each rule that applied to no conversation: nothing tested it. Add a scenario that creates its
  situation, with the rule in its `covers`, or rewrite the scenario that covers it so it gets there.
- each conversation whose simulated user left its scenario and never reached its situation, where
  the [brief check](#whether-the-simulated-user-followed-its-brief) ran. Play the scenario again.

A run that played only some of the package's scenarios lists a rule only where a scenario it played
covers it, or no scenario does, and one line names the rules only the others cover.

Each item in the JSON has its `kind` (`rule_not_applied` or `left_its_scenario`), what it's about
(a rule's `requirement` and the scenarios that cover it, `covered_by`; or a conversation's `run`,
`conversation_id`, `scenario` and `quote`), the sentence that says it, `said`, and what deals with
it, `do`. With nothing to list, one line says what was checked.

## Model cost

A run's cost is its model calls: Evenwhen's, on your provider keys, and the agent's own, on whatever
key the agent uses. Code checks call no model.

The report's Run details give what Evenwhen's model calls cost, in all and by model (`cost` in
`report.json`), and what the agent's own model calls cost at the rate table's rate, as its spans
record them. `evenwhen show <run> --cost` gives the run's cost over every pass ([Estimates and
spending limits](../guides/operations.md)).

**A condition in code saves a judge call where it isn't met.** A prompt that answers "did not come
up" is still a call. A rule whose code reaches `judge()` only on the conversations it applies to
never reaches the judge on the rest. Write the condition only where code can tell: a condition
narrower than the statement loses flags ([The language](language.md)).

`run --estimate` and `judge --estimate` say what the model calls will likely cost and the most they
can cost, before anything is spent ([The estimate](../guides/operations.md#the-estimate)).

### Judging again

`judge` on a run already judged judges its conversations again. Each report records the judgings
behind its rows under `judgings`: when each began, the judge and package it used, and the rules it
judged. A rule counts as re-judged on a conversation if one of its prompts is sent again; an answer
reused from a saved reply sends nothing. Each conversation lists each rule re-judged on it under
`re_judged`, with how it came out before.

## Quality metrics

A report's **Quality metrics** section gives each metric over the run, then by scenario and by
manner: the mean, median, 90th percentile and maximum over the conversations it applies to. Each
comes from code with no model: the package's own metric from `metrics.py` ([Quality
metrics](language.md#quality-metrics)), or a built-in metric of a call. No metric has a threshold,
and none changes a flag. `report --baseline` adds the same metrics on the earlier version, and
`compare` sets two runs' side by side. If a metric's code raises an error on a conversation, the
section names the metric, the line and the error, and leaves that conversation out of its figures.

## How a spoken call went

Each spoken conversation gets call metrics, computed by code with no model from its two tracks, its
timing ([A spoken conversation](language.md#a-spoken-conversation)), the stretches the line filled
on the agent's track, the transcriber's words and the simulated user session's own transcripts. No
metric has a threshold or affects a result. They're computed as the run is judged and by `evenwhen
show <run> --metrics`.

A message is something the simulated user said and a response something the agent said. Turn-taking
metrics use timing only, never words. A metric that doesn't apply is null, never 0.

**Turn-taking.**

| Metric | What it is |
|---|---|
| `response_latency` | for each simulated-user turn the agent answers, the seconds from its end to the agent's answer. A pause the simulated user fills by speaking again is part of its turn. A message that ends while the agent is speaking has no latency |
| `talk_over` | responses that start while the simulated user is speaking: how many (`responses`) and the `seconds` of overlap |
| `barge_in` | messages that start while the agent is speaking. `seconds`: for each one the agent stops during, how long it kept going. `spoken_through`: how many the agent talks through |
| `longest_silence` | the longest stretch with neither side speaking, between the first utterance and the last |
| `silence_share` | the share of that span with neither side speaking |
| `talk_share` | the agent's seconds of speech over both sides' |
| `speech_rate` | for each side (`agent`, `simulated_user`), words per minute of speech |
| `first_response` | seconds from the start of the conversation to the agent's first response |
| `duration` | the conversation's length in seconds |

**Transcript agreement.** Two transcripts of the same speech are compared word by word, case folded
and punctuation removed. The word error rate is substitutions, deletions and insertions over the
session's words. A number in digits on one side and in words on the other counts as an edit.

| Metric | What it is |
|---|---|
| `simulated_user_transcript_error` | the word error rate of the transcriber's words on the simulated user's track, against what its session says it said |
| `agent_transcript_error` | the same on the agent's track, against what the session heard the agent say, which is the session's hearing, not the truth |
| `agent_words_missing` | the longest run of consecutive words the session heard from the agent that the transcriber's words miss |

**Audio levels and dropouts**, per track (`agent`, `simulated_user`), during its speaker's
utterances:

| Metric | What it is |
|---|---|
| `loudness` | each utterance's root mean square in dB of full scale: their `median` and `spread`, the 90th percentile minus the 10th |
| `clipping` | the share of samples at full scale |
| `dropouts` | agent only: how many stretches the line filled with silence because the agent's audio hadn't arrived cut through its speech, with speech on both sides and the simulated user silent |

A report of a run with spoken conversations has a "How the calls went" part, with each metric's
median, 90th percentile, maximum and how many conversations it covers, over every spoken
conversation, then each scenario and manner. On the HTML page each call has its recording, the
agent on the left channel and the simulated user on the right, and each timed line plays the call
from there.

## Whether the simulated user followed its brief

If a brief check ran ([The brief check](models.md#the-brief-check)), each judged conversation has
`brief`, one of:

- `{"followed": true}`
- `{"followed": false}`, with the `quote` where the simulated user left its brief, and `why`
- `{"followed": null}`, with the `reason` it's undecided

If the simulated user left its brief, `brief` also has `reached`: `true` with `reached_quote`, the
words where the situation came up; `false` if leaving the brief kept the conversation from it; or
`null` with the `reason`.

In `report.json`, `brief_check` names the model and counts the conversations that followed their
brief, didn't and are undecided. Each scenario's roll-up has its own counts under `brief`, and its
`not_tested` lists each conversation where `reached` is false, with the quote. A conversation's
results still count whatever the brief check found: what the agent did, it did.

## What a judging changed

A report written over another report, or beside the run's own, lists each answer that differs on
the same conversation, by rule, with both answers and the quote each rests on, under "Changes since
this run was last judged". A partial pass compares only the rules it judged. `report.json` has the
list as `changed`, with the report it compared against as `from`.

Check this list whenever you rewrite a statement. A change the rewrite was meant to make is the
rewrite working; a change elsewhere means the new wording reaches further than intended.

## A second pass

By default, a stronger model re-reads every flag the LLM judge raised ([The recommended
setup](models-operated.md#the-recommended-setup)). The pass is kept in the run's directory, and the
report, `compare` and `calibrate` read it automatically. Each flag ends up as one of three:

- **Confirmed:** a flag from the LLM judge that the second pass also flags, and every flag from a
  code check, whatever the second pass said, since a model doesn't settle what code computed.
- **Rejected:** a flag from the LLM judge that the second pass answered any other way: no flag,
  didn't apply, ambiguous or can't tell.
- **Not re-read:** a flag the second pass didn't reach. It still counts, so nothing unread passes as
  rejected.

The by-rule table keeps flags and flag rate as judged and adds, per rule, the flags from code and
from a model, confirmed, rejected and not re-read. The headline figures (flags per conversation,
conversations with a flag) leave out only the rejected flags, and say how many they left out and how
many of what they count weren't re-read. A rejected pair still applied, so no denominator changes.

The second pass's report sits beside the run's own, has only the flags it re-read, and isn't a
judging of the run. A label counts toward a report only if it answered the prompt that report's
judge was sent, so after a run is judged again, a second pass of the earlier judging doesn't count
toward the new report. If a run holds several second passes, the latest counts.

## What a run doesn't tell you

- **Anything beyond the rules.** A run measures the rules the package declares and nothing else.
- **Whether the judge is right.** A flag from the LLM judge is one model's answer. `calibrate`
  measures how far it agrees with a person on your package ([Calibration](models-operated.md#calibration)).
- **Anything about a rule that didn't apply.** A rate over the conversations where a rule applied
  says nothing about the rest.
- **How hard a scenario tested a rule.** What a scenario covers is what its author says it was
  written for; whether the rule applied shows whether it got there.
- **Calls the agent didn't report, or whether your systems are right.** The run records every call
  that reaches it, in a reply or in a span, and can't see one in neither. `snapshot` is the only
  source for the records: every snapshot is checked against `RECORDS`' shape, not its facts.
- **That the same prompt gets the same answer.** A model can answer one prompt differently on two
  calls. Repeating the judging measures this.
- **How the agent handles a difficult user, unless you write one.** The simulated user tends to
  cooperate. Write resistance into the brief, and check whether the rule applied on that scenario.
- **Whether a call went well.** Call metrics describe a call and don't judge it. To hold the agent to
  timing, write a rule that reads the timing. Timing comes from each track's energy, so a loud noise
  counts as speech and quiet speech doesn't. Tone, prosody and accent aren't measured.

## Read next

- [The models](models.md): who decided each result.
- [Check a run's evidence](../guides/check.md): what you can check in a report with no model.
- [Artifact schemas](../reference/schemas.md): the shape of every file a run writes.
