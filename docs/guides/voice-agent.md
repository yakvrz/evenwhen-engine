# Test a voice agent

Evenwhen tests a voice agent by calling it. Each conversation is one call: the run opens a websocket
to the agent, puts a live speech model on the other end to play the simulated user the scenario's
brief describes, records both sides, and judges the recording against the package's rules. This page
takes an agent from its endpoint to a page of results.

## What you need

| What | For |
|---|---|
| The agent, on a websocket that speaks Evenwhen's voice channel | the calls |
| A package: what the agent must do, the situations to call it in, and how it's reached | what's tested |
| `OPENAI_API_KEY` | the simulated user: OpenAI's `gpt-live-1`, on its own live session for each call; and the voice line `init --voice` writes, whose own session is billed outside the estimate ([What a call costs](#what-a-call-costs)) |
| `OPENROUTER_API_KEY` | the transcriber for each recording, the judge and the brief check |
| An audio judge, `--audio-judge-model` | a rule of your own given `RECORDING`, or one taken from Spoken conversation 10 or earlier. No rule of Spoken conversation 11 needs one. A run with such a rule is refused without one, and there's no default ([The audio judge](../concepts/models-operated.md#the-audio-judge)) |
| The `voice` extra | Spoken conversation's `keeps_one_voice` and `speaks_the_calls_language`, which compare the agent's voice across the call and identify the language it speaks, on your machine; and, from version 10, its `says_numbers_in_groups`, which hears how the agent said each number of four or more digits ([The speaker encoder](../concepts/models-operated.md#the-speaker-encoder), [The language identification model](../concepts/models-operated.md#the-language-identification-model), [The speech recogniser](../concepts/models-operated.md#the-speech-recogniser)) |

Keep the keys in a `.env` file in the directory you run from, next to the variables the package
reads for the agent's address and credential, or point to the file with `--env-file` ([Provider
setup](../getting-started/install.md#provider-setup)). Evenwhen reads them and never prints them.

## The agent's side

Each call is one websocket, which Evenwhen opens to the address the package gives, with the headers
it declares. On it:

| Step | What's sent |
|---|---|
| The call's details | If the package lists parameters for the call, Evenwhen's first frame is text, `{"type": "start", "parameters": {...}}`: the details of the conversation's account the package lists, such as whom the agent calls. The agent reads it before anything else |
| Ready | The agent sends `{"type": "ready", "clock": <its Unix time>, "encoding": "pcm16", "sample_rate": 24000}`, giving its audio format: PCM at 8, 16, 24 or 48 kHz, or G.711 μ-law or A-law at 8 kHz. The call starts when this arrives |
| Audio | Both ways, binary frames of 20 milliseconds in that format (960 bytes for PCM at 24 kHz, 160 for G.711; [`speaks`](../concepts/agent.md#speaks) gives every size), in real time until the call ends: the simulated user's side, silence included, to the agent, and the agent's speech back |
| Reports | Optional text frames from the agent: `{"type": "call", "name", "arguments", "result", "error", "at"}` for each tool call it makes, with `"error"` if the call failed; `{"type": "instructions", "text", "at"}` for the instructions it runs under; `{"type": "clear"}` when it's interrupted, to drop what hasn't played; and `{"type": "done"}` to end the call, as a normal close does. If an agent reports no calls, they're read from its spans |

[`speaks`](../concepts/agent.md#speaks) describes the whole channel: the formats, the clock, each
frame, and what fails a call. The engine calls the agent over this websocket only. A run refuses a
phone number, `tel:+12025550123`, or a SIP address, `sip:agent@example.com`, in the endpoint's
variable.

## The package

A package is a directory of files ([The package](../concepts/package.md)). `evenwhen init
<package> --voice` writes one to start from: an order agent reached on a call, and next to it mocks
of the agent's systems, its test hooks and a voice agent to call, which also shows how to write a
bridge to this channel. `evenwhen validate --package <package>` checks a package with no model and
no call, and tells you what's malformed. The skills `evenwhen skills` writes teach a coding agent to
write and run one ([Skills](assisted-authoring.md#skills)).

| File | Contains |
|---|---|
| `registration.json` | How the agent and your systems are reached: the agent's websocket, and the test hooks that set up each call's account and read its records |
| `agent.py` | The agent's tools in `TOOLS`, the words the texts use for the two sides, and `AGENT_OPENS` |
| `environment.py` | `RECORDS`, the JSON Schema of what the read-records hook returns |
| `scenarios.py` | The situations: each one's `parameters` for the set-up hook, its brief, telling the simulated user who they are and what to do, in the second person, and the manners they may speak in (`MANNERS`) |
| `requirements.py` | What the agent must do: each rule's statement in plain words, and code for what's exact, such as the times of the call's turns |

**Ready-made rules.** Before writing a rule about the call itself, look at the standards: sets of
ready-made rules Evenwhen publishes, which apply only to a package that takes them. Spoken
conversation has rules for what every call shares: who speaks when, silences, pace and keeping one
voice. `evenwhen standards` lists the standards and their current versions, and `evenwhen standards
"Spoken conversation" <version>` gives each rule's sentence and parameters. Take the ones whose
sentence states something you hold the agent to in `requirements.py`, and set every parameter
the rules you take leave open, since none has a default ([Standards](../reference/standards.md)):

```python
standard(
    "Spoken conversation",
    11,
    rules=(
        "speaks_first_on_a_call_it_answers",
        "answers_in_time",
        "leaves_no_long_silence",
        "says_it_is_working_before_going_quiet",
    ),
    parameters={
        "first_words_within": 3,
        "answers_within": 3,
        "longest_silence": 8,
        "acts_quietly_up_to": 3,
    },
)
```

The four values are seconds: how soon after the call connects the agent speaks, the longest
silence before it answers a turn, the longest silence while it holds the floor, and how long it
may take to act before it has to say it is working.
Code decides `speaks_the_calls_language`, `keeps_one_voice` and `says_numbers_in_groups` from the
call's recording, on your machine with the `voice` extra; a call whose recording doesn't settle one
comes to can't tell, and the report says what was measured. Code decides the others from the call's
timing, the judge reads them on the transcript, or both. Up to Spoken conversation 10, the voice and
language rules hand what code can't settle to an audio judge, whose answers are experimental.

`registration.json` declares the voice endpoint with `"kind": "voice"`, and the hooks a chat agent
has ([Register your agent](../getting-started/register-your-agent.md)):

```json
{
  "agent": {
    "kind": "voice",
    "url": "wss://staging.example.com/v1/voice",
    "session_header": "X-Session-Id",
    "account_parameters": {"caller_name": "name", "member_id": "member"},
    "headers": {"Authorization": "AGENT_AUTHORIZATION"}
  },
  "set_up": {"url": "https://staging.example.com/hooks/set-up", "credential": "HOOKS_TOKEN"},
  "read_records": {"url": "https://staging.example.com/hooks/read-records",
                   "credential": "HOOKS_TOKEN"},
  "tear_down": {"url": "https://staging.example.com/hooks/tear-down", "credential": "HOOKS_TOKEN"}
}
```

| Field | What it says |
|---|---|
| `url` | the agent's `wss://` address, or `ws://` on this machine |
| `session_header` | the header the conversation's session ID goes in, so the agent can tell one call from another |
| `account_parameters` | each parameter of the start message, and the account field it takes its value from |
| `headers` | each header that carries a credential, by the variable with its whole value, such as `Bearer …` |
| `set_up`, `read_records`, `tear_down` | the test hooks. `set_up` gets the scenario's `parameters` before the call and answers with the account; `read_records` is read at the start, after each of the agent's utterances and at the end; `tear_down`, if declared, removes the account after the call |

`account_headers`, `turn_silence` and `done_after_silence` are optional too ([A voice
agent](../concepts/agent.md#a-voice-agent)). `agent.py` has `TOOLS`, the agent's tools as
function-calling schemas, which `evenwhen tools` writes from a file your agent's framework already
has ([Tools](../concepts/agent.md#tools)), and `AGENT_OPENS = True` if the agent speaks first, as one
that answers a call greets its caller. Leave it out if the simulated user speaks first, like someone
who picks up a call the agent placed and says "Hello?" A package that also reaches the agent on chat,
where the customer writes first, leaves `AGENT_OPENS` out and gives `voice_endpoint` `agent_opens=True`
instead ([`speaks`](../concepts/agent.md#speaks)).

**In Python instead.** A package with no `registration.json` declares the same endpoint as `speaks
= voice_endpoint(...)` in `agent.py`, its address in an environment variable, and creates and reads
each call's account with `create_account` and `snapshot` in `environment.py`
([`speaks`](../concepts/agent.md#speaks), [`environment.py`](../concepts/agent.md#environmentpy)).
If the run can't reach an agent's systems, that's the way to judge the agent on what it says and the
calls it reports: `create_account` returns the call's details, and `snapshot` returns what the
account contains.

## A first call

With the agent and its systems running, check that the package can reach them, then estimate one call
of one scenario, record your approval of the spend, and place the call:

```bash
evenwhen validate --package <package> --connect
evenwhen run --package <package> --agent-version <version> --scenarios <scenario> \
  --out-dir .evenwhen/runs/<package>/first --estimate
evenwhen budget --out .evenwhen/runs/<package>/first.budget.json \
  --approved-usd <at least what the estimate reserves> --scope "<the question the run answers>"
evenwhen run --package <package> --agent-version <version> --scenarios <scenario> \
  --out-dir .evenwhen/runs/<package>/first --budget .evenwhen/runs/<package>/first.budget.json
```

`validate --connect` runs everything `validate` runs, then contacts each system once, as a run
would. It sets up the first scenario's account through the set-up hook, or `environment.py`, opens
the agent's channel, sends the start message if the endpoint lists parameters, waits for `ready`
and shows the audio format it gives, sends a few seconds of silence and says whether any of the
agent's audio arrived, closes the channel the way a run closes it, reads the records, and tears the
attempt down, through the tear-down hook if there is one. For a package that also declares `reply`,
it checks chat the same way, in a row of its own, and `--connect call` checks the call alone. It
stops at the first step that fails and
gives the error a run would give: an address that can't be reached, a channel that doesn't open, a
`ready` that never comes or gives a format that doesn't exist. Evenwhen calls no model, opens no
live session of its own and needs no budget. The agent's side may call its own models, which you pay for, as on a run.
The estimate needs no key and spends nothing.

| Flag | Sets |
|---|---|
| `--agent-version` | the agent version, recorded on the run: its model, its settings and the backend it reaches |
| `--per-scenario N` | N calls of each scenario, each on a new account |
| `--max-parallelism N` | how many calls are placed at once, which should be no more than the agent can take. Model providers also cap how many live sessions run at once, the agent's and Evenwhen's: a call whose channel doesn't open while other calls are under way says so, and a lower `--max-parallelism` plays fewer at once |
| `--max-call-seconds S` | the longest a call may last, 600 seconds by default. A call it truncates is judged on what came before the cut ([A truncated conversation](../concepts/results.md#a-truncated-conversation)), and a lower limit lowers what the run reserves |

The estimate says what the run costs in model calls: the likely cost, what a budget must cover, and
the upper bound. For the package `evenwhen init --voice` writes, one call of
each scenario:

```text
model cost: likely $0.4788, and a budget must cover $0.9698: Evenwhen's model calls on your provider keys, which --budget limits. The agent's own model calls aren't included
model cost upper bound: $10.0201. This isn't a forecast, and a budget doesn't have to cover it: it assumes every attempt's call lasting --max-call-seconds, and every possible model call, at its model's most expensive route, with its reply at the token limit
```

Approve at least what the model cost line says a budget must cover. Its upper bound assumes every
call, and every call placed again after a failure, lasts the whole `--max-call-seconds`, and every
model's reply runs to its token limit. No run comes near it, and a budget doesn't have to cover it.

[A first run](../getting-started/first-run.md) explains the estimate and the budget, and
[`run`](../reference/cli.md) covers every flag.

## The results

```bash
evenwhen report .evenwhen/runs/<package>/first --out results
```

`results/report.html` opens from disk in any browser, with no network. It has the results rule by
rule and, for each call, its recording, the transcript with each turn's time and the agent's tool
calls, each flag marked where it was said, how the call ended, whether the simulated user followed
its brief, and the call's speech metrics. The recordings are under `results/audio/`, so zip the
folder to send it. [The report](../concepts/results.md#the-report) explains each section.

The run's own directory keeps the evidence the page is made from: `report.md`, the same report;
`recordings/`, one WAV track for each side of each call; and the call logs of every model it used
([Judging later and comparing runs](../concepts/judged-runs.md)).

## What a call costs

This is what a call costs in model calls, which `--budget` limits. The estimate prices each call before it's placed, from its roles' rates:

| Role | Billed by | Built-in rate |
|---|---|---|
| The simulated user, `gpt-live-1` | each second the session is open, about as long as the call | $0.05 a minute |
| The transcriber, `microsoft/mai-transcribe-2` | each second of each of the call's two tracks | $0.10 an hour of track |
| The judge | a prompt for each rule that calls `judge()` on the call | by tokens |
| The audio judge, `--audio-judge-model` | a prompt for each rule given `RECORDING` that calls `judge()` on the call, sent with the recording | by tokens |
| The brief check, on by default for a call; `--brief-check-model none` turns it off | a prompt for each call | by tokens |

The agent's turns run on your infrastructure, so they're counted and never priced. [The
ledger](operations.md#the-ledger) explains how each role's spend is recorded.

The voice line `init --voice` writes next to its package takes the place of your agent, so its spend
is on the agent's side and never in the estimate. Each call opens its own live session on GPT-Live-1
with your `OPENAI_API_KEY`, billed to that key at about $0.05 a minute of call, the built-in rate
for `gpt-live-1`.
