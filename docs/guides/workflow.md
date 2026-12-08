# The workflow, end to end

The steps from a package to a CI check on each new version of the agent, in order. Each gives its
commands and what they produce; the linked pages have the details. The commands use the package
`evenwhen init order_desk` writes, run from the directory that contains `order_desk/`.

## The loop

What's wrong with a rule mostly shows once it has been judged on real conversations, so finding the
problem rules is part of running, and takes more than one round:

1. Read the flags rule by rule, starting at the top of the report, where the rules with the most
   flags and second-pass rejections are.
2. For each rule, decide whether its flags point at the agent or at the rule. If at the agent, fix
   the agent.
3. If at the rule, rewrite its statement, judge that rule again (step 3) and read its flags again.

What each command shows of a problem rule, with no model call:

| Where | What it shows |
|---|---|
| `validate` | what code can see: a rule no scenario covers, a rule that reaches neither a check nor the judge, code no test reaches, a tool or document a statement names that the package doesn't give it, two rules with the same statement, and rules with no condition in code |
| `report` | rules in order of flags and second-pass rejections, ambiguous answers grouped by the words the judge quoted, rules their scenarios mostly didn't test, and rules that apply to nearly every conversation |
| `calibrate` | per rule, how far the LLM judge's flags agree with a person's |
| `compare --new` | how much the agent says per conversation on each version, since flags on rules with no condition in code rise with length |

## 1. Write and validate the package

```bash
evenwhen init order_desk
evenwhen validate --package order_desk
```

`init` writes the package and, next to it, mocks of its systems. `validate` loads the package and
runs every rule on synthetic conversations, with no model and without contacting anything. Edit one
file at a time and validate after each ([Quickstart](../getting-started/quickstart.md), [Register
your agent](../getting-started/register-your-agent.md)).

Before writing rules for what every agent of its kind shares, such as taking turns on a call, look
at the standards, the ready-made rules Evenwhen publishes. `evenwhen standards` lists them, and
`evenwhen standards <name> 1` gives each rule's sentence. None applies unless the package takes it
([Standards](../reference/standards.md)).

Before any judging, have two reviewers compare each rule's code with its statement ([Audit a
package against its statements](audit.md)).

## 2. Estimate the run, then run it

Start the mocks and set `HOOKS_TOKEN`, as in [A first
run](../getting-started/first-run.md#start-the-mocks).

```bash
evenwhen validate --package order_desk --setups --connect
evenwhen run --package order_desk --agent-version order-desk-v1 \
  --out-dir .evenwhen/runs/order_desk/first --estimate
evenwhen run --package order_desk --agent-version order-desk-v1 \
  --out-dir .evenwhen/runs/order_desk/first --max-cost 1
```

`--setups` calls the set-up hook for every scenario, one account each, with no agent. `--connect`
reaches the agent and the hooks once, as a run would, with no model. The estimate needs no key and
spends nothing: it gives the likely cost of Evenwhen's model calls and the upper bound, which
`--max-cost` must cover. The run refuses to start if the upper bound is above `--max-cost`, and
stops once it has spent that much. It plays every scenario against the agent, judges every rule on
each conversation, re-reads the judge's flags with a stronger model, and writes `report.md` ([A
first run](../getting-started/first-run.md)).

