# Installation

Evenwhen needs **Python 3.11 or later** and has four runtime dependencies: `fastapi` and `uvicorn`,
which serve the mocks a scaffolded package runs against until your agent is connected; `websockets`,
which opens a spoken conversation's connection to the agent; and `markdown`, which renders an
interpretation on a results page.

Writing and validating a package, and checking a run's evidence, call no model and need no key. Only
`run` and `judge` call models, through a provider ([Provider setup](#provider-setup)).

## Install

Install into a virtual environment:

```bash
python -m venv .venv && . .venv/bin/activate
pip install git+https://github.com/yakvrz/evenwhen-engine
```

With uv: `uv venv` and `uv pip install git+https://github.com/yakvrz/evenwhen-engine`.

The install has the `evenwhen` command, the library and the skills a coding agent reads. Run every
command on this site from that environment, including the `python` that starts a mock: the mocks
`init` writes import `fastapi`, `uvicorn` and `websockets`.

The optional `voice` extra installs torch, torchaudio, SpeechBrain and transformers, the local models
three rules of the Spoken conversation standard need: `keeps_one_voice` (a speaker encoder),
`speaks_the_calls_language` (a language identification model) and `says_numbers_in_groups` (a speech
recogniser). They run on your machine.

```bash
pip install "evenwhen-engine[voice] @ git+https://github.com/yakvrz/evenwhen-engine"
```

## Verify the install

```bash
evenwhen --help
```

[The quickstart](quickstart.md) continues from here: it scaffolds a package and validates it. Set
`EVENWHEN_DEBUG=1` to print full tracebacks on errors.

## Provider setup

Evenwhen calls its models through an OpenAI-compatible chat-completions endpoint, OpenRouter's by
default, or through Anthropic's API when the base URL is `https://api.anthropic.com/v1`. The model ids
on this site are OpenRouter ids.

A run needs up to two keys:

| Key | What needs it |
|---|---|
| `OPENROUTER_API_KEY` | every `run` and `judge` that calls a model: the simulated user of a text conversation, the judge, the second pass, the brief check and, on a spoken run, the transcriber |
| `OPENAI_API_KEY` | a spoken run, whose simulated user is OpenAI's `gpt-live-1` on a live session for each call. The voice line `init --voice` writes beside its package uses it too, as the agent's side ([Test a voice agent](../guides/voice-agent.md)) |

Put them in a `.env` file in the working directory, which every command reads, or export them:

```bash
export OPENROUTER_API_KEY=sk-...
export OPENAI_API_KEY=sk-...      # for a spoken run
```

A variable already set in the environment wins over the file. The same file can hold the credentials
your package's `registration.json` names.

To use another provider, or to set any model's route, key variable, temperature, token limit,
reasoning effort or timeout, write a profile and pass it to `run` and `judge` with `--profile`:

```toml
[provider]
api_base_url = "https://your-provider.example/v1"
api_key_env = "MY_PROVIDER_KEY"

[judge]
model = "your-provider/judge-model"
```

`[provider]` sets the route and key variable of every model whose own section names none, and its
`env_file` names a file to read in place of `.env`. A spoken run's simulated user keeps OpenAI's route
unless `[simulated_user]` names one. An unknown section or key, or a value of the wrong kind, is
refused before anything is called. [Configuring and measuring the models](../concepts/models-operated.md)
lists every section and key, and the defaults.

The agent isn't reached through the provider: a run reaches it at the address and with the
credentials in `registration.json`, and the agent pays for its own model calls.

## Model roles

| Role | What it does | Default |
|---|---|---|
| Simulated user | plays the person the agent talks to, from the scenario's brief | `google/gemini-3.8-flash`; on a spoken run `gpt-live-1` |
| Judge | reads a rule's statement against the conversation wherever its code calls `judge()` | `openai/gpt-6-luna` |
| Second pass | reads again, on the same prompt, each prompt where the judge gave a flag | `openai/gpt-6.1-terra` at high reasoning effort |
| Brief check | reads each conversation to see whether the simulated user kept to its brief | on for spoken runs, `google/gemini-3.8-flash`; off for text |
| Transcriber | transcribes a call, with each word's times | `microsoft/mai-transcribe-2` |

`--simulated-user-model` and `--judge-model` set the first two on the command line; everything else is
set in the profile. `[second_pass] model = "none"` turns the second pass off.

Before a real run, `--estimate` says what it would cost, with no key. A real run needs `--max-cost`,
the most it may spend in US dollars ([A first run](first-run.md)).
