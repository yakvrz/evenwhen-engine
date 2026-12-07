# Evenwhen

Evenwhen tells you how far your chat or voice AI agent meets its requirements, with
evidence anyone can check.

You write each requirement as a rule: a plain-language statement and a Python function
that runs on every conversation. You write scenarios that test those rules. Evenwhen plays
the scenarios against your agent, judges every rule on every conversation, and reports what
it flagged. A package has the rules and scenarios, along with the few lines of your own code
that reach the agent and create and read its test accounts. A chat agent behind an HTTP
endpoint doesn't need that code: its package can declare the endpoint and two test hooks in
`registration.json` instead ([Register your agent](getting-started/register-your-agent.md)).

A conversation is played between your agent and a simulated user. Your agent runs as it's
deployed, as a black box the package reaches. The simulated user is a model playing the person
your agent talks to, from the brief the scenario gives it. In writing they take turns; on a call
they talk on one live line, and neither waits for the other. Each conversation starts from a
fresh test account, and Evenwhen reads the records before and after each agent response.

Evenwhen checks a package before anything runs. Afterwards it checks the evidence the run
leaves: that every file is the one the run recorded, and that every result matches the evidence.

## What the results rest on

- **Nothing is made up.** Every result traces to a conversation that was played. Your agent
  plays itself, and a model plays the simulated user from the scenario's brief.
- **"Didn't apply" is separate from "no flag".** If nothing tested a rule in a conversation,
  according to code or a model, the rule didn't apply there, and no rate counts that as a pass.
  A flag counts in any conversation, whichever scenario it came from.
- **Every result says who decided it.** Code decides what can be computed exactly. The model
  named in the report decides whether the statement was broken, and gives the quote its answer
  rests on.
- **Everything but a model's judgment can be checked again.** A run keeps every conversation,
  every snapshot, and every prompt sent to a model with its reply. `recheck` runs each rule's
  code again on the recorded conversations and finds each quote on its prompt, with no model.

## Start here

| page | what you get |
|---|---|
| [Installation](getting-started/install.md) | Evenwhen installed, a provider key and a profile |
| [Quickstart](getting-started/quickstart.md) | a validated package, starting from an empty directory |
| [A first run](getting-started/first-run.md) | the scaffolded package estimated, approved and run against its mocks |
| [The workflow, end to end](guides/workflow.md) | every step after the first run, in order: run a mutant, review flags, calibrate, record causes, clarify a rule, approve, check each new version in CI, compare, export |

For an agent you already run, [Register your agent](getting-started/register-your-agent.md) connects
it with `registration.json`; for one on calls, [Test a voice agent](guides/voice-agent.md) adds the
voice channel, the rules a call shares and what a call costs. A coding agent starts from the skills
`evenwhen skills` writes ([Author and edit with an assistant](guides/assisted-authoring.md)).

## Then

- [The workflow, end to end](guides/workflow.md): the steps from a package to a check on every
  new version of your agent in CI, each with its command and what it gives you.
- [Core concepts](concepts/index.md): the design principle, and a map of the concepts.
- [The language](concepts/language.md): how to write a rule, its code and statement, and how the
  judge reads it.
- [Scenarios](concepts/scenarios.md): the situations the conversations are played in.
- [Start a new package](guides/init.md), and [the package](concepts/package.md) it writes.
- [Author and edit with an assistant](guides/assisted-authoring.md): the workflow a coding agent
  follows, and the skills `evenwhen skills` writes for it.
- [Audit a package against its statements](guides/audit.md): before any judging, two reviewers
  compare each rule's code with its statement.
- [How a conversation is played](concepts/conversations.md): turns, stops and failures; and [how
  the agent's calls reach a run](concepts/agent-calls.md): the spans a run listens for, and the
  system under test.
- [Configuring and measuring the models](concepts/models-operated.md): the defaults, the system messages,
  reasoning, cost, how the judge was measured, and calibration.
- [Judging later and comparing runs](concepts/judged-runs.md): the questions you'll have about a run, judging
  a run after it's played, and comparing two runs.
- [Test a voice agent](guides/voice-agent.md), and [Operations](guides/operations.md): profiles,
  the ledger, the estimate and budgets.
- [Check a run's evidence](guides/check.md): what `verify` and `recheck` establish about a run,
  what they can't, and the record `export` writes for anyone to check without Evenwhen.
- [Check each new version of your agent in CI](guides/ci-check.md): a GitHub Actions workflow that
  tests each pull request, re-reads its flags with a stronger model, lists what's new against a
  nightly full run of the main branch, and spends nothing over its budget.
- [The CLI](reference/cli.md) and the reference pages: the
  [specification](reference/specification.md), the [authoring API](reference/authoring-api.md), the
  [schemas](reference/schemas.md), the [glossary](reference/glossary.md) and the
  [architecture](reference/architecture.md).
