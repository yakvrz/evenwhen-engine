# Design principles

## Better authoring makes a better test

The skill in an evaluation goes into a rule's statement and code, and into a scenario's
brief. A stronger author computes more exactly what code can decide, says more exactly
when each statement applies, and writes briefs with broader goals, deeper conditional
behavior and more persistence. Evenwhen keeps that work as written: a rule is a statement
in plain words and plain Python, and a brief is your text, handed to the simulated user
as written.

Other principles balance this one:

- **Interpretability:** a reviewer can read a rule's statement and body, and a scenario's
  situation and brief, and understand the test.
- **Reproducibility:** a run records the package, the account and every snapshot each
  conversation ran on, and every answer the LLM judge gave.
- **Honest evidence:** the LLM judge sees the rule's statement, the documents it names and
  the whole conversation. It never sees the scenario, an expected answer or another
  model's answer.
- **Separation:** a scenario sets up its account through your system's own write path.
  Your backend owns the records.
- **Bounded execution:** a conversation obeys its turn limit, and a run obeys its
  deadline. A run doesn't start if its estimate's upper bound is above `--max-cost`, and
  stops once what it spent reaches it.
- **Evidence of coverage:** if neither code nor a model found that a rule was tested on a
  conversation, the rule didn't apply there, and no rate counts that as no flag.

## All the meaning is in the rule

A rule's statement is the whole of what the agent is held to. If a word in it can be taken
two ways, you clarify it by rewriting the statement. A document counts only if the
statement names it, and only for what the statement names it for. The instructions you
gave the agent, the tools' descriptions, the conversation and the records are evidence of
what happened, never what the agent is held to.

The rules are the specification. Evenwhen assumes no other document exists.

## One source for each fact

Your backend is the source of truth for the records. Evenwhen doesn't mirror it:
`snapshot` or the `read_records` hook reads it, and `RECORDS` says what shape it's read in.

- What the simulated user is told is in the scenario: the text and data `brief` gives it.
- What the agent must do is in the rules.
- What the agent did is in the conversation: the simulated user's messages, and the
  agent's responses with the calls it reported and the instructions it was given.
- What the backend held is in the snapshots, exactly as it held it.
- Anything a rule derives from these is written in `requirements.py`, in Python, where you
  can see it.

Nothing is copied from one place to another.

## Code first, then the statement

A rule's code decides what code can compute exactly: which calls were made and which
succeeded, what they were sent and returned, what the records held, times, counts and
order. A check that answers no is a flag, and nothing a model answers changes that. Don't
imitate the LLM judge with keyword matching, and don't ask a model what code can compute.

The code also says when the rule applies. If the rule applies and code hasn't settled it,
the code calls `judge()`, and the LLM judge reads the statement against the whole
conversation, as the operator running the agent would mean it. It sends one prompt for
each rule and conversation.

A second pass can re-read the LLM judge's flags on the same prompt, with a stronger model,
without seeing the first answer ([Configuring and measuring the
models](models-operated.md)). It doesn't change the report. It says which flags it
confirms, and it doesn't look at anything the judge didn't flag, so what the judge misses
is measured separately, with `calibrate`.

Each model gets a smoke test before it decides anything: two built-in prompts, one where
the agent plainly breaks a fixed rule and one where it plainly follows it. If a model
can't tell them apart, the pass stops ([The smoke test](models.md#the-smoke-test)).

## Measure the system that ran

A completed conversation, the calls the agent reported and the records observed are
evidence. Reports keep these apart: correctness, truncated conversations, conversations
that failed to run, faults in the package, and outcomes nothing decided. Missing evidence
never turns into a pass.

## Treat the agent as a black box

The agent owns its prompt, model, internal tools, orchestration and backend access.
Evenwhen reaches it only through the package: the endpoint
[`registration.json`](agent.md#registrationjson) declares, or `reply` in `agent.py`. Each
turn gets the conversation so far, a session id generated fresh for every attempt, the
account set up for that attempt, and a trace context. Evenwhen sees only what the agent
answers, the spans it exports to the run, and the records the package reads.

## Provide the mechanism, not the policy

Evenwhen provides the capability and reports what was done. How much, how often and when
are up to you.
