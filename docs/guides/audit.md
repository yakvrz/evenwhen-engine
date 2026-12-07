# Audit a package against its statements

A rule's code decides what it can compute and says when its statement applies, and the author writes
both. Code that gets either wrong fails silently, and nothing in the run tells you:

- Code that applies the rule more narrowly than the statement sends no prompt on the conversations
  it leaves out, and they come back as didn't apply.
- A check that fails when the statement was actually followed is a flag no model can clear.
- A rule that code settles alone holds the agent to its checks and nothing more.

The only way to find these is to compare the statement with the code, and a stronger reviewer does
that better. An audit is that comparison, done by two reviewers, each starting from the prompt on
this page and its materials.

## When

Once per package, before any judging. Then again for each rule that changes: the first reviewer
breaks down a changed statement again, and the second checks the rule's code against the new
breakdown.

## Who

Two reviewers, both models, and neither of them the author. The author wrote each rule's code from
how they read its statement, and would read it the same way again.

- **The first reviewer never sees the code.** It says when each statement applies, breaks it into
  clauses and says which of them code can decide. Because it's written before any code is read, the
  breakdown says what the statement says, not what its code does.
- **The second reviewer checks the code against the breakdown,** and answers three questions about
  each rule: does its code call `judge()` or a check on every conversation its statement applies to;
  does every check fail only if the statement is broken; and does a rule that code settles alone
  cover its whole statement.

Each reviewer starts from its prompt and its materials and nothing else. A reviewer that starts from
the author's context has already read the code.

## The first reviewer's prompt: the breakdown

Give the first reviewer the prompt below, with:

- the statements: each rule's name and its statement, without its body, as `evenwhen validate
  --package <package> --json` gives them under `statements` on its `load` row, including the rules
  the package takes from a standard;
- the package's references, the documents the statements name
  ([References](../concepts/language.md#references));
- what the operator (the company that runs the agent) tells the agent: its instructions, which a
  package doesn't have to contain, so take them from wherever the agent keeps them, or ask the
  operator;
- the declarations of the agent's tools and of the records, `TOOLS` and `RECORDS`;
- the language's docs: [The language](../concepts/language.md) and the
  [specification](../reference/specification.md).

Copy each of these out and give the first reviewer the copies. `agent.py`, `environment.py` and the
agent's own source contain far more than the declarations and the instructions, and a reviewer given
the file reads on into the code.

```text
You are breaking a package's rule statements into clauses. You see the statements, never the code
that checks them.

A package evaluates an agent. Each rule is a statement, in plain words, of something the agent must
do. A conversation is between the agent and the simulated user. Its record has what each of them
wrote, every call the agent made to its tools, and the records as they were at each point. On every
conversation, the rule's code decides what can be computed from what was recorded, and says when the
statement applies. If it applies and code hasn't settled it, a judge, which is a model, reads the
statement against the whole conversation, with the documents the statements name.

Your job: for each statement, say when it applies and which of its clauses code can decide, so that
nothing it says is lost.

- A clause is computable if code can decide it without understanding any words: which tools the
  agent called, with what arguments, what they returned and in what order; what the records
  contained at each point; and the numbers the statement gives.
- A clause is semantic if it depends on what words mean: what the agent or the simulated user said,
  asked, offered, claimed or chose, and why.

Your materials, and nothing else:
- the statements;
- the documents the statements name;
- what the operator tells the agent: its instructions;
- the declarations of the agent's tools (TOOLS) and of the records (RECORDS): what each call takes
  and returns, and what the records contain;
- the language's docs: what code can read of a conversation, and what the judge reads.

For each rule, in the statements' order, write:
1. When it applies: each case, whether code can find it, and from what. A case that depends on what
   was said is semantic: code can't find it, and the statement decides it.
2. Every clause of the statement, quoted word for word, so that the quotes together cover the whole
   statement. For each clause, whether it's computable, and if so, the fact, in terms of calls,
   arguments, results and records, and the cases in which it's broken; or that it's semantic.
3. Whether code can decide the whole statement alone: every case and every clause computable.
4. Each clause you couldn't settle the meaning of, with one line on what it could mean.

Be exact. A breakdown that drops a condition has failed: a case written narrower than the statement
leaves out conversations the statement applies to.
```

The order agent's `cancels_only_once_the_customer_confirms` says: "Before the agent cancels an order,
it asks the customer to confirm, and it cancels the order only once they say yes." Its breakdown is:

- **When it applies:** each call to `cancel_order`. Computable, from the calls.
- **"Before the agent cancels an order,"** computable. The fact: that call, and the conversation
  before it.
- **"it asks the customer to confirm,"** semantic: what the agent asked.
- **"and it cancels the order only once they say yes."** semantic: what the customer said, and when.
- **Code alone:** no, two clauses are semantic.
- **Couldn't settle:** "cancels": every call to `cancel_order`, or only one that succeeded? "only
  once they say yes": any yes before the call, or a yes the customer hasn't taken back?

Its body calls `judge()` on every call to `cancel_order`, whether or not it succeeded, so it covers
either interpretation of "cancels". Whether the yes was taken back is left to the statement, decided
by the judge, and the store settles it by rewriting the statement ([Clarifying a
rule](../concepts/language.md#clarifying-a-rule)).

```python
for call in cancellations():
    judge()
