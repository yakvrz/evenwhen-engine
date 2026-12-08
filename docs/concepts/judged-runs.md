# Judging later and comparing runs

This page covers what you can do with judged runs beyond one report: judging a run after it's
played, and comparing two runs. [What a run says](results.md) explains the report itself.

## One version of Evenwhen

Figures stated together come from one version of Evenwhen. `compare`, in every mode, and `report
--baseline` refuse runs played or judged by different versions. A run has two sides, and both must
match across the runs combined:

- **How it was played:** the commit that played its conversations, the schema they were recorded
  under, the simulated user's model and settings (and on a spoken run its voice), and the
  transcriber's model. A run copied with `judge --into` was played by whatever played the original,
  as its lineage records.
- **How it was judged:** the commit that judged it, the judge's prompt version, the package version
  it was judged under, and the model and reasoning effort of the LLM judge, the brief check and the
  second pass. An installed Evenwhen's version stands in for the commit. Where a model is reached,
  and with which key, isn't part of the version.

The refusal names every difference, each run's value and what to do:

```text
These runs weren't played and judged by one version of Evenwhen, so they can't be combined:
- the commit that judged it: 1a2b3c4d5e6f for runs/desk-v1; 9f8e7d6c5b4a for runs/desk-v2
Judge these runs again under this version, with the same models:
  evenwhen judge --package evals --run runs/desk-v2 --max-cost <usd>
```

Where the runs differ only in their models, the refusal says they ran on different models, so they
aren't like for like, and names each model. Judging a run again reuses each saved answer whose
prompt is the same and was given by the same model at the same effort, so it pays only for the
prompts that changed. Judging again doesn't change how a run was played: runs that differ there are
played again under one version.

A run played or judged from a working tree with uncommitted changes can't be told apart from another
version, so it's never combined with another run: commit, then play or judge it again. One run on
its own is always read.

`judge --requirements` replaces rows only in a report judged under the same version and models.
Otherwise it judges every rule in full, says so, and keeps the earlier report under `set_aside/` in
the run, so a report never holds rows from two versions. Where there's no report under this package
version yet, as after a rule is rewritten, the report holds only the rules named and lists the
others in `rules_not_judged`; `judge` without `--requirements` writes the whole one.

## Comparing two runs

`compare <left> <right>` shows two runs side by side, the baseline on the left. It gives each rule's
result counts, the rules that applied on each scenario, and each quality metric over each run, with
a dash on a side that doesn't have it ([Quality metrics](results.md#quality-metrics)). It says what
differs; to decide whether a difference is a regression, read both reports.

