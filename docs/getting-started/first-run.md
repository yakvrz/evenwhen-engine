# A first run

Run the package `evenwhen init` wrote against its mocks, and judge it. ([Quickstart](quickstart.md)
reads the package and validates it.) The estimate needs no key and no mocks. The run needs the mocks
and the model provider's key.

## Estimate

A run plays one conversation per scenario, or `--per-scenario N` of each, each on a fresh customer.
The estimate needs no key and spends nothing. The two model flags below are the defaults, so you can
leave them out, as the package's README does:

```bash
evenwhen run --package order_desk --agent-version order-desk-v1 \
  --simulated-user-model google/gemini-3.8-flash --judge-model openai/gpt-6-luna \
  --out-dir .evenwhen/runs/order_desk/first --estimate
```

```text
model cost: likely $0.0216, and a budget must cover $0.0582: Evenwhen's model calls on your provider keys, which --budget limits. The agent's own model calls aren't included
model cost upper bound: $6.8909. This isn't a forecast, and a budget doesn't have to cover it: it assumes every possible model call, at its model's most expensive route, with its reply at the token limit
            2  conversations
            2  playing.attempts_per_conversation
            4  playing.attempted_conversations_upper_bound
          7.3  playing.simulated_user.calls
  $    0.0090  playing.simulated_user.usd
          7.2  playing.agent_informational.turns   (the agent's side: your key pays)
  $    0.8851  playing.usd_at_the_token_cap
  $    0.0235  playing.usd_reserved
            7  judging.calls
  $    0.0026  judging.usd
  $    0.0049  judging.usd_reserved
    1,126,400  judging.output_tokens_upper_bound
  $    1.7219  judging.usd_at_the_token_cap
            4  judging.dry_run_upper_bound
  $    0.0216  cost_usd.usd_projected
  $    0.0582  cost_usd.usd_reserved
  $    6.8909  cost_usd.usd_at_the_token_cap
  In the JSON, the likely cost is estimate.cost_usd.usd_projected, what a budget must cover is estimate.cost_usd.usd_reserved and the upper bound is estimate.cost_usd.usd_at_the_token_cap.
  Each stage's basis and spread_basis, which explain each figure, are in the full estimate: the JSON on stdout.
second pass: likely $0.0099 by openai/gpt-6.1-terra, $0.0222 if every prompt gets a flag. The figures above include the likely cost. Its flags aren't known yet, so it's priced again under the same budget once they are, and skipped with a warning if it doesn't fit. It assumes 10% of the judge's prompts give a flag, an assumption: this package has no judged run recorded under openai/gpt-6-luna reasoning at high.
```

The estimate is what the run costs in model calls, which `--budget` limits. Its first line is the
likely cost and the amount a budget must cover. The second is the upper
bound: every model call the run could make, at its model's most expensive route, with its reply at
the token limit. No run comes near it, and a budget doesn't need to cover it.

