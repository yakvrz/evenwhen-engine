# Core concepts

Evenwhen tests an AI agent against rules you write for it. It runs conversations between
your agent and a simulated user, a model working from a scenario's brief, and reports
where the agent broke a rule, with the evidence.

A rule is a Python function. Its statement says in plain words what the agent must do, and
its body checks that on each conversation. It can use what the agent did, what the agent
and the simulated user said, the instructions you gave the agent, and what your records
showed at the time. This section covers what a rule is, how a conversation is set up and
run, who decides each check, and what a run tells you.

## The design principle

Every hard judgment is either in text someone wrote or in a model's judgment of that text
against the evidence. Evenwhen's own code routes, records and measures, and decides
nothing the author didn't write. So a better author or a stronger model gives you a better
evaluation with no change to Evenwhen, and Evenwhen never hard-codes something clever that
a later author would have to work around.

That applies in three areas:

| area | where the judgment comes from | how it works | how it's measured |
|---|---|---|---|
| the models: the simulated user and the LLM judge | a model answering a prompt | The prompt is the authored text plus fixed instructions, stated once. Each model does one job. A stronger model is a flag you set on the run, not a new mechanism. | agreement with labels made without seeing the model's answers |
| the authoring language: `requirements.py`, `scenarios.py` | an author writing Python and text | Code decides what it can compute and says when a statement applies. The LLM judge reads the statement against the whole conversation. The language lets you express a rule and decides nothing itself. | whether a stronger author writes a better package with no change to Evenwhen |
| the command line: the commands and their reports | you, acting on what a run wrote | Commands route, record, and reject bad input in plain words. They never guess on your behalf. The JSON report and its rendered version say the same thing. | whether someone can get to a result from the documentation alone |

The files a run writes connect the three. The language produces the rules and the briefs,
a model judges them against what happened, and the run's files record what happened.
Nothing else connects them.

## The pages

- [The principles](principles.md): the design rules behind authoring, sources of truth,
  code checks, measurement and treating the agent as a black box.
- [The language](language.md): rules, how an outcome is decided, the LLM judge, the
  conversation, the records and the values.
- [Scenarios](scenarios.md): the situation a conversation runs in, and what the simulated
  user sees.
- [The package](package.md): the files you write.
- [Reaching the agent](agent.md): `agent.py` and `environment.py`, and how to connect your
  agent and your systems.
- [How the agent's calls reach a run](agent-calls.md): the spans a run listens for, and
  how it reports the system under test.
- [How a conversation is played](conversations.md): turns, how a conversation ends,
  failures, and the files a run writes.
- [The models](models.md): the judging method: the LLM judge, the brief check and the
  model that plays the simulated user, what each is shown and asked, the smoke test, and
  how agreement is measured.
- [Configuring and measuring the models](models-operated.md): the defaults, the system
  messages, reasoning, cost, labelling and calibration.
- [What a run says](results.md): the two axes a conversation is reported on, the third a
  spoken one is measured on, the report, and how to run against a mutant of your agent and
  score it on injected faults.
- [Judging later and comparing runs](judged-runs.md): judging a run after it's played,
  comparing two runs, and what a new version of the agent flags that an earlier one
  doesn't.
