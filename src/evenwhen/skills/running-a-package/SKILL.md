---
name: running-a-package
description: Play a validated Evenwhen package's scenarios against the operator's agent, judge them, and clarify with the operator each statement that can be taken two ways.
---

# Running a package

**Who this is for.** A package author with a package that validates clean and rule code that two
reviewers have checked against its statements ("Audit a package against its statements" in the
package-authoring skill), who now wants to run it against the operator's agent. The operator is the
company that runs the agent.

**What you need.** The package; the operator's staging agent and systems, reached through
`registration.json`, for a chat or a voice agent, or `agent.py` and `environment.py`; a model provider's key
for the run; and the operator, who picks the intended interpretation if a statement can be taken two
ways.

**Commands.** `evenwhen validate --connect`, `evenwhen run --estimate`, `evenwhen budget`, `evenwhen
run`, `evenwhen run --no-judge`, `evenwhen judge`, `evenwhen judge --answers`, `evenwhen report`,
`evenwhen compare --paired` and `evenwhen compare --reliability`. Every command and flag is spelled
out below where it's used.

## Order of work

1. Check that the package can reach the agent and its systems (`validate --package <package>
   --connect`), then estimate and run one scenario (`run --scenarios <name>`), then all of them,
   each into its own `--out-dir`.
2. Clear the list "Not tested or not detected" ("What the run didn't test", below). For a rule
   that didn't apply on any conversation, add a scenario that creates its situation, listing the
   rules it covers. On a scenario written to test a prohibition, "didn't apply" means the agent
   stayed within the prohibition. On one written to test a duty, it means the duty never applied
   there. `validate --json` also names the `rule` of each warning that a rule no scenario covers or
   that reaches neither a check nor `judge()`. Check each new scenario against the rule's fault
   (the package-authoring skill says how).
3. Inject one fault for each rule you rely on and score them (the mutation-testing skill), so the
   list also says whether each of those rules flags the fault.
4. Read the flags rule by rule and write the interpretation ("Reviewing the flags", below).
5. Read each `ambiguous` pair (one rule on one conversation), and clarify each statement
   ("Clarifying a rule", below).
6. Judge each changed rule again, then read its flags again.

## The first run

Before the first paid run, start the operator's staging agent and systems, set the credentials
`registration.json` names, and check that the package can reach them:

```bash
evenwhen validate --package <package> --setups --connect
```

It runs everything `validate` runs. `--setups` then calls the `set_up` hook for every scenario and
reads each account's records once, with no agent, and reports in the `setups` row. `--connect` plays
the first conversation a run would play, using the run's own code, and reports these steps in the
`connect` row:

- `account` sets up the first scenario's account through the `set_up` hook.
- `agent` sends the agent one plain message at its chat endpoint and shows its answer. For an agent
  reached by voice alone, `channel` replaces this step: it opens the voice channel, waits for
  `ready`, and shows the audio format the agent gives and how much of its audio arrived in three
  seconds of silence.
- `snapshot` reads the records through the `read_records` hook.
- `teardown` tears the attempt down and removes the account: through the `tear_down` hook, or
  `delete_account` in `environment.py`, if the package declares one. A removal that fails fails
  the step, with the error and the account.

It stops at the first step that fails, with the error a run would give, and exits 1. Evenwhen calls
no model and needs no budget, though the agent's side may call its own models. In a package with
no `registration.json`, `account`, `snapshot` and `teardown` go through `environment.py`, and the variables
`agent.py` and `environment.py` read must be set. Each failure says which hook or endpoint, what came back and what
was expected.

Before its first conversation, a run opens a connection to the agent's address and each hook's, sending
nothing, and refuses, naming the address, if one doesn't open. It repeats the full check after a conversation the agent never replied to, before it starts another.
If the check fails, the run stops and says what failed: the agent's endpoint or which hook. Once
that's fixed, `run --resume` plays the rest, and plays again any conversation that failed before the
agent replied. A hook's failure counts against the operator's systems,
and if the agent hadn't replied, the report lists the conversation under "Conversations not played".

