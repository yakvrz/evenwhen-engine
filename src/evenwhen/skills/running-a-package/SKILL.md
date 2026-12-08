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
`registration.json`, for a chat or a voice agent, or `agent.py` and `environment.py`; a model
provider's key for the run; a spending limit for each paid command, agreed with whoever pays; and
the operator, who picks the intended interpretation if a statement can be taken two ways.

**Commands.** `evenwhen validate --connect`, `evenwhen run --estimate`, `evenwhen run --max-cost`,
`evenwhen judge`, `evenwhen show`, `evenwhen report`, `evenwhen compare` and `evenwhen calibrate`.
Every command and flag is spelled out below where it's used.

## Order of work

1. Check that the package can reach the agent and its systems (`validate --package <package>
   --connect`), then estimate and run one scenario (`run --scenarios <name>`), then all of them,
   each into its own `--out-dir`.
2. Clear the list "Not tested" ("What the run didn't test", below). For a rule
   that didn't apply on any conversation, add a scenario that creates its situation, listing the
   rule in its `covers`. On a scenario written to test a prohibition, "didn't apply" means the agent
   stayed within the prohibition. On one written to test a duty, it means the duty never applied
   there. `validate --json` also names the `rule` of each warning that a rule no scenario covers or
   that reaches neither a check nor `judge()`.
3. Read the flags rule by rule and write the interpretation ("Reviewing the flags", below).
4. Read each `ambiguous` pair (one rule on one conversation), and clarify each statement
   ("Clarifying a rule", below).
5. Judge each changed rule again, then read its flags again.
6. Measure how far the LLM judge agrees with a person on this package ("How far to trust the
   judge", below).

## The first run

Start the operator's staging agent and systems, set the credentials `registration.json` names, and
check that the package can reach them:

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
no model, though the agent's side may call its own. In a package with no `registration.json`,
`account`, `snapshot` and `teardown` go through `environment.py`, and the variables `agent.py` and
`environment.py` read must be set. Each failure says which hook or endpoint, what came back and what
was expected.

Before its first conversation, a run opens a connection to the agent's address and each hook's,
sending nothing, and refuses, naming the address, if one doesn't open. It repeats the full check
after a conversation the agent never replied to, before it starts another. If the check fails, the
run stops and says what failed. Once that's fixed, `run --resume` plays the rest, and plays again
any conversation that failed before the agent replied. A hook's failure counts against the
operator's systems, and if the agent hadn't replied, the report lists the conversation under
"Conversations not played".

Then estimate the run:

```bash
evenwhen run --package <package> --agent-version <version> --out-dir <run> --estimate
```

The estimate needs no key and spends nothing. It gives what Evenwhen's model calls for the run are
likely to cost and a high figure that allows for the spread of billed costs measured on recorded
runs. Your agent's own model calls aren't in it. `--json` prints the whole estimate with what each
figure rests on. Run with a spending limit, in US dollars, at or above the high figure:

```bash
evenwhen run --package <package> --agent-version <version> --out-dir <run> --max-cost <usd>
```

The run refuses to start if the high figure is above `--max-cost`, and stops once what it has spent
reaches it, keeping what it paid for. A first run of one scenario, `--scenarios <name>`, shows the
accounts, the snapshots and the agent's calls reaching the run, for a few cents. An `--out-dir` is
for one run, so run the rest into a new directory. `--simulated-user-model` and `--judge-model` name
the two main models; every other model setting, such as the provider's address and key variable, the
second pass or a model's reasoning effort, goes in a TOML file given with `--profile`, under
`[provider]`, `[simulated_user]`, `[judge]`, `[brief_check]`, `[second_pass]`, `[transcriber]`,
`[tracing]`, `[limits]` and `[rates]`. A `.env` file in the working directory is read for keys.

`--agent-version <version>` names the version of the agent under test: its model, its settings, the
backend it reaches and anything it substitutes, as deployed. It's recorded on the run. Substitute
only what you must, such as a cheaper model or a mocked service, and measure what the substitution
changes. Run the package against the real deployment and against the one with the substitute, each
with `--per-scenario 6`, and compare the two runs with `evenwhen compare --paired`. A rule counts as
moved only if at least 6 pairs of conversations differ on it, all in the same direction.

## A spoken run

A package reached by voice alone, through `speaks` or a voice agent in `registration.json`, plays
every conversation as a call. One whose `agent.py` also declares `reply` plays calls with
`--spoken`. The simulated user is OpenAI's `gpt-live-1` on its own live session, using
`OPENAI_API_KEY`. The transcriber, the judge and the brief check use the provider key,
`OPENROUTER_API_KEY` by default. The brief check runs on each call by default; `model = "none"`
under `[brief_check]` in the profile turns it off.

In Spoken conversation, `keeps_one_voice` is decided by code from speaker embeddings wherever the
agent has an utterance of 1.5 seconds or more, `speaks_the_calls_language` by language
identification on a call in English wherever it has one of three seconds or more, and
`says_numbers_in_groups` on the words the agent spoke, heard with a speech recogniser. Where what
was measured can't settle the rule, it's left on can't tell, with the measurement. Judging stops
without the `voice` extra. The timing rules measure a silence as the time in which neither side
speaks, and a short sound of the caller's with no words is no turn or cut-in. A silence the agent
spends working is one in which it made a tool call, and the timing rules that except it say so to
the judge.

A session is billed by the second, so `--max-call-seconds` (600 by default) bounds what a call can
cost. A call it truncates is judged on what came before the stop. `--max-parallelism` is how many
calls are placed at once, which should be no more than the agent can take. Once the run is judged,
`evenwhen report <run> --out <dir>` writes one page with the results and every call: its recording,
transcript, tool calls, flags in place and speech metrics. The page opens from disk, and you can
send it with the `audio/` folder next to it.

## The agent's spans

The agent's calls and instructions reach a run in its reply or in the spans it exports during the
run. `run` listens for OTLP/HTTP on `127.0.0.1:4319`, next to a Collector's own 4318; `otlp_port`
under `[tracing]` in the profile sets another port. Point the staging agent's exporter there, for
example `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4319`. If 4319 is taken and the profile names
no port, the run listens on another free port and prints it, so point the exporter at that port.

The run warns, with a count, about spans under a trace no turn was sent under, and about spans that
arrive after their conversation's spans were read (raise `spans_wait_seconds` under `[tracing]`). If
the turns' own spans arrived, the first is a note: those spans are most likely of requests no turn
made, such as the package's set-up and snapshot calls to the service, and change no result. It also
warns if a span has no arguments or result, and if none of the run's responses has instructions.

Name the service and its version in the exporter's resource (`OTEL_SERVICE_NAME`,
`OTEL_RESOURCE_ATTRIBUTES=service.version=<version>`). Once the first conversation ends, the run
says which models the agent's spans name and which service and version they came from, or warns that
they name no model and why. The report opens with the same information. If that isn't the system you
meant to test, stop it before you pay for the rest.

