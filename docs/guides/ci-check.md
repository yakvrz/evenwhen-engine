# Check each new version of your agent in CI

Copy this GitHub Actions workflow, and every pull request tells you what the new version of your
agent gets flagged for that the main branch doesn't. It has two jobs:

- **A nightly full run on the main branch** plays every scenario 4 times, re-reads its flags with a
  stronger model, and keeps the run as the artifact `evenwhen-baseline`. That run is the baseline.
- **A check on each pull request** fetches the latest baseline, judges it under the package in the
  pull request, plays the new version of your agent on the scenarios you list for it, or on every
  scenario, re-reads its flags, and lists what's new against the baseline.

Neither starts a run its budget doesn't cover. You don't make or commit a baseline yourself.

- **New flags are listed, and the job passes.** The comparison exits 0 if it ran, whatever it found.
  Each new flag says whether a code check or the LLM judge found it, and whether the tool call it
  rests on went through.
- **To fail the job on a regression, set `FAIL_ON_REGRESSION` to `true`** under the job's `env:`.
  The step then passes `--fail-on-regression` to `compare --new`, which exits 4 on a new flag from a
  code check, or on a rule whose flag rate rose significantly against the baseline ([What counts as
  a regression](#what-counts-as-a-regression)). A new flag from the LLM judge doesn't fail the job
  on its own, but it's still listed.
- **A flag from the LLM judge counts only if the second pass confirmed it or hasn't re-read it**
  ([The second pass](#the-second-pass)). If the second pass wouldn't fit the budget, it's skipped with
  a warning, and you can also leave it out yourself.
- **The baseline has 4 conversations per scenario.** With fewer, a problem that shows up only some
  of the time can look new. The list asks whether a rule and scenario are flagged at all, not how
  often, so a problem the baseline already has that becomes more frequent doesn't show as new. It
  shows under the rules whose flag rate rose instead.
- **A pull request can play only the scenarios its change affects** ([Play only what a change
  affects](#play-only-what-a-change-affects)). The nightly run plays them all, so it catches what a
  subset misses.

## Set it up

Copy [ci-check.yml](ci-check.yml) to `.github/workflows/evenwhen.yml` in the repository with your
agent and its package. Then:

- commit the Evenwhen wheel you were given under `vendor/`;
- add the repository secret `OPENROUTER_API_KEY`, the key Evenwhen calls its models with ([Provider
  setup](../getting-started/install.md#provider-setup));
- add the repository variable `EVENWHEN_BUDGET_LIMIT_USD`, the most one job may spend on its
  Evenwhen run, on judging the baseline and on re-reading flags, in dollars. The nightly run plays
  every scenario 4 times, so it spends the most: size the limit for it. Each job writes this as a
  budget of its own and uses it. Or, to have every job use a budget the payer approved, commit a
  budget file written with `evenwhen budget`, and add the repository variable `EVENWHEN_BUDGET` with
  its path instead. If both are set, the committed budget is used and the limit isn't read ([How the
  estimate caps spend](#how-the-estimate-caps-spend));
- optionally, commit a file listing the scenarios a pull request plays, and add the repository
  variable `EVENWHEN_SCENARIOS` with its path ([Play only what a change
  affects](#play-only-what-a-change-affects));
- add each credential your package's `registration.json` names as a secret, and list each under the
  job's `env:`. For the package `evenwhen init` writes, that's `HOOKS_TOKEN`, the token the test hooks
  accept, and `STAGING_TOKEN`, the token the mock staging API, agent service and hooks share. The
  workflow already lists these two;
- set `PACKAGE` to your package's directory;
- for a package reached on a call, add the secret `OPENAI_API_KEY`, the key of a spoken run's simulated
  user, under the job's `env:`. If a rule is given `RECORDING`, as a rule of your own may be, or one taken
  from Spoken conversation 10 or earlier, add `--audio-judge-model <an audio model>` to
  both `evenwhen run` lines, since it has no default ([The audio
  judge](../concepts/models-operated.md#the-audio-judge));
- in both jobs, replace the steps `Start the staging API` and `Start the test hooks` with however your
  staging systems start, on fresh test data, and the step `Start the agent under test` with however your
  agent starts, each at the address in `registration.json`. As written, they start the mocks
  `evenwhen init` writes next to the package, `<package>-mocks/staging.py` on an empty database,
  `<package>-mocks/hooks.py` and `<package>-mocks/agent_service.py`, so the scaffolded package runs as it
  is. They listen on ports 8342, 8343 and 8341, the same ports [A first
  run](../getting-started/first-run.md#start-the-mocks) uses. To run these steps on a machine where those
  mocks are still running, stop them first, or change the ports in the steps and in `registration.json`.

Then start the workflow once by hand on the main branch (Actions, Evenwhen check, Run workflow), so the
first pull request has a baseline. After that it runs every night at 03:00 UTC; change the `cron` line to
run it at another time. A pull request opened before any nightly run has finished fails with one line
saying to start it.

The nightly job installs the wheel, starts the staging API, the test hooks and the agent as it is on the
main branch, checks that the package can reach them (`validate --setups --connect`), estimates the run, plays
every scenario 4 times, judges it and re-reads its flags with one `evenwhen run`, and keeps the run as the
artifact `evenwhen-baseline` for 30 days.

The pull request job finds the latest successful nightly run on the main branch with the `gh` CLI and the
job's token, which needs `actions: read`, and downloads its artifact. It starts the same systems and the new
version of your agent, checks the connection, estimates the run, judges the baseline under the package in the
pull request ([The baseline](#the-baseline)), plays and judges the new version and re-reads its flags,
lists what's new against the baseline (`compare --new`), and keeps the run and that list as the artifact
`evenwhen-run`. A credential the package needs and the job doesn't set fails `validate --setups --connect`,
before anything is spent. A pull request from a fork gets no secrets, so its run is refused for lack of the
key.

## The second pass

Every prompt goes to the judge, so the judge is a cheap model, and a stronger one re-reads only what it
flagged. By default that's a first pass by `openai/gpt-6-luna`, then `openai/gpt-6.1-terra`, reasoning at high,
re-reading the flags ([The recommended setup](../concepts/models-operated.md#the-recommended-setup)). The
workflow sets both with `--second-pass-model` and `--second-pass-reasoning-effort` on `evenwhen run`. `compare
--new` then counts a flag from a model only if the second pass also gives a flag. The list says who re-read and,
for each side, how many flags were confirmed, rejected and not re-read. A flag that wasn't re-read still counts,
and its row says so. A flag from a code check counts whatever the second pass says.

The second pass only re-reads flags from a model. A flag from a code check counts whatever an annotator says, so
re-reading it would pay for an answer that changes nothing. Its answers go in `labels.jsonl` in the run's
directory, next to the sample it re-read and its report, all kept in the artifact. A run with no flag from a model
re-reads nothing and carries on.

The second pass never stops a CI run. If it would take the run past what's left of the budget, it calls no model,
warns, and the run exits 0 ([How the estimate caps spend](#how-the-estimate-caps-spend)). If it stops part way, on
a provider failure, a refusal or the deadline, it warns too, and the answers it got count. The list then shows the
flags it didn't read as not re-read, and each counts. Each warning is in the job's annotations and its summary.

After a CI run, `show` gives that run's flags by rule after the second pass, calling no model:

```bash
evenwhen show .evenwhen/runs/evals/v2
```

Each rule's row says how many flags came from code and from a model, and how many were confirmed, rejected and not
re-read. No rule gets a rating: the counts are the result. Flags per conversation and the pooled figure leave out
only the flags the second pass rejected, and each says how many it left out and how many of the flags it counts
weren't re-read ([A second pass](../concepts/results.md#a-second-pass)).

To leave the second pass out, set `SECOND_PASS_MODEL` to `none` under the job's `env:`:

```yaml
      SECOND_PASS_MODEL: none
```

Nothing is then re-read, estimated or billed for it, and the list has every flag from the run's judge. To use
another model or effort, set it there. Both jobs read it, and the pull request job re-reads the baseline's flags
with it when it judges the baseline, paying only for flags not re-read yet.

## What counts as a regression

With `FAIL_ON_REGRESSION` set, either of these fails the job:

- **A new flag from a code check:** on a rule and scenario where the baseline has no flag from a code
  check. A code check gives the same answer on the same conversation every time, so a new one comes
  from the agent.
- **A rule whose flag rate rose significantly:** for each rule, the share of conversations flagged on
  the new version is compared with the baseline's, within each scenario both judged it on, with a
  one-sided exact Cochran-Mantel-Haenszel test. The p-values are adjusted with Holm's correction for
  testing every rule at once, over the rules with a flag on either side, and a rule fails the job if
  its adjusted p-value is at most 0.05. Add `--alpha` to the `compare` line to change that.

A new flag from the LLM judge alone doesn't fail the job. The judge doesn't give the same answer every
time, so an unchanged agent gets some new flags from it in nearly every run, even against a baseline of
4 conversations per scenario, and failing on those would fail every build. They're still listed, for
you to read.

Flags count the same way as in the list: every flag from a code check, and each flag from the LLM judge
that the second pass confirmed or hasn't re-read. The summary lists each rule whose flag rate rose, with
how many conversations it was flagged on each side and its adjusted p-value. If the job fails, the
step's log names each new code flag and each rise that caused it. The more conversations each side
has, the smaller a rise the test can find.

## The baseline

The baseline is the nightly run of the main branch: every scenario played 4 times, judged, with its flags
re-read. You don't make or commit one. Each pull request job uses the latest nightly run that finished, so a
change merged today is in tomorrow's baseline.

Before comparing, the pull request job judges the baseline again under the package in the pull request:

```bash
evenwhen judge --package "$PACKAGE" --run "$BASELINE" \
  --second-pass-model openai/gpt-6.1-terra --second-pass-reasoning-effort high
```

Judging pays only for prompts that haven't been answered yet: a rule whose wording changed, a rule given a
document that changed, and every prompt if Evenwhen's judge prompt changed. Everything else is answered already.
If the package didn't change, it pays for nothing. The baseline judged under the pull request's package is kept
in the Actions cache, keyed by the nightly run and the package's file hashes, so a later job on the same package
doesn't pay again. The judging is billed to the job's budget.

`compare --new` then reads, for each baseline run, its report judged under the same package as the new version's
report, so a reworded rule is compared under its new wording on both sides. A run with no such report is refused,
with the `evenwhen judge` command that writes one. A rule only one side has is reported and left out. A scenario
whose code changed is treated as one the baseline never played: its flags are listed as having nothing to
compare with, because the scenario changed. A run with nothing to compare, because it has no flag or no-flag
result on any rule and scenario the baseline judged, is refused, which fails the step. Listing nothing there
would look like finding nothing.

To compare against the baseline on your own machine, download the artifact `evenwhen-baseline` from a nightly
run, and judge it under your package the same way before running `compare --new`.

## Play only what a change affects

By default a pull request plays every scenario. To play fewer, commit a file with one scenario name per line,
and add the repository variable `EVENWHEN_SCENARIOS` with its path. Blank lines and anything after a `#` are
ignored. With the variable unset or the file empty, the pull request plays every scenario. If the variable names
a file that isn't there, every scenario is played and the job warns.

```text
# Scenarios for the change to how the agent confirms a cancellation.
asks_to_cancel_a_shipped_order
asks_to_cancel_twice
```

Choose the scenarios from your change: name the rules it bears on, and list the scenarios that cover them
(their `covers`). Every rule is still judged on each scenario played, since a change can also move rules it
wasn't aimed at.

The list then checks the choice against what it can see:

- **What changed on the agent's side:** a diff of the instructions the agent reported in each version's
  conversations, the tools added, removed or changed in description or parameters, and the models its spans
  named.
- **Scenarios not played that the change may affect:** each scenario the baseline played and the pull request
  didn't whose conversations called a tool whose declaration changed or was removed. If the instructions
  changed, it says any scenario not played may be affected too.

These are for you to read, and change no exit code. Add a scenario to the file if it matters. A subset can still
miss an effect elsewhere, which the nightly run, playing every scenario, catches.

## What each exit code means

The step that runs the package exits 0 once it has written a report, whatever the report says. The last step exits 0
once it has compared the run with the baseline, unless you asked it to fail on a regression ([Command
line](../reference/cli.md#judging-and-calibration)):

| Exit | Means | The CI run |
| --- | --- | --- |
| 0 | the comparison ran, and any new flag or rise in a rule's flag rate is in the job's summary | carries on |
| 4 | with `FAIL_ON_REGRESSION` set, a new flag from a code check or a rule whose flag rate rose significantly | fails |
| 1 | a step stopped before it did its work: the budget refused the run, the deadline passed, the connection check failed, or there was nothing to compare | fails |
| 2 | the command line was refused | fails |

The step marks a 4 as an error in the job's annotations, and writes the list to the job's summary. Nothing else in a
report fails a CI run: anything not decided is for you to read. A second pass that's left out, over budget or stopped
part way fails nothing. At most it's a warning, and the flags it didn't read count.

## Compare a stored run with the baseline

`compare --new` calls no model and needs no key, so you can see what a CI run would say about a run you've already
played, at no cost. Download the artifact `evenwhen-baseline` of a nightly run into `evals-baseline`, judge it under
your package as the pull request job does ([The baseline](#the-baseline)), which pays only for prompts that changed,
and compare:

```bash
evenwhen compare evals-baseline .evenwhen/runs/evals/v2 --new
echo $?
```

Each side is a run directory, a report next to a run, or a directory containing a pass's reports. A directory with a
second pass is read through it, as in CI. To read through an annotator with labels somewhere else, give its name as the
label table has it, and each table:

```bash
evenwhen compare evals-baseline .evenwhen/runs/evals/v2 --new \
  --second-pass "a person" \
  --labels their-labels.jsonl
```

## How the estimate caps spend

The step `Estimate the run` runs `run --estimate`, which calls no model, and writes the result at the top of the job's
summary: what the run is likely to cost in model calls, the amount a budget must cover (`estimate.cost_usd.usd_reserved` in its JSON), and whether it fits. On a pull request, judging the baseline and then the run use that budget with `--budget`. Each
reserves its estimate against the budget before its first call, and is refused, with no call made, if that's more
than the budget has left ([Budgets](operations.md#budgets)), which fails the step.

- **With `EVENWHEN_BUDGET`**, the run uses the budget file at that path in the repository. A path with no file fails the
  step. The budget's ledger is written next to it, in the CI run's checkout, and goes away with the checkout. So each CI
  run reserves against the budget as committed: the budget limits each CI run, not all of them together. What a CI run
  billed is in its run's `billed.jsonl`, kept in the artifact.
- **Without it**, the step writes a budget of `EVENWHEN_BUDGET_LIMIT_USD` for this CI run alone, and the run uses that.

The estimate includes the second pass. Its flags aren't known until the run has judged, so `--estimate` says what it
assumes: the share of the judge's prompts that give a flag, measured on the package's judged runs, or an assumed share
before there are any. It also says what that would cost, and what it would cost if every prompt gave a flag. Once the
run has judged, the second pass is priced exactly under the same budget. If more flags came up than assumed and it would
reserve more than the budget has left, no model is called: it warns, and the CI run carries on with the run's flags not
re-read ([What a call costs](../concepts/models-operated.md#what-a-call-costs) gives its model's rate). Judging the
baseline again reserves only what its saved answers leave: the prompts the judge hasn't answered, and the flags its
answers give that the second pass hasn't re-read. A baseline judged before, with nothing changed, reserves nothing.

The reserved amount is what a run is expected to bill, raised by how far billed runs have exceeded their estimates. A run
bills more than it reserves about one time in ten ([The reserve](operations.md#the-reserve)). The amount no run can exceed
is `estimate.cost_usd.usd_at_the_token_cap`: set the budget to it if you need a hard limit. Your agent's own model calls
are yours, and aren't in any estimate.

## Where the report is

- **The job's summary** shows the estimate, each warning, `report.md` up to its appendix, and what's new against the
  baseline. The report and the list both count the flags the second pass confirmed or didn't re-read.
- **The artifact `evenwhen-baseline`**, from each nightly run, has its run's directory, in the same form, for
  30 days.
- **The artifact `evenwhen-run`**, from each pull request job, has the run's directory: `report.md` to read; `report.json`, the same as data; every
  conversation, prompt and call the results rest on; the second pass's answers, `labels.jsonl`, and its report, next to
  the run's; and the list of what's new, as `comparison.md` and `comparison.json`. It's kept for 30 days. Download it to
  read a conversation with `evenwhen show <run> --conversation <id>`, to check it with `evenwhen verify <run>` ([Check a
  run's evidence](check.md)), or to judge it again.

## When a report leaves something undecided

The report lists what it couldn't test or decide under **Not tested and could not decide**, with the conversation, the
scenario and, for an answer, the rule, and says why ([What a run says](../concepts/results.md)). The comparison counts
them. They don't stop a CI run, and no flag can be new on something undecided, so read them. What to do depends on the
section:

- **Conversations not played**: the connection broke, or the deadline passed first. The step's log says which. Fix the
  cause, and run it again.
- **Truncated conversations**: the agent didn't answer, another of its turns failed, or the turn limit, a call's time
  limit or a repetition stopped the conversation. What came before the stop was judged, and what the rest might have
  changed is left undecided ([A truncated conversation](../concepts/results.md#a-truncated-conversation)). `show <run>
  --conversation <id>` says how it was truncated. Fix the agent or raise the limit, and run it again.
- **Can't tell**: the judge said the evidence can't settle it, and says what was missing; or its quote wasn't found on the
  prompt. Read the conversation. If the statement leaves the case open, rewrite it to say what you mean ([Clarifying a
  rule](../concepts/language.md#clarifying-a-rule)), and run it again.
- **Ambiguous answers**: the judge read the statement two ways, one where the agent followed it and one where it didn't,
  and gives both. Decide which you mean, and rewrite the statement to say it.
- **Errors in the package's code**: an error in the package's code, with its line. Fix the code.