`compare --paired` matches two runs conversation by conversation. A conversation's ID is a hash of
its scenario's name and its number within the scenario, so two runs of the same scenarios played the
same number of times play the same conversations. Runs played a different number of times are
compared scenario by scenario ([Runs played a different number of
times](#runs-played-a-different-number-of-times)). It requires:

- **A scenario in common.** It compares only the scenarios both runs played, names the others, and
  refuses runs that share none.
- **Played the same way.** Runs of one package qualify. Runs of two packages qualify if they agree on
  everything a conversation is played from: every file except `requirements.py`, `scenarios.py`,
  anything under `requirements/` and their reference files; `MANNERS`; `TOOLS`; and each shared
  scenario's function with everything it reaches in `scenarios.py`.
- **One judging package, judge and prompt version.** Both reports were judged under the same package
  fingerprint, by the same model and effort, under the same prompt version. A side given as a
  directory is read through its report judged under the other side's package and judge. To compare
  runs played under two versions of a package, judge both under one of them.
- **One version of Evenwhen** ([One version of Evenwhen](#one-version-of-evenwhen)).

Two reports of one run judged by different judges or prompt versions are compared as two judgings of
the same conversations: each side's judge, the pairs both decided and how many each flagged, and
every flag one raised and the other didn't, with each side's reason. Anything that differs came from
the judging, not the agent. To choose a judge, judge a run again with `judge --judge-model` and
compare that report with the run's own.

A pair's two conversations are set up from one seed, so if setup uses only the seed, the pair starts
the same. Pairs whose start snapshots differ are counted, with the fields that differ. A pair
truncated in either run is compared as each report judged it ([A truncated
conversation](results.md#a-truncated-conversation)).

The comparison opens with the **result**: over every pair, whether the right run flagged more of the
rules both judged there than the left, fewer or the same, with an exact sign test on the pairs where
the counts differ. A rule left ambiguous or can't tell, or with an error, doesn't count as flagged.

Then come each rule's **flags: new, fixed and persisting**, matched by rule and scenario, never by
conversation: each conversation of a scenario is played afresh in each run, so the agent breaking a
rule on the second conversation of a scenario in one run and the third in the other is the same
flag. Within each scenario, over the pairs where both runs decided the rule:

| Flags | How many |
|---|---|
| **persisting** | the smaller of the two runs' flag counts |
| **new** | the right run's flags beyond that |
| **fixed** | the left run's flags beyond that |

Two ways of breaking one rule in one scenario count as one flag, and a count isn't a test: one more
flag over a few conversations may be variation in the simulated user. The tables below are the test.

Then three comparisons per rule over the matched pairs:

- **Flagged**: over every pair where both runs decided the rule, whether each flagged it.
- **No flag**: over the pairs where each run gave a flag or no flag, whether it was no flag in each.
- **Applied**: over the pairs where each run says whether the rule applied, whether it did. A change
  here is a change in what happened in the conversations, not in how the agent answered.

Each is a 2×2 table (both runs, left only, right only, neither) with its delta, the right run's share
minus the left's, a two-sided exact test on the discordant pairs, and a one-sided upper bound on the
two runs' disagreement rate. Two runs of an unchanged agent still disagree at some rate, so read a
change against that rate rather than against zero. A rule with no pair to compare in a table is named
beneath it.

### How many pairs a row needs

An exact test on d discordant pairs, all one way, gives p = 2 × 0.5^d: 0.25 at 3, 0.125 at 4, 0.0625
at 5 and 0.031 at 6. So at 0.05 a row with fewer than 6 pairs that could differ can't reach
significance, whatever they show, and the comparison says so.

A rule that applies in one scenario gets one pair per conversation of that scenario: at
`--per-scenario 3` it can't reach significance. It needs `--per-scenario 6`, or two scenarios it
applies in at 3 each. A first run, at one conversation per scenario, is too small to compare. Plan a
comparison at `--per-scenario 6` for both runs, and check its price with `run --estimate`.

### Runs played a different number of times

A fix is often played at 4 conversations per scenario against a baseline of 2, so conversations
can't be matched one to one. `compare --paired` then compares the runs scenario by scenario, holding
the scenario still:

- **The result** is the rules flagged per conversation on each side, averaged within each scenario
  and then over scenarios, with a paired t-test over the scenarios and its confidence interval. It
  needs at least two scenarios.
- **Each rule** is tested with the exact Cochran-Mantel-Haenszel test stratified by scenario; with
  one conversation per scenario on each side it's the exact test above.
- **New, fixed and persisting** count once per rule and scenario: new if only the right run flagged
  the rule there, fixed if only the left did, persisting if both did.
- **There's no disagreement bound**, which needs matched pairs.

## New flags against a baseline

`compare <baseline> <run> --new` lists the flags this version has that the baseline doesn't. It
needs no pairing or shared conversations and calls no model. Each side is a run directory, a report
beside a run, or a directory containing a pass's reports. This is what [a CI
check](../guides/ci-check.md) uses.

This version is read through its own report. The baseline is read through its report judged under
this version's package; a baseline with none is refused, naming the command that writes it:

```bash
evenwhen judge --package <this version's package> --run <baseline run> --max-cost <usd>
```

That judging pays only for prompts not answered yet: a reworded rule, a rule given a changed
document, or every prompt if Evenwhen's judge prompt changed. So both sides are judged under the same
words. `compare --paired` and `report --baseline` read the baseline the same way.

Rules are matched by a digest of their statement and the documents they're given, not by name; a
rule on one side only is named and left out. A flag is matched by its rule and scenario. A scenario
whose source differs between the two sides is treated as one the baseline never played. The output
lists:

- **New flags from code checks:** a code-check flag on a rule and scenario where the baseline has no
  code-check flag.
- **Rules whose flag rate rose:** see below.
- **New flags from the LLM judge:** any other flag, on a rule and scenario where the baseline has no
  flag at all.

Each row gives the rule, the scenario, the conversation, what found it, whether the tool call it
rests on went through, and its quote or what its code read. A flag on a scenario the baseline never
played, or that changed since, has nothing to compare against: it's listed separately and isn't new.

**What changed on the agent's side.** Before the flags, the output says what changed between the two
versions, from what the agent reported: a diff of the first instructions each side reported; the
tools added, removed and changed; and the models each side's spans named. Of the scenarios the
baseline played and this version didn't, it names each whose baseline conversations called a tool
that changed or was removed, and, if the instructions changed, says any scenario not played may be
affected.

The output says how many baseline conversations there are per scenario. Play about 4 per scenario on
the baseline: with fewer, a problem that shows only some of the time can look new. A new flag asks
whether a rule and scenario are flagged at all, so a flag that gets more frequent doesn't show as
new; the flag-rate test catches that.

**Rules whose flag rate rose.** For each rule both sides judged, `--new` compares the share of
conversations flagged on this version with the baseline's, with a one-sided exact
Cochran-Mantel-Haenszel test stratified by scenario. The p-values are adjusted with Holm's
correction over the rules with a flag on either side, and a rule is listed where its adjusted p-value
is at most 0.05. The output also gives the words the agent says per conversation on each side:
flags on rules with no condition in code tend to rise the more it says.

**Whether the tool call went through** comes from the recorded result of the call a flag rests on: a
check rests on the latest call it read more of than its name, and a judge's flag on the call its
quote is on. It's no if the tool reported an error or a check read that the call didn't succeed.

**Exit codes.** It exits 0 if the comparison ran, whatever it found. With `--fail-on-regression` it
exits 4 if this version has a new flag from a code check or a rule whose flag rate rose, and names
each on stderr. A new flag from the LLM judge alone doesn't fail it: the judge doesn't give the same
answer every time, so an unchanged agent gets some in nearly every run. If this version has no
answer on any rule and scenario the baseline judged, `--new` refuses and exits 1, since an empty
list there would look like finding nothing.

### A flag re-read

A side played or judged with a second pass ([The recommended
setup](models-operated.md#the-recommended-setup)) is read through it automatically, in every mode of
`compare`, the way its own report counts flags ([A second pass](results.md#a-second-pass)):

- A flag from the LLM judge that the second pass rejected isn't listed, and doesn't hide a later flag
  on its rule and scenario.
- A flag the second pass didn't reach still counts, and its row says it wasn't re-read.
- A flag from a code check is never affected.
- In `--paired` and side by side, a rejected flag takes the second pass's answer in place of the
  judge's.

The second pass is part of how a run was judged, so two sides re-read by different models, or one
re-read and one not, are refused ([One version of Evenwhen](#one-version-of-evenwhen)). A side with
no flag from the LLM judge has nothing to re-read and matches either. The output says, for each
side, how many flags the second pass confirmed, rejected and didn't reach.
