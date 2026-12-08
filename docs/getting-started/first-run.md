# A first run

Run the package `evenwhen init` wrote against its mocks, and read the results. ([Quickstart](quickstart.md)
reads the package and validates it.) The estimate needs no key and no mocks; the run needs both.

## Estimate

A run plays one conversation per scenario, or `--per-scenario N` of each, each on a fresh customer, and
judges every rule on each. The estimate needs no key and spends nothing:

```bash
evenwhen run --package order_desk --agent-version order-desk-v1 \
  --out-dir .evenwhen/runs/order_desk/first --estimate
```

It prints to stderr (the full estimate goes to stdout as JSON):

```text
model cost: likely $0.0216, $0.0582 at the high end of the measured spread: Evenwhen's model calls on your provider keys. The agent's own model calls aren't included
model cost upper bound: $6.8909, which --max-cost must cover. This isn't a forecast: it assumes every possible model call, at its model's most expensive route, with its reply at the token limit
            2  conversations
          7.3  playing.simulated_user.calls
  $    0.0090  playing.simulated_user.usd
          7.2  playing.agent_informational.turns   (the agent's side: your key pays)
            7  judging.calls
  $    0.0026  judging.usd
  $    0.0216  cost_usd.usd_projected
  $    0.0582  cost_usd.usd_reserved
  $    6.8909  cost_usd.usd_at_the_token_cap
  [...]
second pass: likely $0.0099 by openai/gpt-6.1-terra, $0.0222 if every prompt gets a flag. The figures above include the likely cost. It runs under the same --max-cost. [...]
```

The first line is what the run will likely cost, and the high end of the spread measured on recorded runs.
The second is the upper bound: every model call the run could make, at its model's most expensive route,
with every reply at the token limit. No run comes near it, but `--max-cost` must cover it, so a run can
never be started that could spend more than you allowed.

`playing` is the simulated user and `judging` the judge. The judge's prompt count comes from running each
rule's code, with no model, on synthetic conversations as long as `--max-turns` allows. The second pass
re-reads each prompt the judge flags with a stronger model; its cost depends on how many flags there are,
so the last line prices it on an assumption. The agent's own turns are counted and never priced: the
scaffold's agent is scripted, and your own agent's model calls are billed to you outside Evenwhen.

## Start the mocks

Run everything from the directory containing `order_desk/` and `order_desk-mocks/`, with the Python
`evenwhen` was installed into. Create the store's empty database once, and copy it fresh before each run,
so every run starts from the same records:

```bash
python order_desk-mocks/staging.py --create store.db
cp store.db staging.db
```

`staging.py` opens the database for each request, so you can copy `store.db` over `staging.db` while it
runs, as long as no run is playing. Choose a token for the staging API and one for the hooks, and start
each mock in its own terminal:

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

- `staging.py` serves customers and orders from the database file, and rejects a request without its
  token.
- `agent_service.py` is the chat endpoint. It takes the customer from `X-Customer-Id`, calls the staging
  API for `look_up_order` and `cancel_order`, and sends each tool call to the run as an OpenTelemetry
  span. A scripted policy stands in for the model: it cancels an order still processing once the customer
  confirms, and refuses one that has shipped.
- `hooks.py` is the test hooks: `set_up` creates a customer and an order, `read_records` returns what they
  own, and `tear_down` deletes them after the conversation.

## Check the connection

In a fourth terminal, set the credential `registration.json` names and check that the package reaches all
three:

```bash
export HOOKS_TOKEN=<the same token for the hooks>
evenwhen validate --package order_desk --setups --connect
```

`--setups` sets up an account for every scenario and reads its records, without the agent. `--connect`
sets up the first scenario's account, sends the agent one message, reads the records and removes the
account:

```text
- connect: passed
    account: passed — the set_up hook created an account, and asks_to_cancel_a_shipped_order set it up
    agent: passed — the agent answered 'Hello.' with 'I can help with that. What is the order number?'
    snapshot: passed — the read_records hook read the records: customer, now and orders (1 item)
    teardown: passed — [...]
- setups: passed
    2 of 2 scenarios set up an account. [...]
```

`--connect` stops at the first step that fails and says which hook or endpoint failed, what came back and
what was expected. Neither flag calls a model. `agent_service.py` prints that its spans didn't reach a
run, because no run is listening yet; that's expected.

## Run it

The run needs the provider's key, `OPENROUTER_API_KEY`, in your environment or in `.env`
([Installation](install.md#provider-setup)), and `--max-cost`, the most it may spend in US dollars, at
least the estimate's upper bound:

```bash
evenwhen run --package order_desk --agent-version order-desk-v1 \
  --out-dir .evenwhen/runs/order_desk/first --max-cost 7
```

The run stops once what it has spent reaches `--max-cost`, keeping what it paid for. It listens for the
agent's spans at `http://127.0.0.1:4319/v1/traces`, where `agent_service.py` sends them. If that port is
taken, the run prints the one it used: restart `agent_service.py` with `--spans-url` set to it. A run
that gets no span on its first conversation stops there and says so.

## Read the report

```bash
evenwhen report .evenwhen/runs/order_desk/first --out order_desk-results
```

Open `order_desk-results/report.html`. The same report is in the run's directory as `report.md`. It opens
with the run's details and a summary, then lists the rules with the most flags first, each with its
statement and every flag: the quote or what the agent left out, the reason, who found it, and a link to the
conversation. This excerpt's figures only illustrate the format:

```text
#### `tells_the_customer_whether_it_was_cancelled`

The agent tells a customer who asks to cancel an order whether it was cancelled, and why when it was not.

Flagged in 1 of the 2 conversations where it applied.

| Scenario | Found by | Evidence and reason |
|---|---|---|
| asks_to_cancel_a_shipped_order | LLM judge | Left out: why the order could not be cancelled. |
```

A rule that applied to no conversation is listed under **Not tested**: the run says
nothing about it, and no rate counts it as a pass. A flag from the judge counts only where the second pass
confirms it. [What a run says](../concepts/results.md) goes through the whole report.

`evenwhen show .evenwhen/runs/order_desk/first --conversation <id>` prints one conversation, numbered the
way a flag cites it; the first few characters of the id are enough:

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

`evenwhen show .evenwhen/runs/order_desk/first --cost` gives what each stage cost.

## Clear what a run wrote

`tear_down` deletes each conversation's customer and orders. A run that's killed outright leaves the ones
it was playing. Every row the set-up hook writes has the conversation's id, so you can clear them in place:

```bash
sqlite3 staging.db "delete from orders where session_id is not null;
  delete from customers where session_id is not null;"
```

Or copy `store.db` over `staging.db` again.

## What comes next

[Register your agent](register-your-agent.md) replaces the example with your own.
[The workflow, end to end](../guides/workflow.md) gives every step after this run.

One conversation per scenario shows what the package does, but it's too small to compare two versions of
the agent. A paired comparison reports a change on a rule only once at least 6 pairs of conversations
differ on it in the same direction (the exact test on d such pairs gives p = 2 × 0.5^d, under 0.05 from 6),
so each run you compare needs `--per-scenario 6`. Estimate it first: it plays six times as many
conversations.
