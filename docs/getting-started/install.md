# Installation

Evenwhen needs **Python 3.11 or later** and has four runtime dependencies: `fastapi` and
`uvicorn`, which serve the mocks a scaffolded package runs against until your agent is connected;
`websockets`, which opens a spoken conversation's connection to the agent; and `markdown`, which
renders an interpretation on a results page.

Writing and validating a package, and checking a run's evidence, call no model and need no key.
Running a package's scenarios and judging them call a model through a provider ([Provider
setup](#provider-setup)).

## Install

Install Evenwhen from GitHub into a virtual environment:

```bash
python -m venv .venv && . .venv/bin/activate
pip install git+https://github.com/yakvrz/evenwhen-engine
```

Or, with uv, `uv venv` and `uv pip install git+https://github.com/yakvrz/evenwhen-engine`.

The install has the `evenwhen` command, the library, and the skills a coding agent reads. Your own
package can live anywhere. Run every command on this site from that environment, both the `evenwhen`
command and the `python` that starts a mock: the mocks `init` writes import `fastapi`, `uvicorn` and
`websockets`, which come with the install.

There is one optional extra:

```bash
pip install "evenwhen-engine[voice] @ git+https://github.com/yakvrz/evenwhen-engine"  # the speaker encoder, the language identification model and the speech recogniser, for Spoken conversation's keeps_one_voice, speaks_the_calls_language and says_numbers_in_groups
```

Every command that spends money prices its estimate from a rate card. The built-in table has the
default models and a few others, and your profile's `[rates]` table has your own models
([Profiles](../guides/operations.md#profiles)). The `voice` extra is torch, torchaudio and
SpeechBrain, which compare the agent's voice across a call and identify the language it speaks, on
your machine ([The speaker encoder](../concepts/models-operated.md#the-speaker-encoder), [The
language identification model](../concepts/models-operated.md#the-language-identification-model)).

## Verify the install

Check that the command loads:

```bash
evenwhen --help
```

`evenwhen init order_desk` creates a package that loads, and `evenwhen validate --package order_desk`
checks it without calling a model or contacting anything in `registration.json`. [The
quickstart](quickstart.md) continues from here: it reads the scaffold file by file and validates it.

!!! tip "Debugging"
    Set `EVENWHEN_DEBUG=1` to print full tracebacks on errors.

## Provider setup

Commands that use a model call it through an **OpenAI-compatible** chat-completions endpoint,
OpenRouter's by default, or through Anthropic's own API: a base URL of
`https://api.anthropic.com/v1` calls a Claude model, named the way Anthropic names it
(`claude-opus-5-5`), in the API's own format.

Only two commands can spend money, and both take model flags: `run` and `judge`. With `--estimate`,
either one prices its work and exits without a key. No other command calls a model or needs a key.

A run needs up to two keys, depending on what it plays:

| Key | Which runs need it |
| --- | --- |
| `OPENROUTER_API_KEY` | every run, and every `judge` that calls a model: the simulated user of a text conversation, the judge and the brief check, and on a spoken run the transcriber and the audio judge. A `judge` whose every prompt already has an answer, next to the run or from `--answers`, doesn't need it |
| `OPENAI_API_KEY` | a spoken run: its simulated user is OpenAI's `gpt-live-1`, on its own live session for each call. The voice line `init --voice` writes next to its package also opens a live session with this key. That session is the agent's side, and it's billed outside the estimate ([Test a voice agent](../guides/voice-agent.md#what-a-call-costs)) |

Two environment variables set the provider for every model except a spoken run's simulated user:

| Variable | Default | What it is |
| --- | --- | --- |
| `EVENWHEN_API_KEY_ENV` | `OPENROUTER_API_KEY` | the **name** of the environment variable with your API key, so the key itself never goes in a flag |
| `EVENWHEN_API_BASE_URL` | `https://openrouter.ai/api/v1` | the provider's base URL |

With the defaults, you only need to make your keys available under the default names. You can put
them in a `.env` file in the working directory, as `OPENROUTER_API_KEY=sk-...` and
`OPENAI_API_KEY=sk-...`: every command that uses a model reads that file by default, and
`--env-file PATH` reads another file instead. Or export them:

```bash
export OPENROUTER_API_KEY=sk-...
export OPENAI_API_KEY=sk-...      # for a spoken run
```

A command loads the files `--env-file` gives, otherwise the profile's `env_file`, otherwise `.env`.
Give `--env-file` more than once to keep your application's file, with the key, separate from the
package's settings. A later file overrides an earlier one, a real environment variable overrides
every file, and nothing in any file is printed. Between them, the files must contain the keys and the
credentials `registration.json` names, unless those are exported. The pages on this site keep the
keys in `.env`.

To use a different provider, put its URL and key-variable name in a profile such as `provider.toml`:

```toml
[provider]
api_base_url = "https://your-provider.example/v1"
api_key_env = "MY_PROVIDER_KEY"
```

Export `MY_PROVIDER_KEY` with the key and pass `--profile provider.toml` to each command that uses a
model. An exported `EVENWHEN_API_BASE_URL` is refused: unset it and use the profile or explicit
role-prefixed URL flags instead.

Provider flags on a command override these, and every one of them is role-prefixed:
`--simulated-user-*` for the model that plays the simulated user and `--judge-*` for the judge. There
is no bare `--api-key-env` or `--base-url`. The agent isn't reached through the provider: a run reaches
it at the address and with the credentials in `registration.json`.

**The model ids on every page of this site are OpenRouter ids.** With a different provider, put that
provider's own ids in a profile's `[models]` block and point its `[provider]` at that provider's base
URL and key variable.

## Model roles

By default a run calls models in these roles: the simulated user, which plays the person the agent
talks to, from the scenario's `brief`; the judge, which reads each rule against the whole conversation
when its code reaches `judge()`; and, on a spoken run, the transcriber.

Two more are off unless you name a model. The brief check reads each judged conversation to see whether
the simulated user kept to its brief and, if not, whether the conversation still reached the situation
its brief is built around. The audio judge is required if a package gives a rule `RECORDING`. [The
models a run calls](../concepts/models-operated.md#the-models-a-run-calls) has all of them in one table:
what each does, its flag, and its default model.

**The agent**, the system under test, answers with whatever model runs behind it. `--agent-version
VERSION` is the agent version a run records: its model, its settings, the backend it reaches and any
substitutes. Every report says who decided each result: code, or the model that gave the answer. No
model answers a tool call: your agent calls its own tools against your systems, and each call reaches
the run in the spans the agent exports to it. The package's set-up hook creates test accounts there,
from what each scenario's `parameters` say.

A **profile** declares all of this in one file, the provider, the model for each role and rates, passed
as `--profile <file>`. This one names the defaults, so put your own models in their place:

```toml
[provider]
api_base_url = "https://openrouter.ai/api/v1"
api_key_env = "OPENROUTER_API_KEY"
env_file = ".env"

[models]
simulated_user = "google/gemini-3.8-flash"
judge = "openai/gpt-6-luna"
```

Only `run` and `judge` take a profile. Every other command rejects the flag. A profile with a typo fails
before anything is spent, and an explicit flag still overrides it.

See [Operations](../guides/operations.md) for what each role needs, the full table of flags and
environment variables, and the order they're resolved in: flag, then environment, then fallback.

## Verify access

You won't know your provider access works until a model call succeeds: validation and estimates make no
model calls. [A first run](first-run.md) estimates a run of the scaffolded package, records a budget, and
runs it.

!!! tip "Parallelism"
    `EVENWHEN_MAX_PARALLELISM` caps concurrent conversations.
