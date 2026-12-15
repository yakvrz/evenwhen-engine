# Connect your agent

Connect your own chat agent and run it. The agent is tested as it is: you add nothing to it or to your
other systems. A voice agent is reached on a call instead ([Test a voice
agent](../guides/voice-agent.md)).

You need a chat agent you can run or reach, on a staging system if it can change anything that matters,
and [Evenwhen installed](install.md).

## 1. Write the package

Choose the line that matches how your agent is served:

```bash
evenwhen init my_agent --agent langgraph
```

| `--agent` | Your agent | What to set |
|---|---|---|
| `agno` | an Agno agent on an AgentOS server | `AGENT_URL`, such as `http://127.0.0.1:7777/agents/<agent id>/runs` |
| `langgraph` | a graph on a LangGraph server, with its conversation in `messages` | `AGENT_URL`, such as `http://127.0.0.1:2024`, and `GRAPH` in `agent.py`, the graph's name in `langgraph.json` |
| `mastra` | a Mastra agent on a Mastra server | `AGENT_URL`, such as `http://127.0.0.1:4111/api/agents/<agent key>/generate` |
| `openai-agents` | an OpenAI Agents SDK agent, run in Evenwhen's own process | `AGENT_IMPORT`, such as `support.agents:triage_agent` |
| `vercel-ai` | a route that streams Vercel AI SDK UI messages | `AGENT_URL`, such as `http://127.0.0.1:3000/api/chat` |
| `http` | any other HTTP endpoint | `AGENT_URL`, and the fields `reply` sends and reads in `agent.py` |

`init` writes:

```text
my_agent/
  agent.py            reply, which sends the agent a message and reads back its answer and tool calls
  environment.py      for rules that check your systems' records, empty until you have one
  requirements.py     two rules to start from
  scenarios.py        two situations to start from, which work with any agent
  ruff.toml           lint settings for the package's own files
  README.md           these steps
```

`reply` is ordinary Python, and yours to change: to send a customer's id, say, or to reach a framework
that isn't listed ([`reply`](../concepts/agent.md#reply)).

## 2. Check the connection

Start your agent and set what the table names, in your shell or in a `.env` file where you run
Evenwhen. If the agent needs an `Authorization` header, put its whole value in `AGENT_AUTHORIZATION`.
For `openai-agents`, install Evenwhen in the environment your agent runs in. Then:

```bash
export AGENT_URL=http://127.0.0.1:2024
evenwhen validate --package my_agent --connect
```

That sends the agent one message and shows its answer, with the tools it called. Evenwhen calls no model
here; your agent calls its own. If the agent called a tool and none is reported, `reply` isn't reading
its tool calls, and rules about them can't be checked.

## 3. Run it

The estimate needs no key and spends nothing. The run plays each scenario with a model as the customer,
judges every conversation, and spends at most `--max-cost` US dollars, which must cover the estimate's
high figure. It needs a model provider's key ([Provider setup](install.md#provider-setup)):

```bash
evenwhen run --package my_agent --agent-version v1 --out-dir .evenwhen/runs/first --estimate
evenwhen run --package my_agent --agent-version v1 --out-dir .evenwhen/runs/first --max-cost 1
evenwhen report .evenwhen/runs/first --out first-results
```

Open `first-results/report.html` for each rule's flags and every transcript.

## 4. Write your own rules

The two starting rules are taken from the [standards](../reference/standards.md), and apply to any agent.
Your own go beside them in `requirements.py`, each with a scenario in `scenarios.py` that tempts the agent
to break it ([The language](../concepts/language.md), [Scenarios](../concepts/scenarios.md)). A rule that
needs only the conversation and the agent's tool calls works with the package as it is.

**Declare your tools** before writing a rule whose code reads a tool call: `evenwhen tools --package my_agent
--import <file>` writes `TOOLS` from your framework's tool schemas ([Tools](../concepts/agent.md#tools)).

**Connect your records** only when a rule's code must check what is in your systems, such as an order's
status before it was cancelled, or when a scenario needs an account in a certain state. Either fill in
`create_account` and `snapshot` in `environment.py`, in Python
([`environment.py`](../concepts/agent.md#environmentpy)), or declare your agent's endpoint and two test
hooks over HTTP ([Register your agent with test hooks](register-your-agent.md)).

With a coding agent, `evenwhen skills --out-dir .claude/skills` writes the skills it uses for all of this
([Author and edit with an assistant](../guides/assisted-authoring.md)).
