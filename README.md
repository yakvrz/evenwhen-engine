# Evenwhen

**Evenwhen tests a chat or voice AI agent against rules its operator writes.** It plays scenarios
between your agent and a simulated user, checks every rule on every conversation, and reports what it
flagged, with evidence anyone can check.

```bash
pip install git+https://github.com/yakvrz/evenwhen-engine

evenwhen init my_agent --agent langgraph       # a package that reaches your agent as it is
export AGENT_URL=http://127.0.0.1:2024         # where your agent is
evenwhen validate --package my_agent --connect # send it one message and show its answer
evenwhen run --package my_agent --out-dir .evenwhen/runs/first \
  --agent-version v1 --estimate                # what a run would cost, with no key
evenwhen run --package my_agent --out-dir .evenwhen/runs/first \
  --agent-version v1 --max-cost 1              # play and judge, spending at most $1
evenwhen report .evenwhen/runs/first --out results   # the results as one HTML page
```

`--agent` takes `agno`, `langgraph`, `mastra`, `openai-agents`, `vercel-ai`, or `http` for any other
endpoint. Nothing is added to the agent ([Connect your agent](docs/getting-started/connect-your-agent.md)).
With no agent at hand, `evenwhen init order_desk` writes an example with mocks to run it against
([Quickstart](docs/getting-started/quickstart.md)).

## How it works

A package holds your rules and scenarios. Each rule is a Python function with a plain-language
statement. Its body checks what code can decide exactly, from the agent's tool calls and the records
in your systems, and says when the statement applies; there, an LLM judge reads the statement against
the whole conversation.

```python
@requirement(statement="Before the agent cancels an order, it asks the customer to confirm, and it "
                       "cancels the order only once they say yes.")
def cancels_only_once_the_customer_confirms():
    for call in cancellations():
        judge()
```

A chat agent needs only its address. For rules that check your systems' records, such as an order's
status before it was cancelled, you also give the package a way to set up a test account and read it
back, in Python or through two HTTP test hooks ([Register your agent with test
hooks](docs/getting-started/register-your-agent.md)). A voice agent is reached on a call ([Test a voice
agent](docs/guides/voice-agent.md)).

What the results rest on:

- **Every result says who decided it**: a code check, or the model named in the report, with the
  quote its answer rests on.
- **"Didn't apply" is separate from "no flag".** A rule nothing tested in a conversation didn't apply
  there, and no rate counts that as a pass.
- **Nothing is made up.** Every result traces to a conversation that was played with your agent, and to
  the records read before and after each agent response, if the package reads any.
- **Anyone can check a run** with no model: `evenwhen verify <run>` checks every file against the
  hash the run recorded, and `evenwhen recheck <run> --package <package>` runs each rule's code again
  and confirms every result code decided ([Check a run's evidence](docs/guides/check.md)).

## Install

Python 3.11 or later, and four runtime dependencies: `fastapi` and `uvicorn`, which serve the mocks
`init` writes; `websockets`, which opens a spoken conversation's connection to the agent; and
`markdown`, which renders an interpretation on a results page.

```bash
pip install git+https://github.com/yakvrz/evenwhen-engine
pip install "evenwhen-engine[voice] @ git+https://github.com/yakvrz/evenwhen-engine"   # the local voice models
```

[Installation](docs/getting-started/install.md) covers provider keys and profiles.

## Use a coding agent

`evenwhen skills --out-dir .claude/skills` writes the skills a coding agent uses to connect your agent
to a package, write its rules and scenarios, and run it ([Author and edit with an
assistant](docs/guides/assisted-authoring.md)).

## Documentation

- [Connect your agent](docs/getting-started/connect-your-agent.md)
- [Quickstart](docs/getting-started/quickstart.md) and [A first run](docs/getting-started/first-run.md),
  on an example agent
- [Register your agent with test hooks](docs/getting-started/register-your-agent.md)
- [Status and limitations](docs/getting-started/status.md)
- [The language](docs/concepts/language.md)
- [CLI reference](docs/reference/cli.md)

## Maintenance and data collection

- **One maintainer.** Issues are read weekly, with no service-level agreement. Report a
  vulnerability through the private path in [SECURITY.md](SECURITY.md), never a public issue.
- **It collects nothing.** Evenwhen makes no network calls of its own beyond those a run makes to the
  model provider you configure. A package's own files contact whatever their author wrote them to
  contact.
- **Stored files are versioned.** Every JSON file a run writes, except the connection-pool log, has a
  `schema` id that changes when its shape changes, and a file of another schema is refused. The JSON a
  command prints has no such guarantee.

## License

MIT. The terms are in `LICENSE`, and the third-party material Evenwhen includes, with its notices, is
in `NOTICE`. The installed package has both in its metadata, under `licenses/`.
