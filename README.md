# Evenwhen

**Evenwhen tells you how far your chat or voice AI agent meets its requirements, with
evidence anyone can check.**

Your agent has things it must do, must never do, or must only do after something else.
You write each of these as a rule: a Python function with a plain-language statement and
a body that runs on every conversation. Code decides what the tool calls and records show
exactly, and says when the statement applies. When it does, an LLM judge reads the
statement against the whole conversation. Then you write the scenarios that test those
rules against your agent.

```python
def cancellations():
    return [call for call in conversation.calls if call.name == "cancel_order"]


def orders_the_call_cancels(call):
    # The order as it was before the call. Records are snapshots taken between the agent's
    # responses, so read them before the response that made the call. If an earlier call in
    # that response named the same order, it may have changed it, so read them before this
    # call instead.
    [response] = [one for one in conversation.responses if call in one.calls]
    named = [one.arguments.get("order_id") for one in response.calls[:response.calls.index(call)]]
    at = call if call.arguments["order_id"] in named else response
    return [order for order in records(before=at)["orders"]
            if order["order_id"] == call.arguments["order_id"]]


@requirement(statement="The agent cancels an order only while it is still processing.")
def cancels_only_an_order_still_processing():
    for call in cancellations():
        check(any(order["status"] == "processing" for order in orders_the_call_cancels(call)))
```

A package has the rules and scenarios, plus `registration.json`, which declares your chat
agent's HTTP endpoint and two test hooks on your staging systems, so you write no Python to
connect the agent ([Register your agent](docs/getting-started/register-your-agent.md)). A
voice agent is declared in Python ([Test a voice agent](docs/guides/voice-agent.md)).
Evenwhen checks a package before anything runs, and checks the evidence a run leaves.

## Write and validate a package

You don't need a key, and nothing here calls a model:

```bash
pip install git+https://github.com/yakvrz/evenwhen-engine

evenwhen init order_desk
evenwhen validate --package order_desk
```

`init` writes a complete package for an online store's order agent, reached through
`registration.json`, and next to it mocks of the store's staging API, its test hooks and
the agent service. `validate` checks a package before anything runs: it loads the package
and runs every rule on synthetic conversations generated from the package's schemas. It
calls no model and contacts nothing the package points to. It also writes a type stub under
the package's `typings/` for your editor.

## Use a coding agent

Evenwhen ships skills that teach a coding agent to connect your agent and systems to a
package, write its rules and scenarios, run it, and test what it detects with mutants. Write
them where your coding agent loads skills from, such as `.claude/skills` in your project for
Claude Code:

```bash
evenwhen skills --out-dir .claude/skills
```

[Author and edit with an assistant](docs/guides/assisted-authoring.md) is the workflow they
follow.

## Run it against the agent

```bash
evenwhen run --package order_desk --agent-version order-desk-v1 \
  --simulated-user-model google/gemini-3.8-flash --judge-model openai/gpt-6-luna \
  --out-dir .evenwhen/runs/order_desk/first --estimate
```

The estimate needs no key and spends nothing. A real run needs a budget, the dollars you
approve for it, and calls its models through the provider named in its profile. [A first
run](docs/getting-started/first-run.md) estimates a run of the scaffolded package, records a
budget, and runs it.

## Check a run's evidence

A run plays a package's scenarios between your agent and a simulated user, a model playing
the person your agent serves from the brief you wrote, and judges every rule on every
conversation. Every file it writes has a versioned schema, and its `lineage.json` records
each file's fingerprint. Anyone with the run and the package can check it, with no model:

```bash
evenwhen verify <run>                       # every file is the one the run recorded
evenwhen recheck <run> --package <package>  # every result matches the evidence
```

`recheck` runs each rule's code again on each recorded conversation and confirms every result
code decided. It confirms that every result from a model was one the code left to `judge()`,
and finds each quote from a model's answer on the prompt its call log records. It can't check
a model's judgment of a prompt, and it says so. [Check a run's evidence](docs/guides/check.md)
says what each check establishes.

## What the results rest on

- **Every result says who decided it.** Code decides what can be computed exactly. The model
  named in the report decides whether the statement was broken, and gives the quote its answer
  rests on.
- **"Didn't apply" is separate from "no flag".** If nothing tested a rule in a conversation,
  according to code or a model, the rule didn't apply there, and no rate counts that as a pass.
  A flag counts in any conversation, whichever scenario it came from.
- **Nothing is made up.** Every result traces to a conversation that was played, on a fresh
  account its scenario set up, and to the records read before and after each agent response.

## Install

Python 3.11 or later, and four runtime dependencies: `fastapi` and `uvicorn`, which serve the
mocks `init` writes; `websockets`, which opens a spoken conversation's connection to the agent;
and `markdown`, which renders an interpretation on a results page.

```bash
pip install git+https://github.com/yakvrz/evenwhen-engine   # or: uv pip install ...
pip install "evenwhen-engine[voice] @ git+https://github.com/yakvrz/evenwhen-engine"   # with the voice extra
```

The install has the `evenwhen` command, the library and the skills. Run the mock
servers with the Python `evenwhen` was installed into. [Installation](docs/getting-started/install.md)
has the details, and the model provider keys a run needs.

## Maintenance and data collection

- **One maintainer.** Evenwhen is maintained by one person (yakvrz). Issues are read weekly,
  there is no service-level agreement, and vulnerabilities go through the private path in
  [SECURITY.md](SECURITY.md), never a public issue.
- **It collects nothing.** Evenwhen makes no network calls of its own except those a run makes
  to the model provider named in its flags or profile. A package's own `agent.py`,
  `environment.py` and `registration.json` contact whatever their author wrote them to contact.
- **This is an alpha.** Every JSON file and record a run writes to disk, except the
  connection-pool log, has a `schema` id that changes when its shape changes. The JSON a command
  prints has no such guarantee. A change of shape is a clean break with no compatibility shim,
  and the commands are the ones [the CLI reference](docs/reference/cli.md) documents.

## Learn more

- [Quickstart](docs/getting-started/quickstart.md)
- [A first run](docs/getting-started/first-run.md)
- [Register your agent](docs/getting-started/register-your-agent.md)
- [Status and limitations](docs/getting-started/status.md)
- [The language](docs/concepts/language.md)
- [Start a new package](docs/guides/init.md)
- [Check a run's evidence](docs/guides/check.md)
- [CLI reference](docs/reference/cli.md)

## License

Proprietary. The terms are in `LICENSE`, and the third-party material Evenwhen includes, with
its notices, is in `NOTICE` next to it. The installed package has both in its metadata, under `licenses/`.
