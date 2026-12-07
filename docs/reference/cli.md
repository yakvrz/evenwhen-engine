# Command line

Evenwhen has twenty commands. They write a package, play its scenarios against the agent and judge
the results, and check a run's evidence. They're grouped here as `evenwhen --help` groups them. Each
command's own `--help` is the authority on its options. Spell options in full: an abbreviation, such
as `--pack` for `--package`, is refused.

| Group | Commands |
| --- | --- |
| **Writing a package** | `init`, `validate`, `tools`, `skills`, `standards` |
| **Checking a run** | `ls`, `show`, `verify`, `recheck`, `report`, `export` |
| **Playing and judging** | `budget`, `run`, `judge`, `label`, `calibrate`, `approve`, `compare`, `cost`, `health` |

A command that plays or judges loads its profile and env files before it builds its argument parser,
because the provider defaults are read at that point. Before anything runs, it refuses an
`EVENWHEN_API_BASE_URL` left set in the shell. It also refuses an environment variable Evenwhen
doesn't read, and names the one it reads instead ([Operations](../guides/operations.md)).

## Writing a package

| Command | Purpose |
| --- | --- |
| `init` | Scaffold a package for an example order agent reached through [`registration.json`](../concepts/agent.md#registrationjson), with no Python adapter. Run it as `evenwhen init <dir>`. It writes `registration.json`, `agent.py`, `environment.py`, `requirements.py`, `scenarios.py`, `ruff.toml` and `README.md`, and, beside them in `<dir>-mocks/`, mocks of the store's staging API, the agent service and the test hooks. With `--voice`, it scaffolds the order agent reached on a call: `registration.json` declares its voice endpoint and the same test hooks, and the agent speaks first. The mocks then add `voice.py`, a live voice line in front of the agent service. With `--kit <name>`, it writes a kit instead, a package with no mocks to adapt to your own agent: `retail`, for an online store's agent for orders, cancellations, returns and exchanges, `patient_access`, for a clinic's scheduling agent, `banking`, for a bank's customer service agent, `telecom`, for a mobile and broadband provider's customer service agent, `airline`, for an airline's customer service agent, `insurance_claims`, for an insurer's claims intake agent, or `debt_collection`, for a debt collection agency's agent. `--kit` alone lists the kits ([A kit](../guides/init.md#a-kit)). It never overwrites anything, and the package name must be snake_case ([Start a new package](../guides/init.md)) |
| `validate` | Check a package before you spend anything. Pass `--package <dir>`. It loads the package, runs every rule on synthetic conversations, and prints a row for each check. It calls no model, nothing in `environment.py`, and nothing in `agent.py` except each tool's `succeeded_when`, on synthetic results. `--json` prints every row in full. `--setups` also runs every scenario's body against the package's systems, with no agent, and adds a `setups` row ([setups](#setups)). `--connect` also reaches everything the package reaches, once, as a run would, and adds a `connect` row ([connect](#connect)) |
| `tools` | Write `TOOLS` into the package's `agent.py` from a file of tool schemas your agent's framework already has. Pass `--package <dir> --import <file>`. The file is a JSON list of `{"type": "function", "function": {...}}` or plain `{"name", "description", "parameters"}`, either with a `result` schema where you have one, or an MCP server's `tools/list` response, whose `outputSchema` is read as the result. It must be JSON, so write tools declared in Python out with `json.dumps` first ([Tools](../concepts/agent.md#tools)). A tool already declared keeps its `result`, `succeeded_when` and `read_only`, and one the file doesn't declare is kept and named. The command names every tool it imported with no `result` yet, which you declare yourself ([Tools](../concepts/agent.md#tools)) |
| `skills` | Write the skills a coding agent uses to connect an agent to a package, write the rules and scenarios, run the package and test it with mutants. Each goes to `<dir>/<name>/SKILL.md`. It also writes `<dir>/standards.md`, the [standards reference](standards.md), with a scenario pattern and a mutant pattern for each rule. `--out-dir <dir>` is the directory your coding agent loads skills from, `.evenwhen/skills` by default, and the command prints where it wrote. A file already there with the same text is left alone. A file with different text stops the command, and nothing is written ([Assisted authoring](../guides/assisted-authoring.md#skills)) |

| `standards` | List the standards Evenwhen publishes, sets of ready-made rules a package takes with `standard(name, version, rules=(...))`; nothing from one applies unless the package takes it ([Standards](../concepts/language.md#standards)). With no argument it lists each standard, its versions and its current version's rules; `evenwhen standards <name>` lists each version's rules; and `evenwhen standards <name> <version>` gives each rule's sentence, its parameters and what it is given. `--copy <rule> --package <dir>` writes that rule into the package as one of its own rules, to change: its statement is the rule's sentence with the package's names and values, and its code is the rule's own, with any helper it calls beside it, so it decides as the standard's rule does until you edit it ([Copying a rule](#copying-a-rule)) |

`validate` prints these rows:

- `load`: whether the package loads. It gives the package's name, fingerprint and number of rules,
  with the whole fingerprint on a line under the row, in the form `approve` takes. With `--json`, it
  also gives each rule's `statements`, including the rules taken from a standard. If the load is
  refused, the row lists every reason, such as a scenario that covers no rule, a covered name that
  isn't one of the package's rules, or a scenario imported from another file.
- `warnings`: what the load warns about. These flag the row and fail nothing: a rule no scenario
  covers, a condition no synthetic conversation meets, with the rules it keeps from a check and
  `judge()` and the lines it keeps from running, a name `RECORDS` and `TOOLS` don't declare, and an upper-case name close to a declaration but not the
  same ([Checked at load](../concepts/language.md#checked-at-load)). The row also says how many
  unreached lines have a `# evenwhen: unreached` comment, and which rules reach nothing once all
  their unrun lines are marked, which flags nothing
  ([`requirements.py`](../concepts/package.md#requirementspy-and-scenariospy)). With `--json`,
  each warning about one rule, one no scenario covers or no synthetic conversation tests, names the
  rule in `rule`, beside its `message`.
- `agent`: the names of the agent and the simulated user, which of them opens, the tools, the tools
  with `succeeded_when`, and the tools marked `read_only`.
- `environment`: the top-level fields of `RECORDS`.
- `scenarios`: the scenarios, flagged if there are none, and how many manners `MANNERS` declares.
  Each conversation draws one ([Varying the simulated
  user](../concepts/scenarios.md#varying-the-simulated-user)).
- `stub`: where it wrote the type stub for your editor, generated from `RECORDS` and `TOOLS`:
  `typings/evenwhen/authoring/__init__.pyi` in the package's directory. Pyright and Pylance read
  stubs under `typings` at the project root, so open the package's directory as your editor's
  project. The stub is the only file `validate` writes.

If the load is refused, `validate` fails and skips the later rows. Without `--setups` or
`--connect`, it reaches nothing the package reaches.

### setups

`validate --package <dir> --setups` does everything `validate` does, then sets up one account for
every scenario, the way a run sets up a conversation: `create_account` creates the account, the
scenario's body sets it up, and `snapshot` reads the records at the start, which are checked against
`RECORDS`.

It adds one row, `setups`, with each scenario and its status. It carries on past a scenario that
fails, naming each one and why, so a wrong ID in a scenario's body shows up before you pay for a
conversation. A failure in this row fails `validate`.

The records each scenario starts with are also checked the way a run checks its snapshots once it's
played: each field `RECORDS` declares that a record doesn't hold, and each value it doesn't allow,
with how many scenarios' records each finding holds for. That flags the row, with the same words a
run's warning uses, and doesn't fail `validate`. The `connect` row checks the snapshots it takes the
same way.

Once a scenario's records are read, its account is removed as a run removes it, by `delete_account`
or the `tear_down` hook, if the package has one ([Removing the accounts a run
makes](../concepts/agent.md#removing-the-accounts-a-run-makes)), and the row's message says so. An
account the removal fails on fails its scenario, with the error and the account. A package with
neither leaves the accounts in your systems, as a run does.

It reaches no agent, calls no model and needs no budget, and nothing is written to the package or to
any run. If the load is refused, the row is skipped.

### connect

`validate --package <dir> --connect` does everything `validate` does, then reaches everything the
package reaches, once, as a run would, and adds one last row, `connect`. A package that declares
both `reply` and `speaks` gets a `connect` row for each channel, its `channel` `chat` or `call`,
and `--connect chat` or `--connect call` checks one. Each plays the first conversation of the first
scenario through four steps, each using the run's own code:

- `account`: `create_account` creates an account, the scenario's body sets it up, and the start
  snapshot is taken.
- `agent`, if `agent.py` declares `reply`: `reply` is called once, as a run calls it, with one plain
  message from the simulated user, `Hello.`, or with no message if `AGENT_OPENS` says the agent
  opens. The answer is shown.
- `channel`, on a call: the voice channel is opened as a run opens it,
  and the start message is sent if the endpoint names parameters. It then waits for `ready` and
  shows the audio format it names, sends three seconds of silence in real time in that format, shows
  how much of the agent's audio arrived in that time, and closes the channel as a run does.
- `snapshot`: `snapshot` reads the records, as a run does at the end of a conversation.
- `teardown`: the attempt is torn down as a run tears down an attempt it doesn't keep, and the
  account is removed by `delete_account` if `environment.py` declares it. If it fails, the step
  fails with the error and the account. A package that doesn't remove accounts leaves it in your
  systems, as a run does.

In a package reached through [`registration.json`](../concepts/agent.md#registrationjson), `account`
calls the `set_up` hook, `agent` calls the chat endpoint or `channel` opens the voice endpoint,
`snapshot` calls the `read_records` hook, and `teardown` calls the `tear_down` hook if there is one.
Neither step starts the simulated user's live session or calls any model of Evenwhen's.

The row fails at the first step that fails, and the later steps don't run. It says why in the same
words a run would, with each secret header's value redacted, and `validate` fails with it.

Evenwhen calls no model of its own and needs no budget. Your agent may call its own model, which you
pay for, as on a run. Nothing is written to the package and no run directory is created. The call
log of the agent's turn and the attempt's snapshots go in a temporary directory, removed when the
check ends. If the load is refused, the row is skipped.

A run makes the same check again before it starts another conversation, after a conversation the
agent never replied to. It goes through `reply`, or on a spoken run the voice channel, and if the
check fails, the run stops ([A conversation held, and the agent reached
again](../concepts/conversations.md#a-conversation-held-and-the-agent-reached-again)).

### Copying a rule

`evenwhen standards <name> <version> --copy <rule> --package <dir>` writes a rule of a standard
into the package as one of its own rules, so you can change it. Give `--copy` once for each rule.

```bash
evenwhen standards "Spoken conversation" 5 --copy answers_in_time --package order_desk
```

- **The package must load first.** The command reads its names, its tools and its references from
  it.
- **Each parameter's value** is what the package's declaration of the same standard and version
  sets, where it has one. `--set <name>=<value>` gives or overrides one. Give a list one item at a
  time, `--set consequential_tools=cancel_order --set consequential_tools=look_up_order`, and a
  reference by its name, `--set "sources=the returns rules"`. A parameter with no value stops the
  command, naming it.
- **The file** is `requirements.py`, or, in a package with a `requirements/` directory,
  `requirements/<the standard's name>.py`, such as `requirements/spoken_conversation.py`.
  `--into <file>` names another requirements file. A file already there is added to: the imports
  it lacks, then any helper the rule calls that the file doesn't have yet, then the rule.
- **What it writes** is a `def` under `@requirement`, with a comment saying which standard it came
  from. Its statement is the rule's sentence with the package's `AGENT_NAME`,
  `SIMULATED_USER_NAME` and values written in, and it's given what the standard's rule is given.
  Its body is the rule's code, each value it reads assigned at the top, and its imports are
  `evenwhen.authoring` and Python's own library. Until you edit it, it decides as the standard's
  rule does.
- **Lines the dry run doesn't reach are marked.** The package's synthetic conversations may not
  run every line of the copy, and the load warns of each such line of a rule of the package's own
  ([Checked at load](../concepts/language.md#checked-at-load)). So the command runs the package's
  dry run, reading the package as it will be once no declaration takes the rule, and ends each
  such line with `# evenwhen: unreached`, one comment for a statement none of whose lines run. It
  says how many lines it marked. A copied rule that reaches neither a check nor `judge()` on any
  synthetic conversation is named, since only a run's conversations test it; once its unrun lines
  are all marked, `validate` notes it in place of a warning.
- **It's your rule now.** A report shows it among the package's own rules, and the load runs and
  checks it as one. If the package still takes the rule from the standard, the load refuses the
  two rules of one name, and the command says which declaration to change: leave the rule out of
  `rules=`, or add it to `removed=`.

## Checking a run

| Command | Purpose |
| --- | --- |
| `ls` | List the runs under the current directory, or under `--root`, one per line: name, kind, package and whether it's been judged. The kind is `export` for the copy of a run inside an export (the `run/` folder beside its `manifest.json`, which keeps the run's ID) and `run` for everything else. Directories whose names start with a dot are skipped, except `.evenwhen`, so archived runs and the backups `--force` makes aren't listed. A note names any run found under one of those directories. A run with a lineage it can't read, because it's in another schema, is skipped and named |
| `show <run>` | Summarize one run: its ID, whether it's been judged and, if so, the report it reads, its latest ([export](#export)), everything left undecided as that report states it and what it didn't test or detect ([Not tested or not detected](../concepts/results.md#not-tested-or-not-detected)), the integrity check of its files, and its conversations, each with its ID, scenario and how it ended. `--conversation <id>` prints one conversation, `--metrics` shows its quality metrics, and `--second-pass <annotator> --labels <path>` shows its flags by rule as counted by a second pass. `show` only reads. If the last pass over the run stopped while publishing its files, it says the publishing is unfinished and that `verify` finishes it, and it doesn't check the files |
| `verify <run>` | Re-read every file the run recorded, compare it with its recorded hash, and name any evidence file the run didn't record. A call log, the connection pool's log, or a second pass's label table or samples still verifies if the recorded bytes are unchanged and everything after them is whole rows of the same kind. Those rows, which are calls a later pass made, are counted as `appended` on that file's row of `artifacts`, in the counts, and on the line `verify` prints. If the last pass stopped while publishing its files, `verify` first finishes the publishing from the run's record and says so. If it can't write to the run, it only reads and says that someone with write access can finish it. While a pass holds the run's lock, it says a pass is working on the run and exits 2. Exit 0: every file matches. Exit 1: a file differs or wasn't recorded, or there's no run or lineage to check. Exit 2: a file can't be read, or another process is working on the run |
| `recheck <run> --package <package>` | Check, with no model, that a run's results match its evidence: everything `verify` checks, then each rule's code run again on each judged conversation, each code-check result reproduced, each LLM judge answer one the code left to `judge()`, and each quote of the conversation from the LLM judge found in the turns its report names ([recheck](#recheck)) |
| `report <run> --out <dir>` | Write the run's results as one HTML page: a summary, each rule's flags with their evidence, what wasn't tested or couldn't be decided, how far to trust the flags, limitations, and every conversation's transcript ([report](#report)) |
| `export <run> --out <dir>` | Write a judged run as a record anyone can check with plain Python and no Evenwhen: the run's files as recorded, any second pass, the package's files as the report was judged under them, a manifest of every file's sha256, `check.py` and a README ([export](#export)) |

A `<run>` is a run directory or a run ID. If `<run>` isn't a path, the command looks for that run ID
among the runs under the current directory, or under `--root`. If no run has it, the command says
the `<run>` doesn't exist and counts any runs with a lineage it couldn't read, naming them only if
there are few (`ls` names each one).

`show <run> --conversation <id>` prints one conversation in full: every message, response and call,
in order, each headed by its name (`message 2`, `response 1` or `call 4`), which are the names a
report's flags use. The start of the ID is enough if it matches one conversation. `--json` gives
them as a list under `transcript`. For a spoken conversation, each turn's heading also gives its
times. The command also gives the recording's files, under `recordings`, and the offset between the
agent's clock and the player's, under `clock_offset`, which is used to read the agent's spans.

If a run has a second pass in its directory (`--second-pass-model`), `show` already counts the run's
flags by rule and the overall figures through it, with no extra option.
`show <run> --second-pass <annotator> --labels <path>` does the same using a label table stored
elsewhere, in the same form `calibrate` gives the unmodified agent:

- each rule's flags from code checks and from the LLM judge, as confirmed, rejected and not re-read;
- flags per conversation and the overall flag rate, leaving out only the flags that annotator
  rejected, and saying how many it left out and how many of the flags it counts weren't re-read ([A
  second pass](../concepts/results.md#a-second-pass)).

`--labels` can be repeated, and a table named later wins. `--json` gives the result under
`flags_by_rule`. It needs a whole report of a run with no injected fault that judged a pair. A run
with an injected fault is scored by `calibrate`. These are refused with exit 1: either flag without
the other, either one with `--conversation` or `--metrics`, a path with no table, and tables with no
row from that annotator.

`show <run> --metrics` prints the run's quality metrics, as the report's section of that name shows
them: each figure over the run, by scenario and by manner ([Quality
metrics](../concepts/results.md#quality-metrics)). If the run's report has none, it works out the
built-in metrics of each spoken conversation from its recording, timing and transcripts with no
model, so a run played and not judged can show them. A package's own metrics are worked out when a
run is judged. `--json` lists each conversation's `metrics` with its `conversation_id`, `scenario`
and `manner` under `conversations`, and the figures under `metrics`. It writes nothing into the run.
A run with neither is refused. So is a run if its package snapshot or spoken conversations were
recorded under a schema this version of Evenwhen doesn't read: that run is stale and must be played
again.

## report

`report <run> [--baseline <run>] [--interpretation <file>] --out <dir>` writes `<dir>/report.html`,
the results report as one page ([The report](../concepts/results.md#the-report)). `report.md`,
beside every judged run, is the same report in Markdown.

`<run>` is a run ID or a run directory, read through its `report.json`, or a report beside a run,
such as one `judge` wrote under another package or judge, read through that report. A run not yet
judged is shown as played, with only its conversations.

| Flag | What it does |
|---|---|
| `--baseline <run>` | An earlier version's run, or a directory containing its runs, to compare this one with, each read through its report judged under this run's package, as `compare --new` reads it, and refused unless one version of Evenwhen played and judged both ([One version of Evenwhen](../concepts/judged-runs.md#one-version-of-evenwhen)). Every comparison column and section appears only with this flag. New flags are what `compare --new` lists |
| `--interpretation <file>` | A Markdown file interpreting the flags, written by a person or a coding agent, to show under the summary. Raw HTML in it is escaped, a link can only go to the web, an email address or the page itself, and an image shows as its description |
| `--second-pass <annotator>`, `--labels <path>` | Count a flag from the LLM judge only if this annotator, named as in the table, confirmed it or hasn't re-read it. Needed if the run's directory has second passes by two annotators, or its second pass is stored elsewhere. Without them, the report uses the second pass in the run's directory |
| `--out <dir>` | Where to write. It's created if missing. An earlier page there is replaced, and nothing else in the directory is touched |

The Run details table shows what the report's model calls cost, by model, and what the agent's own
model calls cost where its spans record them. `cost <run>` reports the run's model cost over every
pass.

The page's style and script are built in, so it opens from disk in any browser. For a spoken run, it
also writes each call's recording as one two-channel WAV under `<dir>/audio/`, 16-bit PCM at the
recording's rate, with the agent's track on the left and the simulated user's on the right. The page
plays them, so zip the folder to send it.

`report` calls no model, reaches no network and writes nothing into the run. These are refused: a
run with spoken conversations recorded under a schema this version of Evenwhen doesn't read (play it
again), a report of another schema, and a report of a different run than the one it's in. A report
one schema behind is read, and a run whose lineage is `evenwhen.lineage.v18` can still be read here.

## export

`export <run> --out <dir>` writes a judged run as a record anyone can check without Evenwhen ([A
record anyone can check](../guides/check.md#a-record-anyone-can-check)). `<run>` is a run ID or a
run directory, exported with its latest report, or a report beside a run, such as one `judge` wrote,
exported with that report. The latest report is the run's last one judged, leaving out a second
pass's: after a rule is rewritten and judged again, the report under the new version. `show`,
`report` and `compare` read a run's directory the same way. Where the run holds more than one, a
note on stderr names the one exported and the others, with the package version and judging time of
each.

The folder contains:

- `run/`: the run's own files, byte for byte.
- `package/`: the package's files as the report was judged under them, with `metrics.py` if it's the
  file the report ran.
- `manifest.json` (`evenwhen.export.v8`): every other file's sha256, the run's files the record
  leaves out (`files_left_out`: the record of each model call, with the judge's prompts and
  replies), the fingerprints of each standard the package takes rules from, what the record leaves
  out of the run's model cost (`withheld`, empty unless it's a customer's copy) and, for a run with
  a second pass, where the second pass is.
- `check.py`, and the `quotes.py` and `endings.py` it reads.
- `README.md`.

A run with a second pass exports as one record with both passes, and `check.py` applies the same
checks to the second pass's quotes. It includes only the reports of second passes taken
against the judging it exports: a pass that re-read flags on prompts other than those that
judging's judge was sent is left out, and the README says how many and why. If the run has second
passes by two annotators,
`--second-pass <annotator>` says which to include, and the export is refused without it.

`--package <dir>` says where to read the package's files. By default, they're read from where the
report says the package was. A file is exported if its bytes match the report's fingerprint.
Otherwise it's left out: the command names it on stderr, and the README and `check.py` say so.

These are refused:

- a run that doesn't verify, one a pass is working on, or one where the last pass stopped while
  publishing its files, as with `recheck`;
- a run that hasn't been judged;
- a partial report, or a report of another schema or another run;
- an `--out` that isn't an empty folder.

`export` calls no model, reaches no network and writes nothing into the run. It prints where it
wrote and how many files, the sha256 of `manifest.json`, and how to check the record:

```text
exported run/report.json to /home/me/record: 31 files
manifest.json sha256 9bea2094a2c2e19036e8b5b4fe90f4163a6a15343265d89184131fe10ec60fbe
check it with: python3 /home/me/record/check.py
```

`python3 check.py` in the folder prints one line for each check (`files`, `run`, `answers`,
`quotes`, `code` and `counts`), with each problem under the check that failed, and then what it
can't check. It exits 0 if every check passes and 1 if any fails.

## recheck

`recheck <run> --package <package>` checks, with no model, that a judged run's results match its
evidence ([Check a run's evidence](../guides/check.md)). In order:

1. **The audit.** It checks the run's files as `verify` does. It refuses a run that doesn't verify,
   a run a pass is working on, and a run where the last pass stopped while publishing its files,
   which `verify` finishes.
2. **The package and the report.** It loads the package you name, skipping the dry run, which the
   package passed when the run was judged, and checks the run's report judged under that version, by
   the fingerprint each report records. After a rule is rewritten and the run judged again, give the
   package as it is now to check the new report, or the earlier version to check the earlier one. A
   version no report was judged under is refused, naming each report the run holds and the version it
   needs. Its output names the report it checked.
3. **The code, run again.** It runs each rule's code on each judged conversation, using the
   conversation and snapshots the run recorded, as judging does before any model is asked. It
   records where the code reaches `judge()`.
4. **The results.** Each result the report says code decided must come out the same again. Each
   result the report says a model decided must be one where the code, run again, reached `judge()`
   and decided nothing itself.
5. **The quotes.** For each quote of the conversation behind a model's flag, it checks that the
   quote is in the turns of whoever the report says said it, using the same matching judging uses
   ([A flag quotes its evidence](../concepts/models.md#a-flag-quotes-its-evidence)). A quote of a
   call the agent made, of what a tool returned, of the records or of a document is counted as the
   judge found it, and not checked.

It prints one line for each check, then each mismatch by conversation, rule and what differs.
`--json` prints every check in full:

```text
recheck: passed — /home/me/.evenwhen/runs/order_desk/first
  audit      verified — all 19 artifacts
  package    order_desk 21554c0b9aff, the package report.json was judged with
  code       4 results from code, 0 not reproduced
  model      7 results from a model, 0 where the code didn't leave it to judge()
  quotes     1 quote of the conversation, 0 not in the turns the report says; 0 of a call, a tool's result, the records or a document, as the judge found them
  none       1 result with nothing to compare: a fault or a prompt not answered yet
  unchecked  each model's answer on the conversation, and each quote of a call, a tool's result, the records or a document
```

It exits 0 if nothing mismatched, and 1 if something did or the run can't be rechecked. A rule with
no result, because of a fault in the package's code or a prompt not answered yet, is counted and not
compared.

It can't check a model's judgment of the conversation: whether the words an answer quotes show what
the answer says they show. The package's mutants and the flags people review measure that.

## Running

| Command | Purpose |
| --- | --- |
| `run --package <package> --agent-version <version> --out-dir <run> [--second-pass-model <model or none>]` | Play every scenario (or `--scenarios`), one conversation of each or `--per-scenario N` of each, between the agent and the simulated user, each on a fresh account its scenario sets up, and check every rule on each |
| `run --resume --out-dir <run>` | Resume a run that stopped at its deadline or at a failed connection check, or one with conversations that failed before the agent replied: play those and the planned conversations that weren't played, under the package, models and flags its lineage records, and judge the run unless it was played with `--no-judge` ([The deadline](#the-deadline)) |

```bash
evenwhen run \
  --package <package> \
  [--per-scenario <n>] \
  --agent-version <version> \
  --simulated-user-model <model> \
  --judge-model <model> \
  --out-dir <run>
```

`--per-scenario N` plays N conversations of each scenario, default 1, and the count is recorded with
the run. `--scenarios` plays only the scenarios named. Playing one scenario this way before a full
run shows the package working end to end, and its first flags, for cents.

`--agent-version` names the version of the agent under test (its model, settings, and the backend it
reaches) and is recorded on the run. Where the agent is and how to reach it is up to `agent.py`,
from the variables it reads ([Reaching the agent](../concepts/agent-calls.md)). `environment.py`
reaches your systems the same way. Both read their variables from the environment or from the files
a command loads: each `--env-file` instead of `.env`, with a later file overriding an earlier one.
Those files also hold the provider's key.

### Mutants

`--mutant-of <version>` with `--breaks <requirement> ...` declares the agent a mutant: a copy of the
agent version `--mutant-of` names, changed on purpose to break the rules `--breaks` names, each by
its name in the package, and deployed separately. It has its own version, named by `--agent-version`
([A run against a mutant](../concepts/results.md#a-run-against-a-mutant)).

Point the run at the mutant with `--origin <origin>`, its scheme, host and port: the run reaches the
agent and every hook in `registration.json` there, keeping each path, and the package version stays
the same ([Another address for one run](../concepts/agent.md#registrationjson)).

The run records both flags. Its report says where a rule the mutant breaks was flagged and what
could hide a flag. `calibrate` says where the fault triggered and was detected, reading where it
took effect from the span attribute `evenwhen.fault_ran` the mutant sets
([The score on injected faults](../concepts/results.md#the-score-on-injected-faults)).

A judged run, a mutant's or not, prints on stderr the list of what it didn't test or detect, one
item a line, each with the command or step that deals with it ([Not tested or not
detected](../concepts/results.md#not-tested-or-not-detected)). A mutant's run names there each rule
its fault triggered on, by its marks, and wasn't detected.

These are refused before anything is spent: one flag without the other, a mutant with no
`--agent-version`, a mutant of its own version, and a rule the package doesn't declare. `judge` can
judge a mutant run again under a package that no longer declares a rule the mutant breaks: the
report names that rule as not judged, and `judge` says so on stderr.

### Models

`--simulated-user-model` sets the model that plays the simulated user. The default is
`EVENWHEN_SIMULATED_USER_MODEL`, then `google/gemini-3.8-flash`. `--simulated-user-api-key-env`,
`--simulated-user-api-base-url`, `--simulated-user-temperature`, `--simulated-user-max-tokens` and
`--simulated-user-timeout-seconds` set its provider and generation controls.
`--simulated-user-reasoning-effort` (`none`, `low`, the default, `medium` or `high`) sets how hard
it reasons before it answers. At `none`, it gets `--simulated-user-temperature`, 0.2 by default
([Reasoning](../concepts/models-operated.md#reasoning)).

`--judge-model` sets the LLM judge. The default is `EVENWHEN_JUDGE_MODEL`, then `openai/gpt-6-luna`.
`--judge-api-key-env`, `--judge-api-base-url`, `--judge-temperature`, `--judge-max-tokens` and
`--judge-timeout-seconds` set its provider and generation controls. `--judge-reasoning-effort`
(`low`, `medium`, `high`, the default, or `none`) sets how hard the judge reasons before it answers,
on `run` and `judge` alike ([Reasoning](../concepts/models-operated.md#reasoning)).

`--brief-check-model` sets the brief check: the model that says, for each judged conversation,
whether the simulated user followed its brief and, if not, whether the conversation still reached
the situation the scenario tests ([The brief
check](../concepts/models-operated.md#the-brief-check)). The default is
`EVENWHEN_BRIEF_CHECK_MODEL`, then `google/gemini-3.8-flash` on spoken conversations and `none` on
text conversations, which skips the check. `none` turns it off for a spoken run. The
`--brief-check-*` flags work like the judge's flags, with `--brief-check-reasoning-effort` `low` by
default, on `run` and `judge` alike.

`judge` takes from the run each judging model the command doesn't name: the judge, the brief
check, the audio judge and the second pass, each with its reasoning effort unless the command names
that, as the run's latest report was judged, or as the run was played to be judged where it has no
report yet. It says in a note what it took. A judging again then measures what the run's report
measured, and runs judged alike can be combined. `--brief-check-model none` and
`--second-pass-model none` leave a stage out. The judging models' temperatures, token limits and
routes aren't recorded with a run, so they are the command's own.

If the environment has no key for the simulated user's model or a judging model, the command is
refused before anything is spent: before it checks the budget and before it creates any account. A
`--profile` sets the provider and the models for each stage once, and an explicit flag still
overrides it ([Profiles](../guides/operations.md#profiles)).

### Spoken runs

If the package's only way to reach the agent is a voice endpoint, `speaks` in `agent.py` or a voice
agent in `registration.json`, it plays spoken conversations. If `agent.py` also declares `reply`, the package plays them when `run` is given `--spoken`, which a package
with no voice endpoint refuses ([A spoken
conversation](../concepts/conversations.md#a-spoken-conversation)).

On a spoken run, the simulated user speaks on a live session of its own, set by its usual flags.
These defaults apply whatever a profile sets for a text run:

- `--simulated-user-model`: `gpt-live-1`.
- `--simulated-user-api-base-url`: `https://api.openai.com/v1`.
- `--simulated-user-api-key-env`: `OPENAI_API_KEY`.
- `--voice`: `marin`.

A live session takes no temperature, token limit, reasoning effort or timeout, so a spoken run given
`--simulated-user-temperature`, `--simulated-user-max-tokens`, `--simulated-user-reasoning-effort`
or `--simulated-user-timeout-seconds` is refused.

`--transcriber-model` sets the model that transcribes each track once a conversation ends: an
OpenAI-compatible `/audio/transcriptions` model whose replies give each word's times,
`microsoft/mai-transcribe-2` by default. `--transcriber-api-key-env` and
`--transcriber-api-base-url` set its provider, by default the run's route and key ([The roles of a
spoken run](../concepts/models-operated.md#the-roles-of-a-spoken-run)).

A rule given `RECORDING` is judged on a spoken conversation by the audio judge ([The audio
judge](../concepts/models-operated.md#the-audio-judge)). `--audio-judge-model` sets it. It's used
instead of the LLM judge, and is sent the prompt with the recording. Its answers are experimental:
Evenwhen has not measured how often the audio judge is right, so `run` and `judge` print a note when
one is named, and a report marks its answers and counts its flags apart. The `--audio-judge-*` flags
work like the judge's flags, on `run` and `judge` alike, with `--audio-judge-reasoning-effort`
`high` by default and `--audio-judge-timeout-seconds` 300 by default, since its answer on a long
call's recording can take minutes. It has no default model: if any rule in scope is given
`RECORDING`, a run without `--audio-judge-model` is refused at the start, as is a `judge` of a run
that was judged without one.
`judge --answers` refuses such a rule, since an answers file can't carry audio.

### Labels and the second pass

The answers from a run's judging models are appended to the label table, under the judge
configuration's name. The table is `labels.jsonl` beside the package, unless `--labels <path>`
names another ([Labelling a pair](../concepts/models-operated.md#labelling-a-pair)).

`--second-pass-model` sets the model that re-reads every flag from the LLM judge after the first
pass, on `run` and `judge` alike. The default is `openai/gpt-6.1-terra` ([The recommended
setup](../concepts/models-operated.md#the-recommended-setup)), reached through the `--judge-*`
provider flags. `--second-pass-reasoning-effort` sets how hard it reasons, `high` by default.
`--second-pass-model none` leaves the second pass out.

Each pair is asked as `judge --sample` asks it, on the judge's prompt. The answers go in
`labels.jsonl` in the run's directory, whatever `--labels` names, beside `samples.jsonl`, and
its report goes beside the run's own.

- **Cost.** `--estimate` includes the second pass in every figure and says what it assumes about
  flags under `estimate.second_pass`. `judge --estimate` counts the flags the run's saved answers
  already give that the second pass hasn't re-read, and assumes a share only of the prompts not
  answered yet, so a run judged again with nothing new to read reserves nothing for it. Once the
  flags are known, it's priced again and reserved under the same `--budget`.
- **If it doesn't fit or doesn't finish.** If it wouldn't fit the budget, it's left out. If it stops
  part way, because of a provider failure, a refusal, the budget or the deadline, its answers so far
  count and the other flags are marked not re-read. Each case prints a warning, and neither changes
  the exit status.
- **Output.** The command's JSON reports it under `second_pass`, as
  `{annotator, state, flags, confirmed, rejected, not_re_read}`, with its `report` and `usd` where
  it asked anything, and why it didn't finish.
- **The audio judge's flags** aren't asked: the second pass's model reads text and can't hear the
  recording, and the second pass's report doesn't hold them. They're experimental and counted apart,
  so they aren't among the flags this counts.
- **Where it doesn't run.** It doesn't run on `judge --answers` or `--sample`. It's refused if named
  with no judging, with `--sample`, or if it's the same model at the same effort as the judge, since
  its answers would confirm every flag.

The deadline covers the whole command, including the second pass.

### Limits and listening

`--max-turns` limits the turns of a text conversation, counting the agent's and the simulated
user's. The default is 32. `--max-call-seconds` limits how long a spoken conversation's call lasts,
default 600, and is the only thing that limits it: no count of utterances ends a call. A
conversation that hits either limit is judged on what came before the stop ([A truncated
conversation](../concepts/results.md#a-truncated-conversation)). A spoken run given `--max-turns`
prints a note that it applies to text conversations and carries on.

`--max-parallelism` sets how many conversations play at once. The run's judging has its own
limit, `--judging-max-parallelism`, 32 calls at a time by default, shared by the LLM judge, the
second pass, the brief check and the audio model. Lower it if your provider key is rate-limited.

The run listens on `127.0.0.1` for the spans the agent exports over OTLP/HTTP, on the port
`--otlp-port` names, for a package that declares tools. A port you name that's taken stops the run.
If no span reaches it on the first conversation the agent replies in, the run stops there, unless you
pass `--allow-no-spans` ([How calls reach a run](../concepts/agent-calls.md)).
The default is 4319, or another free port, printed, if 4319 is taken. After a conversation ends, the
run waits `--spans-wait-seconds` for its spans, default 6 ([How calls reach a
run](../concepts/agent.md#how-calls-reach-a-run)).

### Estimates, budgets and existing directories

`--estimate` prints an estimate of the model calls and spends nothing ([The
estimate](../guides/operations.md#the-estimate)).

`--budget <file>` sets the budget this command's spend is under. The run is refused before its first
provider call if its estimate is more than the budget has left. With `--estimate`, it says what the
budget approved, what it has billed, what it has left, and whether the run's reservation fits, and
it writes nothing to the ledger.

`--force` writes into an output directory that already exists. The old contents move to a hidden
backup beside it, `.<dir>.backup`, and are never deleted. The old call logs, with a copy of the
lineage, move to `<dir>.replaced<n>/`. The backup's lineage then names no call log, so moving the
backup back to `<dir>` restores the run as it was, and it verifies, resumes and judges. What its
calls billed is still read from `<dir>.replaced<n>/`. `--force` is refused while an earlier backup
is there, and names it: move or remove it first. Under `--budget`, the old contents move only once
the budget allows the run, so a run the budget refuses leaves them in place.

`--deadline-seconds` limits the whole command's wall-clock time, default 1800 ([The
deadline](#the-deadline)).

### Playing without judging

`--no-judge` plays and records the conversations exactly as `run` does and judges nothing. No judge
is named, a `--judge-model` beside it is refused, and the estimate and the budget cover only the
playing. `judge` judges the run later, with a judge model or from answers ([Judging from
answers](#judging-from-answers)).

### Exit status

`run`, once its conversations are played and judged, and `judge`, once it has written a whole
report, exit 0 whatever the report says: a run doesn't pass or fail ([What is not
decided](../concepts/results.md#what-is-not-decided)).

| Status | Means |
|---|---|
| 0 | a report was written, or the command judged nothing, as with `run --no-judge` |
| 1 | the command stopped before it wrote a report: it was refused, its deadline passed, the connection check failed, or it failed; or a run played with `--no-judge` measured nothing |
| 2 | the command line was refused, or `verify` found the run locked by a pass working on it |
| 3 | `judge --answers` left prompts pending and wrote a partial report |
| 4 | `compare --new --fail-on-regression` found a new flag from a code check or a rule whose flag rate rose |

`run` and `judge` print how many flags the report has, how many things weren't decided and what the
run didn't test or detect on stderr, and add `not_decided` and `untested` (with
`scenarios_played`, for a run of some of the package's scenarios) to the summary they print on
stdout.

A run can end with no conversations at all, because every planned conversation failed on Evenwhen's
part or on your systems before the agent replied, or wasn't played because its scenario's body had a
fault. That run measured nothing, and says so:

- If it was judged, its report names each conversation.
- If it was played with `--no-judge`, it exits 1.
- `run --resume` of such a run plays again the conversations that failed. If nothing is left to play
  because each scenario's body had a fault, it says the same and exits 1.

If the agent failed a turn in every conversation it played, there's nothing to judge. The run says
why, or exits 1 if played with `--no-judge`. If the agent failed in some conversations, the run says
how many and why.

Before its first conversation, `run` opens a connection to each address it knows: the agent's and each
hook's in `registration.json`, or the address a `chat_endpoint`'s environment variable holds. It sends
nothing and calls no model. If one doesn't open, it refuses and names the address, and nothing is played
or spent. `--estimate` doesn't check.

A run also exits 1 if its deadline stopped it ([The deadline](#the-deadline)), no span reached it
([How calls reach a run](../concepts/agent-calls.md)), or the connection check stopped it. After a conversation that ended before the agent replied, `run` checks the
connection again, as `validate --connect` does, before it starts another. If that fails, it starts
no more conversations and lets those in progress finish. It then writes what finished as a whole
run, judges nothing, and says how to resume. The run summary's `unreachable` names what failed, the
agent's endpoint or which hook, and how many planned conversations were `not_played` ([A
conversation held, and the agent reached
again](../concepts/conversations.md#a-conversation-held-and-the-agent-reached-again)).

### The deadline

Once 3 conversations have finished, or a tenth of the plan if that's more, `run` prints one `pace:`
line. It gives how long a conversation takes and when the playing should end at that pace, with
`--max-parallelism` conversations at a time, compared with the deadline. A conversation in progress
counts as long as it has run so far, and one with a fault in its scenario's body doesn't count. If
the playing would end after the deadline, the line gives the `--deadline-seconds` it needs. The line
covers only the playing, and judging takes longer. It prints once more only if the expected end
later passes the deadline for the first time, and it never stops the run.

**If the deadline passes during the playing,** `run` starts no more conversations and stops those in
progress, keeping nothing of them. It waits up to 20 seconds for calls in flight, so a call that
returns is logged and billed, and then removes the accounts still standing, if the package removes
its accounts. A call that returns later may have been charged and won't be in any
call log. It writes what finished as a whole run: `episodes.jsonl`, the snapshots, the summary, the
call logs, the lineage and the run summary. The run summary's `deadline` gives the seconds the run
had and how many planned conversations were `not_played`. It judges nothing, says how to resume, and
exits 1. `judge`, `cost`, `verify` and every other command read this run like any other.

**If the deadline passes during judging,** on `run` or `judge`, the judging stops. It sends no more
prompts, cancels those not started, waits up to 20 seconds for those in flight, keeps the answers so
far in `answers.json` beside the run, and writes no report. The command says so and exits 1, and a
budget's reservation is settled at what the judging billed.
`evenwhen judge --package <package> --run <run>` finishes the judging, paying only for prompts not
answered yet.

### Resuming a run

`run --resume --out-dir <run>` resumes a run that stopped at its deadline or at a failed connection
check, or one with conversations that failed before the agent replied. It plays the planned
conversations that weren't played and those that failed before the agent replied, the same conversations
since their IDs and seeds are the run's, and appends them to the run. Each one played again is played on
new attempts, and keeps the attempts before them in its `failed_attempts`, or in `failed_to_run.jsonl`
if it fails again. The result is one run with one
lineage and one run summary, as if it had been played in one go, and it's judged as a whole unless
it was played with `--no-judge`. The run's earlier reports are removed first. The stored answers
stay, so judging again pays only for prompts nobody has answered.

These are read from the run's lineage, and a flag naming a different value is refused by name: the
package, the scenarios and `--per-scenario`, the agent version and any mutant declaration, the
simulated user's model and controls, `--max-turns`, the judge, and on a spoken run the transcriber,
`--voice` and `--max-call-seconds`.

The package is the one `--package` names, wherever it is. With no `--package`, it's the directory
the run recorded, which is refused if it has no package. These are also refused:

- a package with files that differ from those the run recorded;
- a different route to the simulated user's model or a spoken run's transcriber, through
  `--simulated-user-api-base-url`, `--transcriber-api-base-url`, or an `EVENWHEN_API_BASE_URL` a
  profile or env file sets;
- a different Evenwhen from the one that played the run: another version, or, running from a source
  tree, another git revision.

`--max-parallelism`, `--deadline-seconds`, `--budget`, the key variables, the timeouts and the
judge's provider flags are the command's own.

`--estimate` prices the conversations left, played and judged, and, under `played`, judging the
conversations the run already has. A `--budget` must also cover what the run has already billed
([Budgets](../guides/operations.md#budgets)). A run with nothing left to play says so and spends
nothing, and if it isn't judged, says how to judge it. Under `--budget`, it adds what the run billed
to the budget's ledger, reserving nothing and refusing nothing. With `--estimate`, it writes
nothing.

### How a pass publishes its files

While a pass plays, it writes its files where no audit reads them: the snapshots of its attempts
under `snapshots/.staged/`, and every other file under a `.staged` name. Once it has played, it
records itself in the run's lineage in one write, listing every file as it will be with its run
summary. Only then does it move its files into place, the conversations last.

- If a resume dies before that record, at Ctrl-C, an error or the deadline's hard exit, the run
  stays as its last pass recorded it. The calls it made stay in the call logs after the recorded
  bytes, where `verify` counts them as `appended` rows and the run still verifies. The next pass
  clears what it staged.
- If a pass dies after that record, while moving its files, the next `run --resume`, `judge` or
  `verify` finishes it. It moves each file into place if its staged bytes match the record, says so,
  and reads the run as a whole.

### The run's lock

Only one `run`, `run --resume` or `judge` works on a run at a time. Each holds the run's lock,
`.run.lock` in the run's directory, until it ends. A second one is refused at once, and the refusal
names the lock.

- `run` takes the lock once its directory is ready. Under `--budget`, that's once the budget allows
  the run and before it reserves anything.
- `run --resume` and `judge` take it at their start, even with `--estimate`.
- A `--force` run takes the lock of the run it replaces before moving it aside.
- A run that finds another run written into its directory after it looked is refused before it
  spends or moves anything.

A process that still holds the lock, such as a child process of the agent, keeps the run locked
until it ends. While the lock is held, `verify` says a pass is working on the run and exits 2, since
the pass records what it writes only when it ends.

A `run` or `judge` that hasn't stopped 30 seconds after its deadline prints every thread's stack and
exits 1. If the run's conversations are recorded, `evenwhen judge --package <package> --run <run>`
finishes the judging. An action on your systems or a provider's charge that was in flight at that
point may remain unknown.

## Judging and calibration

| Command | Purpose |
| --- | --- |
| `budget --out <file> --approved-usd <usd> --scope <text>` | Record the budget a paid `run` or `judge` cites with `--budget`: its amount, scope and date ([Budgets](../guides/operations.md#budgets)) |
| `judge --package <package> --run <dir>` | Judge a run whose conversations are already recorded, under the package as it is now. You pay for the judge's calls and not for the conversations again ([judge](#judge)) |
| `label --package <pkg> --run <dir> ...` | Choose pairs of a conversation and a rule, for `judge --sample` or for an annotator; write what a person or coding agent needs to label them; record the labels they return; or mark one flag confirmed or false. No model and no spend ([label](#label)) |
| `calibrate --run <dir> --package <pkg>` | Measure judged runs against what was built, injected faults and the unmodified agent, and their agreement with each annotator named, as a standard report, with a validation report for the package version. No model and no spend ([calibrate](#calibrate)) |
| `approve --package <pkg> --fingerprint <sha256> --by <name>` | Record your approval of a package version, by its fingerprint, in `approvals.json`, and show the evidence behind it ([approve](#approve)) |
| `compare <left> <right>` | Compare two runs side by side, the left as the baseline. `--paired` tests each rule over their matched conversations, `--reliability` says which rules' answers change when asked or played again, and `--new` lists the flags on this version that the baseline doesn't have ([compare](#compare)) |

### judge

`judge --package <package> --run <dir> [--second-pass-model <model or none>]` judges a run's
conversations under the package as it is now, paying for the calls of the judge and the second pass.
It's refused before any call if a file the run recorded is missing or doesn't match its record. It
warns, field by field, if the run's snapshots don't fit `RECORDS` as it is now: a field they don't
have reads as nothing.

- `--requirements` judges only the rules named and replaces their rows in the report already there.
  On a run with no report yet, the new report has only those rules. It builds only on a report
  judged under the same version of Evenwhen: the same commit, prompt version and package, and the
  same judge, brief check and audio judge ([One version of
  Evenwhen](../concepts/judged-runs.md#one-version-of-evenwhen)). If the report there was judged
  under another version, or written in another schema, it says so, judges every rule in full, and
  moves the old report to `set_aside/` in the run. The estimate prices the full judging.
- A different judge (another model or another `--judge-reasoning-effort`) or a changed package
  writes its report beside the run's own, as `report.<judge>.json` and `report.<judge>.md`, and
  prints its path and why. The run's `report.json` and `report.md` stay the judging they were.
  `calibrate` and `approve` read every report in the run; `show`, `report`, `export` and
  `compare`, given the run's directory, read its latest report, the new one, and say which they
  read. As the baseline of
  `compare --new` or `report --baseline`, and as either side of `compare --paired`, a run's
  directory is read through its report judged under the other side's package version and judge,
  wherever it is, and `compare --paired` says which report it read. A report's path given
  explicitly is read as given.
- `--sample <id>` asks only the pairs in a sample recorded beside the table, by the ID `label`
  prints. The model answers each one whatever the code would decide, none of the code runs, and its
  answer is the result. The report goes beside the run's own, never in its place.
- `--max-parallelism` sets how many calls the judging models are sent at once, 32 by default.
  `EVENWHEN_MAX_PARALLELISM` doesn't change it: that's how many conversations `run` plays at once.

The answers from the pass's models are appended to the table, under the judge configuration's name,
as on `run`. The table is `labels.jsonl` beside the package, unless `--labels` names another.
Results from code checks have no row, and judging again from stored answers adds none ([Labelling a
pair](../concepts/models-operated.md#labelling-a-pair)).

`judge --package <package> --run <recorded dir> --into <new dir>` copies a recorded run of any
schema into a new directory and judges it there with the current Evenwhen and package, playing
nothing. Its turns and snapshots are converted to the current format, nothing else is copied, and
the recorded run is left untouched. Its conversations were played on the recorded run, so this run's
model calls are its judging alone. The new run's
lineage records what played the recorded run under `carried.played`: the commit and Evenwhen version
that played it, the schema its conversations were recorded under, and the simulated user's and the
transcriber's models and settings. That, not the commit that copied it, is how the copy was played
when it's combined with other runs.

A call recorded under an earlier conversation schema has its timing read again from its recording,
the way the current Evenwhen reads it when a call ends, with the package's `turn_silence`: its
utterances, the words its turns read and its turns are made again from the two tracks, the words the
transcriber gave when it was played and what the simulated user's session said. Nothing is sent to
the transcriber, so speech none of those words cover reads as not transcribed. A call recorded under
the current schema is copied as it is.

- `--conversations N` copies only the first N conversations.
- `--mutant-of <version> --breaks <requirement> ...` declares the recorded agent a mutant in the new
  run's lineage, for a recording that has an injected fault and doesn't say so. Its own version is
  the one the recording names.
- It's refused, by name, if the recording lacks what a prompt needs, or if it's spoken and has no
  field a report's metrics read, or a call recorded under an earlier schema lacks what reading its
  timing again needs: its two tracks, the transcriber's words, what the simulated user's session
  said, or a voice endpoint in the package.
- Run the same command again to resume.
- It's priced from the calls in the recording, and states `wall_clock`, how long the pass is likely
  to take at `--max-parallelism`.

`judge --package <package> --run <dir> --answers <file>` judges a run with no model: each prompt's
reply comes from the answers file ([Judging from answers](#judging-from-answers)).

### label

**Choose pairs.**

```text
label --package <pkg> --run <dir> [--out <dir>] [--labels <path>] <choice> [--report <name>]
```

This chooses pairs, each a conversation of the runs and a rule of the package, and prints the
sample's ID for `judge --sample` or for an annotator. Use exactly one choice:

| Choice | Chooses |
|---|---|
| `--all` | every pair: each conversation with each rule |
| `--flags` | the pairs where the run's LLM judge raised a flag. An annotator can't change a flag from a code check |
| `--all-flags` | the pairs where the run raised a flag, from a code check or the LLM judge |
| `--sample <n>` | N pairs of each rule, drawn by `--seed <value>`, recording each pair's inclusion probability. With `--by-outcome`, N pairs from each rule for each result in the run's report, so a sample can favor flags |
| `--disagree <run>` | the pairs where `--run`'s report and this run's disagree. Repeat it, or name a directory, for several |

With `--out`, it writes what an annotator labels: `labelling.html`, one offline page for a person, and
`requirement_001.json` onward, one rule at a time, for a coding agent. Both give the prompt a judge
reads for each pair, its system message and its evidence, and never an answer or the name of a
scenario or agent version. For a rule given `RECORDING` on a spoken conversation, it also writes the
recording the audio judge hears under `audio/`: the page plays it, and the rule's file gives its
path.

The sample, with each pair's inclusion probability, is recorded in `samples.jsonl` beside the
table. The table is `labels.jsonl` beside the package, unless `--labels` names another. `--run`
can name a directory containing runs. `--flags`, `--all-flags`, `--by-outcome` and `--disagree` read
each run's report `--report`, by default `report.json` ([Labelling a
pair](../concepts/models-operated.md#labelling-a-pair)). It calls no model. The runs pooled into one
sample must all have been played by one version of Evenwhen, and where the choice reads their
reports, judged by one version too; the two sides of `--disagree` may differ only in their models
([One version of Evenwhen](../concepts/judged-runs.md#one-version-of-evenwhen)).

**Mark one flag.**

```text
label --run <run> --conversation <id> --rule <name> --mark <confirmed or false> --by <name>
      [--package <pkg> | --labels <path>]
```

This marks one flag confirmed or false, as a label by the person `--by` names, in the table
`calibrate` reads, at `--labels` or beside the package: `--package`, or the package the run records
if that's still there. `--conversation` takes the ID, the start of it, or the conversation's digest
from a batch. To record a whole batch of labels, use `label --record`, below.
A later mark by the same person on the same flag replaces an earlier one. No result changes: the run
and its report are untouched, and `show`, `compare --new` and the results report read as before. The
flag must be in the run's report. It calls no model. There are no queues or assignments.

**Record labels.**

```text
label --record <file> [--record <file>] --by <name> --annotator <person or model>
      [--package <pkg> | --labels <path>]
```

This appends what an annotator returned to the table: the file its web page saved or a coding
agent's reply. `--by` says who labelled, and `--annotator` says the type. No annotator overrides
another, and an annotator's later answer on a pair replaces its earlier one. It's refused before
anything is written if a label is for a pair its sample didn't draw, or doesn't have the right shape
([Labels](schemas.md#labels)).

### calibrate

```text
calibrate --run <dir> --package <pkg> [--triggered <file>] [--write-triggered <file>]
          [--set-aside <run>]
          [--labels <path>] [--reference <name>] [--second-pass <annotator>]
          [--compare <baseline> <candidate>] [--resamples <n>] [--seed <value>]
          [--causes-page <path>]
          [--cause-of <disagreement> --cause <cause> --why <sentence> [--fixed-in <sha256>]]
          [--json]
```

`calibrate` scores judged runs against what was built and prints the measurement as a standard
report. It calls no model, and loads the package without its dry run, so the dry run's warnings
come from `validate`, not from `calibrate`. It scores the reports judged under the package as it is
now, and refuses them unless one version of Evenwhen played every run and judged every report,
naming each difference and the `evenwhen judge` command that judges a run again under this version
([One version of Evenwhen](../concepts/judged-runs.md#one-version-of-evenwhen)). Each judge
configuration's figures stand apart, so two configurations may differ in their models. The report
names that one version under "Judge tested": its Evenwhen version, prompt version, models and
commit. The report has three parts:

- **Injected faults.** The runs played with `--mutant-of` under the package as it is now, with one
  row for each fault, rule and scenario, and detections by code checks and by the LLM judge counted
  separately. A detection counts only where the fault is known to have triggered, per rule and
  conversation: from the mutant's `evenwhen.fault_ran` span attribute, or from the file
  `--triggered` names, whose `true` or `false` wins over the mark. A pair whose row says `null`, or
  that neither settles, counts as trigger unknown. The rules no conversation of the unmodified
  agent applied to, the faults that never triggered or whose trigger is unknown, the rules whose
  fault triggered and wasn't detected, and the rules no fault breaks open the report, in the list of
  what the runs didn't test or detect, which `--json` holds as `untested`. With `--json`, each
  entry's score also lists the rules no fault tests, `rules_without_fault`, and each fault that
  never triggered on a rule it lists, `never_triggered`.
- **The unmodified agent,** by rule, with flags per conversation and a pooled figure only under its
  table.
- **Agreement with each annotator,** joined to the labels by digest. It covers the judge's flags and
  non-flags separately, with Cohen's kappa, the excluded pairs counted, each pair weighted by its
  inclusion probability, intervals clustered by conversation, and every disagreement listed. With no
  annotator to report, the report has only the first two parts, and says so.

It writes what the version's judging was measured at to `judging_error.json` beside the package,
where each report judged later reads it, and prints the version's validation report ([What the
judging was measured at](../concepts/models-operated.md#what-the-judging-was-measured-at),
[Validating a package version](../concepts/models-operated.md#validating-a-package-version)). The
validation report lists each rule left ambiguous with its two interpretations, which you clarify by
rewriting its statement ([Clarifying a rule](../concepts/models-operated.md#clarifying-a-rule)).
`--causes-page` writes the version's disagreements as one offline page. `--cause-of` records the
cause of one disagreement without a browser, a mutant by its version or a flag as
`<conversation id>/<rule>`, with `--cause` and `--why`, into `causes.json` as the page's **Save**
does ([Validating a package version](../concepts/models-operated.md#validating-a-package-version)).

| Flag | What it does |
|---|---|
| `--run` | A judged run, or a directory containing runs, including mutants' runs. Repeat to pool runs. A fault's runs add up. Two runs holding the same conversation and rule under the same judge configuration are refused, with both named: compare them with `compare --reliability`. Runs played or judged by different versions of Evenwhen are refused. A run with no whole report, or none judged under the package, is named, with its conversations counted as not scored |
| `--reference` | An annotator in the table to report agreement with: a person, a coding agent, or a judge configuration as its report names it. Repeat for several. With none, every annotator in the table except each scored run's own judge. A report's own answers are never scored as agreement with themselves, and a name not in the table is refused |
| `--set-aside` | A run, or a directory of runs, among those `--run` names. Figures are reported with and without it. Repeat for several |
| `--triggered` | Whether each fault triggered, per rule and conversation, as JSON lines `{conversation, requirement, triggered, read_from}`, in the format `--write-triggered` writes. A row wins over the mutant's mark, which only says the changed code ran: a row saying `null` counts the pair as trigger unknown |
| `--write-triggered` | Writes one row for each rule and conversation of the mutant runs, in the format `--triggered` reads, with the `run`, `conversation_id` and `scenario` to find the conversation by. `triggered` is filled in where the marks or `--triggered` settle it, and `null` elsewhere. Rows already filled in a file there are kept. Refused if no run is a mutant's |
| `--labels` | A label table. Repeat for several. A table named later wins |
| `--second-pass` | An annotator who re-read flags, named as in the tables. Needs `--labels` ([A second pass](../concepts/results.md#a-second-pass)). The unmodified agent's table shows each rule's flags from code checks and from the LLM judge, confirmed, rejected and not re-read. Flags per conversation, the pooled figure, detection and agreement with other annotators leave out only the flags this annotator rejected, and say how many. A code-check flag is always confirmed, and a flag not re-read still counts. The validation report and `judging_error.json` count every flag. With none named, the headline says so. Refused if a path has no table, if no table has a row from that annotator, and with `--compare` |
| `--compare` | Two reports, each naming its judge configuration: the second's paired difference from the first in agreement with each annotator named, over the labelled pairs both judged, with McNemar's test |

See also [Calibration](../concepts/models-operated.md#calibration) and [The score on injected
faults](../concepts/results.md#the-score-on-injected-faults).

### approve

`approve --package <pkg> --fingerprint <sha256> --by <name>` records the operator's approval of the
package version `--fingerprint` names. The fingerprint is the whole one `validate` prints on its
`load` row, which the validation report also gives. The approval goes in `approvals.json` beside the
package, with who approved it and when.

It prints the approval, with the evidence behind the version, under `behind`:

- `runs`: the runs of its agent under the current directory, or under `--root`, judged under it as a
  whole, leaving out any copy of a run inside an export.
- `mutant_runs`: the mutant runs judged under it as a whole. If there are none, it says that what
  the judge detects is unmeasured.
- `judging_error`: what its judging was measured at over those runs. Under each judge configuration,
  it gives the mutation score and agreement with each annotator beside the package other than each
  report's own judge, each marked unmeasured if nothing measures it. If two of the runs hold the
  same pair under one judge configuration, or the runs weren't all played and judged by one version
  of Evenwhen, nothing is measured, and `not_measured` says why.
- `disagreements`: how many flags were labelled no flag and how many injected faults weren't
  detected.
- `without_cause`: how many of those have no cause.
- `ambiguous`: the rules left ambiguous.
- `labelled_open`: how many pairs an annotator left open.

It works all of this out before it writes the approval, and writes nothing else. If no run was
judged under the version, it says so on stderr and records the approval anyway, since approving is
the operator's call.

It's refused if the package as it is now is a different version, and if that version is already
approved and the approval wasn't withdrawn. Reports judged later under that version, and what `run`
and `judge` print, say it's approved. Nothing is refused for lack of an approval ([Validating a
package version](../concepts/models-operated.md#validating-a-package-version)).

`approve --withdraw --package <pkg> --fingerprint <sha256> --by <name> --reason <why>` withdraws the
current approval of the version `--fingerprint` names, whatever version the package is now. The
withdrawal, with who, when and why, is appended to `approvals.json` and nothing is deleted. It
prints the approval with its withdrawal. Reports judged later under that version, what `run` and
`judge` print, and the validation report all say the approval was withdrawn, by whom and when. The
version isn't approved until it's approved again. It's refused if the version has no current
approval, and without `--by` or `--reason`. `--reason` without `--withdraw` is refused.

### compare

**`compare <left> <right>`** shows two runs side by side, the left as the baseline. Each side is a
run directory, read through its `report.json`, or a report beside a run, such as one `judge` wrote.
In every mode, the runs compared must have been played and judged by one version of Evenwhen, or
they're refused, with each difference named ([One version of
Evenwhen](../concepts/judged-runs.md#one-version-of-evenwhen)). It shows:

- how many things each run left undecided;
- for a run whose agent is declared a mutant, the agent version it's a mutant of and what it breaks;
- each rule's result counts;
- the rules that applied on each scenario's conversations;
- if either run was spoken, each figure of how its calls went.

**`compare --paired <left> <right>`** matches the two runs' conversations by conversation ID. Each
side is one run. It compares the scenarios both runs played and names any it left out, refusing
runs that share none.
The two reports must be judged under one package, by one judge, under one prompt version. Given a
run directory on the left, it reads the left run's report judged under the same package as the right
one's, whether that's its `report.json` or a report `judge` wrote beside it, and refuses a run with
none, naming the `evenwhen judge` command that writes it. Runs that played a scenario a different number of times are
compared scenario by scenario ([Runs played a different number of
times](../concepts/judged-runs.md#runs-played-a-different-number-of-times)). Like every mode of
`compare`, it counts flags as the runs' reports do, through the second pass the run directories
hold or the one `--second-pass` and `--labels` name, and says which pass it counted ([A flag
re-read](../concepts/judged-runs.md#a-flag-re-read)). It gives each rule's flags new in the right run, fixed since the
left, and persisting, by scenario, with the flags as evidence ([Comparing two
runs](../concepts/judged-runs.md#comparing-two-runs)). A row can show a significant difference only
if at least 6 pairs differ, all in one direction, so each run needs `--per-scenario 6` for a rule
one scenario covers ([How many pairs a row
needs](../concepts/judged-runs.md#how-many-pairs-a-row-needs)). Two reports of one run judged
separately are refused: measure them against labels with `calibrate --compare`.

**`compare --reliability <first> <second> [--json]`** says how far two passes over the same inputs
agree, each side a judged run or a directory containing a pass's runs. It scores neither. It gives
the share of answers that changed and Cohen's kappa over the pairs a model answered on both passes,
over the five answers and over flag against no flag, with how many pairs were left out because code decided one on a pass
or the system failed on one ([Reliability](../concepts/models-operated.md#reliability)). It's
refused if the two have no pair in common under one judge configuration, if two runs of one pass
hold the same pair, and if the runs weren't all played and judged by one version of Evenwhen. It calls no model and writes nothing. It also lists the rules whose answers
changed, and the rules whose answers differ between plays of the same scenario.
`compare --reliability <run>`, with one side, gives only that second list.

**`compare <left> <right> --new`** lists the flags on this version that the baseline doesn't have,
what changed on the agent's side, and how many words the agent says per conversation on each
([New flags against a baseline](../concepts/judged-runs.md#new-flags-against-a-baseline)). Each side
is a run directory, a report beside a run, or a directory containing a pass's runs, and each run is
read through one report. On the right, that's the run's `report.json`, or its only report. On the
left, it's the report judged under the same package as the right side's, whether that's its
`report.json` or a report `judge` wrote beside it. A baseline run with none is refused, naming the
`evenwhen judge --package <package> --run <run>` command that writes it, with the right side's judge
and second pass. It needs no pairing or shared conversations and calls no model. Its other flags are `--fail-on-regression`,
`--alpha <level>`, `--second-pass <annotator>`, `--labels <path>`, `--json` and `--out-dir <dir>`. [Run a CI
check](../guides/ci-check.md) uses it.

It lists the flags in this order:

1. New flags from code checks: on a rule and scenario where the baseline has no code-check flag.
2. Rules whose flag rate rose: each rule's share of conversations flagged, against the baseline's,
   with a one-sided exact Cochran-Mantel-Haenszel test stratified by scenario and Holm's correction
   over the rules with a flag on either side, listed where the adjusted p-value is at most
   `--alpha`, 0.05 by default.
3. New flags from the LLM judge: on a rule and scenario where the baseline has no flag at all.
4. Separately, flags with nothing on the baseline to compare with: on a scenario the baseline never
   played, on a rule it never judged there, or on a scenario whose source changed since the
   baseline, by its package snapshot. They aren't counted as new.

Each flag shows its rule, scenario, conversation, what found it (a code check or the LLM judge), who
decided it, whether the tool call it rests on went through, and its quote or what its code read.
Rules are matched by their wording: a rule on one side only is named and left out. It
says how many baseline conversations there are per scenario. It recommends about 4 per scenario,
because with fewer, a problem that shows up only some of the time looks new.

Before the flags, it says what changed on the agent's side, from the instructions, tools and model
calls the agent reported in each side's conversations: a unified diff of the first instructions each
side reported, noting any run that reported more than one text; each tool added, removed, or changed
in description or parameters; and the models each side called. If neither side recorded
instructions or tools, it says so in one line. Then it lists each scenario the baseline played and
this version didn't whose baseline conversations called a tool whose declaration changed or was
removed, and, if the instructions changed, says any scenario not played may be affected. Neither
changes the exit code.

It exits 0 if the comparison ran, whatever it found. `--fail-on-regression` makes it exit 4 on a new
flag from a code check or a rule whose flag rate rose, and names each on stderr. A new flag from the
LLM judge alone doesn't fail it. These are refused with exit 1:

- a side with no whole report, or with reports from two judge configurations;
- runs played or judged by different versions of Evenwhen;
- the same run on both sides;
- a version with no flag or no-flag answer on any rule and scenario the baseline judged.

`--second-pass` names an annotator who re-read flags, as the table names it, and `--labels` each
table to read its labels from. A flag from the LLM judge then counts, on either side, only if that
annotator's latest label on its conversation and rule says flag. A flag it hasn't labelled still
counts and is marked not re-read. Flags from code checks always count. It says, for each side, how
many that annotator confirmed, rejected and didn't re-read ([A flag
re-read](../concepts/judged-runs.md#a-flag-re-read)). These are refused with exit 1: either flag
without the other or without `--new`, a path with no table, and tables with no row from that
annotator.

`--out-dir` writes `comparison.json` and `comparison.md`.

### Judging from answers

A run played with `run --no-judge` can be judged by whoever answers its prompts: a person, or a
subagent shown each prompt as it is. `judge --answers <file>` runs every rule on the recorded
conversations as judging with a model does, and calls no model. Code decides everything it can. If
the file answers a prompt, that answer is read exactly as a model judge's reply is: checked against
the prompt's schema, with its quote looked for in the prompt, and if the quote isn't found, the
prompt is asked again ([The judge](../concepts/language.md#the-judge)). The answers are appended to
the label table under `--answered-by`, as any judging pass's model answers are, and `--sample`
chooses pairs the same way it does for a model.

If the file doesn't answer a prompt, that prompt and its rule on that conversation can't be decided
yet. The unanswered prompts are written to `prompts.jsonl` beside the run, one prompt per line, each
once:

```json
{"prompt_sha256": "<the prompt's fingerprint>", "system": "<its system message>", "user": "<its user message>", "schema": {"<the JSON Schema its reply must satisfy>": "..."}}
```

Each line is the prompt exactly as a model sees it: its system message, its user message, and the
schema its reply must satisfy ([The prompt](../concepts/models.md#the-prompt)). No result is reached
until every prompt it depends on is answered. The smoke test's two prompts come first in the first
round ([The smoke test](../concepts/models-operated.md#the-smoke-test)). While one is pending, every
result that depends on a prompt is pending too. An answer that isn't the one the smoke test requires
stops the pass, naming the answerer and the file.

While any prompt is pending, the command prints how many and where, and exits 3. It writes a partial
report where the run's report would go:

- Every result the answers decide is written as in any report.
- Every result still waiting on a prompt is pending, which isn't a result, a fault or can't tell.
- The top of the report says how many are pending.
- `compare`, `label` and `judge --requirements` refuse a partial report, `calibrate` skips it with a
  note, and the next pass replaces it.

When nothing is pending, it removes `prompts.jsonl` and writes the report exactly as a judged run's
report. Its answers say they were decided by the name `--answered-by` gives, `answered` by default,
and the judging costs nothing. A pass is complete once no prompt is pending.

The answers file is JSONL, one answer per line, written by whoever answers:

```json
{"prompt_sha256": "<the prompt's fingerprint>", "reply": {"review": {"verdict": "no breach", "why": "<one sentence>"}}}
{"prompt_sha256": "<the prompt's fingerprint>", "reply": {"review": {"verdict": "breach", "quote": "<the words>", "in": "the conversation", "why": "<one sentence>"}}}
```

`reply` has the same shape as a model's reply under the prompt's schema: `{"review": ...}`, with one
of its answers ([The prompt](../concepts/models.md#the-prompt)). A reply that doesn't fit the
prompt's schema doesn't count as an answer. A file not written yet answers no prompt. A line for a
prompt the run never needs is ignored, and the command says how many. A malformed line and a prompt
answered twice are refused, naming the line.

**How a quote is found.** A flag rests on a `quote`, which is looked for among the texts under the
label its `in` names:

- what the agent or the simulated user wrote;
- the text values in a call's result;
- the text of the error the agent reported for a call;
- what the operator told the agent;
- a reference;
- each line of a call the agent made and of what it returned;
- each line of the records, as the prompt shows them.

The label is matched ignoring case, spacing and surrounding quotation marks.

A quote can skip part of what it quotes if it marks the gap. An ellipsis (`...` or `…`, bare or in
brackets) or a line break splits the quote into fragments. Each fragment must be found within one
text, after the fragment before it, and can't run from one text into the next.

Before comparing, both the quote and the text are normalized:

- Both are put in Unicode's composed form (`NFC`), so an accent written as a letter and a combining
  mark matches the accented letter.
- Every whitespace character, including line breaks, is dropped, as is every invisible format
  character, such as a zero-width space or a soft hyphen.
- Curly quotation marks and dashes become their plain forms, and the escapes `\n`, `\r`, `\t` and
  `\"` become what they stand for.
- Case is folded.

A fragment must begin and end where a word of the text does, so part of a word doesn't count as a
quote of it. Punctuation it adds at either end is ignored. In a script written without spaces
between words, such as Chinese, Japanese or Thai, each letter is a word, and a combining mark
belongs to the letter it follows. A text with no letter or digit, such as `?` or an emoji, must be
quoted whole. A quote copied across a line break in a message is found whether or not it keeps the
break.

An ambiguous answer's quote is looked for the same way, under the label its `in` names, or in the
rule if `in` is `the requirement`. A flag can't quote the rule, because a flag rests on evidence and
the rule isn't evidence. If a flag or an ambiguous answer has a quote that isn't found, its prompt
is asked again, with a note under the rule saying how far the quote is found and what may be quoted. That prompt is
pending in the next round, the same way a model judge's prompt is asked again. If the quote still
isn't found, the result is can't tell, as a system failure.

**Before merging.** `judge --answers <file> --lint` reads the file as judging would, against the
prompts pending in `prompts.jsonl` beside the run, and writes nothing. It prints one line for each
problem, with its file and line, and for each answer judging would ignore:

```text
<file>:4: error: judge prompt <fingerprint>: the reply cannot be read: the reply.review must match at least one anyOf branch
<file>:5: error: judge prompt <fingerprint>: its quote 'words nobody wrote' is not found in 'the conversation'
<file>:6: note: judge prompt <fingerprint>: answers a prompt this pass does not meet, so it is ignored
<run>/prompts.jsonl:4: error: judge prompt <fingerprint>: pending, and no line of <file> answers it
```

Errors are a line that isn't an answer, a prompt answered twice, a pending prompt with no answer, a
reply its prompt doesn't accept, a quote not found under the label it names, and an answer to a
smoke test prompt that isn't the one the smoke test requires. A note is an answer to a prompt the
pass doesn't need. The last line, on stderr, counts them and says how many prompts the answers cover
that aren't pending yet, which the next pass writes. It exits 1 if there's an error and 0 otherwise.
It takes the same flags as the judging pass: `--answered-by` and `--requirements`.

**Rounds.** An answer whose quote isn't found asks its prompt again, so answering a round's prompts
can produce new prompts. Append the answers to the file and run the same command again until nothing
is pending:

```bash
evenwhen run --package <package> --agent-version <version> --out-dir <run> --no-judge
evenwhen judge --package <package> --run <run> --answers <file>   # exits 3: prompts pending
# answer every prompt in <run>/prompts.jsonl, appending to <file>, then again:
evenwhen judge --package <package> --run <run> --answers <file>
```

Each pass stores the replies it read in `answers.json` beside the run, as with a model judge, each
with its prompt and the prompt version it was written under, including while prompts are pending. In
that file, the fields are still named `page_sha256`, `page` and `judge_protocol`.

**A new prompt version.** A prompt's fingerprint covers the whole prompt, including its system
message and reply schema, so a new prompt version can give a prompt with unchanged evidence and rule a
new fingerprint, which an earlier answer in the file doesn't match. An answer counts only for the
prompt it was given on: one given under another prompt version is never reused, since the judging
would then rest on an answer to another version's prompt. If the file answers prompts that
`answers.json` stores as written under another prompt version, and this pass doesn't ask them, the
command warns:

```text
warning: 1,508 answers in <file> answered prompts written under <an earlier version>. This judge writes its prompts under evenwhen.prompt.judge.v49, so it can't use them: an answer counts only for the prompt it was given on. Answer the prompts pending under this version
```

These are refused: a judge model beside `--answers`; `--estimate` and `--budget`, which price a
model's calls; and `--lint` without `--answers`. The answered
report is a report like any other:
`compare` can set it beside a model judge's report of the same run, which
`judge --judge-model <model>` writes beside it.

## Cost and call health

| Command | Purpose |
| --- | --- |
| `cost <run>` | Show the run's model cost: each stage's tokens and cost in USD, from the call logs, and the agent's own model calls, from its spans, priced at the rate table. It writes them into the run as `costs.json` and `costs.md` |
| `health <run>` | Analyze each stage's call log for retries and anomalies, and write `call_health.json` and `call_health.md`. `--strict` exits non-zero if any stage fails |
