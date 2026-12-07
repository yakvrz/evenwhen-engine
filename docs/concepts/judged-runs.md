# Judging later and comparing runs

This page covers what you can do with judged runs beyond one report: judging a run after it's
played, and comparing two runs. [What a run says](results.md) explains the report itself.

## One version of Evenwhen

Figures stated together come from one version of Evenwhen. Every command that combines runs into
one result refuses runs played or judged by different versions: `calibrate`, `label`, `compare` in
every mode and `report --baseline`. `approve` shows no measured figures over such runs, and says
why. A run has two sides, and both have to match across the runs combined:

- **How it was played:** the commit that played its conversations, the schema they were recorded
  under, and the simulated user's model and settings, including its voice on a spoken run, and the
  transcriber's model. A run copied with `judge --into` was played by whatever played the recorded
  run, which its lineage records under `carried.played`, not by the commit that copied it.
- **How it was judged:** the commit that judged it, the judge's prompt version, the package version
  it was judged under, and the model and reasoning effort of the LLM judge, the brief check, the
  audio judge and the second pass. The second pass counts only where a command counts flags through
  the runs' own second passes: not in `calibrate --compare`, `compare --reliability` or `label`, nor
  where `--second-pass` names the annotator both sides are read through. When Evenwhen is installed
  rather than run from a checkout, its version stands in for the commit. The processing tier is a
  price, not part of the version, and neither is where a model is reached.

The refusal names every difference, each run's value and what to do:

```text
These runs weren't played and judged by one version of Evenwhen, so they can't be combined:
- the commit that judged it: 1a2b3c4d5e6f for runs/desk-v1; 9f8e7d6c5b4a for runs/desk-v2
Judge these runs again under this version, with the same models:
  evenwhen judge --package evals --run runs/desk-v2 --judge-model openai/gpt-6-luna --judge-reasoning-effort high --brief-check-model none --second-pass-model none
```

Where the runs differ only in their models, the simulated user's, the transcriber's or a judging
stage's, the refusal says they ran on different models, so they aren't like for like, and names
each stage with each run's model.

Judging a run again reuses each stored answer whose prompt is the same, byte for byte, and was given
by the same model at the same reasoning effort, so it pays only for the prompts that changed.
Judging again doesn't change how a run was played: runs that differ in that are played again under
one version.

A run played or judged from a working tree with uncommitted changes can't be told apart from any
other version, so it's never combined with another run: commit the changes, then play or judge it
again. A run copied with `judge --into` by a version that didn't record what played the recorded run
is refused the same way, and the refusal gives the command that copies it again. One run on its own
is read as before.

In `calibrate`, each judge configuration's figures stand apart, so two configurations compared with
`--compare` may differ in their models; everything else must match. The two sides of
`label --disagree` are compared the same way.

`judge --requirements` replaces rows only in a report judged under the same version, with the same
models. Otherwise it judges every rule in full, says so, and keeps the earlier report under
`set_aside/` in the run. A report built that way never holds rows from two versions. Where no report
under this package version is there yet, as after a rule is rewritten, the report holds only the
rules named, names the package's others in `rules_not_judged`, and says so in its `Rules` row and
summary; `judge` without `--requirements` writes the whole one.

## Judging from an answers file

You can play a run without a judge and have a person or a subagent answer its prompts afterwards.
`run --no-judge` plays and records the conversations and judges nothing. `judge --answers <file>`
then evaluates every rule with no model. A prompt the file answers uses that reply, parsed the same
way as a model's. Each prompt it doesn't answer is written to `prompts.jsonl` beside the run,
exactly as a judge would see it: its system message, its user message and the schema its reply must
satisfy. Each answer is one JSONL line, `{"prompt_sha256": <fingerprint>, "reply": {...}}`, with the
reply in the shape the prompt's schema requires.

