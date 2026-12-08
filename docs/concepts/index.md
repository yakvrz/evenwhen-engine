# Core concepts

Evenwhen tests an AI agent against rules you write for it. It plays conversations between
your agent and a simulated user, a model working from a scenario's brief, and reports
where the agent broke a rule, with the evidence.

A rule is a Python function. Its statement says in plain words what the agent must do, and
its body checks that on each conversation, using what the agent did, what the agent and
the simulated user said, the instructions you gave the agent, and what your records showed
at the time.

## The design principle

Every hard judgment is either in text someone wrote or in a model's judgment of that text
against the evidence. Evenwhen's own code routes, records and measures, and decides
nothing the author didn't write. A better author or a stronger model gives you a better
evaluation with no change to Evenwhen.

| area | where the judgment comes from | how it works | how it's measured |
|---|---|---|---|
| the models: the simulated user and the LLM judge | a model answering a prompt | The prompt is the authored text plus fixed instructions. Each model does one job. A stronger model is a setting on the run, not a new mechanism. | agreement with a person's labels (`calibrate`) |
| the authoring language: `requirements.py`, `scenarios.py` | an author writing Python and text | Code decides what it can compute and says when a statement applies. The LLM judge reads the statement against the whole conversation. | whether a stronger author writes a better package with no change to Evenwhen |
| the command line | you, acting on what a run wrote | Commands route, record, and reject bad input in plain words. They never guess on your behalf. | whether someone can get to a result from the documentation alone |

## The pages

- [The principles](principles.md): the design rules behind authoring, sources of truth,
  code checks, measurement and treating the agent as a black box.
- [The language](language.md): rules, how an outcome is decided, the LLM judge, the
  conversation, the records and the values.
- [Scenarios](scenarios.md): the situation a conversation runs in, and what the simulated
  user sees.
- [The package](package.md): the files you write.
- [Reaching the agent](agent.md): `registration.json`, `agent.py` and `environment.py`.
- [How the agent's calls reach a run](agent-calls.md): the spans a run listens for.
- [How a conversation is played](conversations.md): turns, how a conversation ends,
  failures, and the files a run writes.
- [The models](models.md): what the LLM judge, the brief check and the simulated user are
  shown and asked, and the smoke test.
- [Configuring and measuring the models](models-operated.md): the defaults, the profile,
  cost and calibration.
- [What a run says](results.md): the report and what each result means.
- [Judging later and comparing runs](judged-runs.md): judging a recorded run, comparing two
  runs, and the flags a new version of the agent has that an earlier one doesn't.