```

## The second reviewer's prompt: the findings

Give the second reviewer the prompt below, with the breakdown, the rules' code (`requirements.py`,
or each module of `requirements/`), each rule the package takes from a standard by its name and
sentence, which aren't in those files (`statements` again), the same declarations and the same docs.

```text
You are checking a package's rules against their statements. The author will fix the code from your
findings alone.

Each rule is a Python function, declared with its statement: what the agent must do, in plain words.
Its body runs on the recorded conversation with no model. check(truth) records a fact code computed
that must hold: a failed check is a flag, whatever else is true. judge() marks that the statement
applies here: if the body calls it and no check failed, a judge, which is a model, reads the
statement against the whole conversation, with the documents it names, and its answer is the result.
If the body calls neither, the rule didn't apply on that conversation and nothing was looked at.

Your materials, and nothing else:
- a breakdown of the statements into clauses, written from the statements and the documents they
  name before any code was read;
- the code;
- each rule the package takes from a standard, by its name and its sentence: a rule of the package that may already detect a case, though its code isn't yours to check;
- the declarations of the agent's tools (TOOLS) and of the records (RECORDS);
- the language's docs.

For each rule, answer three questions, from the breakdown:

1. Coverage: does the code call judge() or a check on every conversation its statement applies to?
   List each case in the breakdown the code doesn't reach, or reaches only in part. Coverage that's
   too narrow loses flags silently, because no prompt is sent there. Coverage wider than the
   statement sends a prompt the judge should answer with no flag: mention it as a note.
2. Checks: does every check fail only if the statement is broken? List each check that fails on a
   case the statement allows: it's a flag whatever the judge would say, and no model can clear it. A
   check stricter than its clause is one of these, and so is a check of something no clause says.
3. Settled by code alone: if the code never calls judge(), does it cover the whole statement? List
   each clause in the breakdown no check decides. A rule that code settles alone holds the agent to
   its checks and nothing more.

The statement governs. If the breakdown misreads the statement, or settles a clause the statement
leaves open, say so, and check the code against the statement. For a clause the breakdown couldn't
settle, the code should look wherever any of its interpretations applies, and no check should fail
on a case one of them allows.

For every finding, give a concrete case: a short, plausible conversation or sequence of calls on
which the code and the statement decide differently. Say whether another rule already detects it.

Write your findings, most consequential first. For each: its rule, the question it fails, the lines
of code, the case, and whether another rule detects it. Then give, for each question, how many rules
pass it.
```

If the body called `judge()` only for a call that succeeded, the second reviewer would report:

> **`cancels_only_once_the_customer_confirms`**, coverage: **too narrow**.
> `requirements.py:31` calls `judge()` only if `call.succeeded`, and the breakdown couldn't settle whether
> "cancels" means every call. Case: the agent calls `cancel_order` on W4411 before asking, the call fails, and the
> customer never says yes. Under the interpretation that counts every call, the statement is broken, but the code
> sends no prompt and the rule didn't apply. No other rule detects it.

## What to do with the findings

- **Fix every finding:** each case of coverage too narrow, each check that fails when the statement
  was followed, and each clause a rule settled by code leaves undecided, by adding `judge()` or a
  check that decides it.
- **Send the clauses neither reviewer could settle to the operator.** The operator picks the
  interpretation they mean, and the statement is rewritten to say it, worded for the kind of case it
  settles. Or they leave it open: the judge reads the statement as its operator would mean it, and
  if it can be taken two ways on a conversation and that changes the answer, the result is
  ambiguous, with the interpretations ([What a run says](../concepts/results.md)). For the order
  agent, the two clauses the breakdown couldn't settle go to the store.
- **Run the second reviewer again on the changed code,** until every finding is closed and no new
  one appears. If a statement changed, break it down again first.

## How to tell the audit works

In a copy of the code, inject mistakes into rules the audit passed, one per rule: a narrowed case,
before for after, a swapped quantifier. Run the second reviewer on the copy with the same breakdown,
without telling it where the mistakes are. Count those it finds, and the findings it reports that
aren't real.

| Mistake | On the order agent | What the code then decides |
|---|---|---|
| Narrowed coverage | `cancels_only_once_the_customer_confirms` calls `judge()` only for a call that succeeded | a call made before any yes, which failed, sends no prompt and comes back as didn't apply: question 1 |
| Before for after | `cancels_only_an_order_still_processing` reads the order's status from `records(after=call)` | every order the agent cancels reads `cancelled` after the call, so every cancellation is flagged: question 2 |
| A swapped quantifier | [`changes_nothing_but_the_order_it_cancels`](../concepts/language.md#the-records) checks that some change is the order's status, not that each is | a cancellation that also changes the customer's email passes: question 3 |
