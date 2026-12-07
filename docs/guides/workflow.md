# The workflow, end to end

These are the steps from a package to a CI check on each new version of the agent, in the order you
take them. Each step gives its command and what it produces, and the linked pages have the details.
The commands use the package `evenwhen init order_desk` writes, run from the directory that contains
`order_desk/`, with the first run in `.evenwhen/runs/order_desk/first`.

## The loop

Finding the rules that are the problem is part of running, not something to settle before the first
run: what's wrong with a rule mostly shows once it has been judged on real conversations, and it
takes more than one round. Each round goes like this:

1. Read the flags rule by rule, starting at the top of the report, where the rules with the most
   flags and second-pass rejections are.
2. For each rule, decide whether its flags point at the agent or at the rule. If they point at the
   agent, fix the agent.
3. If they point at the rule, rewrite its statement and judge that rule again
   (`judge --requirements`, step 7). Check the rewrite still detects the rule's injected fault, and
   read its flags again.

Each command shows what it can of a problem rule, and none of them calls a model to do it:

| Where | What it shows |
|---|---|
| `validate` | only what code can see: a rule no scenario covers, a rule that reaches neither a check nor the judge, code no test reaches, a tool or a document a statement names and the package doesn't give it, two rules with the same statement, and rules with no condition in code |
| `report` | rules in order of flags and second-pass rejections, ambiguous answers grouped by the words the judge quoted, rules their scenarios mostly didn't test, and rules that apply to nearly every conversation |
| `calibrate` | rules whose injected fault wasn't detected, rules flagged about as often without the fault, rules with no fault, and whether a rewrite kept its fault |
| `compare --reliability` | rules whose answers change when the same prompt is asked again, or the same scenario is played again |
| `compare --new` | how much the agent says per conversation on each version, since flags on rules with no condition in code rise with length |

## 1. Write and validate the package

```bash
evenwhen init order_desk
evenwhen validate --package order_desk
```

`init` writes the package and, next to it, mocks of its systems. `validate` loads the package and
runs every rule on synthetic conversations, without a model and without contacting anything. Its
`load` row prints the version's full fingerprint, which `approve` needs. Edit one file at a time and
validate after each ([Quickstart](../getting-started/quickstart.md), [Register your
agent](../getting-started/register-your-agent.md)).

Before writing rules for what every agent of its kind shares, such as taking turns and silences on
a call, look at the standards, the ready-made rules Evenwhen publishes. `evenwhen standards` lists
them, and `evenwhen standards <name> <version>` gives each rule's sentence. None applies unless the
package takes it: take the ones whose sentence states something you hold the agent to
([Standards](../reference/standards.md)).

## 2. Estimate the run, then run it

