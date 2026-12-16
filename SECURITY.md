# Security

Report a vulnerability privately, through GitHub's private vulnerability
reporting on this repository (Security → Report a vulnerability), never in a
public issue. Say which command and which artifact, and what an annotator of the
run could do with it.

What Evenwhen handles that is worth a report:

- the model provider's keys, read from the environment variables the profile's
  `api_key_env` settings name (`OPENROUTER_API_KEY` by default), or from the
  file its `env_file` names (`.env` by default), and never written into a run
  directory: a run that records one is a defect. The same file may hold the
  variables a package reads, such as a staging token, which Evenwhen loads into
  the environment for the package and does not record;
- what a package's `snapshot` returns, which a run stores in `snapshots.jsonl`
  and `snapshots/`: the operator's data, at rest in the run directory. The
  plan and every conversation's row keep the account verbatim, so it holds ids
  only, never a credential;
- a package's Python files — `agent.py`, `environment.py`, `requirements.py`
  and `scenarios.py` — which Evenwhen imports and runs with the process's
  full privileges; `agent.py` and `environment.py` are the operator's code,
  holding whatever access to the agent and the operator's systems the
  operator gives them;
- the receiver a run holds for the spans the agent exports, for a package that
  declares `TOOLS`: an OTLP/HTTP endpoint on `127.0.0.1` only, at the port the
  profile's `otlp_port` names (4319 by default), for the length of the run. It keeps
  only spans under a trace id a turn of the run was sent under, refuses what
  it cannot read, and refuses a request larger than 16 MiB, or than 64 MiB
  once inflated.

Evenwhen collects nothing: the only network calls it makes are to the model
provider you configure, and to the addresses a package's `registration.json`
names. A package's `agent.py` and `environment.py` make their own calls, to the
agent and the systems they are written for.
