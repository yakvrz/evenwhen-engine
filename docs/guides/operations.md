# Estimates and spending limits

Every `run` and `judge` that calls a model needs `--max-cost <usd>`, the most it may spend.
`--estimate` tells you what to set it to, with no key and no spend. This page covers the estimate,
how `--max-cost` holds a command to its limit, how to read what a run cost, and a few operational
notes. The rates behind every figure are in [What a call
costs](../concepts/models-operated.md#what-a-call-costs).

```bash
evenwhen run --package <package> --out-dir <run> --agent-version <version> --estimate
evenwhen run --package <package> --out-dir <run> --agent-version <version> --max-cost 1
evenwhen show <run> --cost
```

Only Evenwhen's own model calls count: the simulated user, the judge, the second pass, the brief
check and the transcriber, on your provider keys. The agent's own model calls are on whatever key
the agent uses, and are reported but never limited.

## The estimate

`run --estimate` says what a run's model calls will cost, and `judge --estimate` what judging an
existing run will cost, without a key or a model call. For a package with one scenario, played once:

```text
1 conversation to play

                likely     high
  playing      $0.0045  $0.0117
  judging      $0.0018  $0.0039
  second pass  $0.0099  $0.0298
  total        $0.0162  $0.0455

The high figure allows for billed costs running as far above the likely figure as they did on 9 in 10 recorded runs, and for twice the likely number of flags in the second pass. --max-cost must be at least the high figure, and the command stops when what it has spent reaches --max-cost. Neither figure includes the agent's own model calls.
```

Each stage has two figures, and so does the total:

- the likely figure, `usd`, and `usd_projected` for the total: each figure as your recorded runs
  measured it, or a typical figure where nothing is recorded yet.
- the high figure, `usd_reserved`: the likely figure times the measured spread of billed over
  projected ([The high figure](#the-high-figure)). `--max-cost` must be at least the total's.

`--estimate --json` prints the whole estimate as JSON instead, with the totals under
`estimate.cost_usd` and a block per stage: `playing`, `transcribing` on a spoken run, `judging`,
`brief_checking` where the brief check is on, and `second_pass`.
Each stage's `basis` in the JSON says what its figures rest on. What the stages count:

- **Playing.** Calls to the simulated user's model: conversations times the replies a conversation
  takes, scaled by `--max-turns`. A conversation that fails on Evenwhen's side is played once more,
  and the estimate prices each conversation once. On a spoken run, the simulated user's live
  sessions and the transcriber's two tracks per conversation, each as long as the package's
  recorded calls were on average, or 103 seconds before any is recorded. The agent's turns are
  counted and never priced.
- **Judging.** Before a run plays, the prompts per conversation are counted by running each rule's
  code, with no model, on synthetic conversations as long as `--max-turns` allows: the JSON gives
  the most any of them asks as `dry_run_upper_bound`, and what it rests on as `upper_bound_basis`.
  Once the package has judged runs recorded, the prompts they measured take over. `judge
  --estimate` counts the prompts exactly on the run's own conversations, minus every prompt
  already answered.
- **Brief checking.** One prompt per judged conversation, where the brief check is on.
- **The second pass.** Its flags aren't known yet, so it assumes a share of the judge's prompts end
  in a flag: measured on the package's judged runs, or a tenth before any. `judge --estimate`
  prices each flag already raised and not yet re-read as one prompt.
- **Prompts sent again and the smoke test.** Each stage adds one call for the share of prompts sent
  again after a quote wasn't found, and the smoke test's two prompts per model, up to eight calls
  ([The smoke test](../concepts/models-operated.md#the-smoke-test)).
- **Resuming.** `run --resume --estimate` prices the conversations left to play and the judging of
  the whole run.

**What your runs teach it.** The estimate walks up from `--out-dir` (for `judge`, from the run) to
the nearest directory named `runs`, and reads every run under it: their call logs, saved answers,
conversations and the projections of earlier passes (`pass_estimates.jsonl`). A run counts as this
package's if it was played or judged from this package's directory or under its fingerprint. A
measured figure is weighted against its starting figure as if that were 10 calls, so a figure
measured over `n` calls is `(n × measured + 10 × prior) / (n + 10)`. Keep every run under one
directory named `runs` and the estimates improve as you go.

### The high figure

`usd_reserved` is each stage's projection times its spread: the 90th percentile of billed over
projected across its recorded passes, never below 1. So a pass bills more than this about one time
in ten. The spread comes from this package's recorded passes once 20 are recorded, otherwise from
every package's under the `runs` directory, otherwise from built-in measurements (1.13 for the judge,
2.61 for the simulated user's model). A pass of `run` or `judge` that finishes appends its
projection to the run's `pass_estimates.jsonl`, which later estimates compare with what it billed.

The second pass's high figure assumes twice the likely number of flags. On a spoken run, the high
figure takes each call to last as long as 9 in 10 of the package's recorded calls did, or 151
seconds before any is recorded, and allows for the share of conversations played again.

## The spending limit

`--max-cost USD` is required on `run` and `judge` unless `--estimate` is given.

- **Before anything starts**, the command estimates itself and refuses if the high figure is above
  the limit:

  ```text
  run could cost $0.0455 by its estimate's high figure, above --max-cost 0.02, so nothing was started
  ```

- **While it runs**, it adds up what its calls have cost from the run's call logs, and stops once
  that reaches the limit, the same way it stops at its deadline: the conversations already played
  and judged are kept. This is what holds a run that costs more than its high figure to the limit.
  `run --resume` continues a run that stopped short.

The limit counts only what this command spends: calls a run's logs held before the command began
aren't counted again. The agent's own calls are never counted.

## What a run cost

`evenwhen show <run> --cost` prints each stage's calls, tokens and cost in US dollars from the
run's call logs, over every pass; `--json` prints them as `evenwhen.costs.v1`.

- A call is billed at the charge its provider stated, where its log records one, and otherwise at
  its tokens times the rate table's rate. On an OpenRouter route each call asks for its charge; a
  direct endpoint states none. Each total says how much came from each source, under
  `billed_from.provider_charge` and `billed_from.rate_table`.
- `charge_vs_rate_table` compares each model's charged calls with what the rate table would bill
  for them. A ratio near 1 means the calls took the route the rate assumes; well above or below 1
  means another route, or a wrong rate.
- The agent's turns are counted, with no usage to price. The model calls its spans record are priced
  at the rate table's rate under `agent_model_calls`, and `run_usd` is the run's whole model cost,
  Evenwhen's and the agent's.
- A stage whose provider reported no usage reads `UNKNOWN`, never $0.00.
- A model no rate prices is named and never priced at another model's rate.

The report's Run details give the same figures for the pass that wrote it.

## The agent version

Evenwhen reaches the agent as it's deployed, at the address in `registration.json`. It has no model,
prompt or tools of the agent's to configure. `--agent-version <name>` names the version under test
(its model, settings and backend) and is recorded in `episodes_summary.json` and `lineage.json`. It
has no default, so a run always names the version it played against.

## Operational notes

- **A package is code you run.** Loading a package imports its Python files with the process's full
  privileges and runs its rules on synthetic conversations. `validate`, `run` and `judge` all load
  it. Only load packages from authors you trust.
- **A run's files contain the conversations.** `episodes.jsonl` and the call logs hold the full text
  of both sides and every call's arguments and result, and `snapshots.jsonl` holds what the records
  contained. Briefs, test hooks or an agent that reach real customer data produce runs that contain
  it.
- **Keep runs outside a git worktree.** Removing a linked worktree deletes every file in it,
  including runs. `run` and `judge` warn when the run's directory is inside one.
- **Parallelism.** `run --max-parallelism` limits the conversations played at once (default 24).
  Judging sends up to 32 calls at a time, which `judge --max-parallelism` or `[judge]
  max_parallelism` in the profile changes.
- **Debugging.** `EVENWHEN_DEBUG=1` prints full tracebacks.