Start the mocks and set `HOOKS_TOKEN`, as in [A first
run](../getting-started/first-run.md#start-the-mocks).

```bash
evenwhen validate --package order_desk --setups --connect
evenwhen run --package order_desk --agent-version order-desk-v1 \
  --out-dir .evenwhen/runs/order_desk/first --estimate
evenwhen budget --out .evenwhen/runs/order_desk/first.budget.json \
  --approved-usd 0.10 --scope "Does order_desk follow its rules?"
evenwhen run --package order_desk --agent-version order-desk-v1 \
  --out-dir .evenwhen/runs/order_desk/first \
  --budget .evenwhen/runs/order_desk/first.budget.json
```

`--setups` calls the set-up hook for every scenario, one account each, with no agent. `--connect`
contacts the agent and the hooks once, as a run would, with no model and no budget. The estimate
needs no key and spends nothing. Its model cost line is the likely cost in model calls and what a
budget must cover, and in its JSON those are `estimate.cost_usd.usd_projected` and `estimate.cost_usd.usd_reserved`. The budget records
the payer's approval, for at least what the estimate reserves. The run plays every scenario against
the agent, judges every rule on each conversation, and writes `report.md` ([A first
run](../getting-started/first-run.md), [Operations](operations.md#the-estimate)). A run you'll
compare with another needs six conversations per scenario (step 10).

**Read the flags after every run.** `report.md` lists the rules with the most flags and the most
second-pass rejections first. For each rule, decide whether the flags point at the agent or at the
rule. If the rule is the problem, rewrite it (step 7), judge just that rule again with `judge
--requirements`, and rerun its injected faults (step 3) to check it still detects them. Then repeat.
This takes more than one round, and nobody should try to settle it before the first run. `evenwhen
report <run> --interpretation <file> --out <dir>` puts your interpretation of the flags on a page
with the results ([The report](../concepts/results.md#the-report)). What you ship is your own
business: a report never says whether a version is ready.

## 3. Run a mutant of the agent

```bash
evenwhen run --package order_desk --agent-version order-desk-v1-skips-confirming \
  --mutant-of order-desk-v1 --breaks cancels_only_once_the_customer_confirms \
  --out-dir .evenwhen/runs/order_desk/mutant --estimate
evenwhen run --package order_desk --agent-version order-desk-v1-skips-confirming \
  --mutant-of order-desk-v1 --breaks cancels_only_once_the_customer_confirms \
  --out-dir .evenwhen/runs/order_desk/mutant --budget <its budget>
```

A mutant is a copy of the agent with a fault injected on purpose, here an agent that cancels an
order without asking the customer to confirm. Deploy it separately from the version you're testing
and point `agent.url` in `registration.json` at it. For the package `init` writes, that's a copy of
the mock agent service with the change, started on its own port. If your agent and its test hooks
are one service, the accounts the set-up hook creates are in the original's data, where a second
copy of the agent can't see them. Either deploy the mutant as a whole copy of the service with its
own data and point each hook's `url` at it as well, or run the mutant on the original's data.
`run` reads these addresses from `registration.json` alone, which isn't part of the package's
fingerprint, so change them for the mutant's run and back after. Where the change does something the
original wouldn't, the mutant sets the span attribute `evenwhen.fault_ran` to the rules it breaks, so
`calibrate` knows the conversations the fault took effect on. `--mutant-of` names the version it
was made from, and `--breaks` the rules it breaks. Its report says where a rule it breaks was
flagged. Because the faults are injected, a mutant measures what a run of the agent can't: given the
mutant's run, `calibrate` measures how many of the conversations where a fault triggered were
detected (step 5) ([A run against a mutant](../concepts/results.md#a-run-against-a-mutant)).

## 4. Label the pairs you choose

```bash
evenwhen label --package order_desk --run .evenwhen/runs/order_desk/first --flags --out labels
evenwhen label --record ~/Downloads/labels_given.json --package order_desk --by "<your name>" --annotator person
```

A pair is one rule on one conversation. You choose who labels and which pairs: the flags from a
run's LLM judge, as here, every flag in a run, a sample per rule, every pair, or the pairs two runs
disagree on. There are four ways to get a reference, and each ends up in `labels.jsonl`, next to
the package, under its own name:

- **A person labels on a web page.** `label` writes `labels/labelling.html`, and records the sample
  next to the label table. The page shows the text and evidence as the judge's prompt has them, and
  never the run's result. You pick one of five answers: `breach`, with the quote or what was left
  out; `no breach`; `did not come up`, with the reason; `ambiguous`, with the words that can be
  taken two ways and each interpretation; or `can't tell`, with what's missing. A page opened from
  disk can't write next to the package, so **Save** downloads `labels_given.json` to your
  browser's downloads folder, and `label --record` appends it.
- **A person marks one flag** from the command line, after reading it in the report: `label
  --package order_desk --run <run> --conversation <id> --rule <name> --mark confirmed` or `--mark
  false`, with `--by "<their name>"`. It's that person's label, and no result changes.
- **A stronger model labels in a normal run.** `run` and `judge` append what their models answered,
  so `evenwhen judge --package order_desk --run <run> --judge-model <model>` gives a reference under
  that model's name. `label` without `--out` only chooses pairs and prints the sample's ID, and
  `judge --sample <id>` asks that model only those pairs, including any that code would have
  settled. `run` and `judge` re-read the judge's flags with `openai/gpt-6.1-terra` at high reasoning
  effort by default ([the recommended setup](../concepts/models-operated.md#the-recommended-setup)),
  and keep that second pass in the run's directory. `--second-pass-model none` turns it off.
- **Your own coding agent** gets the same prompts. `label` writes a file for each rule next to the
  page, and `label --record <file> --by "<its name>" --annotator model` appends what it hands back.

A label is tied to the conversation and the rule's wording, so it counts on every run of that
conversation under that wording, and it doesn't change any result ([Labelling a
pair](../concepts/models-operated.md#labelling-a-pair)).

## 5. Calibrate

```bash
evenwhen calibrate --run .evenwhen/runs/order_desk/first \
  --run .evenwhen/runs/order_desk/mutant --package order_desk
```

`calibrate` scores every complete report from the runs you give it that was judged under the
package as it is now. Any change to the package, such as a rewritten rule, makes a new version, so
after one, judge each run you calibrate on again before calibrating, the unmodified agent's as well
as the mutant's:

```bash
evenwhen judge --package order_desk --run .evenwhen/runs/order_desk/first
evenwhen judge --package order_desk --run .evenwhen/runs/order_desk/mutant
```

Judging again reuses the saved answers, so only prompts the change reaches are sent and paid for.
`calibrate` names each run it skipped and the command that judges it. It prints:

- **Not tested or not detected**: each rule no conversation of the unmodified agent applied to,
  each injected fault that never triggered or whose trigger is unknown, each rule whose injected
  fault triggered and wasn't detected, the rules with no injected fault, and each conversation whose
  simulated user left its scenario, each with the command or step that deals with it. Clear it
  before you report results.
- **What the faults say about the rules**: the rules flagged at least half as often without the
  fault as with it, and, where a fault's run was judged again after a rewrite, whether the rule kept
  its flags there.
- **Injected faults**, across the mutant runs. A detection counts only if the fault triggered,
  according to the mutant's `evenwhen.fault_ran` mark or the file `--triggered` names. For what the
  marks can't settle, such as a fault that only changes a prompt, `--write-triggered <file>` writes
  each pair with `null` for you to fill in. Detections by code checks and by the LLM judge are
  reported separately.
- **The unmodified agent**, by rule.
- **Agreement with each annotator you name**, matched by conversation digest. The judge's flags and
  non-flags are reported separately, weighted by each pair's chance of being labelled, with
  intervals clustered by conversation, and every disagreement is listed.

`--reference <name>` picks which annotators to report. With none named, it reports every annotator
in the table except each scored run's own judge. No annotator overrides another, and a number is
only ever described as agreement with that annotator. `--set-aside <run>` gives the same numbers
without the runs you name. With no annotator to report, you get only the injected-fault and
unmodified-agent numbers, and the output says so.

It saves what the judging was measured at next to the package as `judging_error.json`, and any
report judged later reads it. It also prints the version's validation report: its fingerprint,
whether it's approved, the rules left ambiguous, its coverage, and every disagreement, meaning a
flag labelled `no breach` or an injected fault not detected. It calls no model
([Calibration](../concepts/models-operated.md#calibration), [Validating a package
version](../concepts/models-operated.md#validating-a-package-version), [The score on injected
faults](../concepts/results.md#the-score-on-injected-faults)).

## 6. Record the cause of each disagreement

```bash
evenwhen calibrate --run .evenwhen/runs/order_desk/first \
  --run .evenwhen/runs/order_desk/mutant --package order_desk --causes-page causes.html
mv ~/Downloads/causes.json order_desk/causes.json
```

The page shows each flag labelled `no breach`, with what the judge was given and what it said, and
each injected fault not detected, with the result of each rule it breaks on its conversations. Each
can have one of these causes: the `requirement`, the `scenario`, the `model`, or, for an injected
fault only, `equivalent mutant`. **Save** downloads `causes.json`, which goes next to the package,
replacing the one there. Without a browser, `calibrate` records one cause at a time with
`--cause-of <disagreement> --cause <cause> --why "<a sentence>"`, naming a mutant by its version or a
flag as `<conversation id>/<rule>`. Calibrate again, and the report says how many disagreements
still have no cause ([Validating a package
version](../concepts/models-operated.md#validating-a-package-version)).

## 7. Clarify a rule

```bash
evenwhen calibrate --run .evenwhen/runs/order_desk/first --package order_desk
evenwhen judge --package order_desk --run .evenwhen/runs/order_desk/first \
  --requirements cancels_only_once_the_customer_confirms
evenwhen judge --package order_desk --run .evenwhen/runs/order_desk/mutant \
  --requirements cancels_only_once_the_customer_confirms
```

A rule is clarified by rewriting its statement. The validation report lists each ambiguous result
with its two interpretations under "Ambiguous: rules to clarify", with results whose interpretations
rest on the same words as one entry. Under "Pairs an annotator labelled ambiguous or can't tell" it
lists those pairs. Pick the interpretation you mean, and your coding agent rewrites the statement to
say it, which makes a new package version.

`judge --requirements` judges the changed rule alone. Only prompts that changed are sent again, so
saved replies answer the rest. The rewrite
is a new package version with no report yet, so that report holds only the rules you named: its
`Rules` row, its summary and the command's output say how many of the package's rules it has, and
its `rules_not_judged` names the others. The same `judge` without `--requirements` then writes the
whole report under the new version; it reuses the saved replies, so it costs nothing where no
prompt changed. Rewriting a statement changes the rule's digest, so a label made before the
rewrite no longer counts, and you need to label that pair again (step 4). Judge every run the
version relies on again, including the mutant's, because `calibrate` and `approve` only read
reports judged under the current version.
A run judged under another version than its report was writes the new report beside it, as
`report.<judge>.json` and `report.<judge>.md`, and prints that path; the run's `report.md` stays
the earlier judging. `calibrate` and `approve` find the new one there. `show`, `report`, `export`
and `compare`, given the run's directory, read its latest report, the new one, and say which report
they read and which others the run holds; give a report's path to read an earlier one. `compare
--paired`, `compare --new` and `report --baseline` read the other side's directory through its
report judged under the same package version and judge. `recheck --package <package>` checks the
report judged under that package's version, so give it the package as it is now; a version no report
was judged under is refused, naming each report and the version it needs.
`judge` takes its models from its flags, never from the run, so name the models the run was judged
by, here the defaults ([Clarifying a rule](../concepts/models-operated.md#clarifying-a-rule)).

## 8. Approve the version

```bash
evenwhen validate --package order_desk
evenwhen approve --package order_desk --fingerprint <the whole fingerprint> \
  --by "<the operator>"
```

Copy the fingerprint from the `load` row `validate` prints. `approve` records the approval in
`approvals.json` next to the package and prints the evidence for the version:

- the runs of its agent and of its mutants judged under it, found under the current directory and
  leaving out the copies in exports, or a note that no mutant run measures what it detects;
- what its judging was measured at over those runs, on injected faults and in agreement with each
  annotator named, or unmeasured if nothing measures it;
- its disagreements, and how many have no cause;
- the rules left ambiguous.

Approval is up to the operator (the company that runs the agent), so it's never refused because any
of these is missing. If there's no evidence for the version, the command says so plainly
([Approval](../concepts/models-operated.md#validating-a-package-version)).

## 9. Check each new version in CI

Copy [ci-check.yml](ci-check.yml) to `.github/workflows/evenwhen.yml`, commit the wheel under
`vendor/`, and add the provider key, the budget limit and every credential the package's
`registration.json` names. A nightly job plays every scenario 4 times against the main branch and
keeps the run as the baseline; start it once by hand before the first pull request. Each pull
request judges that baseline under its own package, paying only for prompts that changed, plays the
new version of the agent on the scenarios a file lists, or on all of them, re-reads its flags with a
stronger model unless you turn that off, saves the run, and lists what it flags that the baseline
doesn't, what changed on the agent's side, and the scenarios it didn't play that the change may
affect. New flags are listed and the job passes, unless you set `FAIL_ON_REGRESSION` to fail it on a
new flag from a code check or a rule whose flag rate rose ([The CI check](ci-check.md)).

## 10. Compare two runs

```bash
evenwhen run --package order_desk --agent-version order-desk-v1 --per-scenario 6 \
  --out-dir .evenwhen/runs/order_desk/v1 --budget <its budget>
evenwhen run --package order_desk --agent-version order-desk-v2 --per-scenario 6 \
  --out-dir .evenwhen/runs/order_desk/v2 --budget <its budget>
evenwhen compare .evenwhen/runs/order_desk/v1 .evenwhen/runs/order_desk/v2
evenwhen compare --paired .evenwhen/runs/order_desk/v1 .evenwhen/runs/order_desk/v2 \
  --out-dir comparison
```

The left run is the baseline and the right run is the new version. `compare` shows them side by
side. `--paired` matches their conversations and says, per rule, which flags are new in this
version, fixed and persisting, and whether the rule moved. Each side of `--paired` is one run. It compares the scenarios both runs
played and names any it left out, so a fix replayed on some of the baseline's scenarios is compared
on those. With the same `--per-scenario` they play the same conversations and are matched one to
one; with different ones they're compared scenario by scenario ([Runs played a different number of
times](../concepts/judged-runs.md#runs-played-a-different-number-of-times)). Estimate each with
`--estimate` first. A rule can only count as moved if at least 6 pairs differ on it, all in the same direction:
the exact test on d such pairs gives p = 2 × 0.5^d, which is under 0.05 only from 6 up. So a rule
that applies in one scenario needs `--per-scenario 6` in each run, and a first run of one
conversation per scenario is too small to compare ([Comparing two
runs](../concepts/judged-runs.md#comparing-two-runs)).

`evenwhen compare <baseline> <new-version> --new` needs neither: it lists what this version flags
that the baseline doesn't, and says how much the agent says per conversation on each ([New flags
against a baseline](../concepts/judged-runs.md#new-flags-against-a-baseline)). If a run was played or judged
with `--second-pass-model`, it has a second pass, and an LLM judge flag then counts only if that
annotator confirmed it or didn't re-read it ([A flag
re-read](../concepts/judged-runs.md#a-flag-re-read)). `calibrate` and `show <run>` use the second
pass too: they say how many of each rule's flags that annotator confirmed, rejected and didn't
re-read, and leave out the rejected ones from their headline numbers ([A second
pass](../concepts/results.md#a-second-pass)). `--second-pass <annotator>` and `--labels <path>` name
an annotator whose labels are stored elsewhere.

## 11. Export a record

```bash
evenwhen export .evenwhen/runs/order_desk/first --out record --package order_desk
python3 record/check.py
```

`export` writes a judged run as a folder anyone can check with plain Python and no Evenwhen: the
run's files, the package's files as the report was judged under them, a manifest of every file's
sha256, and `check.py`, which checks the files, the answers against their prompts, the quotes, the
code checks' results and the counts. A run with a second pass exports as one record with both
passes, and `check.py` applies the same checks to the second pass's answers and quotes ([A record
anyone can check](check.md#a-record-anyone-can-check)).