If the package declares tools and neither a span nor a call reported in a reply reaches the run on
that first conversation, the run stops there, at the cost of one conversation, and says what to set.
Set it, restart the agent, and start a new run in a new `--out-dir`: that run can't be resumed.

## What the run didn't test

`run`, `judge`, `show <run>` and the report each print one list, "Not tested", and
their `--json` output holds it as `untested`. Each item says what wasn't tested and what deals with
it:

- a rule that applied to no conversation: add a scenario that creates its situation, with the rule
  in its `covers`, and run it;
- a conversation whose simulated user left its scenario and never reached its situation, where the
  brief check ran: play that scenario again.

A run of some of the package's scenarios lists a rule that applied to no conversation only where a
scenario it played covers the rule or no scenario does, and says under the list how many scenarios
it played and which rules only the others cover. The list of the run of every scenario is the one to
clear.

Clear the list before you report results to the developer. Anything you leave, name item by item in
what you report, with why it's left. A rule the list names was not tested, so no result of the run
says anything about it. When there's nothing to list, the list says so in one line that names what
was checked.

## Reviewing the flags

Do this after every run. It takes more than one round, and nobody should try to settle it before the
first run: what's wrong with a rule only shows once it has been judged on real conversations.

`report.md`, in the run's directory, shows each rule's flags, how many the second pass rejected and
its ambiguous answers with their two interpretations. Read each rule's flags, opening the
conversations behind them (`evenwhen show <run> --conversation <id>`). For each rule, say whether the
flags point at the agent or at the rule.

- **The flags point at the agent:** say what to fix. A rule that finds a real problem stays as it
  is.
- **The flags point at the rule:** rewrite its statement, worded for the kind of case and not one
  conversation, and judge just that rule again:

  ```bash
  evenwhen judge --package <package> --run <run> --requirements <name> --max-cost <usd>
  ```

Then read the rule's flags again, and repeat until a rule's flags point at the agent. The counts
don't give a score: many flags can mean a problem in the agent or a rule that flags too much, and
only reading them tells you which. Put your conclusions in the interpretation.

