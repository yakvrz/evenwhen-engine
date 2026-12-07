# Design principles

## Better authoring makes a better test

The skill in an evaluation goes into a rule's statement and code, and into a scenario's
brief. A stronger author computes more exactly what code can decide, says more exactly
when each statement applies, and writes briefs with broader goals, deeper conditional
behavior, more varied language and more persistence. Evenwhen preserves that work instead
of flattening it into a fixed form: a rule is a statement in plain words and plain Python,
and a brief is your text, handed to the simulated user as written.

Other principles balance this one:

- **Interpretability:** a reviewer can read a rule's statement and body, and a scenario's
  situation and brief, and understand the test.
- **Reproducibility:** a run records the package, the account and every snapshot each
  conversation ran on, and every answer the LLM judge gave.
- **Honest evidence:** the LLM judge sees the rule, its statement, the documents it names
  and the whole conversation. It never sees the scenario, an expected answer or another
  model's answer.
- **Separation:** a scenario's body sets up its account through the package's own
  operations, using your system's own write path. Your backend owns the records.
- **Bounded execution:** a conversation obeys its turn limit, and a run obeys its
  deadline. Spend is bounded before a run starts, by an estimate made before the first
  provider call.
- **Evidence of coverage:** if neither code nor a model found that a rule was tested on a
  conversation, the rule didn't apply there, and no rate counts that as no flag.

## All the meaning is in the rule

Everything else in a prompt only shows what happened. A rule's statement is the whole of
what the agent is held to, and if a word in it can be taken two ways, you clarify it by
rewriting the statement. A document counts in a prompt only if the statement names it, and
only for what the statement names it for. The instructions you gave the agent, the tools'
descriptions, the conversation and the records are evidence of what happened, never what
the agent is held to.

The rules are the specification. Evenwhen assumes no other document exists.

## One source for each fact

Your backend is the source of truth for the records. Evenwhen doesn't mirror it in
catalogs, entities, effects or transition rules: `snapshot` reads it, and `RECORDS` says
what shape it's read in.

Each fact has one place:

- What the simulated user is told is in the scenario: the text and the data `brief` gives
  it.
- What the agent must do is in the rules. Each states it in plain words, and its body says
  what code decides and when the statement applies.
- What the agent did is in the conversation: the simulated user's messages, and the
  agent's responses with the calls it reported and the instructions it was given.
- What the backend held is in the snapshots, exactly as it held it.
- Anything a rule derives from these is written in `requirements.py`, in Python, where you
  can see it.

The same goes for each fact a rule uses. What someone the agent hears asserts (the
simulated user's messages, the tools' results, your instructions) is in the conversation.
What your systems hold is in the records. What you require is in the rule, its statement
and code, and in the references its statement names. Common knowledge is in how the
statement is understood, or in code. Nothing is copied from one place to another.

## Code first, then the statement

A rule's code decides what code can compute exactly: which calls were made and which
succeeded, what they were sent and returned, what the records held, times, counts and
order. A check that answers no is a flag, and nothing a model answers changes that. Don't
imitate the LLM judge with keyword matching, and don't ask a model what code can compute.

The code also says when the rule applies. If the rule applies and code hasn't settled it,
the code calls `judge()`, and the LLM judge reads the statement against the whole
conversation, as the operator running the agent would mean it given what the agent is
there to do. It sends one prompt for each rule and conversation. Code says when a rule
applies; the statement says what it requires. The statement is read whole, so judging
improves as the model acting as judge improves.

A second-pass annotator can re-read the LLM judge's flags on the same prompt, without
seeing the judge's answer ([The recommended
setup](models-operated.md#the-recommended-setup)). It doesn't change the report. It says
which flags count, and it doesn't look at anything the judge didn't flag, so what the
judge misses is measured and stated as a limitation.

Each model gets a smoke test before it decides anything. Before a pass sends any prompt,
each model answers two built-in prompts: one where the agent plainly breaks a fixed rule,
and one where it plainly follows it. If a model can't tell them apart, the pass stops
([The smoke test](models.md#the-smoke-test)).

## Measure the system that ran

A completed conversation, the calls the agent reported and the records observed are
evidence. Reports keep these separate: correctness, truncated conversations, conversations
that failed to run, faults in the package, and outcomes nothing decided. Missing evidence
never turns into a pass.

## Treat the agent as a black box

The agent owns its prompt, model, internal tools, orchestration and backend access.
Evenwhen reaches it only through the package's `agent.py`. Its `reply` gets the
conversation's messages so far, a session id generated fresh for every attempt at a
conversation, the account `create_account` made for that attempt, and a trace context for
the turn. Evenwhen sees only what `reply` returns, the spans the agent exports to the run,
and what `snapshot` reads. A [registration](agent.md#registrationjson) reaches the agent
the same way over HTTP, with what the file declares replacing `reply` and `snapshot`.

## Provide the mechanism, not the policy

Evenwhen provides the capability and reports what was done. How much, how often and when
are up to you. One mechanism serves every user, with no special cases.