Each stage is one of the models the run calls ([The models a run
calls](../concepts/models-operated.md#the-models-a-run-calls)): `playing` is the simulated user and
`judging` is the judge. The totals include the second pass, which the last line prices, since which
prompts will give a flag isn't known yet. A brief check, on by default for a call and off by default in
writing, adds `brief_checking`, one prompt per conversation. `playing.agent_informational.turns` counts
the agent's turns and prices none of them: the agent's side is yours, billed to your own key and never in
the estimate. The scaffold's agent is scripted and calls no model.

The prompt count comes from running each rule's code, with no model, on synthetic conversations as long
as `--max-turns` allows, so it's the most a conversation can need. Each model's call count also includes
the smoke test's two prompts, each sent once before the pass sends any other, and the reserved amount
covers the most the smoke test can use ([The smoke test](../concepts/models.md#the-smoke-test)). The
reserved amount is the projection, raised by how far billed amounts have exceeded projections on recorded
passes ([The reserve](../guides/operations.md#the-reserve)). Once your runs have judged conversations, the
estimate uses the judge's recorded calls instead ([The estimate](../guides/operations.md#the-estimate)).

## Start the mocks

Run everything from the directory containing `order_desk/` and `order_desk-mocks/`, with the Python
`evenwhen` was installed into. Create the store's empty database once, and copy it fresh before each run,
so every run starts from the same records:

```bash
python order_desk-mocks/staging.py --create store.db
cp store.db staging.db
```

You don't need to restart `staging.py` between runs. It opens `staging.db` afresh for each request and
keeps nothing open in between, so you can copy `store.db` over it while it's running, as long as no run is
playing.

Choose a token for the staging API and a token for the hooks, and start each mock in its own terminal:

```bash
export STAGING_TOKEN=<a token you choose>
python order_desk-mocks/staging.py --database staging.db --port 8342
```

```bash
export STAGING_TOKEN=<the same token>
python order_desk-mocks/agent_service.py --port 8341 --staging-url http://127.0.0.1:8342
```

```bash
export STAGING_TOKEN=<the same token> HOOKS_TOKEN=<a token for the hooks>
python order_desk-mocks/hooks.py --port 8343 --staging-url http://127.0.0.1:8342
```

- `staging.py` serves customers and their orders from the database file, and rejects any request without
  its token.
- `agent_service.py` is one chat endpoint. It gets its customer from `X-Customer-Id`, never from the chat,
  calls the staging API for `look_up_order` and `cancel_order`, and sends a run each tool call as an
  OpenTelemetry span. A scripted policy replaces the model: it cancels an order still processing once the
  customer confirms, and refuses one that has shipped.
- `hooks.py` is the three test hooks: `set_up` creates a customer and an order through the staging API,
  `read_records` returns what they own, and `tear_down` deletes them once the conversation is over.

## Check the connection

In a fourth terminal, set the credential `registration.json` names, and check that the package can reach
all three:

```bash
export HOOKS_TOKEN=<the same token for the hooks>
evenwhen validate --package order_desk --setups --connect
```

`--setups` calls the set-up hook for every scenario and reads each account's records once, without the
agent, and reports it as one more row, `setups`. `--connect` contacts each system once, the way a run would,
and reports it as another, `connect`:

```text
- connect: passed
    account: passed — the set_up hook created an account, and asks_to_cancel_a_shipped_order set it up
    agent: passed — the agent answered 'Hello.' with 'I can help with that. What is the order number?'
    snapshot: passed — the read_records hook read the records: customer, now and orders (1 item)
    teardown: passed — the attempt's snapshots were removed, as a run does for an attempt it doesn't keep; the tear_down hook removed each account it made, as it does after each conversation of a run
    Evenwhen called no model. If your agent calls one, that's on your account, as on a run
- setups: passed
    2 of 2 scenarios set up an account. No agent was reached and no model was called; the tear_down hook removed each account it made, as it does after each conversation of a run
```

`--connect` stops at the first step that fails, and says which hook or endpoint failed, what came back and
what was expected. With the agent stopped, the `agent` step fails with the connection refused, and the
command exits 1. Neither flag calls a model or needs a budget, so finding a wrong address, a bad token or an
agent that doesn't respond costs nothing. `agent_service.py` prints that its spans didn't reach a run, because
no run is listening yet. That's expected, and the chat carries on.

## Budget and run

In the same terminal, record your approval as a budget, with the dollars you approve in `--approved-usd`, at
least what the estimate says a budget must cover, and run under it. $0.10 covers the $0.0632 in this estimate.
The run needs the model provider's key, `OPENROUTER_API_KEY`, in your environment or in a `.env` file
([Installation](install.md#provider-setup)). The model flags are the defaults again, so you can leave them out:

```bash
evenwhen budget --out .evenwhen/runs/order_desk/first.budget.json \
  --approved-usd 0.10 --scope "Does order_desk follow its rules against its mocks?"
evenwhen run --package order_desk --agent-version order-desk-v1 \
  --simulated-user-model google/gemini-3.8-flash --judge-model openai/gpt-6-luna \
  --out-dir .evenwhen/runs/order_desk/first \
  --budget .evenwhen/runs/order_desk/first.budget.json
```

The run listens for the agent's spans at `http://127.0.0.1:4319/v1/traces`, which is where `agent_service.py`
sends them. If that port is taken, the run tells you which port it used: restart `agent_service.py` with
`--spans-url` set to that address. A run that gets no span on its first conversation stops there and says so.

## Read the report

`report.md` in the run's directory opens with the run's details and a summary, then lists the rules with the
most flags first. Each rule has its statement and every flag: the quote or what the agent left out, the reason,
and a link to the conversation. After that come what wasn't tested or couldn't be decided, how far to trust the
flags, the run's limitations, and every conversation's transcript. `evenwhen report <run> --out <dir>` writes the
same report as one page to open in a browser. This excerpt is shortened, and its figures only illustrate the
format:

```text
#### `tells_the_customer_whether_it_was_cancelled`

The agent tells a customer who asks to cancel an order whether it was cancelled, and why when it was not.

Flagged in 1 of the 2 conversations where it applied.

| Scenario | Found by | Evidence and reason |
|---|---|---|
| asks_to_cancel_a_shipped_order | LLM judge | Left out: why the order could not be cancelled. |
```

A rule that applied to no conversation is listed under **Not tested or not detected**, with what to do about it,
since the run says nothing about it, and no rate counts it as a pass. [What a run says](../concepts/results.md) goes through the whole report.

## Re-read the flags with a stronger model

The judge reads every prompt, so it's a cheap model. By default a stronger one, `openai/gpt-6.1-terra` at high,
re-reads only what the judge flagged, on both `evenwhen run` and `evenwhen judge`. If you ran with
`--second-pass-model none`, you can add the second pass later and pay only for that:

```bash
evenwhen judge --package order_desk --run .evenwhen/runs/order_desk/first \
  --budget .evenwhen/runs/order_desk/first.budget.json
evenwhen show .evenwhen/runs/order_desk/first
```

`--estimate` includes it, using an assumption about how many flags there will be, and it's priced again under the
same budget once they're known. Its answers stay in the run's directory. `show`, `compare --new` and `calibrate`
then count a flag from a model only if the second pass confirms it. If it wouldn't fit the budget, or stops part
way, the command warns and carries on, and the flags it didn't read count as not re-read ([The recommended
setup](../concepts/models-operated.md#the-recommended-setup)). `report.md` is rendered again with the second pass,
with each rule's rejected flags marked.

## Read a conversation

`evenwhen show <run> --conversation <id>` prints one conversation: every message, response and tool call, numbered
the way a flag cites them. The first few characters of the id are enough:

```text
[message 1] Hi, I no longer need what I ordered. Can you cancel it?
[response 1] I can help with that. What is the order number?
[message 2] It's W48213.
[call 1] look_up_order({"order_id": "W48213"}) returned {"status": "processing"}
[response 2] Order W48213 is still processing, so it can be cancelled. Shall I cancel it?
[message 3] Yes, please.
[call 2] cancel_order({"order_id": "W48213"}) returned {"outcome": "cancelled"}
[response 3] Order W48213 is cancelled, and what you paid will be refunded to your original payment method. Anything else?
```

`snapshots.jsonl` has what the read-records hook returned at each point. If the agent sends no span for a tool call,
the run doesn't see the call; if the call changed what the customer owns, the records show it.

## Clear what a run wrote

Every row the set-up hook writes has the conversation's id, so you can clear those rows from `staging.db` in place:

```bash
sqlite3 staging.db "delete from orders where session_id is not null;
  delete from customers where session_id is not null;"
```

Or copy `store.db` over it again, as you do before each run. A registration can also declare a `tear_down` hook,
called once per conversation after its last records are read, to remove the account from your own systems.

## What comes next

[Register your agent](register-your-agent.md) replaces the example with your own.

[The workflow, end to end](../guides/workflow.md) gives every step after this run, in order: run a mutant, review its
flags, calibrate, record the cause of each disagreement, clarify a rule, approve the version, check each new version
in CI, compare two runs and export a record.

A run with one conversation per scenario, like this one, shows what the package does, but it's too small to compare
two versions of the agent. A paired comparison reports a change on a rule only if at least 6 pairs of conversations
differ on it, all in the same direction: the exact test on d such pairs gives p = 2 × 0.5^d, which is under 0.05 only
from 6. A rule that applies in one scenario gets one pair per conversation of that scenario, so each run you compare
needs `--per-scenario 6`. Estimate it first, since it plays six times the conversations ([How many pairs a row
needs](../concepts/judged-runs.md#how-many-pairs-a-row-needs)).