The first round starts with the smoke test's prompts ([The smoke test](models.md#the-smoke-test)).
Answering prompts can produce new ones, because a prompt is sent again after a reply with a quote
that isn't found. Append the answers and run `judge --answers` again until nothing is pending. Until
then, the report is partial. The final report is a normal judged run's report: it shows who
answered, judging costs nothing, and `compare` can set it beside a model judge's report of the same
run ([Judging from answers](../reference/cli.md#judging-from-answers)). An answer counts only for the
prompt it was given on: one given on a prompt of another prompt version is never reused.

## Comparing two runs

`compare <left> <right>` shows two runs side by side. Put the baseline on the left and the new
version on the right. It gives each rule's result counts, the rules that applied on each scenario,
and, if either run has quality metrics, each metric over each run: its mean, median, 90th percentile
and maximum, and how many conversations that covers, with a dash on a side that doesn't have it
([Quality metrics](results.md#quality-metrics)). It says what differs. To decide whether a difference
is a regression, read both rendered reports.

`compare --paired` matches two runs conversation by conversation. Each side is one run, given as
its directory or as a report's path. A directory holding reports judged under several package
versions is read through the one judged under the same package version and judge as the other
side, and the command says which report it read. If the
scenarios you want to compare are spread over several runs on one side, compare each of those runs
with the other side, one command each. Two runs with the same scenarios
and the same number of each play the same conversations, because a conversation's ID is a hash of
its scenario's name and its number within that scenario. Runs of the same scenarios played a
different number of times are compared scenario by scenario instead ([Runs played a different
number of times](#runs-played-a-different-number-of-times)). It requires five things:

- **A scenario in common.** It compares only the scenarios both runs played. Scenarios only one run
  played are left out, named at the top, and every figure covers the shared ones alone. A fix
  replayed on 2 of the baseline's 4 scenarios is compared on those 2. It refuses runs that share no
  scenario.
- **Played the same way.** Runs of one package qualify. Runs of two packages qualify if what each
  recorded of its package agrees on everything a conversation is played from. That's every file of
  the package except `requirements.py`, `scenarios.py`, anything under `requirements/` and its
  reference files; `MANNERS`; `TOOLS`; and, for every scenario both runs played, its function in
  `scenarios.py` with every helper, constant and import it reaches in that file.
- **One judging package.** Both reports were judged under the same package fingerprint, so every
  rule is judged the same way on both sides.
- **One judge and one prompt version.** Both reports were judged by the same judge (its model and
  reasoning effort) under the same prompt version, since the prompt's words are part of the
  measurement.
- **One version of Evenwhen.** Both runs were played and judged by the same version ([One version
  of Evenwhen](#one-version-of-evenwhen)), so a difference between them comes from the agent.

`judge` under an edited package writes its report beside the run's own, and each side of `compare`
is a run directory, read through its `report.json`, or a report beside a run. To compare two runs
played under two versions of a package, judge both under one of them.

Two reports of one run judged by two judges, read side by side, open by saying they were judged on
different models, naming each. With `--paired`, two reports of one run judged separately, by two
judges or under two prompt versions, are compared as two judgings of the same conversations: the
comparison names each
side's judge first, counts the pairs both decided and how many each flagged, and lists every flag
one judging raised and the other did not, with the rule, the conversation, and what each side came
to with the reason its report gives. A report keeps no reason for an answer of no flag. Anything that
changed between them came from the judging, not the agent. To choose a judge, judge a run again
with `judge --judge-model` and compare the report it writes with the run's own; measure the two
against labels with `calibrate --compare` ([Calibration](models-operated.md#calibration)), and
each one's catches of injected faults side by side with `calibrate` over runs judged by both.

To see how far two passes over the same conversations agree under one judge configuration, and
which rules' answers change when asked or played again, use `compare --reliability`
([Reliability](models-operated.md#reliability)).

A pair's two conversations are set up from one seed, so if setup uses only the seed, the pair starts
the same. Their start snapshots can still differ, since your system names what it creates. The pairs
that didn't start the same are counted, and the fields that differ are sorted by how they differ:
those whose value differs on every pair, as a value your system creates afresh for each account,
such as an ID, does; those whose value differs on some pairs, with how many; and those only one side
has, or a list of a different length, with how many. A difference in setup shows in the last two. If a conversation
was truncated in either run, the pair is compared as each report judged it, on what came before the
stop: a flag found before the stop counts, and anything the stop left undecided counts the same way
as can't tell ([A truncated conversation](results.md#a-truncated-conversation)).

The comparison opens with the **result**: over every pair, whether the right run flagged more of the
rules both runs judged there than the left, fewer, or the same, with an exact sign test on the pairs
where the counts differ. A rule left ambiguous or can't tell, or whose code raised an error, doesn't
count as flagged.

Then come each rule's **flags: new, fixed and persisting**. A flag is matched across the two runs by
its rule and its conversation's scenario, never by the conversation. Each conversation of a scenario
is played afresh in each run, so the agent breaking a rule on the second conversation of a scenario
in one run and on the third in the other is the same flag, in the same situation. Within each
scenario, over the pairs where both runs decided the rule:

| Flags | How many |
|---|---|
| **persisting** | the smaller of the two runs' flag counts |
| **new** | the right run's flags beyond that |
| **fixed** | the left run's flags beyond that |

So a scenario where the left flagged a rule on 1 of its 4 pairs and the right on 2 has 1 persisting
and 1 new. Each is shown next to the rule's statement, with the conversations each run flagged it on
and the evidence for each flag. The comparison's summary totals them, so a CI job can see how many
flags this version has that its baseline didn't.

This matching has limits:

- **Two ways of breaking one rule in one scenario count as one flag.** A flag fixed and a different
  one new in the same scenario show as one persisting. The flags say what each conversation broke.
- **It doesn't say which conversation persists.** The counts are per scenario, and every
  conversation of it that each run flagged is listed.
- **A pair either run didn't decide isn't counted.** Ambiguous, can't tell or an error on either
  side is neither a flag nor no flag, and is counted separately below.
- **A count isn't a test.** One more or one fewer flag over a few conversations of a scenario may be
  variation in the simulated user, not a change in the agent. The **Flagged** comparison below is
  the test. The list includes the judge's mistakes as well as the agent's, so read it with the
  conversations open.

Then come three comparisons per rule over the matched pairs:

- **Flagged**: over every pair where both runs decided the rule, whether each flagged it. A rule
  that didn't apply wasn't flagged, so a pair where it applied in only one run counts. A pair either
  run left ambiguous or can't tell, or where either has an error, is counted separately.
- **No flag**: over the pairs where each run gave a flag or no flag on the rule, whether it was no
  flag in each.
- **Applied**: over the pairs where each run says whether the rule applied, whether it did in each,
  whoever said so. Can't tell and a system failure say neither. A change here is a change in what
  happened in the conversations, not in how the agent answered or how the judge read it.

Each one is a 2×2 table of what it counts, flagged, no flag or applied: in both runs, the left
only, the right only, and neither. Its delta is the right run's share minus the left's, so a rule
flagged more often on the right has a positive delta under **Flagged** and a negative one under **No
flag**. A rule with no pair to compare in a table, such as one no pair has put to the agent in both
runs for **No flag**, is named beneath that table rather than listed with zeros. Each table has a
two-sided exact test on the discordant pairs and a one-sided upper bound on the two
runs' disagreement rate. The bound matters because a baseline agent and an unchanged copy of it
still disagree at some rate, which is noise from the test itself. Read this version's change against
that rate rather than against zero. A three-arm comparison (baseline, unchanged copy, new version)
is three of these calls, and `--tolerance` states the disagreement rate you'd accept between two
runs of the same agent, so the bound is reported against it.

### How many pairs a row needs

An exact test on d discordant pairs, all one way, gives p = 2 × 0.5^d: 0.25 at 3, 0.125 at 4, 0.0625
at 5 and 0.031 at 6. So at alpha 0.05, a row with fewer than 6 pairs that could differ can't reach
significance, whatever they show. The comparison says so, so that "not significant" there isn't
taken to mean "unchanged".

A rule that applies in one scenario gets one pair per conversation of that scenario. At
`--per-scenario 3` it has 3 pairs and can't reach significance. It needs 6, all one way:
`--per-scenario 6`, or two scenarios it applies in at 3 each. If a rule can't tolerate any flag,
look at its new flags. If you need to show a change, pay for pairs on the rules where it matters.

So a first run, with one conversation per scenario, is too small to compare: two such runs give a
rule that applies in one scenario a single pair, and one pair can't reach significance. Plan a
comparison at `--per-scenario 6` for both runs, and estimate each with `run --estimate` before you
approve its budget.

### Runs played a different number of times

A fix is often played at 4 conversations per scenario against a baseline of 2. The baseline has no
third or fourth conversation of a scenario to match, so conversations can't be matched one to one.
`compare --paired` then compares the runs scenario by scenario: each run's conversations of a
scenario against the other's of the same scenario. The scenario is what's held still, so
differences between scenarios don't count as differences between the runs.

- **The result** is the rules flagged per conversation on each side, averaged over each scenario's
  conversations and then over the scenarios, so each scenario counts once. The difference comes with
  a paired t-test over the scenarios and its confidence interval. It needs at least two scenarios.
- **Each rule's comparisons** use the exact Cochran-Mantel-Haenszel test, which tests a difference
  in rate within each scenario and combines the scenarios exactly, conditional on each scenario's
  counts. Its estimate is the Mantel-Haenszel difference in rate. With one conversation per scenario
  on each side, it's the same exact test as a comparison by conversation. A row can move only if the
  most lopsided outcome its counts allow, every conversation on one side one way and every one on
  the other side the other way, would reach significance, and the table says so where it can't.
- **New, fixed and persisting** count once per rule and scenario, since a count of flags over 4
  conversations isn't comparable with one over 2: new if only the right run flagged the rule there,
  fixed if only the left did, and persisting if both did.
- **There's no disagreement bound**, which needs matched pairs.

## New flags against a baseline

`compare <baseline> <run> --new` lists the flags this version has that the baseline doesn't. It
needs no pairing and no shared conversations, and it calls no model, so the two sides can be any
conversations. Each side is a run directory, a report beside a run, or a directory containing a
pass's reports. This is what [a CI check](../guides/ci-check.md) uses.

Each run is read through one report. This version's is its `report.json`, or its only report. The
baseline's is its report judged under the same package as this version's, whether that's its
`report.json` or a report `judge` wrote beside it. A baseline run with none is refused, naming the
command that writes it:

```bash
evenwhen judge --package <this version's package> --run <baseline run> \
  --judge-model <this version's judge> --judge-reasoning-effort <its effort> \
  --second-pass-model <its second pass> --second-pass-reasoning-effort <its effort>
```

That judging pays only for prompts not answered yet: a reworded rule, a rule given a changed
document, or every prompt if Evenwhen's judge prompt changed. So both sides are judged under the same
words, and a reworded rule is compared. `compare --paired` and `report --baseline` read the baseline
the same way.

Rules are matched by a digest of their statement and the documents they're given, not by name. A
rule only one side has is named and left out. A flag is matched by its rule and scenario. A scenario
whose source differs between the two sides' package snapshots is treated as one the baseline never
played. The output lists, in this order:

- **New flags from code checks:** a flag from a code check, on a rule and scenario where the
  baseline has no flag from a code check.
- **Rules whose flag rate rose:** see below.
- **New flags from the LLM judge:** any other flag, on a rule and scenario where the baseline has no
  flag at all.

Each row gives the rule, the scenario, the conversation, what found it (a code check or the LLM
judge, with the model), whether the tool call it rests on went through, and its quote or what its
code read. A flag on a scenario the baseline never played, on a rule it never judged there, or on a
scenario that changed since the baseline, has nothing to compare against, so it's listed separately
with the reason, and isn't new.

**What changed on the agent's side.** Before the flags, the output says what changed between the
two versions, from what the agent reported on its turns: a unified diff of the first instructions
each side reported, noting a run that reported more than one text; the tools added, removed, and
changed in description or parameters, with what changed; and the models each side's spans named. If
neither side recorded instructions or tools, it says so in one line. Then, of the scenarios the
baseline played and this version didn't, it lists each whose baseline conversations called a tool
whose declaration changed or was removed, as scenarios the change may affect. If the instructions
changed, it adds that any scenario not played may be affected. These are for reading, and change no
exit code.

The output says how many baseline conversations there are per scenario. Play about 4 per scenario on
the baseline: with fewer, a problem that shows up only some of the time can look new. A new flag asks
whether a rule and scenario are flagged at all, not how often, so a flag the baseline has that gets
more frequent doesn't show as new. Like any flag, these can be the judge's mistakes as well as the
agent's.

**Rules whose flag rate rose.** For each rule both sides judged, `--new` compares the share of
conversations flagged on this version with the baseline's, within each scenario both judged it on,
with a one-sided exact Cochran-Mantel-Haenszel test that the rate is higher on this version. The
sides aren't matched conversation by conversation, so the test is stratified by scenario whatever
the number of conversations on each side. The p-values are adjusted with Holm's correction, the
standard one for testing many hypotheses at once, over the rules with a flag on either side, since a
rule with none can't have risen. A rule is listed where its adjusted p-value is at most `--alpha`,
0.05 by default, with how many conversations it was flagged on each side. Flags count as in the
list.

The output also says how many words the agent says per conversation on each side. Flags on rules with
no condition in code tend to rise the more it says, so a rise in those can come from longer replies
and not from a new problem.

**Whether the tool call went through** comes from the recorded result of the call the flag rests on.
A check rests on the latest call it read more of than its name, or else the latest it read by name.
A flag from the LLM judge rests on the call its quote is on. Either way, the answer is no if the
tool reported an error or a check read that the call didn't succeed, and yes otherwise. So a tool
that reports a refusal only in its result counts as gone through, unless a check read that it didn't
succeed. It doesn't apply to a flag on anything else, such as what the agent said, something it left
out, or the records at the end. If a rule has several flags on one conversation, the answer is no
only if every call they rest on failed.

**Exit codes.** It exits 0 if the comparison ran, whatever it found. With `--fail-on-regression` it
exits 4 if this version has a new flag from a code check or a rule whose flag rate rose, for a CI job
that should fail on one, and names each on stderr. A new flag from the LLM judge alone doesn't fail
it: the judge doesn't give the same answer every time, so an unchanged agent gets some in nearly every
run. A flag with nothing to compare against isn't new and doesn't change the exit code. If
this version has no flag or no-flag answer on any rule and scenario the baseline judged, `--new`
refuses and exits 1, since listing nothing there would look like finding nothing.

### A flag re-read

By default, an annotator re-reads a side's flags, as in [the recommended
setup](models-operated.md#the-recommended-setup). A side played or judged with one has that second
pass in its directory, and `compare` uses it automatically: `--new`, `--paired` and side by side
all count flags the way a run's own report does. The second pass is part of how a run was judged,
so two sides re-read by different annotators, or one re-read and one with flags from the LLM judge
that wasn't, are refused ([One version of Evenwhen](#one-version-of-evenwhen)). A side with no flag
from the LLM judge has nothing to re-read, and matches either. If the annotator's labels are stored
elsewhere, `--second-pass <annotator>` names it as in the table, such as `a person`, and
`--labels <path>`, repeatable, names each table to read. Both sides are then read through that
annotator, whatever second pass their directories hold:

```bash
evenwhen compare <baseline> <run> --new --second-pass "a person" \
  --labels their-labels.jsonl
```

- **A flag from the LLM judge the annotator labelled counts, on either side, only if the annotator's
  latest label also flags it.** Any other label rejects it: no flag, didn't apply, ambiguous or
  can't tell. A rejected flag isn't listed, and it doesn't hide a later flag on its rule and
  scenario.
- **A flag the annotator hasn't labelled still counts,** and its row says it wasn't re-read. A
  baseline flag it hasn't labelled still hides a later flag, so a partly re-read baseline hides more
  than a fully re-read one.
- **A flag from a code check is never affected,** whatever the annotator said.
- **In `--paired` and side by side, a rejected flag takes the annotator's label** in place of the
  judge's flag, so its rule counts no flag, didn't apply, ambiguous or can't tell there instead.

The output says which pass its flags come from: who re-read and, for each side, how many flags from the LLM judge that annotator
confirmed, rejected and didn't re-read. If two tables have its label on one pair, the table named
later wins. Labels come from the table because a report of the annotator's pass covers only the
flags it was asked about: used as a baseline, it has no non-flags, so nearly every rule and scenario
would look as if it had no baseline.

These are refused and exit 1: `--second-pass` without `--labels`, `--labels` without
`--second-pass`, either with `--reliability`, a path with no table, and tables where no row is by that
annotator. It's fine if one of the tables has only other annotators' rows.

`calibrate` and `show <run>` count a run's flags through a second pass the same way, by rule and in
their headline figures ([A second pass](results.md#a-second-pass)).
