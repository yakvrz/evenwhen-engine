# Check each new version of your agent in CI

Copy this GitHub Actions workflow, and every pull request tells you what the new version of your
agent gets flagged for that the main branch doesn't. It has two jobs:

- **A nightly run on the main branch** plays every scenario 4 times, re-reads its flags with a
  stronger model, and keeps the run as the artifact `evenwhen-baseline`. That run is the baseline.
- **A check on each pull request** fetches the latest baseline, judges it under the package in the
  pull request, plays the new version of your agent on the scenarios you list for it, or on every
  scenario, re-reads its flags, and lists what's new against the baseline.

What to expect:

- **New flags are listed, and the job passes.** The comparison exits 0 if it ran, whatever it found.
  Each new flag says whether a code check or the LLM judge found it, and whether the tool call it
  rests on went through.
- **To fail the job on a regression, set `FAIL_ON_REGRESSION` to `true`** under the job's `env:`.
  The step then passes `--fail-on-regression` to `compare --new`, which exits 4 on a new flag from a
  code check, or on a rule whose flag rate rose significantly against the baseline ([What counts as
  a regression](#what-counts-as-a-regression)). A new flag from the LLM judge is listed but doesn't
  fail the job on its own.
- **A flag from the LLM judge counts only if the second pass confirmed it or didn't re-read it**
  ([The second pass](#the-second-pass)).
- **No command spends more than `--max-cost`.** Each refuses to start if its estimate's upper bound
  is above the limit, and stops once it has spent it ([How spending is capped](#how-spending-is-capped)).
- **The baseline has 4 conversations per scenario.** With fewer, a problem that shows up only some
  of the time can look new. The list asks whether a rule and scenario are flagged at all, not how
  often, so a known problem that becomes more frequent shows under the rules whose flag rate rose,
  not as a new flag.
- **A pull request can play only the scenarios its change affects** ([Play only what a change
  affects](#play-only-what-a-change-affects)). The nightly run plays them all.

## Set it up

Copy [ci-check.yml](ci-check.yml) to `.github/workflows/evenwhen.yml` in the repository with your
agent and its package. Then:

- add the repository secret `OPENROUTER_API_KEY`, the key Evenwhen calls its models with ([Provider
  setup](../getting-started/install.md#provider-setup));
- add the repository variable `EVENWHEN_MAX_COST_USD`, in dollars. Each Evenwhen command in a job
  gets it as `--max-cost`: the nightly `run`, and on a pull request the `judge` of the baseline and
  the `run` of the new version, each separately. The nightly run plays every scenario 4 times, so
  size the limit for its estimate's upper bound;
- optionally, commit a file listing the scenarios a pull request plays, and add the repository
  variable `EVENWHEN_SCENARIOS` with its path;
- add each credential your package's `registration.json` names as a secret, and list each under the
  workflow's `env:`. For the package `evenwhen init` writes, that's `HOOKS_TOKEN`, the token the test
  hooks accept, and `STAGING_TOKEN`, the token the mock staging API, agent service and hooks share.
  The workflow already lists these two;
- set `PACKAGE` to your package's directory;
- for a package reached on a call, add the secret `OPENAI_API_KEY`, the key of a spoken run's
  simulated user, under `env:`;
- in both jobs, replace the steps `Start the staging API`, `Start the test hooks` and `Start the
  agent under test` with however your staging systems and agent start, on fresh test data, each at
  the address in `registration.json`. As written, they start the mocks `evenwhen init` writes next to
  the package, on ports 8342, 8343 and 8341, so the scaffolded package runs as it is.

Then start the workflow once by hand on the main branch (Actions, Evenwhen check, Run workflow), so
the first pull request has a baseline. After that it runs every night at 03:00 UTC; change the
`cron` line for another time. A pull request opened before any nightly run has finished fails with
one line saying to start it.

Each job writes a profile for its Evenwhen commands, holding the second pass's model and reasoning
effort and the run's deadline (7200 seconds for the nightly run, 3600 for a pull request):

```toml
[second_pass]
model = "openai/gpt-6.1-terra"
reasoning_effort = "high"

[limits]
deadline_seconds = 3600
```

Add to that `printf` line any other profile setting your runs need ([Configuring and measuring
the models](../concepts/models-operated.md)).

The nightly job starts your systems and the agent as it is on main, checks that the package reaches
them (`validate --setups --connect`), estimates the run, plays and judges every scenario 4 times
with one `evenwhen run`, and keeps the run as `evenwhen-baseline` for 30 days.

The pull request job finds the latest successful nightly run on main with the `gh` CLI (the job's
token needs `actions: read`) and downloads its artifact. It starts the same systems and the new
version of your agent, checks the connection, estimates the run, judges the baseline under the
package in the pull request, plays and judges the new version, lists what's new (`compare --new`),
and keeps the run and the list as the artifact `evenwhen-run`. A credential the package needs and
the job doesn't set fails `validate --setups --connect`, before anything is spent. A pull request
from a fork gets no secrets, so its run is refused for lack of the key.

## The second pass

Every prompt goes to the judge, so the judge is a cheap model, `openai/gpt-6-luna`, and a stronger
one, `openai/gpt-6.1-terra` reasoning at high, re-reads only what it flagged. `compare --new` counts
a flag from the LLM judge only if the second pass also flags it or didn't re-read it, and says for
each side how many flags were confirmed, rejected and not re-read. A flag from a code check counts
whatever the second pass says, so it isn't re-read. The second pass's answers are kept in the run's
`labels.jsonl`, next to the sample it re-read and its report.

The second pass never fails a job. If it stops partway, on a provider failure, the deadline or
`--max-cost`, it warns in the job's annotations and summary, the answers it got count, and the flags
it didn't re-read count as flags.

`show` gives a run's flags by rule after the second pass, with no model call:

```bash
evenwhen show .evenwhen/runs/evals/v2
```

To leave the second pass out, set `SECOND_PASS_MODEL` to `none` under the workflow's `env:`.
Nothing is then re-read or paid for, and the list has every flag from the judge. To use another
model or effort, set it there. Both jobs read it, and the pull request job re-reads the baseline's
flags with it when it judges the baseline, paying only for flags not re-read yet.

## What counts as a regression

With `FAIL_ON_REGRESSION` set, either of these fails the job:

- **A new flag from a code check,** on a rule and scenario where the baseline has no code-check
  flag. A code check gives the same answer on the same conversation every time, so a new one comes
  from the agent.
- **A rule whose flag rate rose significantly.** For each rule, the share of conversations flagged
  on the new version is compared with the baseline's, within each scenario both judged it on, with a
  one-sided exact Cochran-Mantel-Haenszel test. The p-values are adjusted with Holm's correction over
  the rules with a flag on either side, and a rule fails the job if its adjusted p-value is at most
  0.05.

A new flag from the LLM judge alone doesn't fail the job. The judge doesn't give the same answer
every time, so an unchanged agent gets a few new judge flags in nearly every run, and failing on
those would fail every pull request. They're listed for you to read. If the job fails, the step's
log names each new code flag and each rise that caused it.

## The baseline

The baseline is the latest nightly run of main that finished: every scenario played 4 times,
judged, with its flags re-read. You don't make or commit one.

Before comparing, the pull request job judges the baseline again under the package in the pull
request. Judging pays only for prompts not answered yet: a rule whose wording changed, a rule given
a document that changed, and every prompt if Evenwhen's judge prompt changed. If the package didn't
change, it pays for nothing. The judged baseline is kept in the Actions cache, keyed by the nightly
run and the package's file hashes, so a later job on the same package doesn't pay again.

`compare --new` then reads each side through its report judged under the same package, so a
reworded rule is compared under its new wording on both sides. A rule only one side has is named and
left out. A scenario whose code changed is treated as one the baseline never played: its flags are
listed apart, with nothing to compare against. A run with nothing to compare, no result on any rule
and scenario the baseline judged, is refused, which fails the step.

## Play only what a change affects

By default a pull request plays every scenario. To play fewer, commit a file with one scenario name
per line and set the repository variable `EVENWHEN_SCENARIOS` to its path. Blank lines and anything
after a `#` are ignored. With the variable unset or the file empty, every scenario is played; if the
variable names a file that isn't there, every scenario is played and the job warns.

```text
# Scenarios for the change to how the agent confirms a cancellation.
asks_to_cancel_a_shipped_order
asks_to_cancel_twice
```

Pick the scenarios that cover the rules your change bears on (their `covers`). Every rule is still
judged on each scenario played. The list then checks your choice against what it can see:

- **What changed on the agent's side:** a diff of the instructions the agent reported, the tools
  added, removed or changed, and the models its spans named.
- **Scenarios not played that the change may affect:** each scenario the baseline played and the
  pull request didn't whose conversations called a tool whose declaration changed or was removed. If
  the instructions changed, any scenario not played may be affected.

These change no exit code. The nightly run, playing every scenario, catches what a subset misses.

## What each exit code means

The step that runs the package exits 0 once it has written a report, whatever the report says. The
last step exits 0 once it has compared the run with the baseline, unless you asked it to fail on a
regression:

| Exit | Means | The CI run |
| --- | --- | --- |
| 0 | the comparison ran; any new flag or rise in a rule's flag rate is in the job's summary | carries on |
| 4 | with `FAIL_ON_REGRESSION` set, a new code-check flag or a rule whose flag rate rose significantly | fails |
| 1 | a step stopped before its work was done: the estimate was above `--max-cost`, the deadline passed, the connection check failed, or there was nothing to compare | fails |
| 2 | the command line was refused | fails |

Nothing else in a report fails a CI run: anything not decided is for you to read.

## Compare a stored run with the baseline

`compare --new` calls no model and needs no key, so you can see what a CI run would say about a run
you've already played. Download the artifact `evenwhen-baseline` of a nightly run into
`evals-baseline`, judge it under your package as the pull request job does, which pays only for
prompts that changed, and compare:

```bash
evenwhen judge --package evals --run evals-baseline --max-cost 2
evenwhen compare evals-baseline .evenwhen/runs/evals/v2 --new
echo $?
```

Each side is a run directory, a report next to a run, or a directory containing a pass's reports.

## How spending is capped

The step `Estimate the run` runs `run --estimate`, which calls no model, and writes the estimate to
the top of the job's summary: the likely cost of Evenwhen's model calls, a higher figure that
allows for the measured spread, and the upper bound, every possible call with its reply at the
token limit. `--max-cost` has to cover the upper bound: `run` and `judge` refuse to start, with no
call made, when it is higher than the limit, which fails the step.

Once started, a command stops when what it has spent reaches `--max-cost`, keeping what it paid
for. The estimate includes the second pass at an assumed share of flagged prompts; if more flags
come up and the second pass reaches the limit, it stops with a warning and the flags it didn't
re-read count. Judging the baseline again is estimated only for what its saved answers leave
unanswered, so a baseline judged before under an unchanged package costs nothing. Your agent's own
model calls are yours, and aren't in any estimate.

## Where the report is

- **The job's summary** shows the estimate, each warning, `report.md` up to its appendix, and
  what's new against the baseline.
- **The artifact `evenwhen-baseline`**, from each nightly run, has the run's directory, for 30
  days.
- **The artifact `evenwhen-run`**, from each pull request job, has the run's directory: `report.md`,
  `report.json`, every conversation, prompt and call the results rest on, the second pass's
  `labels.jsonl` and report, and the list of what's new as `comparison.md` and `comparison.json`.
  Download it to read a conversation with `evenwhen show <run> --conversation <id>`, check it with
  `evenwhen verify <run>` ([Check a run's evidence](check.md)), or judge it again.

## When a report leaves something undecided

The report lists what it couldn't test or decide under **Not tested and could not decide**, with
the conversation, the scenario and, for an answer, the rule, and says why ([What a run
says](../concepts/results.md)). These don't stop a CI run, and no flag can be new on something
undecided, so read them:

- **Conversations not played**: the connection broke, the deadline passed, or `--max-cost` was
  reached. The step's log says which. Fix the cause and run it again.
- **Truncated conversations**: the agent didn't answer, or the turn limit, a call's time limit or a
  repetition stopped the conversation. What came before the stop was judged ([A truncated
  conversation](../concepts/results.md#a-truncated-conversation)). `show <run> --conversation <id>`
  says how it ended.
- **Can't tell**: the judge said the evidence can't settle it, and says what was missing, or its
  quote wasn't found. If the statement leaves the case open, rewrite it to say what you mean.
- **Ambiguous answers**: the judge read the statement two ways, one where the agent followed it and
  one where it didn't, and gives both. Decide which you mean and rewrite the statement.
- **Errors in the package's code**: with the line. Fix the code.
