# Test a voice agent

Evenwhen tests a voice agent by calling it. Each conversation is one call: the run opens a websocket
to the agent, puts a live speech model on the other end to play the simulated user the scenario's
brief describes, records both sides, transcribes the recording, and judges the call against the
package's rules. This page takes an agent from its endpoint to a page of results.

## What you need

| What | For |
|---|---|
| The agent, on a websocket that speaks Evenwhen's voice channel | the calls |
| A package: what the agent must do, the situations to call it in, and how it's reached | what's tested |
| `OPENAI_API_KEY` | the simulated user: OpenAI's `gpt-live-1`, one live session per call; and the voice line `init --voice` writes, whose own session is billed outside the estimate ([What a call costs](#what-a-call-costs)) |
| `OPENROUTER_API_KEY` | the transcriber, the judge and the brief check |
| The `voice` extra, `pip install "evenwhen[voice] @ git+https://github.com/yakvrz/evenwhen-engine"` | Spoken conversation's `keeps_one_voice`, `speaks_the_calls_language` and `says_numbers_in_groups`, which compare the agent's voice across the call, identify the language it speaks, and hear how it said each long number, on your machine ([The speaker encoder](../concepts/models-operated.md#the-speaker-encoder), [The language identification model](../concepts/models-operated.md#the-language-identification-model), [The speech recogniser](../concepts/models-operated.md#the-speech-recogniser)) |

Keep the keys in a `.env` file in the directory you run from, next to the variables the package
reads for the agent's address and credential, or name another file with `env_file` under
`[provider]` in a profile ([Provider setup](../getting-started/install.md#provider-setup)). Evenwhen
reads them and never prints them.

## The agent's side

Each call is one websocket, which Evenwhen opens to the address the package gives, with the headers
it declares. On it:

| Step | What's sent |
|---|---|
| The call's details | If the package lists parameters for the call, Evenwhen's first frame is text, `{"type": "start", "parameters": {...}}`: the details of the conversation's account the package lists, such as whom the agent calls |
| Ready | The agent sends `{"type": "ready", "clock": <its Unix time>, "encoding": "pcm16", "sample_rate": 24000}`, giving its audio format: PCM at 8, 16, 24 or 48 kHz, or G.711 μ-law or A-law at 8 kHz. The call starts when this arrives |
| Audio | Both ways, binary frames of 20 milliseconds in that format (960 bytes for PCM at 24 kHz, 160 for G.711), in real time until the call ends: the simulated user's side, silence included, to the agent, and the agent's speech back |
| Reports | Optional text frames from the agent: `{"type": "call", "name", "arguments", "result", "error", "at"}` for each tool call, with `"error"` if it failed; `{"type": "instructions", "text", "at"}` for the instructions it runs under; `{"type": "clear"}` when it's interrupted, to drop what hasn't played; and `{"type": "done"}` to end the call, as a normal close does. If an agent reports no calls, they're read from its spans |

[`speaks`](../concepts/agent.md#speaks) describes the whole channel: the formats, the clock, each
frame, and what fails a call. Evenwhen calls the agent over this websocket only: a phone number
(`tel:+12025550123`) or a SIP address (`sip:agent@example.com`) as the endpoint is refused.

## The package

A package is a directory of files ([The package](../concepts/package.md)). `evenwhen init <package>
--voice` writes one to start from: an order agent reached on a call, and next to it mocks of the
agent's systems, its test hooks and a voice line to call, which also shows how to write a bridge to
this channel. `evenwhen validate --package <package>` checks a package with no model and no call.
The skills `evenwhen skills` writes teach a coding agent to write and run one
([Skills](assisted-authoring.md#skills)).

| File | Contains |
|---|---|
| `registration.json` | How the agent and your systems are reached: the agent's websocket, and the test hooks that set up each call's account and read its records |
| `agent.py` | The agent's tools in `TOOLS`, the words the texts use for the two sides, and `AGENT_OPENS` |
| `environment.py` | `RECORDS`, the JSON Schema of what the read-records hook returns |
| `scenarios.py` | The situations: each one's `parameters` for the set-up hook, its brief, and the manners the simulated user may speak in (`MANNERS`) |
| `requirements.py` | What the agent must do: each rule's statement in plain words, and code for what's exact, such as the times of the call's turns |

**Ready-made rules.** Before writing a rule about the call itself, look at the Spoken conversation
standard: ready-made rules for what every call shares, such as who speaks when, silences, pace and
keeping one voice. `evenwhen standards "Spoken conversation" 1` gives each rule's sentence and
parameters. Take the ones you hold the agent to in `requirements.py`, and set every parameter they
leave open, since none has a default ([Standards](../reference/standards.md)):

```python
standard(
    "Spoken conversation",
    1,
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

The four values are seconds: how soon after the call connects the agent speaks, the longest silence
before it answers a turn, the longest silence while it holds the floor, and how long it may take to
act before it has to say it's working. Code decides `speaks_the_calls_language`, `keeps_one_voice`
and `says_numbers_in_groups` from the call's recording, with the `voice` extra; a recording that
doesn't settle one comes to can't tell, and the report says what was measured. The other rules are
decided by code from the call's timing, by the judge on the transcript, or both.

`registration.json` declares the voice endpoint with `"kind": "voice"`, and the same hooks a chat
agent has ([Register your agent](../getting-started/register-your-agent.md)):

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
| `headers` | each header that carries a credential, by the variable holding its whole value, such as `Bearer …` |
| `set_up`, `read_records`, `tear_down` | the test hooks. `set_up` gets the scenario's `parameters` before the call and answers with the account; `read_records` is read at the start, after each of the agent's utterances and at the end; `tear_down`, if declared, removes the account after the call |

`account_headers`, `turn_silence` and `done_after_silence` are optional ([A voice
agent](../concepts/agent.md#a-voice-agent)). `agent.py` has `TOOLS`, which `evenwhen tools` writes
from a file your agent's framework already has ([Tools](../concepts/agent.md#tools)), and
`AGENT_OPENS = True` if the agent speaks first, as one that answers a call greets its caller. Leave
it out if the simulated user speaks first, like someone who picks up a call the agent placed. A
package that also reaches the agent on chat, where the customer writes first, leaves `AGENT_OPENS`
out and gives `voice_endpoint` `agent_opens=True` instead ([`speaks`](../concepts/agent.md#speaks)).

**In Python instead.** A package with no `registration.json` declares the same endpoint as `speaks
= voice_endpoint(...)` in `agent.py`, and creates and reads each call's account with
`create_account` and `snapshot` in `environment.py` ([`environment.py`](../concepts/agent.md#environmentpy)).
If a run can't reach the agent's systems, that's how to judge the agent on what it says and the
calls it reports: `create_account` returns the call's details, and `snapshot` what the account
holds.

## A first call

With the agent and its systems running, check that the package reaches them, estimate one call of
one scenario, and place the call:

```bash
evenwhen validate --package <package> --connect
evenwhen run --package <package> --agent-version <version> --scenarios <scenario> \
  --out-dir .evenwhen/runs/<package>/first --estimate
evenwhen run --package <package> --agent-version <version> --scenarios <scenario> \
  --out-dir .evenwhen/runs/<package>/first --max-cost <at least the high figure>
```

`validate --connect` sets up the first scenario's account, opens the agent's channel, sends the
start message if the endpoint lists parameters, waits for `ready` and shows the audio format it
gives, sends a few seconds of silence and says whether any of the agent's audio came back, closes
the channel, reads the records, and removes the account through the tear-down hook if there is one.
A package that also declares `reply` gets a chat row too; `--connect call` checks the call alone. It
stops at the first step that fails, with the error a run would give. Evenwhen calls no model and
opens no live session of its own; the agent's side may call its own models, on your account.

| Option | Sets |
|---|---|
| `--agent-version` | the name of the agent version, recorded on the run |
| `--per-scenario N` | N calls of each scenario, each on a new account |
| `--max-parallelism N` | how many calls are placed at once; keep it within what the agent can take. Providers also cap how many live sessions run at once: a call whose channel doesn't open while others are under way says so |
| `--max-call-seconds S` | the longest a call may last, 600 seconds by default. A call it cuts short is judged on what came before ([A truncated conversation](../concepts/results.md#a-truncated-conversation)), and a limit below the estimate's call length lowers the estimate |
| `--voice NAME` | the simulated user's voice, as its model names it, `marin` by default |

The estimate needs no key and spends nothing. For the package `evenwhen init --voice` writes, one
call of each scenario:

```text
2 conversations to play

                 likely     high
  playing       $0.1717  $0.3563
  transcribing  $0.0114  $0.0210
  judging       $0.0028  $0.0053
  brief check   $0.0098  $0.0216
  second pass   $0.0104  $0.0312
  total         $0.2062  $0.4353

The high figure allows for billed costs running as far above the likely figure as they did on 9 in 10 recorded runs, for longer calls and conversations played again, and for twice the likely number of flags in the second pass. --max-cost must be at least the high figure, and the command stops when what it has spent reaches --max-cost. Neither figure includes the agent's own model calls.
```

`playing` is the simulated user's live sessions. `--max-cost` must be at least the high figure, or
the run refuses to start. Once started, the run stops when it has spent `--max-cost`, so it never
spends more ([A first run](../getting-started/first-run.md)).

The transcriber and the brief check are set in a profile passed with `--profile`, under
`[transcriber]` and `[brief_check]`; `[brief_check] model = "none"` turns the brief check off
([Configuring and measuring the models](../concepts/models-operated.md)).

## The results

```bash
evenwhen report .evenwhen/runs/<package>/first --out results
```

`results/report.html` opens from disk in any browser, with no network. It has the results rule by
rule and, for each call, its recording, the transcript with each turn's time and the agent's tool
calls, each flag marked where it was said, how the call ended, whether the simulated user followed
its brief, and the call's speech metrics. The recordings are under `results/audio/`, so zip the
folder to send it ([The report](../concepts/results.md#the-report)).

The run's own directory keeps the evidence the page is made from: `report.md`, `recordings/` with
one WAV track for each side of each call, and the call logs of every model it used.

## What a call costs

The estimate prices each call before it's placed, from each role's rate:

| Role | Billed by | Built-in rate |
|---|---|---|
| The simulated user, `gpt-live-1` | each second the session is open, about as long as the call | $0.05 a minute |
| The transcriber, `microsoft/mai-transcribe-2` | each second of each of the call's two tracks | $0.10 an hour of track |
| The judge | a prompt for each rule that calls `judge()` on the call | by tokens |
| The brief check | a prompt for each call | by tokens |
| The second pass | a prompt for each flag from the judge | by tokens |

The agent's turns run on your infrastructure, so they're counted and never priced. `evenwhen show
<run> --cost` gives each stage's tokens and cost after the run.

The voice line `init --voice` writes next to its package stands in for your agent, so its spend is
on the agent's side and never in the estimate. Each call opens its own live session on `gpt-live-1`
with your `OPENAI_API_KEY`, at about $0.05 a minute of call.