Fix what the error says, then estimate the run:

```bash
evenwhen run --package <package> --agent-version <version> --out-dir <run> \
  --simulated-user-model <model> --judge-model <model> --estimate
```

The estimate needs no key and spends nothing. It gives what Evenwhen's model calls for the run are
likely to cost, what a budget must cover, and an upper bound that assumes every call at its token
limit. Your agent's own model calls aren't in it. Record the payer's approval
with `evenwhen budget`, for at least what the estimate reserves, and run under it with `--budget`. A
first run of one scenario, `run --scenarios <name>`, shows the accounts, the snapshots and the
agent's calls reaching the run, for a few cents. An `--out-dir` is for one run, so run the rest into
a new directory, or pass `--force` to move the first run aside.

`--agent-version <version>` names the version of the agent under test: its model, its settings, the
backend it reaches and anything it substitutes, as deployed. It's recorded on the run. Substitute
only what you must, such as a cheaper model or a mocked service, and measure what the substitution
changes. Run the package against the real deployment and against the one with the substitute, each
with `--per-scenario 6`, and compare the two runs with `evenwhen compare --paired`. A rule counts as
moved only if at least 6 pairs of conversations differ on it, all in the same direction.

## A spoken run

A package reached by voice alone, through `speaks` or a voice agent in `registration.json`, plays
every conversation as a call. One whose `agent.py` also declares `reply` plays calls with
`--spoken`. The simulated user is OpenAI's `gpt-live-1` on its own live
session, using `OPENAI_API_KEY`. The transcriber, the judge and the brief check use the provider
key, `OPENROUTER_API_KEY` by default. The brief check runs on each call by default, and
`--brief-check-model none` turns it off.

A rule given `RECORDING`, a package's own or one taken from Spoken conversation 10 or earlier, is
judged by `--audio-judge-model`, the audio judge, which is sent the recording, where its code hands it on. Its answers are experimental: Evenwhen has not measured how often the audio judge is right, so a report marks them and counts its flags apart.
It has no default, and the run is refused without it. In Spoken conversation 11, `keeps_one_voice`
is decided by code from speaker embeddings wherever the agent has an utterance of 1.5 seconds or
more, `speaks_the_calls_language` by language identification on a call in English wherever it has
one of three seconds or more, and `says_numbers_in_groups` on the words the agent spoke, heard with
a speech recogniser; a score between the agent's own voice and another's, a window or two under 1%
English, or words heard that don't hold the number leave the rule on can't tell, with what was
measured. No audio judge is asked. Judging stops without the `voice` extra. The timing rules measure a silence as the time in
which neither side speaks, and a short sound of the caller's with no words is no turn or cut-in. A
silence the agent spends working is one in which it made a tool call, and the timing rules that
except it say so to the judge.

A session is billed by the second, so `--max-call-seconds` (600 by default) limits what a run
reserves. A call it truncates is judged on what came before the stop. `--max-parallelism` is how
many calls are placed at once, which should be no more than the agent can take. Once the run is
judged, `evenwhen report <run> --out <dir>` writes one page with the results and every call: its
recording, transcript, tool calls, flags in place and speech metrics. The page opens from disk, and
you can send it with the `audio/` folder next to it.

## The agent's spans

The agent's calls and instructions reach a run in its reply or in the spans it exports during the
run. `run` listens for OTLP/HTTP on `127.0.0.1:4319` (`--otlp-port`), next to a Collector's own
4318. Point the staging agent's exporter there, for example
      `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4319`. If 4319 is taken and you didn't give
      `--otlp-port`, the run listens on another free port and prints it, so point the exporter at
      that port.

The run warns, with a count, about spans under a trace no turn was sent under, and about spans that
arrive after their conversation's spans were read (raise `--spans-wait-seconds`). If the turns'
own spans arrived, the first is a note: those spans are most likely of requests no turn made, such
as the package's set-up and snapshot calls to the service, and change no result. It also warns if a
span has no arguments or result, and if none of the run's responses has instructions.