`evenwhen report <run> --interpretation <file> --out <dir>` writes the results as one HTML page,
with your interpretation of the flags under the summary ([The
report](../concepts/results.md#the-report)). A report never says whether a version is ready to
ship; that's your call.

## 3. Clarify a rule

```bash
evenwhen judge --package order_desk --run .evenwhen/runs/order_desk/first \
  --requirements cancels_only_once_the_customer_confirms --max-cost 1
```

A rule is clarified by rewriting its statement. The report lists each ambiguous answer with its two
interpretations, grouped by the words they rest on. Pick the one you mean and rewrite the statement
to say it, which makes a new package version.

`judge --requirements` judges only the rules you name and leaves the others' rows as they were. Saved
answers are reused, so only prompts that changed are sent and paid for. `judge` without
`--requirements` then writes the whole report under the new version, paying only where a prompt
changed.

A run judged under another package version than its report writes the new report beside it, as
`report.<judge>.json` and `report.<judge>.md`, and prints that path. `show`, `report` and
`compare`, given the run's directory, read its latest report and say which one they read; give a
report's path to read an earlier one. `recheck --package` checks the report judged under that
package, so give it the package as it is now. `judge` takes its models from its options and
profile, so name the models the run was judged with if they weren't the defaults.

## 4. Calibrate the judge

```bash
evenwhen calibrate --run .evenwhen/runs/order_desk/first --package order_desk \
  --sample 10 --out calibration
evenwhen calibrate --run .evenwhen/runs/order_desk/first --package order_desk \
  --labels calibration/sheet.csv
```

`calibrate` measures how far the LLM judge agrees with a person, and calls no model. The run must
be judged under the package as it is now; otherwise it's refused with the `judge` command that
judges it.

`--sample N` draws up to N conversations for each rule the LLM judge decided and writes
`sheet.csv`, with columns `conversation_id`, `scenario`, `rule`, `statement` and `answer`, and each
conversation's transcript under `conversations/`. The sheet doesn't show the judge's answer. A
person reads each transcript and writes `breach` or `no breach` in the `answer` column, or leaves it
blank to skip the row.

`--labels` scores the filled sheet: per rule and overall, the precision and recall of the judge's
flags against the person's, and Cohen's kappa, each with a 95% bootstrap interval. `--json` prints
the figures as JSON. A rule with low precision is one to read and probably rewrite.

## 5. Check each new version in CI

Copy [ci-check.yml](ci-check.yml) to `.github/workflows/evenwhen.yml`, and add the provider key, the
repository variable `EVENWHEN_MAX_COST_USD` and every credential the package's `registration.json`
names. A nightly job plays every scenario 4 times against main and keeps the run as the baseline;
start it once by hand before the first pull request. Each pull request judges that baseline under
its own package, paying only for prompts that changed, plays the new version of the agent, and
lists what it flags that the baseline doesn't. New flags are listed and the job passes, unless you
set `FAIL_ON_REGRESSION` ([The CI check](ci-check.md)).

## 6. Compare two runs

```bash
evenwhen run --package order_desk --agent-version order-desk-v1 --per-scenario 6 \
  --out-dir .evenwhen/runs/order_desk/v1 --max-cost 5
evenwhen run --package order_desk --agent-version order-desk-v2 --per-scenario 6 \
  --out-dir .evenwhen/runs/order_desk/v2 --max-cost 5
evenwhen compare .evenwhen/runs/order_desk/v1 .evenwhen/runs/order_desk/v2
evenwhen compare --paired .evenwhen/runs/order_desk/v1 .evenwhen/runs/order_desk/v2 \
  --out-dir comparison
```

The left run is the baseline and the right one the new version. `compare` shows them side by side.
`--paired` matches their conversations and says, per rule, which flags are new, fixed and
persisting, and whether the rule moved. It compares the scenarios both runs played and names any it
left out. With the same `--per-scenario` the conversations are matched one to one; with different
ones they're compared scenario by scenario ([Runs played a different number of
times](../concepts/judged-runs.md#runs-played-a-different-number-of-times)).

A rule counts as moved only if at least 6 pairs differ on it, all in the same direction: the exact
test on d such pairs gives p = 2 × 0.5^d, under 0.05 only from 6 up. So a rule that applies in one
scenario needs `--per-scenario 6` in each run ([Comparing two
runs](../concepts/judged-runs.md#comparing-two-runs)).

`compare <baseline> <new-version> --new` needs no pairing: it lists what this version flags that the
baseline doesn't. A flag from the LLM judge counts only if the second pass confirmed it or didn't
re-read it ([New flags against a
baseline](../concepts/judged-runs.md#new-flags-against-a-baseline)).
