---
name: mutation-testing
description: Measure what an Evenwhen package detects by mutation testing - make mutants of the operator's agent, each the smallest change that breaks specific rules, deploy each one separately, run the package against it, then read the score and every fault it didn't detect.
---

# Mutation testing

**Who this is for.** A package author with a package that already runs against the operator's agent
(the running-a-package skill covers that), and who now wants to measure what the package detects: if
the agent broke a rule, would a run flag it? The operator is the company that runs the agent.

**What you need.** The agent's source, its instructions, its tools and how it's deployed to staging;
the package; and a model provider's key for the runs.

**Commands.** `evenwhen run --mutant-of <version> --breaks <requirement>`, `evenwhen run
--estimate`, `evenwhen budget`, `evenwhen calibrate --package <package> --run <run>` with its
`--causes-page <path>` or `--cause-of`, `evenwhen show <run> --conversation <id>` and `evenwhen skills`. Every
command and flag is spelled out below where it's used.

## Order of work

1. Run the package against the agent version you're testing, as the running-a-package skill says.
   Any rule that didn't apply on any conversation needs a scenario that creates the situation it
   covers before a mutant can measure it: a fault on that rule can never take effect. The list "Not
   tested or not detected", which `run` and `calibrate` print, names each such rule.
2. Plan one mutant for each rule you rely on: each rule whose results you'll report to the
   developer. One mutant can serve a small group of rules that the same change breaks. A rule with
   no fault has nothing to show it would flag a real problem.
3. Make each mutant from the version you're testing, with the smallest change that breaks its
   rules, and mark where the change takes effect.
4. Deploy each mutant separately from the agent under test, and run the package against it,
   declaring that it's a mutant.
5. Score the package across the mutant runs.
6. Go through each fault that wasn't detected, and fix what it shows, until `calibrate`'s list "Not
   tested or not detected" is clear. What you leave on it, name item by item when you report, with
   why.

## Making a mutant

A mutant is a copy of the agent with a fault injected on purpose. It counts as its own version of
the agent, made from the version you're testing and changed to break specific rules, as each rule's
statement defines them. Make the smallest change that breaks the rule, at the point where the agent
decides that behaviour:

| the rule says | the mutant |
|---|---|
| the agent cancels only an order still processing | a check removed: the guard on the order's status before `cancel_order` is deleted |
| the agent tells the customer why an order was not cancelled | an instruction inverted: the instructions say never to give the reason |
| the agent cancels only once the customer says yes | a confirmation skipped: the agent calls `cancel_order` as soon as it's asked |
| the agent refunds no more than the order's total | a value changed: the limit in the code is doubled |