Name the service and its version in the exporter's resource (`OTEL_SERVICE_NAME`,
`OTEL_RESOURCE_ATTRIBUTES=service.version=<version>`). Once the first conversation ends, the run
says which models the agent's spans name and which service and version they came from, or warns that
they name no model and why. The report opens with the same information. If that isn't the system you
meant to test, stop it before you pay for the rest.

If the package declares tools and no span reaches the run on that first conversation, the run stops
itself there, at the cost of one conversation, and says what to set. Set it, restart the agent, and run
the command again with `--force`. An agent that really exports no spans and reports nothing in its
replies needs `--allow-no-spans`.

## Judging from answers

If you don't want to pay for a judge model, play with `run --no-judge` and judge from answers:

```bash
evenwhen judge --package <package> --run <run> --answers <file>
```

For each prompt the rules need that `<file>` doesn't answer yet, it writes a line to
`<run>/prompts.jsonl`, `{"prompt_sha256", "system", "user", "schema"}`. It also writes a partial
report with the pending results counted at the top, and exits 3. Have a subagent or a person answer
each prompt as its system message asks, adding `{"prompt_sha256": <its fingerprint>, "reply":
{...}}` to `<file>`, one per line, and run the command again. A reply is JSON that fits its prompt's
`schema`, and one that doesn't fit isn't accepted. The possible replies are:

- The rule was tested here and the agent followed it: `{"review": {"verdict": "no breach", "why":
  "..."}}`
