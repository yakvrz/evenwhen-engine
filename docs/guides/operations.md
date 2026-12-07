# Operations

## Model roles

A run names the agent version, the model that plays the simulated user and the judge. The agent is
reached at the address in `registration.json`, and named by `--agent-version`, the name of the
version you deploy ([Reaching the agent](../concepts/agent.md)). The model flags configure
Evenwhen's own model calls. The package's test hooks reach your systems.

The models a run calls, what each does, its flag and its default are all in one table: [The models a
run calls](../concepts/models-operated.md#the-models-a-run-calls).

If a rule's code calls `judge()` on a conversation, that's one model call with its own prompt,
asking whether the agent followed the rule, given the whole conversation ([The
prompt](../concepts/models.md#the-prompt)). `judge` and `run` judge several conversations at once,
up to 32 calls at a time; `judge --max-parallelism` changes that.

Each model role is set by **flag, then environment, then default**. You can set the models once in
your environment:

```sh
export EVENWHEN_SIMULATED_USER_MODEL=google/gemini-3.8-flash
export EVENWHEN_JUDGE_MODEL=openai/gpt-6-luna
```

A stronger model re-reads this judge's flags by default ([The recommended
setup](../concepts/models-operated.md#the-recommended-setup)), and `--second-pass-model none` turns
that off.

`--agent-version` has no environment default, by design: a run always names the version it plays
against, so a stale shell export can never supply it.

A rule has no model configuration of its own. Models are configured only at run level, and every
file that records a decision names the model that made it.

## Profiles

A profile is a TOML or JSON file that fixes a run's whole setup: the provider (`[provider]`:
`api_base_url`, `api_key_env`, `env_file`), the models for each role (`[models]`: `simulated_user`,
`judge`, `brief_check`) and the rates of models the built-in table doesn't price (`[rates]`). Pass
it with `--profile <file>`. It's loaded before the arguments are parsed, and it sets the
`EVENWHEN_*` variables the commands read.

The order of precedence, strongest first:

    explicit CLI flag  >  profile  >  ambient EVENWHEN_* env  >  fallback

A profile overrides the shell environment on purpose: a value in a file is deliberate, and a stale
shell export shouldn't silently win. An unknown key or a mistyped value fails at load, before
anything is spent.

A profile that sets the model for the simulated user and the judge, here to the defaults:

```toml
[models]
simulated_user = "google/gemini-3.8-flash"
judge = "openai/gpt-6-luna"
```

`simulated_user` sets `EVENWHEN_SIMULATED_USER_MODEL`, `judge` sets `EVENWHEN_JUDGE_MODEL` and
`brief_check` sets `EVENWHEN_BRIEF_CHECK_MODEL`. A profile says nothing about the agent:
`--agent-version` names its version, and `registration.json` says where it is.

**Your own models are priced from the profile.** Every command that spends money estimates first,
and an estimate needs a rate for each model. The built-in table prices the default models. Declare
any other model in the profile's `[rates]` table, in USD per 1M tokens, as `[cache-miss input,
cache-hit input, output]`. A fourth number is the cache write, for a provider that bills the prompt
tokens it writes to its cache above the input rate. Without it, those tokens bill at the input rate.
A fifth number is USD per second of audio, for a spoken run's simulated user and transcriber, which
are billed by the second:

```toml
[rates]
"acme/judge-v3" = [0.50, 0.05, 1.50]
"acme/cached-v1" = [1.00, 0.10, 4.00, 1.25]
"acme/transcriber-v2" = [0, 0, 0, 0, 0.0001]
```

It sets `EVENWHEN_MODEL_RATES` (`MODEL=in,hit,out[,write[,audio]];...`), which you can also set
directly. A model priced by neither the profile nor the built-in table is refused before anything
is spent, and the error lists these options. Nothing is ever priced at another model's rate. Every
model a run names needs a rate: the simulated user's, the judge's and those of a spoken run's roles.

## The agent version

Evenwhen reaches the agent as it's deployed, at the address in the package's `registration.json`. It
doesn't construct an agent, has no model, prompt or tools to configure for it, and makes no
assumption about what's behind the endpoint. `--agent-version VERSION` names the agent version (its
model, settings, the backend it reaches and any substitutes) and is recorded on the run
([Architecture](../reference/architecture.md)).

```sh
evenwhen run --package <package> --out-dir <run> \
  --agent-version order-desk-v1 \
  --simulated-user-model google/gemini-3.8-flash \
  --judge-model openai/gpt-6-luna
```

The name is stored in `episodes_summary.json` and `lineage.json`.

You pay for the agent's own model use. Its turns run on your infrastructure. Each turn is logged in
`call_logs/agent.jsonl` and counted, with no usage to price. The model calls the agent's spans record
are priced at the rate table's rate if it has their model, and a model with no rate stays unpriced
rather than guessed at another model's rate ([How calls reach a
run](../concepts/agent.md#how-calls-reach-a-run)). The report and `cost` give them next to
Evenwhen's numbers, and a budget never counts them. `cost` splits the calls by who pays: the agent's
turns are counted as `agent_side_turns`, its own model calls are priced under `agent_model_calls`,
and every other stage (the simulated user's model and the judge) is metered in `usd`, on the key
Evenwhen's calls use. `run_usd` is the run's whole model cost, the two together.

## The ledger

A call's cost is the provider's own charge for it if the call's log records one, and otherwise its
tokens at the rate table's rate. On an OpenRouter route, each call asks for its charge (usage
accounting) and its log records it as `charge_usd`: `usage.cost`, and for a call on an upstream key
of the account's own (`usage.is_byok`), the upstream's cost on top,
`usage.cost_details.upstream_inference_cost`. OpenRouter states the upstream's cost on every call,
and on any other call it's the same money as `cost`. The log stores the three as `cost_usd`,
`is_byok` and `upstream_cost_usd`. A direct endpoint states no charge, so its calls are billed from
the table. A charge that isn't a non-negative number is recorded as none, and a charge of zero on a
model the table prices above zero is billed from the table. The budget's ledger, `cost` and the
report's cost line all bill this way, and each says how much of its total came from each source:
`billed_from.provider_charge` and `billed_from.rate_table`, each with its calls and USD.

Attempts abandoned on a timeout carry no charge, and all three bill them from the table at the
call's prompt tokens. An attempt timed out if no answer came in time, or if the provider answered
that it timed out: a status of 408 or 504, or the same code in the body of its answer. If every
attempt timed out, the call reported no usage, so its log records an `error`, with its attempts
counted and not priced.

A `evenwhen.call_record.v5` row records the charge without its parts. On an OpenRouter call it adds
the upstream's cost if the usage stated one, and the row doesn't say whether the call ran on an
upstream key of the account's own. Its charge is unitemized and is counted as recorded: exact for a
call on the account's own key and twice what was billed for any other, so never below the ledger and
at most twice it. Nothing halves it, because the row doesn't show which calls to halve. `cost` gives
the unitemized part of the provider's charge in `unitemized_charge`, and doesn't compare any of it
with the rate table. A budget's ledger carries it as `unitemized_usd` on each measured line, and its
reconciliation line and its refusal say how much of what it has billed is unitemized.

`cost` compares each model's charged calls with what the rate table would bill for them, in
`charge_vs_rate_table` (the calls, both amounts and their ratio), so a wrong rate shows up. The
built-in rates are for the route a call is sent to, OpenRouter's headline price for the model below
its long-context tier. A ratio near 1 means the calls took that route. A ratio above 1 means they
took a more expensive route or the rate is too low, and a ratio well below 1 means the rate is too
high.

## The estimate

`run --estimate` estimates what a run costs in model calls, and `judge --estimate` what judging an
existing run costs, without a key or a model call. `--budget` limits that cost. The agent's own model
calls aren't in the estimate.

The table goes to stderr and the whole estimate, as JSON, to stdout, under `estimate`. With
`--budget` too, it says where the budget stands, without writing to its ledger, in a line after the
table and in the JSON under `budget`:

- what it approved, `approved_usd`;
- what it has billed, `billed_usd`, counting a reservation not settled yet at what it reserved
  (`reserved_open_usd` of the total) and what the run's call logs record that no budget has billed;
- what's left, `left_usd`;
- what this command would reserve, `reserves_usd`;
- whether that `fits`.

A paid command that doesn't fit is refused before any call ([Budgets](#budgets)).

The estimate gives three amounts for every priced stage, summed in `cost_usd`. The totals are at
`estimate.cost_usd.usd_projected`, `estimate.cost_usd.usd_reserved` and
`estimate.cost_usd.usd_at_the_token_cap`, and a stage's are at `estimate.<stage>.usd_reserved`, such
as `estimate.judging.usd_reserved`:

- `usd_projected`, the likely cost: each number as recorded runs measure it, and otherwise a prior.
  A prior is a typical figure, such as a tenth of the judge's prompts flagged or a conversation as
  long as the simulated user's typical number of replies; a few assume the most a call can cost,
  such as every prompt token written to the cache if no call from the package has measured its
  cache.
- `usd_reserved`, what the budget check reserves: the projection raised by the spread of billed over
  projected that recorded passes measured ([The reserve](#the-reserve)).
- `usd_at_the_token_cap`, the upper bound: every call the run or the pass can make, at its model's
  most expensive route, with every reply at its token limit.

All three include the second pass, even though its flags aren't known yet. `estimate.second_pass`
says what it `assumes`, the share of the judge's prompts that end in a flag, measured on the
package's judged runs or a prior of a tenth, weighted against that prior as 10 prompts. It gives
the `calls` and `usd` that leads to, `usd_reserved` priced at twice that share, since how many flags
a run gives varies widely, `usd_every_prompt_flagged`, and `usd_at_the_token_cap` with every prompt flagged, and the last
line printed says so. `judge --estimate` reads the answers saved with the run first: each flag the
judge's answers already give that the second pass's model hasn't re-read is priced as one prompt, and
the share applies only to the prompts the judge hasn't answered. So judging a run again with every
prompt answered and every flag re-read reserves nothing for the second pass. Once its flags are
known, it's priced exactly and reserved under the same budget ([The second
pass](ci-check.md#the-second-pass)).

The first line printed gives the likely model cost and what a budget must cover:
`model cost: likely $0.0348, and a budget must cover $0.0667`, and says these are Evenwhen's model
calls on your provider keys, which `--budget` limits. The second gives the upper bound and what
it assumes: every model call that can be made, at its model's most expensive route, with its reply
at its token limit, and on a spoken run every attempt's call lasting `--max-call-seconds` as well.
No run comes near it, and a budget doesn't have to cover it. On a spoken run a line between the two
says how long each figure takes a call to last, and that what a budget must cover also allows for a
share of the conversations being played again and for the judging's measured spread. Each stage's numbers follow, one per
line. Every count is printed as it is in the estimate: a projected count is a mean over recorded
conversations and keeps its fraction. What each number is based on (each stage's `basis`,
`upper_bound_basis`, `token_prior_basis` and `spread_basis`) isn't printed. A line says it's in the
JSON on stdout.

- **Playing.** `playing.simulated_user.calls` is the number of calls to the model that plays the
  simulated user: conversations times calls per conversation, scaled by `--max-turns` against the
  limit the surveyed runs used, and priced at that model in `playing.simulated_user.usd`.
  `playing.agent_informational.turns` counts the agent's turns the same way. You pay for them,
  `cost_status` reads `external_unmetered`, and the estimate never prices them.
- **Attempts.** `playing.attempts_per_conversation` is 2 and
  `playing.attempted_conversations_upper_bound` is twice the conversations, because a conversation
  that fails on Evenwhen's side, or on your systems before the agent replied, is played once more
  from the start under a new session ID ([Sessions](../concepts/agent.md#sessions)). A second
  attempt only follows a failure, so the projection prices each conversation once: the selected
  scenarios times `--per-scenario`. `playing.usd_at_the_token_cap` prices every attempt the run may
  start. `playing.basis` says so.
- **A spoken run.** `playing.simulated_user` prices the simulated user's live sessions instead of
  its calls. `playing.simulated_user.sessions` is one for each conversation, each for a call as long
  as the mean of this package's recorded calls (each recorded conversation's call, from the line's
  start to the last words said), weighted against a starting figure as 10 calls. The starting
  figure is 103 seconds, or `--max-call-seconds` if that's shorter, and is used alone before any
  call is recorded. It's the mean call of Evenwhen's example voice agent, so it's only a place to
  start: your agent's calls may run longer or shorter, and the package's own recorded calls replace
  it as they come in. A call
  is never taken to last longer than `--max-call-seconds`. The likely figure leaves out the few
  seconds the agent's channel takes to open; the reserve and the upper bound price each session for
  the up to 20 seconds it may wait for the channel before the line starts. `playing.seconds_a_call` is the
  call length it took, `playing.calls_measured` how many recorded calls it's based on, and
  `playing.max_call_seconds` the longest a call may last. The sessions come to
  `playing.simulated_user.audio_seconds`, at the model's rate per second. `transcribing` prices the
  transcriber: the two tracks of each conversation, each as long as the call. The reserve takes
  each call to last `playing.seconds_a_call_reserved`: as long as 9 in 10 of the recorded calls
  were or less, weighted the same way against a starting figure of 151 seconds, the length 9 in 10
  of the example agent's calls were at or under, and never less than the likely length. The
  reserve doesn't stop a run: a run whose calls outlast it is billed what they cost when it
  finishes, and that comes off your budget. The reserve holds a session and two tracks of that
  length for each conversation, and for
  `playing.played_again_share` of them played again: the attempts after the first over the
  conversations this package's runs opened a simulated user session for, weighted against a prior
  of a quarter as 10 conversations. Its
  `usd_at_the_token_cap` prices every attempt as lasting `--max-call-seconds`, which limits a spoken
  conversation, plus the session's wait, so that number is an upper bound on both. For the
  transcriber it also prices each track a second time, for the stretches of speech it's sent again
  because no word covered them, which never add up to more than the track. Each `basis` says the
  call length it assumed.
- **Judging.** The prompts per conversation are counted by running each rule's code, with no model,
  on the load's synthetic conversations as long as `--max-turns` allows, or, for a spoken run, on
  the spoken synthetic conversations from `validate`'s dry run, so a rule that reads turn timing is
  counted as a run would reach it. That's one prompt for each rule, if its code calls `judge()` and
  records no failed check. The most any synthetic conversation asks is an upper bound, because a
  played conversation reaches fewer cases. `judging.ceiling` states it, and
  `judging.dry_run_upper_bound` is that count over the run's conversations. A synthetic
  conversation runs to the turn limit and calls every tool, and a played one seldom does, so on a
  text run each prompt is priced holding only the first turns of its conversation, two for each
  reply the simulated user is likely to send (`playing.simulated_user.calls` over the
  conversations), and the tools called in them. Once the judge's calls
  on this package's recorded runs include judged conversations, the prompts per conversation
  measured there take over from the upper bound: the distinct prompts in the judge's call log, under
  any version of the current prompt version's layout and at the same judge model and effort, over
  the run's judged conversations. They're weighted against the upper bound as 10 calls (each prompt
  a call), and never below what was measured. A call log doesn't identify conversations, so runs
  with the same played conversations count them once, with their prompts pooled, counted under the
  single version that asked the most of them, because each version asks a rule on its own prompt.
  A run with a conversation the agent never replied on isn't counted: that conversation wasn't
  played and is judged on no rule, so the run's prompts per conversation would come out short.
  `judging.basis` says what the count is based on, and over how many conversations and prompts.
  `judge --estimate` counts the prompts exactly, by running each rule's code with no model on the
  run's own judged conversations, minus every prompt the judge has already answered for the run.
- **Brief checking.** The brief check gets one prompt for each judged conversation ([The brief
  check](../concepts/models-operated.md#the-brief-check)), at its own rate, measured in its own
  stage. Before a run plays, each prompt is priced like the judge's prompts for the run, which
  contain the conversation and more. `judge --estimate` prices each as written on the run's own
  conversations, minus every prompt the brief check has already answered for the run. Its prompts
  are priced with one extra call for a tenth of them sent again, which is the prior. It's on by
  default for spoken conversations, so a spoken run's estimate includes it, and `--brief-check-model
  none` prices no brief check.
- **The audio judge.** On a spoken run, the prompts of rules given `RECORDING` go to the audio judge
  ([The audio judge](../concepts/models-operated.md#the-audio-judge)). They're priced in
  `audio_judge`, a stage of its own, the same way as the judge's, and taken out of `judging`. Before
  a run plays, they're the share of the dry run's prompts that ask those rules, and `judge
  --estimate` counts them exactly on the run's spoken conversations. Each call also carries its
  recording. Before a run plays, the recording is as long as a call is assumed to last, the same as
  a spoken run's sessions. For `judge --estimate`, it's the mean length of the recordings its
  prompts are sent with. Each second is 32 tokens (the prior), weighted against what calls of the
  model in its stage on this package's recorded runs measured: each call's prompt tokens minus its
  prompt as written, over the seconds of audio it was sent. No part of a recording is priced as
  served from a cache, and `audio_basis` says what its tokens are based on.
- **Prompts sent again.** If a reply's quote isn't found, its prompt is sent again once, which is
  one more call, so each stage's prompts are priced with one extra call for the share sent again.
  That share is the distinct prompts the stage's call log shows sent again over those sent first, on
  this package's recorded runs, under any version of the stage's prompt and at the same model and
  effort, weighted against a prior of a tenth of the prompts as 10 prompts, so a new prompt version
  keeps the share its package measured. Until such a run is recorded, it's the prior alone. A prompt sent again never counts as a prompt of its own: the judging's
  prompts count each prompt as first sent. Each basis says the share it priced and what it's based
  on.
- **The smoke test.** If a pass asks any model anything, each model it can send a prompt to answers
  the smoke test's two prompts first ([The smoke test](../concepts/models-operated.md#the-smoke-test)).
  `judging.calls` and `brief_checking.calls` each count two more, one per prompt, priced as written.
  A prompt is sent once more if its reply can't be parsed, and sent again as often if a quote isn't
  found, so the smoke test can take up to eight calls. `usd_reserved` and `usd_at_the_token_cap`
  price those, and each basis says so. A pass that asks nothing, such as judging a run with every
  prompt already answered, prices no smoke test. The smoke test's calls are marked `trial` in the
  call log, and no number measured from recorded runs counts them, because its prompts are
  Evenwhen's, not the package's.
- **Resuming a run.** `run --resume --estimate` prices the conversations the run has left to play,
  played and judged as above, and under `played`, the judging of the conversations it already has,
  as `judge --estimate` prices it. The run is judged whole once the rest are played, in one pass, so
  its smoke test is priced once.
- **USD** is a projection from token priors, never an upper bound. Each call is priced at the route
  it's sent to, at the rate table's rate, with cache writes at the table's write rate if it has one,
  and scaled by what the provider charged this package's calls (see below). `usd_at_the_token_cap`
  prices every call at the highest rate any route and context tier of its model bills, the playing
  over every attempt the run may start, the judging over every call the pass can make, and every
  reply at its token limit: the reply budget plus its effort's reasoning allowance
  ([Reasoning](../concepts/models-operated.md#reasoning)). "Every call the pass can make" means each
  prompt sent twice, if its reply can't be parsed, and sent again as often if a quote isn't found. A
  run's judge may be sent a prompt for each rule on each conversation, and its brief check one
  prompt per conversation, and each model answers the smoke test's eight calls at most.

### The reserve

`usd_reserved` is each stage's projection times the stage's spread: the 90th percentile of billed
over projected across its recorded passes (the smallest ratio that nine in ten of the passes are at
or below), and never below 1. So a pass bills more than it reserves about one time in ten. A stage's
`spread_basis` says which of these its spread comes from:

- this package's recorded passes of the stage, if at least 20 are recorded;
- otherwise every package's recorded passes under the runs root, if at least 20 are;
- otherwise the built-in survey: 1.13 for the judge, measured on 120 of its passes on played runs
  under the current prompt layout, each priced as a package's first pass, with no run recorded
  before it;
- the simulated user's model always takes the built-in survey's, 2.61, measured on 238 chat runs
  that only played, because its calls go under a routing session for each attempt and its passes
  aren't recorded;
- a judging stage no measurement covers, such as the brief check until 20 of its passes are
  recorded, takes the largest built-in multiplier of a judging stage, and its basis says so.

A stage's reserve is never below the most calls it can make, including the smoke test, at the price
its projection gives each call.

A pass of `run` or `judge` that judges appends a line to the run's `pass_estimates.jsonl` once it
completes, with its judging finished and its report written. The line has each stage that sends its
calls under one routing session (the judge's and the brief check's), with its projection,
`usd_projected`, and its `routing_session` ([Spend and call
health](../reference/schemas.md#spend-and-call-health)). What the stage billed is what its call log
records under that session, each call billed the way `cost` bills it. A pass stopped by its
deadline, or killed, failed or refused by its budget, appends nothing, so a pass that didn't send
all its prompts never pulls the spread down. A pass counts once, however many copies of its run
contain it, and a pass that billed nothing measures nothing. The simulated user's model is sent a
routing session for each attempt at a conversation, drawn as the conversation is played, so its
spread isn't recorded.

**Calls per conversation** (how many calls to the simulated user's model and turns of the agent a
conversation takes, and the turn limit they were measured under) come from the built-in survey:
`calls-per-conversation from the builtin survey, pooled over N recorded conversations across M
runs`.

**What your runs measure.** The estimate walks up from `--out-dir` (for `judge`, from the run) to
the nearest directory named `runs`, and reads every run under it. Nothing has to be run first. A run
counts as this package's if a package it records (the one its `lineage.json` says it played, or one
a report says it was judged under) was at this package's directory or had its fingerprint, the
package's name and its files ([The package's
identity](../concepts/package.md#the-packages-identity)), wherever the run is stored there:
`runs/<package>/<run>/`, `runs/<run>/` or deeper. The directory keeps a package's runs attached to
it while it's edited in place. The fingerprint does so wherever the package is moved or copied under
its name. A run judged at its new directory also counts. Every other run there belongs to another
package, and can only raise a number. The estimate reads each run's call logs (`call_logs/`), its
saved answers (`answers.json`), its conversations (`episodes.jsonl`) and its passes' projections
(`pass_estimates.jsonl`). A measured number never waits for a sample size: it's weighted against its
prior as if the prior were 10 calls, so a number measured over `n` is `(n × measured + 10 × prior) /
(n + 10)`, and the basis gives the `n`.

- **The simulated user's tokens per call** are the survey's, with every prompt token priced as
  written to the cache, weighted against this package's calls at the simulated user's model, and
  raised to what other packages' or models' calls measured if that's more. A prompt contains the
  conversation so far, so it's taken as longer in proportion to `--max-turns` against the limit it
  was measured under. A reply's measured tokens include what its call reasoned, and the survey's
  calls had no reasoning, so a simulated user that reasons is priced for its reasoning only as far
  as recorded calls measured it, and in full at its token limit.
- **The judge's prompt** is one prompt per call, priced from how long a prompt is: 1,178 tokens of
  fixed words (the system message, the evidence's five labels, the rule's tags and the reply
  schema); 69 per message or response's text; 46 per call; 285 each for the records at the start and
  at the end; 4,500 for a response's instructions, sized as a long system prompt plus the agent's
  tools; and the rule's statement, the references and the tools, as the prompt writes them, at 4.15
  characters per token. Once this package's calls to the judge's model under the current prompt
  layout are recorded, `run --estimate` takes the mean length of the prompts they sent, as written,
  weighted against that as 10 calls, because a synthetic conversation runs to `--max-turns` and a
  played one seldom does. `judge --estimate` measures the prompts of the
  conversations it will judge instead, at the same characters per token. The prompts are scaled by the ratio of the prompt
  tokens this package's recorded calls at the judge's model measured to those calls' own prompts as
  written, at the same characters per token, weighted against 1 as ten calls. The calls correct the
  characters per token, and the prompts this pass sends still set the length. With no such call, the
  ratio other packages' or models' calls measured raises it if it's above 1.
- **The cache.** A prompt's prefix is its system message and its user message up to the end of the
  references it gives: the part every prompt of the package with the same references begins with,
  and what a provider's cache can serve across conversations. Each call records its fingerprint,
  `prefix_sha256`. If no recorded call at the model has a prompt's prefix, such as on a package's
  first pass or the first after a reference or the prompt version changed, the prompt finds the
  cache cold. `run --estimate` compares the prefix of each of the package's prompts as written now,
  `judge --estimate` the prefix of each prompt it prices, and the basis says what share of the
  prompts are on a new prefix. A package's prompts can only have the prefixes its rules' references
  and the brief check give them, so a call record with no `prefix_sha256` is matched to whichever of
  those its prompt begins with. A call is cold if the first recorded call on its prefix, at its
  model, was sent under its own routing session: the prefix first came in its own pass. A call
  record with no prefix never counts as cold.
  - **On a new prefix**, a prompt in a conversation the pass sends 3 or more prompts is priced by
    its place there. The conversation's first prompt finds the cache cold, unless a prompt of an
    earlier conversation began the same way: through the tools block where one did, as `judge
    --estimate` counts it, and otherwise through the prefix. Each later prompt is served what it
    shares with the conversation's other prompts, as written. That share is scaled by what this package's cold
    calls at the model were served against it, weighted against 0.87 as 10 calls (about what
    providers served on whole first passes), and the rest of each prompt is priced as written to
    the cache. `run --estimate` places the prompts as its synthetic conversations ask them.
  - **Other prompts on a new prefix**, in a conversation the pass sends one or two prompts, such as
    a pass that judges one or two rules, are priced at the cold cache: the shares of the prompt the
    cache served and wrote on this package's cold calls at the model, or, if none is recorded, the
    built-in survey's: 20% served and 80% written for the judge. A stage the survey didn't measure
    prices every prompt token of such a prompt as written to the cache.
  - **On a prefix sent before**, a prompt is priced at the warm cache: the shares this package's
    other calls at the model measured. If there are none, as after a package's first pass, when all
    its calls are cold, it's priced at the cold cache those calls measured, the least a prefix sent
    before is served. If the package's calls at the model measured neither, no token is priced as
    served from a cache, and every prompt token is priced as written to one, the most a prompt token
    can cost.
- **The judge's layout.** The prompt version identifies the prompt's words, and its layout the
  structure: how a prompt is arranged, the form an answer takes in the reply, and how prompts are
  grouped into calls. Every number the judge's recorded calls measure comes from calls in the prompt
  version's current layout. If no call in it measured what a cache served, warm or cold, or what the
  model reasoned at an effort, the calls of the latest earlier layout that measured it price it,
  under the same rules. The prompt is still priced as written now, and the charge only from the
  current layout. Each number's basis gives the versions it's based on, and says if they're an
  earlier layout's.
- **The judge's answers** are priced as answers that quote, with their reason, at 49 tokens per
  call.
- **The judge's reasoning**, at `low`, `medium` and `high`, is a prior of 50, 135 and 270 tokens per
  call ([Reasoning](../concepts/models-operated.md#reasoning)). If the provider reported the
  reasoning, this package's calls at that effort and model are averaged and weighted against it.
  Other packages' calls at that effort and model raise it if they spent more.
- **The provider's charge.** A charge is recorded only on an OpenRouter route, so only a role sent
  to OpenRouter is scaled by one. Its number is the rate table's, scaled by the share of the table's
  number OpenRouter charged this package's calls of the role at the same model, weighted against the
  table as 10 calls and never below a tenth. The table's number counts a call's reasoning once among
  its output tokens, so the reasoning the estimate prices in each reply isn't counted again in the
  share. The share other packages' or models' calls were charged can only raise it.
  `usd_at_the_token_cap` is never scaled: it stays the worst case of the model's most expensive
  route.

The JSON says what each number is based on: the simulated user's `token_prior_basis`, and the
judging's and the brief checking's `basis`, `upper_bound_basis` and `token_prior_basis`. Each also gives
`output_tokens_upper_bound`, the model's token limit over every call the pass can make;
`usd_at_the_token_cap`, those calls with every reply at the cap and at the most expensive route; and
`usd_reserved` and its `spread_basis`. `cost_usd.usd_at_the_token_cap` sums them with
`playing.usd_at_the_token_cap`, and `cost_usd.usd_reserved`, which the budget check reserves, with
`playing.usd_reserved`, next to `cost_usd.usd_projected`. Each covers the playing, the judging and
the brief checking. Keep every run under one directory named `runs` and the estimates learn from it.

## Budgets

A budget is the written approval a paid `run` or `judge` cites with `--budget`: the dollars
approved, the scope they cover and the date, in one file, written by `evenwhen budget --out <file>`.

- **The scope is for people.** No code reads it, and anyone looking at it later has only that
  sentence to tell what was approved. Write the question the spend answers, such as "Does version 2
  follow the refund rules?", and let `--approved-usd` be its upper limit. A plan of runs changes as
  the first ones teach you something, but the question doesn't.
- **One budget, one ledger.** Every run and every `judge` that cites a budget draws on one ledger,
  next to the budget as `<file>.ledger.jsonl`, with a hidden lock next to that,
  `.<file>.ledger.jsonl.lock`. Each reserves its estimate's `cost_usd.usd_reserved` before its first
  provider call ([The reserve](#the-reserve)) and settles that reservation to what it billed when it
  ends. If its reserve exceeds what the budget has left, it's refused before any call. The budget
  check's line and its refusal give the amount reserved. A command refused or failed before its own
  reservation settles nothing, so a second `judge` of a run refused at its lock leaves the first
  one's reservation unsettled.
- **Ledgers follow the run's call logs, and each call is billed on one ledger.** Before each command
  decides, the budget's ledger picks up what the run's call logs record beyond what that ledger has
  for it and what every other budget has billed of it: spend under no budget, and the spend of a
  pass killed before it settled, and that reservation is then settled at what the run billed. What a
  budget bills of a run is written to the run's `billed.jsonl`, one line each time, after the
  ledger, so a line lost between the two is billed again, never left unbilled. Each line says what
  the call logs contained at that moment, and counts only if the run's call logs still begin with
  it. A copy made without them, or with part of them, gets no credit for the calls it lacks, and
  their spend is billed again.

  A pass holds its run's lock until it ends, so if a run under the budget has a free lock, any
  reservation on it belongs to a pass killed before it settled. Each command's budget check settles
  it at what that run's call logs record, and leaves unsettled the reservation of a pass still
  working on its run. If a run's directory can't be read or its call logs can't be measured, a
  reservation it left open stays unsettled and counts against its budget at what it reserved.

  A run is counted by its run ID and directory together, so a copy of a run is counted against its
  own call logs, and so is a run moved to another directory. A copy includes the `billed.jsonl` of
  the run it was copied from, so the calls it has from that run are already billed. A copy made
  without that file brings them onto the ledger a second time: the ledgers can contain more than was
  spent, never less.

  A call that names a model no rate prices can't be measured, and the command is refused until a
  rate prices it, as a profile's `[rates]` table does ([Profiles](#profiles)). The same goes for a
  stage if the provider reported neither usage nor a charge on any answered call: `cost` reads it as
  `UNKNOWN`, the command that spent it leaves its reservation unsettled and says so, and the run's
  next budget check is refused, naming the stage.
- **A budget's approved amount is a finite number of dollars above zero, and its date a calendar
  day.** `budget` refuses anything else.
- **A larger budget limit is a new budget.** A budget records an approval that was given, so
  `budget` refuses to overwrite one. Write the new approval to its own file, which starts its own
  ledger. A run that already spent and then cites the new budget, as a `judge` of it does, first
  brings onto the new ledger what it recorded that no budget has billed, and nothing a budget has
  billed: the new budget pays only for what's new. A budget that's too small is refused before any
  call, and the error gives the least a new budget for the run needs: what the run has recorded that
  no budget has billed, plus what the command reserves.
- **Resuming a run counts as spending on it.** `run --resume` under a budget is checked the same way
  as `judge` of the run: the budget's ledger picks up what the run has billed, then reserves what
  the estimate reserves for the conversations left, played and judged, and for judging the
  conversations the run already has.
- **A pass `--force` replaced counts as another run.** If it made a call, `--force` moves its call
  logs, its `billed.jsonl`, its `pass_estimates.jsonl` and a copy of its lineage out to
  `<run>.replaced<n>` next to the run. What it spent stays on the ledger it settled to and doesn't
  count toward the new run. If it was killed before it settled, a `--force` run under the same
  budget settles its reservation, under the pass's own ID, at what its call logs record, before
  moving the pass aside. Otherwise any budget check on the budget settles it, once no pass is
  working on the run, from the call logs moved out. One killed before any call, which moved nothing
  out, keeps its reservation unsettled.

## Operational notes

- **A package is code you run.** Loading a package imports its `environment.py`, `agent.py`,
  `requirements.py` and `scenarios.py` with the process's full privileges, and runs its rules on
  synthetic conversations. `validate`, `run`, `judge` and `label` all load it. `run` calls its
  scenarios' bodies and, in a package with no `registration.json`, its `create_account` and `snapshot`. Only load
  packages from authors you trust.
- **A run's files contain the conversations.** `episodes.jsonl` and the call logs have the full text
  of the agent's and the simulated user's messages and the arguments and result of every call that
  reached the run, and `snapshots.jsonl` has what the records contained. Briefs written from real
  customer data, or test hooks and an agent that reach it, produce run directories containing real
  customer data. `.evenwhen/` is gitignored, not protected.
- **Keep runs outside a git worktree.** Removing a linked worktree deletes every file in it,
  including its runs, whether or not git tracks them. `run` and `judge` warn if the run's directory
  is inside one, and give the worktree's name. Keep runs in the repository's main working tree or
  outside it.
- **Parallelism and debugging.** `--max-parallelism` (or `EVENWHEN_MAX_PARALLELISM`) limits how many
  conversations are played at once. Judging sends up to 32 calls at a time, from one bounded pool,
  whatever that's set to, unless `judge --max-parallelism` says otherwise. `EVENWHEN_SIMULATED_USER_ATTEMPTS` (default 3) is how
  many times the simulated user's model is asked for one turn before the turn fails.
  `EVENWHEN_DEBUG=1` prints full tracebacks.