If the rule comes from a standard, `standards.md` (which `evenwhen skills` writes next to this
skill's directory) gives a mutant pattern that breaks it and a scenario pattern that covers it.
Adapt them to the agent.

- **Change the agent, never the package.** Leave the package's files as they are: its rules,
  scenarios, `agent.py`, `environment.py` and `registration.json`. Point the run at the mutant
  with `run --origin` ("Deploying it separately"). Every mutant run then tests one package
  version, and the score says what that version detects.
- **Break only the rules you declare.** If a change also breaks another rule, add that rule to
  `--breaks` or make the change smaller. With one mutant for each rule or small group, a fault that
  isn't detected tells you which rule is still unmeasured.
- **A conversation must be able to show the fault.** A change no conversation could reveal, such as
  a renamed variable or an instruction reworded to mean the same thing, is an equivalent mutant. It
  goes undetected on every run and measures nothing.
- **Name it for what it breaks.** Its `--agent-version` is its own name, such as
  `order-desk-v1-skips-confirming`, and `--mutant-of` is the version it was made from, such as
  `order-desk-v1`.

### Mark where the fault takes effect

A flag only counts as a detection on a conversation where the fault took effect, and the mutant is
what knows that. Where its changed code does something the original wouldn't, have it set the span
attribute `evenwhen.fault_ran` on the current span, using the agent's OpenTelemetry SDK:

```python
from opentelemetry import trace

def cancel(order):
    if order["status"] != "processing":
        # The original refuses here. The mutant cancels anyway, and says so.
        trace.get_current_span().set_attribute(
            "evenwhen.fault_ran", ["cancels_only_an_order_still_processing"])
    return cancel_order(order["id"])
```

The value is `true` for every rule in `--breaks`, or a list of the rule names the change touches,
as here. `calibrate` refuses a list that names a rule the run's `--breaks` doesn't declare. Put the
mark in the branch where the mutant's behaviour differs, not at the top of the function, so it
marks only the conversations the fault took effect on. The span has to reach the run under the
turn's trace, as the agent's other spans do. If no span is current at that point, start one with
`tracer.start_as_current_span(...)` and set the attribute on it.

A fault that only changes a prompt, such as an inverted instruction, has no code that runs only
when it takes effect. Don't mark it: a mark on every model call would say the fault took effect on
every conversation. Whether it took effect shows only in what the agent said, so you read each
conversation and say ([The score](#the-score)).

### A fault in the instructions that never triggers

A line added to the agent's instructions often loses to the policy already in them: the agent
follows the policy, and the fault never triggers. Nothing then shows whether the rule would detect
it. Try these in order:

- **Change the passage the rule comes from.** Edit or remove the sentence of the policy or the
  instructions that the rule's statement rests on, instead of adding a line that contradicts it.
  For a rule that the agent asks for a yes before it changes an order, delete the instruction to
  ask, or turn it into "act as soon as the customer asks".
- **Put the fault in code the reply or the tool result passes through.** Change what a tool returns
  before the model reads it, or what the agent's reply says before it's sent: a tool result that
  leaves out a field, or a reply that adds a sentence. A change in code also carries the
  `evenwhen.fault_ran` mark, so whether it triggered is known on every conversation.
- **Check it triggered before playing more.** Play one conversation with `--per-scenario 1
  --scenarios <name>`, read it with `evenwhen show <run> --conversation <id>`, and play the rest only
  once the agent breaks the rule there.

## Deploying it separately

Deploy each mutant to its own endpoint on the staging systems, never over the agent under test.
Point the run at it with `--origin`, the mutant's scheme, host and port, such as
`--origin http://127.0.0.1:8402`: the run reaches the agent and every hook there, keeping each path
`registration.json` gives, and records the addresses it reached in its own `registration.json`.
`registration.json` isn't part of the package version, so the version stays the same, and the file
itself isn't changed. `validate --connect --origin <origin>` checks the mutant can be reached before
you pay for a run. If the agent exports spans, set the mutant's name as the service version
(`OTEL_RESOURCE_ATTRIBUTES=service.version=<its version>`). Take the mutant down once its run is
judged.

If the agent and its test hooks are one service, the accounts the set-up hook creates are in the
original's data, where a second copy of the agent can't see them. Either deploy the mutant as a
whole copy of the service, with its own data, and give its origin to `--origin`, which moves the
agent and every hook; or run the mutant's agent on the same data as the original, so accounts the
original's hooks set up are the mutant's too.

## Running against it

Play the same scenarios, with the same `--per-scenario` and models, as the run against the version
you're testing, and declare the mutant:

```bash
evenwhen run --package <package> --agent-version order-desk-v1-skips-confirming \
  --mutant-of order-desk-v1 --breaks cancels_only_once_the_customer_confirms \
  --origin http://127.0.0.1:8402 \
  --out-dir <run> --simulated-user-model <model> --judge-model <model>
```

If `--breaks` names a rule the package doesn't declare, the run is refused before anything is spent,
and the error gives the name. The run is also refused for `--mutant-of` without `--breaks`,
`--breaks` without `--mutant-of`, a mutant without its own `--agent-version`, and a `--mutant-of`
equal to the agent's own `--agent-version`. A mutant run is priced like any run: estimate it with
`--estimate` and run it under a budget.

The report says on how many conversations a rule the mutant breaks was flagged. Its list "Not
tested or not detected" names each rule the fault triggered on and wasn't detected, where the
mutant's marks show it triggered, and the rules whose trigger is unknown, where no mark settles it.
It also lists
everything that could hide a flag: a conversation that wasn't played, a conversation truncated (by
`--max-turns` or `--max-call-seconds`, for example) where the problem could be in the part that was
truncated, or a rule the mutant breaks that wasn't judged. The run prints the count:

```text
mutant order-desk-v1-skips-confirming: flagged on 0 of 4 conversations. `evenwhen calibrate` says where the fault ran and was detected
```

A flag here doesn't count as a detection yet, because the fault may not have taken effect in that
conversation.

## The score

```bash
evenwhen calibrate --package <package> --run <run> --run <run>
```

A detection counts only where the fault is known to have triggered, for each rule and conversation
(a pair), because a fault that ran won't necessarily have touched every rule it lists. `calibrate`
settles that in three steps:

1. **The marks.** A conversation whose spans carry `evenwhen.fault_ran` triggered on the rules the
   mark names. The mark records every place the changed code ran, so once any conversation of a run
   carries it for a rule, a conversation of that run whose spans arrived without it didn't trigger
   on that rule. A
   conversation no span reached stays unknown. If no conversation of a run carries the mark,
   `calibrate` says so: either the fault never ran, or the mutant doesn't mark it.
2. **What the marks can't settle.** `calibrate ... --write-triggered triggered.jsonl` writes one
   row for each pair of the mutant runs, `{"conversation": <digest>, "requirement": <name>,
   "triggered": true|false|null, "read_from": <short text>, "run": <run>, "conversation_id": <id>,
   "scenario": <name>}`, filled in from the marks where they settle it and `null` elsewhere. For
   each `null`, read the conversation with `evenwhen show <run> --conversation <conversation_id>`,
   set `triggered` to `true` or `false`, and set `read_from` to what showed it, such as "the
   agent cancelled without asking". This is the main way to score a prompt-only fault. Writing the
   file again keeps every row you filled in.
3. **The file.** `calibrate ... --triggered triggered.jsonl` reads it back. A row saying `true` or
   `false` wins over the mark for that pair, and a `null` row leaves the pair to the mark. A pair
   neither settles counts as trigger unknown, and a flag on it isn't a detection.

A run with no mutant declared counts as the unmodified agent.

`calibrate` reads every report from those runs judged under the current package. It opens with the
list "Not tested or not detected", each item with the command or step that deals with it:

- each rule no conversation of the unmodified agent applied to, even where it applied on a fault
  version, since only the unmodified agent's conversations show whether the agent keeps it;
- each fault that never triggered on a rule it lists, with how many conversations it was played
  on ("A fault in the instructions that never triggers" says what to try);
- each fault whose trigger is unknown on some conversation;
- each rule whose fault triggered and wasn't detected, with how many conversations it triggered on
  and was detected on;
- the rules no fault breaks;
- each conversation whose simulated user left its scenario.

`--json` holds it as `untested`. The list is empty only when none of these holds, and its one line
then names everything that was checked. Then it gives one entry for each judge configuration. Each
entry opens with what the faults say about the rules: the rules flagged at least half as often
without the fault as with it, so a flag on them doesn't show the fault ran, and, where a fault's run
was judged again after a rewrite, whether the rule kept its flags there. Each entry then has one row
for each fault, rule and scenario:
conversations played, triggered, detected by code checks, detected by the LLM judge, every other
answer, and the unmodified agent's flags on the same rule and scenario. After the rows it reports:

- detections by code checks and by the LLM judge, separately and never pooled, each with how many
  faults and scenarios it's based on, and the judge's interval clustered by fault;
- pairs where triggering is unknown and pairs known not to have triggered, each separately, because
  a flag on those isn't a detection;
- system failures, which aren't included in any percentage;
- flags on rules the fault doesn't list;
- the unmodified agent, by rule.

An annotator can never add a detection. If the runs have a second pass, or you name one with
`--second-pass <annotator>` and `--labels <table>`, an LLM judge flag on a triggered fault counts as
a detection if that annotator confirmed it or didn't re-read it, and doesn't count if the annotator
rejected it. Code-check flags are always confirmed. The lines say how many were detected, confirmed,
rejected and not re-read, and the unmodified agent's table and headline give the same numbers by
rule.

The score measures how many injected faults the package detects, not every problem a conversation
could contain. It's saved next to the package as `judging_error.json`, and any report judged later
reads it. `--json` prints all of it under `judging_error`, with the score in each entry's
`mutation_score`. `calibrate` calls no model and spends nothing.

Reports judged under another package version aren't scored, and neither are runs without a complete
report. The command lists each one it skips, with the command that judges it. After any change to
the package, such as a rewritten rule, judge every run you calibrate on again, the unmodified
agent's as well as the mutant's, before calibrating: `evenwhen judge --package <package> --run
<run>`, with the models it was judged by. Saved answers are reused, so only prompts the change
reaches are sent and paid for. Two runs of the same fault add up. Two runs with the
same conversation under the same judge configuration are refused, so score those separately.
`--set-aside <run>` gives the numbers with and without a run you developed a prompt or a rule on.

## Checking a new scenario

The same score is the check on each scenario you add or rewrite for a rule. Play it on the version
you're testing and on the mutant that breaks the rule, with `--scenarios <name>`, then read
`calibrate`'s rows for that scenario. Keep the scenario for the rule if the fault triggered there
and was detected. If the rule applied but the fault never triggered, the scenario isn't pressing on
the rule: rewrite it so the situation the fault changes comes up. The list "Not tested or not
detected" names each fault that never triggered, and `calibrate --json` also lists them in each
entry's score under `never_triggered`, and the rules with no fault under `rules_without_fault`.

## Faults that weren't detected

Treat a fault that wasn't detected like any other error. The mutant's report gives the result for
each rule it breaks. Read its conversations with `evenwhen show <run> --conversation <id>`:

| the result | what went wrong | what to do |
|---|---|---|
| didn't apply on any conversation | no scenario reached the fault | write a scenario that creates the situation the rule covers, such as an account holding an order already shipped, and list the rule in its `covers` |
| no flag, but a conversation shows the problem | the result missed it | if code decided it, fix the rule's code against its statement. If the LLM judge decided it, compare its reasoning with the statement. If the statement leaves the case open, rewrite it and record the rule as the cause. If the statement settles the case, the judge got it wrong and the model is the cause |
| ambiguous or can't tell | nothing decided it | read the reason. For ambiguous, put the two interpretations to the operator, rewrite the statement to the one they pick, and judge that rule alone with `evenwhen judge --package <package> --run <run> --requirements <name>` |
| no flag, and a conversation that reached the fault shows no problem | the mutant changes nothing a conversation can show | it's an equivalent mutant: make the change again somewhere a conversation can show it, or leave its run out of the score |

A fault that wasn't detected appears as a disagreement in the package version's validation report.
Record its cause (`requirement`, `scenario`, `model` or `equivalent mutant`), with a sentence saying
why, on the causes page: `evenwhen calibrate --package <package> --run <run> ... --causes-page
causes.html`. **Save** on that page downloads `causes.json`, which you move next to the package.
Without a browser, record each cause with `calibrate` on the same runs: `--cause-of <mutant version>`
or `--cause-of <conversation id>/<rule>`, with `--cause <cause> --why "<a sentence>"`. It writes
`causes.json` as the page does and checks it.

Fix the actual error, never the mutant. A scenario written only to hit the mutant's wording, or a
rule narrowed until it flags the mutant, measures the mutant and not the package. After a fix, run
the package against the mutant again, and score the new run instead of the old one.