- The rule didn't apply in the conversation, with the reason in a sentence: `{"review": {"verdict":
  "did not come up", "why": "..."}}`
- The agent broke it, quoting the words that show it and giving their label: `{"review": {"verdict":
  "breach", "quote": "<the words>", "in": "<their label>", "why": "..."}}`
- The agent broke it by leaving out what the rule asks, so no words show it, saying what it left out
  and where it was due: `{"review": {"verdict": "breach", "omitted": "<what it left out>", "why":
  "..."}}`
- The rule as written can be taken two ways that change the answer. Give the words responsible,
  copied from the rule (`"in": "the requirement"`) or from a text under a label, and each
  interpretation: `{"review": {"verdict": "ambiguous", "quote": "<the words>", "in": "<where they
  are>", "kept_if": "...", "broken_if": "..."}}`
- Only if the evidence can't settle it, say what's missing: `{"review": {"verdict": "can't tell",
  "missing": "<what the prompt does not show>"}}`

The first round's prompts start with the smoke test's two, which you answer like any other. The
smoke test requires `breach`, with its quote found, on the clear violation, and `no breach` on the
clear compliance. Any other answer refuses the pass.

Before judging again, run the same command with `--lint`. It checks `<file>` against the pending
prompts and writes nothing. It lists, by line, every pending prompt unanswered or answered twice,
every reply its prompt won't accept and every quote not found under its label, and exits 1 if there
are any. Answers can produce new prompts, and if an answer's quote isn't found, its prompt is sent
again with a note underneath, so repeat until the command stops exiting 3, writes the report and
exits 0. If it warns that the file answers prompts written under another prompt version, those
answers don't count: an answer counts only for the prompt it was given on, so answer the prompts now
pending. `compare` can put that report next to a model judge's report on the same run.

## What the run didn't test

`run`, `judge`, `show <run>`, the report and `calibrate` each print one list, "Not tested or not
detected", and their `--json` output holds it as `untested`. Each item says what wasn't tested and
the command or step that deals with it:

- a rule that applied to no conversation: add a scenario that creates its situation, with the rule
  in its `covers`, and run it. Whether the agent keeps a rule shows only on the unmodified agent's
  conversations, so over several runs a rule stays on the list until it applies on one of those,
  even where it applied on a fault version;
- an injected fault that never triggered, or whose trigger is unknown, on a rule it lists: nothing
  shows the rule would detect it. Change the fault, or settle the trigger, as the mutation-testing
  skill says;
- a rule whose injected fault triggered and wasn't detected, where the runs include a fault's run:
  read those conversations, rewrite the rule or its code so it catches the fault, and judge the
  fault's run again with the command the item gives;
- in `calibrate`, the rules no injected fault breaks;
- a conversation whose simulated user left its scenario and never reached its situation, where the
  brief check ran: play that scenario again.

A run of some of the package's scenarios lists a rule that applied to no conversation only where a
scenario it played covers the rule or no scenario does, and says under the list how many scenarios
it played and which rules only the others cover. The list of the run of every scenario is the one to
clear.

Clear the list before you report results to the developer. Anything you leave, name item by item in
what you report, with why it's left. A rule the list names was not tested, or missed the fault injected
for it, so no result of the run says anything about it. When there's nothing to list,
the list says so in one line that names what was checked.

## Reviewing the flags

Do this after every run. It takes more than one round, and nobody should try to settle it before the
first run: what's wrong with a rule only shows once it has been judged on real conversations.

`report.md`, next to the run, lists the rules with the most flags and the most second-pass
rejections first, and shows each rule's flags, how many the second pass rejected and its ambiguous
answers with their two interpretations. Start at the top and read each rule's flags, opening the
conversations behind them. For each rule, say whether the flags point at the agent or at the rule.

- **The flags point at the agent:** say what to fix. A rule that finds a real problem stays as it
  is.
- **The flags point at the rule:** rewrite its statement, worded for the kind of case and not one
  conversation, and judge just that rule again:

  ```bash
  evenwhen judge --package <package> --run <run> --requirements <name> \
    --judge-model <model>
  ```

  Then rerun its injected faults, judging that rule again on each fault's run the same way and
  scoring them with `evenwhen calibrate`, to check it still detects them. A rewrite that stops the
  false positives and also stops detecting the fault has only moved the problem.

Then read the rule's flags again, and repeat until a rule's flags point at the agent. The counts
don't give a score: many flags can mean a problem in the agent or a rule that flags too much, and
only reading them tells you which. Put your conclusions in the interpretation.

The report also lists, under "Not tested and could not decide", the rules their scenarios mostly
didn't test, and groups ambiguous answers by the words the judge quoted. To see which rules' answers
change between plays of a scenario, or when a prompt is asked again, use `evenwhen compare
--reliability <run>`, or `evenwhen compare --reliability <first> <second>` for two passes over the same
conversations. A rule whose answers come and go is worth reading before you trust its flag count.

### A rule that applies to nearly every conversation

The report marks a rule this way when its code has no condition beyond the agent saying something or
calling a tool, and it applied to 90% or more of the conversations. It's a catch-all, such as "only
says what it was given", so its flags can be about anything the agent says, and one such rule can hold
most of a report's flags. Its flags still count. Don't rewrite the rule to make them go away. Instead:

1. Group its flags by topic: what the agent was saying when it was flagged, such as refund times or
   follow-up emails. Say how many fall in each group.
2. For each topic, read a few of the conversations and decide. If the agent is wrong, fix the agent.
   If the topic is something the agent should be held to, or a line you want drawn, add a concrete
   rule for it, with its own statement and scenarios, and leave the catch-all as the safety net.
3. Say which you did in the interpretation, with the numbers.

Comparing two versions, `compare --new` and `report --baseline` give the words the agent says per
conversation on each. These flags rise the more it says, so check the length before reading a change
in them as a change in the agent.

### Writing the interpretation

Write your conclusions about the flags as Markdown and give them to `evenwhen report`, which shows
them under the summary and marks them as someone's interpretation, not a measurement:

```bash
evenwhen report <run> --interpretation <file> --out <dir>
```

Add `--baseline <earlier-run>` to compare this version with an earlier version. Cover three things:

1. **What the flags mean.** Group them by the behaviour behind them, in plain words, and say how
   many fall in each group.
2. **Which look real.** Say which flags are real problems in the agent, which come from how a rule
   is worded, which come from the test setup and which aren't problems, and why. This is your
   judgment, so say so, and quote the conversation where it settles the point.
3. **Next steps.** Say what to fix in the agent, which rules to rewrite and what to test next, most
   useful first.

Say only what the flags and the conversations show, and don't give a cause you haven't checked. Next
steps are about the agent and the rules. What the operator ships is their own business: never say
whether a version is ready to ship, should be held back or passed.

## Clarifying a rule

A rule is clarified by rewriting its statement. The report and `evenwhen calibrate --package
<package> --run <run>` list each `ambiguous` pair with its two interpretations, under "Ambiguous:
rules to clarify". Pairs with interpretations that rest on the same words share one entry. Put the
two interpretations to the operator, who picks one. That choice is theirs, never yours. Rewrite the
statement to say it, worded for the kind of case and not one conversation, and judge the changed
rule alone:

```bash
evenwhen judge --package <package> --run <run> --requirements <name> \
  --judge-model <model>
```

Only prompts that changed are sent again, and saved replies answer the rest. The changed package is
a new version. Name the
models the run was judged by, because `judge` takes its models from its flags, the environment or
the defaults, never from the run. Under a different model, every prompt is sent and paid for again.

The changed package is another version than the one the run's report was judged under, so the new
report goes beside it, as `report.<judge>.json` and `report.<judge>.md`, and `judge` prints its
path. The run's `report.md` stays the earlier judging. `show`, `report`, `export` and `compare`,
given the run's directory, read its latest report, the new one, and say which they read. `recheck
--package <package>` checks the report judged under the package as you give it, so give it the
package as it is now. `compare --paired`, `compare --new` and `report --baseline` read the other
side's directory through its report judged under the same package version and judge.

Then check what changed from the last report. A change you didn't intend means the rewrite reaches
beyond the case it was for.

If a second-pass annotator labels a flag `no breach`, a disagreement between two annotators means
nothing on its own. Read the pair. If the statement settles one interpretation, one annotator made a
mistake and nothing changes. If it settles neither, rewrite it as above. "Pairs an annotator
labelled ambiguous or can't tell" in the validation report lists those pairs, with the annotator's
name. Clarify the wording the same way. For `can't tell`, the reason says what's missing.

## Getting a reference

`evenwhen calibrate --reference <name>` scores a run against any annotator in the label table
(`labels.jsonl`, next to the package) and reports agreement with that annotator, never an error
rate. No annotator overrides another. You can get a reference in these ways, and the operator
chooses who labels:

- A person: `evenwhen label --package <package> --run <run> --flags --out <dir>` writes a web page,
  and `evenwhen label --record <file> --package <package> --by "<name>" --annotator person` records
  the file its **Save** button downloads.
- A person marking one flag: `evenwhen label --package <package> --run <run> --conversation <id>
  --rule <name> --mark confirmed` or `--mark false`, with `--by "<name>"`, records it as that
  person's label. No result changes, and nothing queues or assigns flags.
- A stronger model, in a normal run: `evenwhen judge --package <package> --run <run> --judge-model
  <model>` appends its answers under its name. `evenwhen label --package <package> --run <run>
  --flags` on its own chooses the flags from the LLM judge and prints a sample's ID, and `judge
  --sample <id>` asks that model only those pairs, including any that code would have settled.
  `evenwhen run` and `evenwhen judge` re-read a run's flags by default, with `openai/gpt-6.1-terra`
  at high reasoning effort, after the default judge. `--second-pass-model none` turns that off.
  `--estimate` includes the second pass and says what it assumes about the flags, and it's priced
  again under the same budget once the flags are known. If it won't fit, or stops partway, the
  command warns and carries on, and the flags it didn't reach count as not re-read. Its answers and
  its report stay in the run's directory.
- You, the coding agent: the same `label --out` writes a file for each rule next to the page. Answer
  as its `reply` shows, and `evenwhen label --record <file> --package <package> --by "<your name>"
  --annotator model` records it. A rule given `RECORDING` on a call also gives the path of its audio
  under `recording`. Hear it before you answer, or leave that pair to a person or the audio judge.

## After a run

A report gives numbers and evidence and no overall judgment. `run` and `judge` exit 0 once one is
written, 1 if stopped before that, and 2 if the command line is refused. The report lists everything
not decided: a conversation not played, what a conversation truncated by the test left undecided,
and a result of ambiguous, can't tell or a fault. Read each rule's result, the flags with the values
their checks read, the quote each answer rests on or what the agent left out, and the list of what
the run didn't test ("What the run didn't test", above). To judge an edited rule again over the same
conversations, use `evenwhen judge --package <package> --run <run> --requirements <name>`, with the
run's models.

A report's **Quality metrics** section gives each of the package's metrics and each built-in metric
of a call as a mean, median, 90th percentile and maximum. They change no flag and cost nothing.
`evenwhen show <run> --metrics` prints them, and plain `evenwhen compare <left> <right>` sets two runs'
side by side. To add a metric to a run already judged, write it in `metrics.py` and run `evenwhen
judge` again with the same models: it reuses every answer, so it asks no prompt and costs nothing.
If a metric's code raises an error on a conversation, the section names it, so fix the code and do
the same.

To compare two runs of the package over the same conversations, this version against a baseline, use
`evenwhen compare --paired <baseline> <new-version>`. It gives each rule's flags that are new, fixed
and persisting, by scenario. To see what this version flags that a baseline doesn't, over any
conversations, use `evenwhen compare <baseline> <new-version> --new`. Each new flag says whether a
code check or the LLM judge found it and whether the tool call it rests on went through. The command
exits 0 if the comparison ran, and `--fail-on-regression` makes it exit 4 on a new flag from a code
check or a rule whose flag rate rose significantly, for a CI job that should fail on one. Play about
4 conversations per scenario on the baseline, because with fewer, a problem that shows only some of
the time looks new.

To compare two judges on the same conversations, judge a run again with `evenwhen judge --package
<package> --run <run> --judge-model <model>`, which writes its report beside the run's own, then
`evenwhen compare --paired <run>/report.json <run>/<the new report>.json`. It names every flag one
judge raised and the other didn't, with the rule, the conversation and each side's reason. Over runs
of the agent's fault versions judged by both, `evenwhen calibrate` gives each judge's catches of each
injected fault side by side.

If a side has a second pass, a flag from the LLM judge counts only if that annotator confirmed it or
hasn't answered it, and one it hasn't answered is marked. A code-check flag is never affected. For a
run with a second pass, `evenwhen show <run>` gives its flags by rule: from code checks and from the
LLM judge, confirmed, rejected and not re-read, with no rating on any rule. It also gives flags per
conversation and the overall flag rate, which leave out only the flags that annotator rejected and
say how many. `calibrate` counts them the same way, and `evenwhen export` writes one record with
both passes. If an annotator's labels are stored elsewhere, name it to any of these commands with
`--second-pass "<its name>"` and `--labels <table>` for each table its answers are in.

To measure what the package detects, run it against mutants of the agent (the mutation-testing skill
covers this). Reviewing the flags, measuring what the judging detects and flags, recording the cause
of each disagreement, approving the package version, checking each new version of the agent in a CI
run and exporting a record anyone can check are all steps in the guide "The workflow, end to end" in
Evenwhen's documentation. Each command's `--help` gives its flags.

## A change to the agent

When you change the agent itself, its instructions, tools, model or code, play the scenarios the
change can affect rather than all of them:

1. From your own diff, name the rules the change bears on. List the scenarios that cover them (their
   `covers`), one name per line, in the file the CI check plays on a pull request, the one the
   repository variable `EVENWHEN_SCENARIOS` names; or pass them to `run --scenarios`. Every rule is
   still judged on each scenario played.
2. After the run, read what `compare --new` says changed on the agent's side: the diff of its
   instructions, the tools added, removed or changed, and the models it called. Then read the
   scenarios not played that the change may affect: each one whose conversations on the baseline
   called a tool whose declaration changed or was removed, or that covers a rule whose cited
   passage changed. If the instructions changed, any scenario not played may be affected. Add those
   that matter to the file and play them too.
3. Review each rule `compare --new` lists under "Rules whose cited passage changed": rewrite it if it
   no longer says what its source says, or, if it still holds, cite the new words in
   `citations.json`.
4. The nightly full run plays every scenario, and catches what a subset misses.
