# Command line

Evenwhen has thirteen commands. They write a package, play its scenarios against the agent and judge
the results, and check a run's evidence. They're grouped here as `evenwhen --help` groups them. Each
command's own `--help` is the authority on its options. Spell options in full: an abbreviation, such
as `--pack` for `--package`, is refused.

| Group | Commands |
| --- | --- |
| **Writing a package** | `init` `validate` `tools` `skills` `standards` |
| **Playing and judging** | `run` `judge` |
| **Reading results** | `show` `report` `compare` |
| **Checking evidence** | `verify` `recheck` |
| **Trusting the judge** | `calibrate` |

Only `run` and `judge` call Evenwhen's models, and so cost money. Both need `--max-cost` unless they
are given `--estimate`. Every other command calls no model.

`EVENWHEN_DEBUG=1` prints full tracebacks.

## Writing a package

### init

`evenwhen init <dir>` scaffolds a package for an example order agent reached through
[`registration.json`](../concepts/agent.md#registrationjson). It writes `registration.json`,
`agent.py`, `environment.py`, `requirements.py`, `scenarios.py`, `ruff.toml` and `README.md`, and,
beside them in `<dir>-mocks/`, mocks of the store's staging API, the agent service and the test
hooks. The package name must be snake_case, and nothing is ever overwritten ([Start a new
package](../guides/init.md)).

- `--agent <kind>` writes a package that reaches your own chat agent as it is, with two rules and two
  scenarios that work with any agent, and no mocks. The kinds are `http`, `agno`, `langgraph`, `mastra`,
  `openai-agents` and `vercel-ai`, and `--agent` alone lists them ([Connect your
  agent](../getting-started/connect-your-agent.md)).
- `--voice` scaffolds the example order agent reached on a call: `registration.json` declares its voice
  endpoint, the agent speaks first, and the mocks add `voice.py`, a live voice line in front of the
  agent service.
- `--kit <name>` writes a kit instead: the rules a kind of agent usually owes, with the figures that
  differ between companies as parameters, the scenarios that press them and the standard rules it
  takes, for you to adapt to your own agent. It writes no mocks. `--kit` alone lists the kits ([A
  kit](../guides/init.md#a-kit)).

### validate

`evenwhen validate --package <dir>` checks a package before you spend anything. It loads the
package, runs every rule on synthetic conversations, and prints a row for each check. It calls no
model, nothing in `environment.py`, and nothing in `agent.py` except each tool's `succeeded_when`,
on synthetic results. `--json` prints every row in full.

- `load`: whether the package loads, with its name, fingerprint and number of rules. If the load is
  refused, the row lists every reason, such as a scenario that covers no rule or a covered name
  that isn't a rule.
- `warnings`: what the load warns about, which flags the row and fails nothing: a rule no scenario
  covers, a condition no synthetic conversation meets, a name `RECORDS` and `TOOLS` don't declare,
  an upper-case name close to a declaration ([Checked at
  load](../concepts/language.md#checked-at-load)). It also counts the lines marked
  `# evenwhen: unreached`. With `--json`, a warning about one rule names it in `rule`.
- `agent`: the names of the agent and the simulated user, which of them opens, and the tools, with
  those that have `succeeded_when` and those marked `read_only`.
- `environment`: the top-level fields of `RECORDS`.
- `scenarios`: the scenarios, flagged if there are none, and how many manners `MANNERS` declares.
- `stub`: where it wrote the type stub for your editor, `typings/evenwhen/authoring/__init__.pyi` in
  the package's directory, generated from `RECORDS` and `TOOLS`. Open the package's directory as
  your editor's project so Pyright and Pylance find it. The stub is the only file `validate` writes.

If the load is refused, `validate` fails and skips the later rows.

#### setups

`--setups` also sets up one account for every scenario, as a run does: `create_account` (or the
`set_up` hook) creates it, the scenario's body sets it up, and `snapshot` (or `read_records`) reads
the records, which are checked against `RECORDS`. It adds a `setups` row with each scenario's status
and carries on past one that fails, so a wrong ID in a scenario's body shows up before you pay for a
conversation. A failure fails `validate`. Records that don't fit `RECORDS` flag the row without
failing it.

Each account is then removed by `delete_account` or the `tear_down` hook, if the package has one
([Removing the accounts a run makes](../concepts/agent.md#removing-the-accounts-a-run-makes)). A
package with neither leaves the accounts in your systems. No agent is reached and no model is
called.

#### connect

`--connect` also reaches everything the package reaches, once, as a run would, and adds a `connect`
row. A package that reaches its agent on chat and on a call gets a row for each, and
`--connect chat` or `--connect call` checks one. Each plays the first scenario through these steps,
with the run's own code:

- `account`: the account is created and set up, and the start snapshot is taken.
- `agent`, on chat: one message, `Hello.`, is sent through `reply` or the chat endpoint (or none, if
  the agent opens), and the answer is shown.
- `channel`, on a call: the voice channel is opened, it waits for `ready`, sends three seconds of
  silence in the format the agent names, says how much of the agent's audio arrived, and closes.
- `snapshot`: the records are read, as at the end of a conversation.
- `teardown`: the account is removed where the package removes accounts.

The row fails at the first step that fails and says why in the words a run would use, with secret
header values redacted. Evenwhen calls no model; any model your agent calls is on your account.
Nothing is written to the package and no run directory is created.

`--origin <scheme://host:port>` reaches the agent and every test hook at that origin, keeping each
path, for `--connect` and `--setups`.

### tools

`evenwhen tools --package <dir> --import <file>` writes `TOOLS` into the package's `agent.py` from
tool schemas your agent's framework already has. The file is JSON: a list of
`{"type": "function", "function": {...}}` or plain `{"name", "description", "parameters"}` objects,
each with an optional `result` schema, or an MCP server's `tools/list` response, whose
`outputSchema` is read as the result. Write tools declared in Python out with `json.dumps` first. A
tool already declared keeps its `result`, `succeeded_when` and `read_only` where the file gives
none, and a tool the file doesn't list is kept and named. The command names each imported tool with
no `result`, which you declare yourself ([Tools](../concepts/agent.md#tools)).

### skills

`evenwhen skills [--out-dir <dir>]` writes the skills a coding agent uses to connect an agent to a
package, write its rules and scenarios, and run it, each to `<dir>/<name>/SKILL.md`, and the
[standards reference](standards.md) to `<dir>/standards.md`. `<dir>` is the directory your coding
agent loads skills from, such as `.claude/skills`; the default is `.evenwhen/skills`. A file already
there with the same text is left alone; one with different text stops the command and nothing is
written ([Assisted authoring](../guides/assisted-authoring.md#skills)).

### standards

`evenwhen standards` lists the standards Evenwhen publishes: sets of ready-made rules a package takes
with `standard(name, version, rules=(...))` ([Standards](../concepts/language.md#standards)).
`evenwhen standards <name>` lists each version's rules, and `evenwhen standards <name> <version>`
gives each rule's sentence, its parameters and what it is given.

#### Copying a rule

`evenwhen standards <name> <version> --copy <rule> --package <dir>` writes a rule of a standard into
the package as one of its own rules, so you can change it. Give `--copy` once for each rule.

```bash
evenwhen standards "Spoken conversation" 1 --copy answers_in_time --package order_desk
```

- **The package must load first.** The command reads its names, tools and references.
- **Parameters** take the values the package's declaration of the same standard and version sets.
  `--set <name>=<value>` gives or overrides one. Give a list one item at a time,
  `--set consequential_tools=cancel_order --set consequential_tools=look_up_order`, and a reference
  by its name. A parameter with no value stops the command.
- **The file** is `requirements.py`, or `requirements/<the standard's name>.py` in a package with a
  `requirements/` directory. `--into <file>` names another. A file already there is added to.
- **What it writes** is a `def` under `@requirement`, with a comment naming the standard. Its
  statement is the rule's sentence with the package's names and values written in, and its body is
  the rule's code, so it decides as the standard's rule does until you edit it.
- **Lines the dry run doesn't reach** are marked `# evenwhen: unreached`, and the command says how
  many.
- **It's your rule now.** If the package still takes the rule from the standard, the load refuses two
  rules of one name: leave it out of `rules=`, or add it to `removed=`.

## Running

`evenwhen run` plays every scenario, or those `--scenarios` names, `--per-scenario N` times each
(default 1), between the agent and the simulated user, each conversation on a fresh account its
scenario sets up, and then judges every rule on each.

```bash
evenwhen run --package <package> --out-dir <run> --agent-version <version> --estimate
evenwhen run --package <package> --out-dir <run> --agent-version <version> --max-cost <usd>
```

- `--out-dir` is the run's own directory, new or empty. Everything the run writes goes there.
- `--agent-version` names the version of the agent under test, its model, settings and backend, and
  is recorded on the run. A run always names it.
- `--origin <scheme://host:port>` reaches the agent and every test hook in `registration.json` at that
  origin, keeping each path, for example a second deployment of the agent. The run records the
  addresses it reached.
- Play one scenario first with `--scenarios <name>`: it shows the package working end to end, and
  its first flags, for cents.

### Models and the profile

`--simulated-user-model` sets the model that plays the simulated user (default
`google/gemini-3.8-flash`) and `--judge-model` the LLM judge (default `openai/gpt-6-luna`).
Everything else about how Evenwhen calls its models comes from a TOML file named by `--profile`: the
provider's base URL and key variable, each model's temperature, token limit, reasoning effort and
timeout, the brief check, the second pass, the transcriber, tracing, the deadline and rates for
models the built-in table doesn't price ([Configuring and measuring the
models](../concepts/models-operated.md)). A flag on the command line overrides the profile. Without
a profile every setting takes its default, and models are called through OpenRouter with
`OPENROUTER_API_KEY`.

Keys and the variables `agent.py` and `environment.py` read come from the environment and from `.env`
in the current directory, or the file `[provider] env_file` names. A command missing a key it needs
is refused before it spends anything or creates any account.

### Spoken runs

A package whose only way to reach the agent is a voice endpoint, `speaks` in `agent.py` or a voice
agent in `registration.json`, plays spoken conversations. One that also declares `reply` plays them
when given `--spoken` ([A spoken conversation](../concepts/conversations.md#a-spoken-conversation)).

On a spoken run the simulated user speaks on a live session of its own: `gpt-live-1` through
`https://api.openai.com/v1` with `OPENAI_API_KEY`, unless `--simulated-user-model` or the profile's
`[simulated_user]` names others. `--voice` sets its voice (default `marin`). A live session takes no
temperature, token limit, reasoning effort or timeout, so a spoken run with any of those set under
`[simulated_user]` is refused. Each track is transcribed when the call ends by
`microsoft/mai-transcribe-2`, or the model `[transcriber]` names.

### Limits

- `--max-turns` limits a text conversation's turns, the agent's and the simulated user's together
  (default 32).
- `--max-call-seconds` limits a call's length (default 600). It is the only limit on a call.
- A conversation that hits either is judged on what came before the stop ([A truncated
  conversation](../concepts/results.md#a-truncated-conversation)).
- `--max-parallelism` sets how many conversations play at once (default 24). The run's judging sends
  up to 32 calls at once, or what `[judge] max_parallelism` sets; lower it for a rate-limited key.

For a package that declares tools, the run listens on `127.0.0.1` for the spans the agent exports
over OTLP/HTTP, on port 4319 or another free port it prints, or the port `[tracing] otlp_port`
names, and waits `[tracing] spans_wait_seconds` (default 6) after each conversation for its spans
([How the agent's calls reach a run](../concepts/agent-calls.md)). If the first conversation the
agent replies in brings no span and the agent reported no calls, the run stops there and judges
nothing, since every rule that reads a tool call would say it didn't come up. Fix the agent's
exporter and start a new run in a new `--out-dir`; this run can't be resumed.

### The second pass

After the first pass, a stronger model re-reads every flag from the LLM judge, on `run` and `judge`
alike: `openai/gpt-6.1-terra` at `high` reasoning by default, reached like the judge.
`[second_pass] model` and `reasoning_effort` change it, and `model = "none"` leaves it out. It's
refused if it would be the same model at the same effort as the judge. Its answers and its report go
in the run's directory beside the run's own; where a run has been re-read more than once, the
latest second pass counts. A flag it rejects is left out of the report's overall figures, which say
how many ([A second pass](../concepts/results.md#a-second-pass)).

If it doesn't finish, because of a provider failure, the spending limit or the deadline, its answers
so far count and the other flags are marked not re-read. That prints a warning and doesn't change
the exit status.

### Estimates and the spending limit

`--estimate` prints what the command's model calls are likely to cost and a high figure, then
exits. It needs no key, calls no model and writes nothing. It prints how many conversations it would
play or judge, then each stage's likely cost and high figure and their totals. The high figure is
the likely cost raised by the spread of billed over projected that recorded passes measured
([Estimates and spending limits](../guides/operations.md)). The second pass is included. The
agent's own model calls are yours and not included. `--json` prints the whole estimate as JSON
instead, with what each figure rests on; it's refused without `--estimate`.

`--max-cost <usd>` is required unless `--estimate` is given. The command refuses to start if the
estimate's high figure is above it, naming the figure it would need. Once started, it counts what
its calls have cost from the run's call logs and stops when that reaches the limit, keeping what it
paid for: it stops as it does at its [deadline](#the-deadline), and can be resumed or judged again
the same way. `show <run> --cost` reports what a run's calls cost.

### Playing without judging

`--no-judge` plays and records the conversations and judges nothing. A `--judge-model` beside it is
refused, and so is a profile that sets `[second_pass]`, unless its `model` is `"none"`. The
estimate and `--max-cost` cover only the playing. `evenwhen judge` judges the run later.

### Exit status

`run` and `judge` exit 0 once they have written a report, whatever it says: a run doesn't pass or
fail ([What is not decided](../concepts/results.md#what-is-not-decided)).

| Status | Means |
|---|---|
| 0 | the command finished: a report was written, or a run played with `--no-judge` recorded its conversations |
| 1 | the command was refused or failed, or stopped before writing a report: its deadline or spending limit, a failed connection check, or no span from the agent; or a run played with `--no-judge` measured nothing |
| 2 | the command line was refused, or `verify` found a file it can't read or the run locked by another pass |
| 4 | `compare --new --fail-on-regression` found a regression |

On stderr, `run` and `judge` say how many flags the report has, what wasn't decided and what the run
didn't test; the summary on stdout carries the same as `not_decided` and `untested`.

A run measures nothing if every planned conversation failed before the agent replied, or its
scenario's body had a fault, or the agent failed a turn in every conversation. It says why, and a
judged run's report names each conversation.

Before its first conversation, `run` opens a connection to each address it knows, the agent's and
each hook's. If one doesn't open, it refuses and names it, and nothing is played or spent. After a
conversation that ended before the agent replied, `run` checks the connection again, as
`validate --connect` does. If that fails, it starts no more conversations, lets those in progress
finish, writes what finished as a whole run, judges nothing and says how to resume ([If the agent
can't be reached](../concepts/conversations.md#a-conversation-held-and-the-agent-reached-again)).

### The deadline

`run` and `judge` each have a wall-clock deadline, 1800 seconds unless `[limits] deadline_seconds`
in the profile sets another. Once a few conversations have finished, `run` prints one `pace:` line:
how long a conversation takes and when the playing should end at that pace, against the deadline,
with the `deadline_seconds` it needs if that's later. It covers only the playing.

- **During the playing,** `run` starts no more conversations, stops those in progress and keeps
  nothing of them, waits up to 20 seconds for calls in flight, and removes the accounts still
  standing if the package removes accounts. It writes what finished as a whole run, judges nothing,
  says how to resume and exits 1. Every other command reads that run like any other.
- **During judging,** it sends no more prompts, waits up to 20 seconds for those in flight, keeps the answers so far
  beside the run and writes no report, then exits 1.
  `evenwhen judge --package <package> --run <run> --max-cost <usd>` finishes the judging, paying
  only for prompts not answered yet.

A command that hasn't stopped 30 seconds after its deadline prints every thread's stack and exits 1.
A call to your systems or a provider in flight at that point may not be recorded.

### Resuming a run

`run --resume --out-dir <run> --max-cost <usd>` resumes a run that stopped at its deadline, its
spending limit or a failed connection check, or one with conversations that failed before the agent
replied. It plays those conversations and the planned ones not played, under the same IDs and seeds,
appends them to the run, and judges the whole run unless it was played with `--no-judge`. The result
is one run with one lineage, as if played in one go. Stored answers stay, so judging again pays only
for prompts not answered yet.

The run's settings are read from its lineage, and a flag or profile setting naming a different
value is refused by name: the scenarios, `--per-scenario`, the agent version, the simulated user's
model, temperature, token limit and reasoning effort, `--max-turns`, `--no-judge`, the judge, the
brief check and the second pass with their reasoning efforts, and on a spoken run `--spoken`, the
transcriber, `--voice` and `--max-call-seconds`. The package is the one `--package` names, or the
directory the run recorded. Also refused: package files that differ from those the run recorded, a
different address for the simulated user's model or the transcriber, and a different version of
Evenwhen (from a source tree, another git revision). `--max-parallelism`, the deadline,
`--max-cost`, the key variables and the timeouts are the command's own.

`--estimate` prices the conversations left, and judging the run. A run with nothing left to play
says so and spends nothing.

### How a pass publishes its files

A pass is one go at a run: playing it, resuming it or judging it. While it works, it writes its
files under `.staged` names no check reads. When it has finished, it records every file in the run's
lineage in one write, then moves the files into place, the conversations last.

- If it dies before that record, the run stays as its last pass recorded it. Calls it made stay in
  the call logs after the recorded bytes, where `verify` counts them as `appended`, and the run still
  verifies.
- If it dies after that record, the next `run --resume`, `judge` or `verify` finishes moving the
  files whose staged bytes match the record, and says so.

### The run's lock

Only one `run`, `run --resume` or `judge` works on a run at a time. Each holds `.run.lock` in the
run's directory until it ends, and a second one is refused at once, naming the lock. `run --resume`
and `judge` take it at their start, even with `--estimate`. While it is held, `verify` says a pass is
working on the run and exits 2. A process that inherited the lock, such as a child process of the
agent, keeps the run locked until it ends.

## Judging and calibration

### judge

`evenwhen judge --package <package> --run <dir> --max-cost <usd>` judges a run's recorded
conversations under the package as it is now. You pay for the judging models' calls and not for the
conversations again, and only for prompts not answered before. It's refused before any call if a
file the run recorded is missing or changed. It warns, field by field, where the run's snapshots
don't fit `RECORDS` as it is now.

- **Models.** Each judging model the command doesn't name, with its reasoning effort, is taken from
  the run, as its latest report was judged or as it was played to be judged, and a note says so. A
  judging again then measures what the run's report measured.
- **Where the report goes.** Judged by the same judge under the same package, the report is the run's
  `report.json` and `report.md`. A different judge or a changed package writes `report.<judge>.json`
  and `report.<judge>.md` beside them, and says so; the run's own report stays as it was. `show`,
  `report` and `compare` read a run's latest report and say which.
- `--requirements <rule> ...` judges only those rules and replaces their rows in the report already
  there. If that report was judged under another package version, models or version of Evenwhen,
  every rule is judged in full and the earlier report is kept under `set_aside/`.
- `--into <dir>` copies the run's conversations, snapshots and package snapshot into a new directory
  and judges them there, leaving `--run` untouched. The conversations must be of the schema this
  version writes. Run the same command again to resume.
- `--max-parallelism` sets how many calls go to the judging models at once (default 32).
- `--estimate`, `--json` and `--max-cost` work as on `run`, as do the [deadline](#the-deadline) and
  the [second pass](#the-second-pass).

### calibrate

`calibrate` measures how far the LLM judge agrees with a person, in two steps. It calls no model.

```bash
evenwhen calibrate --run <run> --package <package> --sample 20 --out <dir>
# a person fills in the answer column of <dir>/sheet.csv
evenwhen calibrate --run <run> --package <package> --labels <dir>/sheet.csv
```

1. `--sample N --out <dir>` draws N conversations of each rule the LLM judge decided in the run's
   report judged under the package, and writes them to the new or empty directory `<dir>` as
   `sheet.csv`, with each conversation's transcript under `conversations/`. The same request draws
   the same sample. Rules code decided aren't sampled.
2. The person reads each transcript and fills in the `answer` column with `breach` (the rule was
   broken) or `no breach`. The other columns are `conversation_id`, `scenario`, `rule` and
   `statement`. Rows left blank are skipped.
3. `--labels <file>` scores the filled sheet against the judge: per rule and over every answered
   row, precision (the share of the judge's flags the person also flags), recall (the share of the
   person's flags the judge also flags) and Cohen's kappa, each with a 95% bootstrap interval.
   `--json` prints the figures as JSON.

It's refused for a run with no judged report under the package, one where the LLM judge decided
nothing, and a sheet row that names a rule or conversation the report doesn't have.

## Reading results

A `<run>` is a run directory or a run ID. A run ID is looked for among the runs under the current
directory, or under `--root`.

### show

`evenwhen show` with no run lists the runs found under the current directory or `--root`, most
recent first: name, package, whether it was judged and when it finished. Directories whose names
start with a dot are passed over, except `.evenwhen`, and a run whose lineage can't be read is
named and skipped.

`evenwhen show <run>` summarizes one run: its ID, whether it's been judged and which report it
read, what that report left undecided and what it didn't test
([Not tested](../concepts/results.md#not-tested)), the integrity check of its files, and
each conversation with its ID, scenario and how it ended. If the last pass stopped while publishing
its files, it says so and that `verify` finishes it. `show` only reads.

- `--conversation <id>` prints one conversation in full: every message, response and call, in order,
  each headed by the name a report's flags use (`message 2`, `response 1`, `call 4`). The start of
  the ID is enough. On a spoken conversation, each turn gives its times, and the recording's files
  are named.
- `--metrics` prints the run's quality metrics as the report shows them: over the run, by scenario
  and by manner ([Quality metrics](../concepts/results.md#quality-metrics)). For a spoken run with no
  report, the built-in metrics are computed from its recordings.
- `--cost` prints each stage's tokens and cost in US dollars from the run's call logs. A call whose
  log has the provider's own charge is billed at that charge; a model no rate prices is named, never
  priced at another model's rate.
- `--json` prints what's shown as JSON.

### report

`evenwhen report <run> --out <dir>` writes `<dir>/report.html`, the run's results as one page: a
summary, each rule's flags with their evidence, what wasn't tested or couldn't be decided, how far
to trust the flags, limitations, and every conversation's transcript ([The
report](../concepts/results.md#the-report)). `report.md`, beside every judged run, is the same report
in Markdown. A run not yet judged is shown as played.

- `--baseline <run>` compares the run with an earlier version's run, or a directory of its runs,
  each read through its report judged under this run's package, as `compare --new` reads it. Without
  it the page has no comparison.
- `--interpretation <file>` shows a Markdown file interpreting the flags, written by a person or a
  coding agent, under the summary. Raw HTML in it is escaped, links can only go to the web, an email
  address or the page itself, and images show as their description.
- `--out` is created if missing. An earlier page there is replaced and nothing else is touched.

The page opens from disk in any browser. For a spoken run, each call's recording is written under
`<dir>/audio/` as a two-channel WAV, the agent on the left and the simulated user on the right, and
the page plays them, so zip the folder to send it. `report` calls no model, reaches no network and
writes nothing into the run.

### compare

`evenwhen compare <left> <right>` compares two runs, the left as the baseline. Each side is a run
directory, read through its report, or a report beside a run. Runs played or judged by different
versions of Evenwhen are refused, with each difference named ([One version of
Evenwhen](../concepts/judged-runs.md#one-version-of-evenwhen)). Flags are counted as each run's
report counts them, through its second pass.

- **Side by side** (no mode): what each run left undecided, each rule's result counts, the rules that
  applied on each scenario's conversations, and how a spoken run's calls went.
- **`--paired`** matches the two runs' conversations by conversation ID and gives, per rule, the
  flags new on the right, fixed since the left and persisting, with a two-sided exact test on the
  discordant pairs ([Comparing two runs](../concepts/judged-runs.md#comparing-two-runs)). The
  reports must be judged under one package. Runs that played a scenario a different number of times
  are compared scenario by scenario ([Runs played a different number of
  times](../concepts/judged-runs.md#runs-played-a-different-number-of-times)). A row can show a
  significant difference only if at least 6 pairs differ, all one way ([How many pairs a row
  needs](../concepts/judged-runs.md#how-many-pairs-a-row-needs)). Two reports of one run by
  different judges are compared as two judgings of the same conversations.
- **`--new`** lists the flags on this version that the baseline doesn't have, and calls no model
  ([New flags against a baseline](../concepts/judged-runs.md#new-flags-against-a-baseline)). Each
  baseline run is read through its report judged under this version's package; one with none is
  refused, naming the `evenwhen judge` command that writes it. Either side can be a directory of a
  pass's runs.

`--new` first says what changed on the agent's side, from the instructions, tools and models the
agent reported, and which scenarios not played may be affected. Then, in order:

1. New flags from code checks, on a rule and scenario where the baseline has no code-check flag.
2. Rules whose flag rate rose: a one-sided exact Cochran-Mantel-Haenszel test stratified by
   scenario, with Holm's correction over the rules, at 0.05.
3. New flags from the LLM judge, where the baseline has no flag at all.
4. Separately, flags on a scenario the baseline never played or that changed since, which aren't
   counted as new.

Rules are matched by their wording; a rule on one side only is named and left out. Each flag shows
its rule, scenario, conversation, what found it and whether the tool call it rests on went through.
It says how many baseline conversations there are per scenario; about 4 per scenario keeps a problem
that shows up only some of the time from looking new.

`--new` exits 0 if the comparison ran, whatever it found. With `--fail-on-regression` it exits 4 on
a new flag from a code check or a rule whose flag rate rose, and names each on stderr. A new flag
from the LLM judge alone doesn't fail it. [Check a new version in CI](../guides/ci-check.md) uses
it.

`--out-dir <dir>` writes `comparison.json` and `comparison.md`; `--json` prints the comparison as
JSON.

## Checking evidence

### verify

`evenwhen verify <run>` re-reads every file the run recorded, compares it with its recorded sha256,
and names any evidence file the run didn't record. A call log still verifies if its recorded bytes
are unchanged and what follows is whole rows, calls a later pass made, which it counts as
`appended`. If the last pass stopped while publishing its files, `verify` first finishes the
publishing, or, if it can't write to the run, says someone who can must.

| Status | Means |
|---|---|
| 0 | every file matches |
| 1 | a file differs or wasn't recorded, or there's no run to check |
| 2 | a file can't be read, or another pass is working on the run |

### recheck

`evenwhen recheck <run> --package <package>` checks, with no model, that a judged run's results
match its evidence ([Check a run's evidence](../guides/check.md)):

1. **The files**, as `verify` checks them. A run that doesn't verify, is locked, or stopped while
   publishing is refused.
2. **The package and the report.** It loads the package and checks the run's report judged under
   that version, by the fingerprint each report records. After a rule is rewritten and judged again,
   give the package as it is now. A version no report was judged under is refused, naming each
   report and the version it needs.
3. **The code, run again** on each judged conversation, from the conversation and snapshots the run
   recorded. Each result the report says code decided must come out the same; each result it says a
   model decided must be one where the code reached `judge()` and decided nothing itself.
4. **The quotes.** Each quote of the conversation behind a model's flag must be in the turns of
   whoever the report says said it ([A flag quotes its
   evidence](../concepts/models.md#a-flag-quotes-its-evidence)). A quote of a call, a tool's result,
   the records or a document is counted, not checked.

```text
recheck: passed — /home/me/.evenwhen/runs/order_desk/first
  audit      verified — all 19 artifacts
  package    order_desk 21554c0b9aff, the package report.json was judged with
  code       4 results from code, 0 not reproduced
  model      7 results from a model, 0 where the code didn't leave it to judge()
  quotes     1 quote of the conversation, 0 not in the turns the report says; 0 of a call, a tool's result, the records or a document, as the judge found them
  unchecked  each model's answer on the conversation, and each quote of a call, a tool's result, the records or a document
```

Each mismatch follows by conversation and rule. `--json` prints every check in full. It exits 0 if
nothing mismatched and 1 otherwise. It can't check whether a model's judgment was right;
`calibrate` measures that.