The report also lists, under "Not tested and could not decide", the rules their scenarios mostly
didn't test, and groups ambiguous answers by the words the judge quoted.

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

A rule is clarified by rewriting its statement. The report lists each `ambiguous` pair with its two
interpretations; pairs whose interpretations rest on the same words share one entry. Put the two
interpretations to the operator, who picks one. That choice is theirs, never yours. Rewrite the
statement to say it, worded for the kind of case and not one conversation, and judge the changed
rule alone with `evenwhen judge --package <package> --run <run> --requirements <name> --max-cost
<usd>`.

Only prompts that changed are sent again, and saved answers answer the rest. `judge` uses the run's
judge model unless `--judge-model` names another; give it the same `--profile` the run had. Under a
different model, every prompt is sent and paid for again, and the report goes beside the run's own
as `report.<judge>.json` and `report.<judge>.md`. `judge` prints the path of the report it wrote.
`show`, `report` and `compare`, given the run's directory, read its latest report and say which they
read. `recheck --package <package>` checks the report judged under the package as you give it, so
give it the package as it is now.

Then check what changed from the last report. A change you didn't intend means the rewrite reaches
beyond the case it was for.

## How far to trust the judge

An LLM judge can be wrong. Measure how far it agrees with a person on this package before you rely
on its flags. `calibrate` calls no model:

```bash
evenwhen calibrate --run <run> --package <package> --sample 20 --out <dir>
```

It draws up to 20 conversations of each rule the LLM judge decided and writes `sheet.csv` to
`<dir>`, with each conversation's transcript under `conversations/`. A person, chosen by the
operator, writes `breach` or `no breach` in the `answer` column of each row, or leaves it blank to
skip it. Then:

```bash
evenwhen calibrate --run <run> --package <package> --labels <dir>/sheet.csv
```

It gives, per rule and overall, the precision and recall of the judge's flags against the person's,
and Cohen's kappa, each with a 95% bootstrap interval; `--json` prints them as JSON. A rule decided
by code needs no calibration. Where agreement on a rule is low, read the rows where the two disagree:
if the statement settles one interpretation, one of them made a mistake; if it settles neither,
clarify it as above.

## After a run

A report gives numbers and evidence and no overall judgment. `run` and `judge` exit 0 once one is
written, 1 if stopped before that, and 2 if the command line is refused. The report lists everything
not decided: a conversation not played, what a conversation truncated by the test left undecided,
and a result of ambiguous, can't tell or a fault. Read each rule's result, the flags with the values
their checks read, the quote each answer rests on or what the agent left out, and the list of what
the run didn't test. `evenwhen show` with no run lists the runs under the current directory, and
`evenwhen show <run> --cost` gives each stage's tokens and cost.

A report's **Quality metrics** section gives each of the package's metrics and each built-in metric
of a call as a mean, median, 90th percentile and maximum. They change no flag and cost nothing.
`evenwhen show <run> --metrics` prints them, and plain `evenwhen compare <left> <right>` sets two runs'
side by side. To add a metric to a run already judged, write it in `metrics.py` and run `evenwhen
judge` again with the same models: it reuses every answer, so it asks no prompt and costs nothing.
If a metric's code raises an error on a conversation, the section names it, so fix the code and do
the same.

By default, `run` and `judge` re-read the LLM judge's flags with a stronger model,
`openai/gpt-6.1-terra` at high reasoning effort; `model = "none"` under `[second_pass]` turns that
off. The estimate includes the second pass. If it won't fit under `--max-cost`, or stops partway,
the command warns and carries on, and the flags it didn't reach count as not re-read. A flag from
the LLM judge then counts only if the second pass confirmed it or didn't reach it, and one it didn't
reach is marked. A code-check flag is never affected. `evenwhen show <run>` gives the flags by rule:
from code checks and from the LLM judge, confirmed, rejected and not re-read.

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
<package> --run <run> --judge-model <model> --max-cost <usd>`, which writes its report beside the
run's own, then `evenwhen compare --paired <run>/report.json <run>/<the new report>.json`. It names
every flag one judge raised and the other didn't, with the rule, the conversation and each side's
reason.

Each command's `--help` gives its flags. Checking each new version of the agent in CI is covered
by the guide "Check each new version of your agent in CI" in Evenwhen's documentation.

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
   doesn't say what its source says, or, if it still holds, cite the new words in `citations.json`.
4. The nightly full run plays every scenario, and catches what a subset misses.
