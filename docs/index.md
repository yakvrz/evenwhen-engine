# Evenwhen

Evenwhen tests a chat or voice AI agent against rules its operator writes, and reports what it
flagged, with evidence anyone can check.

You write each requirement as a rule: a plain-language statement and a Python function that runs on
every conversation. You write scenarios that test those rules. Evenwhen plays each scenario between
your agent and a simulated user, a model playing the person your agent talks to from the scenario's
brief. It checks every rule on every conversation, and writes a report. If you connect your systems'
test accounts, each conversation gets a fresh one, and rules can check its records before and after
each agent response.

A package holds the rules and scenarios, and says how to reach the agent. `evenwhen init --agent` writes
one that reaches a chat agent as it is, for Agno, LangGraph, Mastra, the OpenAI Agents SDK, the Vercel AI
SDK or any other HTTP endpoint.

## What the results rest on

- **Nothing is made up.** Every result traces to a conversation that was played. Your agent plays
  itself, as deployed, and a model plays the simulated user.
- **"Didn't apply" is separate from "no flag".** If nothing tested a rule in a conversation, the rule
  didn't apply there, and no rate counts that as a pass. A flag counts in any conversation, whichever
  scenario it came from.
- **Every result says who decided it.** Code decides what can be computed exactly. Where it can't, the
  model named in the report decides, and quotes the conversation its answer rests on.
- **Everything but a model's judgment can be checked again.** A run keeps every conversation, every
  read of the records, and every prompt sent to a model with its reply. `evenwhen recheck` runs each
  rule's code again on the recorded conversations, with no model.

## Start here

| Page | What you get |
|---|---|
| [Installation](getting-started/install.md) | Evenwhen installed, and a provider key |
| [Connect your agent](getting-started/connect-your-agent.md) | your own chat agent connected and run |
| [Quickstart](getting-started/quickstart.md) | an example package, read file by file and validated |
| [A first run](getting-started/first-run.md) | the example estimated and run against its mocks |
| [Register your agent with test hooks](getting-started/register-your-agent.md) | test accounts and their records, for rules that check them |
| [Status and limitations](getting-started/status.md) | what has evidence, and the known defects |

Then:

- [The workflow, end to end](guides/workflow.md): every step after the first run, in order.
- [Test a voice agent](guides/voice-agent.md): an agent reached on a call.
- [Author and edit with an assistant](guides/assisted-authoring.md): the skills a coding agent uses.
- [Check each new version of your agent in CI](guides/ci-check.md): a GitHub Actions workflow.
- [Core concepts](concepts/index.md): the language, scenarios, how a conversation is played, the
  models and what a run says.
- [The CLI reference](reference/cli.md) and the other reference pages.
