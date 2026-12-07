# Assisted authoring

A capable coding assistant can improve a package by writing better rules, scenarios and the setup
operations they're played from, while leaving a package a person can read.

## Workflow

1. Read what the operator (the company that runs the agent) expects of the agent, and how the agent
   and its systems are reached.
2. Write `registration.json`, with the agent's chat endpoint and the two test hooks; `agent.py`,
   with `TOOLS` and the agent's and the simulated user's names; and `environment.py`, with `RECORDS`
   ([Register your agent](../getting-started/register-your-agent.md)).
3. Write the rules: for each thing the agent must do, a statement in plain words and a body that
   mirrors it. Write concrete rules first, then one or two catch-all rules as a safety net
   ([Concrete rules first](../concepts/package.md#concrete-rules-first)).
4. Write the scenarios: for each situation the rules should meet, the rules it covers (those it's
   written to trigger and tempt the agent to break), the `parameters` the set-up hook builds it
   from, and a brief addressed to the simulated user in the second person.
5. Run `evenwhen validate` until it passes with no warnings. The operator reads the statements, and
   this is the point to settle with them whether the statements say what they mean. Each fact a rule
   uses has one place, and nothing is copied from one place to another
   ([Rules](../reference/specification.md#2-requirements)).
6. Before any judging, audit each rule's code against its statement ([Audit a package against its
   statements](audit.md)).
7. Once a run has played the scenarios, read each rule's result, and add scenarios for any rule that
   didn't apply on any conversation.

## Skills

Four skills teach a coding agent this work: connecting the operator's agent and systems to a package
(`operator-contract`), writing its rules and scenarios (`package-authoring`), running it against the
agent, judging it and clarifying with the operator anything that can be taken two ways
(`running-a-package`), and measuring what it detects with mutants of the agent (`mutation-testing`).
They ship with Evenwhen. Write them where your coding agent reads skills from, such as
`.claude/skills` in your project for Claude Code:

```bash
evenwhen skills --out-dir .claude/skills
```

Without `--out-dir`, they go to `.evenwhen/skills`, and the command prints where it wrote. Each is written
to `<name>/SKILL.md` under that directory: a Markdown file with its `name` and
`description` in the front matter. That's the layout a coding agent that supports skills loads from
its skills directory, in the project or in your home directory, as its own documentation describes.
Next to them, the command writes `standards.md`, the [standards
reference](../reference/standards.md) generated from the same code, with a scenario pattern that
covers each rule and a mutant pattern that breaks it, which `mutation-testing` points to. A file
already there with the same text is left alone. A file with different text makes the command fail
and nothing is written, so a file you've edited is never overwritten.

## Rules

A rule's `statement=` is its statement: the whole duty in plain words, referring to the agent by
`AGENT_NAME`. It contains everything the agent is held to, and a word that can be taken two ways is
clarified by rewriting it ([Clarifying a rule](../concepts/language.md#clarifying-a-rule)). A rule
is given only what its statement names. Its body mirrors the statement: `for` means "each", `if`
means "when", `check(truth)` is each thing code computed that must hold, and `judge()` marks where
the statement decides ([The language](../concepts/language.md)).

**Code decides every exact fact.** What the statement is about (the calls that cancel an order, the
order a call names) is a comprehension over `conversation` or `records(...)`. What it combines is
Python's `and`, `or`, `any` and `all`. A call's name, its arguments and result, a record's field, a
comparison, a count and the order of events are all for code, and a check records each one that must
hold.

**Code says when the statement applies, and the statement says what's required.** If the rule
applies and code hasn't settled it, the body calls `judge()`, and the LLM judge reads the statement
against the whole conversation, with the documents it names. "Cancel it only once they say yes"
applies at each call to `cancel_order`, and whether the agent asked and the customer said yes is
left to the statement:

```python
@requirement(statement="Before the agent cancels an order, it asks the customer to confirm, and it "
                       "cancels the order only once they say yes.")
def cancels_only_once_the_customer_confirms():
    for call in cancellations():
        judge()
```

The code calls `judge()` on every conversation the statement applies to, because covering less than
the statement loses flags silently. A check should fail only if the statement is actually broken,
because nothing a model answers can clear it. If a rule's body never calls `judge()`, it holds the
agent to its checks alone, so its checks have to cover its whole statement.

**To say that nothing else changed, use what changed.** `changes(call)` lists what a call changed in
the records, and a check over it says everything else stayed as it was.

**Whether a task succeeded is stated by rules,** as positive duties: the agent tells the customer
whether the order was cancelled, and why if it wasn't.

Don't put facts into a brief to make a check pass. A brief says how the simulated user behaves, and
what it must know is given to it in `brief`'s things, from what the scenario's body set up.

## Briefs

Ask the coding assistant to vary:

- goal and motivation;
- initial beliefs, including plausible misconceptions;
- language and communication style;
- ambiguity and partial disclosure;
- reactions to offers, refusals, delays, and clarification;
- persistence and escalation;
- stopping behaviour.

Each variation should change behaviour in a meaningful way. Avoid persona traits that can't affect
the conversation.

A brief must not reveal rule names, statements or expected checks to the model that plays the
simulated user. It may describe the real-world behaviour needed to make the scenario coherent.

## Setups

The account and its setup are the operator's code, behind the `set_up` hook. It creates a new test
identity for each attempt at a conversation from the scenario's `parameters`, and returns the
account: identifiers and nothing secret, because the account is stored with every conversation.
Anything it draws at random comes from `seed`, the same for a given conversation in every run, so
the paired conversations of two runs start the same way. It writes through the system's own write
path, as the operator's integration tests do. `read_records` returns the records as they are in the
system, in the shape `RECORDS` gives them.

A scenario sets up one situation. A behaviour worth testing in two situations is two scenarios.
Variety within one comes from what the hook draws from the seed, and from `--per-scenario N`, which
plays N conversations of each scenario, each on a new account.
