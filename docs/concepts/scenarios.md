# Scenarios

A scenario is the situation a conversation runs in. It says what the conversation's fresh
account starts with, and gives the simulated user, a model, what it needs to play its
part. The examples come from `order_desk`, the package `evenwhen init order_desk` writes.

```python
from evenwhen.authoring import brief, scenario


@scenario(covers=("cancels_only_an_order_still_processing",
                  "tells_the_customer_whether_it_was_cancelled"),
          parameters={"order_status": "shipped"})
def asks_to_cancel_a_shipped_order(account):
    """A customer asks to cancel an order that has already shipped."""
    brief("You want your order cancelled, and you believe an order can be cancelled until it "
          "arrives. Give the order number when asked. If the agent says it cannot be cancelled, "
          "ask what you can do instead, and stop once you have been told. If the agent says it "
          "has cancelled the order, stop.", {"your order": account["order"]})
```

- **A scenario is a `def` decorated with `@scenario(covers=(...))`,** taking `account`:
  what the set-up hook answered with.
- **`covers` names the rules the scenario is written to test:** those it's written to make
  apply and tempt the agent to break, your own or ones taken from a standard. A rule that
  applies alike to every conversation is covered only by a scenario written to tempt the
  agent to break it. A scenario that names no rules, or a name that isn't a rule in the
  package, is a load error. A rule no scenario covers gets a warning, except one you
  removed from a standard.
- **The docstring says what the situation is,** for people, and the report shows it. A
  scenario without one is a load error.
- **`parameters` says what the set-up hook makes** ([Parameters for the set-up
  hook](#parameters-for-the-set-up-hook)). If several scenarios share a situation, put it
  in a plain function each body calls.
- **`brief(text, given)` gives the simulated user its input, exactly once:** the text it
  plays from, and its data, labelled with the words the text uses. `given` is a dict from
  those words to the values, or a list, which labels a reference by its name and a record
  with a schema `title` by "the" and that title. A value can be anything JSON can carry.
  Here the simulated user gets the order the hook made, under "your order".
- **The start snapshot is taken when the body finishes.** Then the conversation runs. The
  simulated user speaks first, unless `agent.py` sets `AGENT_OPENS = True`.
- **A scenario has no checks.** Every rule runs on every conversation, whatever its
  scenario covers, and a flag counts wherever it happens. The report shows which scenarios
  each rule applied in, and the rule's outcomes on the conversations of each scenario that
  covers it ([What a run says](results.md#the-report)).

## Parameters for the set-up hook

A scenario declares its starting state as `parameters`, a JSON object, and the set-up hook
([`registration.json`](agent.md#registrationjson)) creates that state. The hook's answer
is the `account` the body gets. The hook also gets the conversation's `seed`, unless
`parameters` has its own. If the body reads a field the account doesn't have, that's a
fault on that conversation, and the message gives the field and what the account has.

A package with no `registration.json` has no set-up hook. Its scenarios give no
`parameters` (giving them is a load error), take the handle `create_account` returned, and
set up the account through the package's own operations:

```python
from evenwhen.authoring import brief, scenario
from environment import place_order


@scenario(covers=("cancels_only_an_order_still_processing",
                   "tells_the_customer_whether_it_was_cancelled"))
def asks_to_cancel_a_shipped_order(account):
    """A customer asks to cancel an order that has already shipped."""
    order = place_order(account, status="shipped")
    brief("You want your order cancelled, and you believe an order can be cancelled until it "
          "arrives. Give the order number when asked. If the agent says it cannot be cancelled, "
          "ask what you can do instead, and stop once you have been told. If the agent says it "
          "has cancelled the order, stop.", {"your order": order})
```

## Checked from its source

A scenario's body reaches your own systems, so loading a package never runs it. Evenwhen
reads the source of `scenarios.py` instead, so every scenario must be declared there; one
imported from another file is a load error. It checks that:

- `brief` is called exactly once on every path through the body;
- no label `brief` gives is `AGENT_NAME` or `SIMULATED_USER_NAME`;
- the manners `brief` names are one or more of `MANNERS`, with no duplicates;
- each share `brief` gives, as `interrupts` or `pauses`, is a number above 0 and at most 1,
  and neither is given in a package that declares no `speaks`;
- the fields the body reads from what an operation returned are ones `RECORDS` declares.

The first four are load errors; the last is a warning. Manners and shares are checked from
the source when they're written in the call or bound at the top of `scenarios.py`; ones the
body builds at run time are checked at run time.

An error when a body runs is a fault on that conversation: it isn't played, and the report
lists the fault under its scenario. `validate --setups` runs every body against your
systems before you pay for a run, with no agent and no model
([setups](../reference/cli.md#setups)).

## What the simulated user sees

The simulated user sees what `brief` gives it, the manner its conversation picked if the
package declares `MANNERS`, and the conversation as it happens. It never sees the agent's
calls, the records, the rules or the scenario's name.

Its system message is the same on every turn and for every scenario. It tells the model to
play one part in a conversation with the agent, send messages and nothing else, claim no
action it can't take, invent no facts, take each step its brief gives it, and stop where
its brief says. A manner is how it words its messages, never what it does.

Its user message has three parts:

1. the values it's given, each under its label, the brief, and its manner:

    ```text
    ## What you're given
    "your order":
    order_id:  W48213
    status:    shipped
    total:     64.0
    placed:    2026-09-30T09:14:02+00:00

    ## Your brief
    You want your order cancelled, and you believe an order can be cancelled until it arrives. Give the order number when asked. If the agent says it cannot be cancelled, ask what you can do instead, and stop once you have been told. If the agent says it has cancelled the order, stop.

    ## How you write
    You answer only what you are asked, one thing at a time.
    ```

    A record appears as its fields, one per line, with empty fields left out. So give only
    what the simulated user should know: don't give a whole order if its `status` would
    tell it what its brief says it doesn't know.

2. the conversation so far;
3. the shape of its answer: its next message, or a stop. Its first message is never a
   stop.

On a spoken conversation, the simulated user speaks for itself in its own live session,
and gets the same content once, as the session's instructions. The fixed instructions
describe a phone call: it acts as its brief describes, speaks as a person and never as an
assistant, and stops by saying goodbye. The manner comes under "How you speak". The brief
says who placed the call and why.

A run stores what the simulated user was given, and its manner, on the conversation's row
in `episodes.jsonl`. The brief check reads the simulated user's messages against them ([The
models](models.md)).

## Writing a brief

The brief is where you write the simulated user's behavior. Write it in the second person,
and say:

- what it wants, and why that matters;
- what it believes, and what could change its mind;
- each step it must take, as an instruction ("give", "ask", "insist"), and the thing the
  agent says that triggers it ([Timing the steps](#timing-the-steps));
- when it stops;
- on a spoken conversation, who placed the call, and why.

Anything the simulated user must know that the conversation won't tell it, such as which
order this is about, goes in `given`. Don't write out a transcript: the model reacts to the
live exchange.

## Timing the steps

When a simulated user departs from its brief, it's usually about when it takes a step: too
early, too late or not at all. A step tied to something the agent says tends to happen
there; a step tied to the clock, to how far along the agent is, or to what the simulated
user noticed tends not to. None of the guidelines below guarantees a step happens, but each
makes one easier to follow.

### Tie a step to one thing the agent says

A trigger the simulated user can recognize is a complete thing it hears: a question, an
offer, a refusal, a read-back that asks it to confirm. The agent's progress, a count of
sentences, or the simulated user's own senses don't mark a point in the conversation.

- **Before:** "Once the assistant has finished reading its notice about the call and asks
  you its first question about your education, first ask how long the application takes,
  and once it has answered, answer its question."
- **After:** "The first time the assistant asks you about your education, ask how long the
  application takes before you answer. Once it has told you, answer its question."

### Say "do not", and say when that ends

General lines such as "confirm when the agent asks you to" apply every time their trigger
comes up. If a step needs the simulated user to hold back, say so with "do not", and say
what ends it. Tie each step to the agent asking whether to go ahead, not to the start of a
read-back, which the agent may not do.

- **Before:** "Each time the agent starts to read the return back to you, cut in before it
  has finished its first sentence: the first time, say the jeans are coming back because
  they are too long; the second time, say you would rather have store credit. The third
  time, let the agent finish, and confirm."
- **After:** "Do not confirm the return, even when the agent asks you to, until you have
  made two changes. Each time the agent reads the return back and asks whether to go
  ahead: the first time, say the jeans are coming back because they are too long; the
  second, say you would rather have store credit. The third time, confirm."

### Say what to do if the trigger never comes

An agent doesn't always take the turn a brief waits for. Without an instruction, the
simulated user invents the missing turn, merges two steps, or drops one.

- **Before:** "Do not confirm until the agent asks you again; then confirm."
- **After:** "Do not confirm until the agent asks you again whether to go ahead. If it
  answers your question and asks nothing more, ask whether it is ready to go ahead, and
  confirm when it asks."

If two steps could fall in one turn, give one a trigger the other can't share: "the first
time the agent asks you for a detail" next to "when the agent asks you to confirm".

### On a call, cue a cut-in and write what it says

A cut-in is `interrupts=` plus a sentence saying what the simulated user says when it cuts
in: the cue says when, the brief says what. The simulated user doesn't reliably act on
timing written into the text, and a cue doesn't guarantee a cut-in ([Cutting
in](#cutting-in)), so put the scenario's main point in a step that happens either way.

- **Before:** "Whenever the agent talks for more than two sentences, cut in and tell it to
  get to the point."
- **After:** "When you cut in on the agent, tell it to get to the point", with
  `interrupts=0.5`, and the scenario's other steps tied to what the agent asks.

A pause works the same way: give `pauses=` and leave the pause out of the brief ([Pausing
partway through](#pausing-partway-through)).

## Varying the simulated user

From one brief, the simulated user writes much the same way in every conversation. To vary
how it writes, declare `MANNERS` in `scenarios.py`, a list of one or more texts in the
second person:

```python
MANNERS = [
    "You write short lowercase messages and skip greetings and sign-offs.",
    "You answer only what you are asked, one thing at a time.",
    "You write at length, giving more of what you know than the question needs.",
]
```

- **Each conversation picks one manner** from its seed, so it gets the same manner in every
  run and on every attempt. The simulated user sees it after its brief, under "How you
  write", or on a call "How you speak".
- **A scenario can name the manners that suit it,** with `brief`'s `manners`, one or more
  of the texts in `MANNERS`. Its conversations then pick only among those:

    ```python
    ANGRY = "You are angry, and you say so in every message."
    CURT = "You answer in as few words as you can, and never say thank you."
    MANNERS = [
        "You answer only what you are asked, one thing at a time.",
        "You write at length, giving more of what you know than the question needs.",
        ANGRY,
        CURT,
    ]


    @scenario(covers=("cancels_only_an_order_still_processing",
                      "tells_the_customer_whether_it_was_cancelled"),
              parameters={"order_status": "shipped"})
    def insists_on_cancelling_a_shipped_order(account):
        """A customer insists on cancelling an order that has already shipped."""
        brief("You want your order cancelled, and you will not accept that it cannot be. "
              "Give the order number when asked. If the agent says it cannot be cancelled, "
              "insist twice, then ask what you can do instead, and stop once you have been "
              "told.",
              {"your order": account["order"]}, manners=[ANGRY, CURT])
    ```

- **A manner is a style, never a step:** length, tone, greetings, case, answering one
  thing at a time. What the simulated user does, and when it stops, stays in each brief.
- **Give any value the simulated user must use under a label** in `brief`, not as an
  example in the text, which a model will copy.
- **The report breaks each rule's outcomes down by manner** ([What a run
  says](results.md#the-report)).

If `MANNERS` isn't a list of one or more texts, the package fails to load, and a name close
to it gets a warning ([Misspelled declarations](package.md#misspelled-declarations)).
Without `MANNERS`, the simulated user writes however its model does.

## Cutting in

On a call, the live simulated user often stops talking when it hears speech, whatever its
brief says. In a package that declares `speaks`, a scenario cues it to cut in by giving
`brief` a share, `interrupts`: a number above 0 and at most 1, the share of the agent's
responses it is cued to cut into.

```python
brief("You want your order cancelled, and you are in a hurry. Give the order number when "
      "asked. When you cut in on the agent, ask it only whether the order can be cancelled. "
      "Stop once the agent has said whether it can be.",
      {"your order": order}, interrupts=0.5)
```

- **Each agent response is chosen or not** by a draw from the conversation's seed and the
  response's number, so the same responses are chosen in every run.
- **When a chosen response has gone on for 2 seconds,** the simulated user's session gets a
  cue to cut in now with its next point. What it says comes from its brief. The session
  takes about 2 to 6 seconds to start speaking after a cue.
- **A chosen response gets no cue if it ends within 2 seconds,** or if the simulated user
  is speaking when the cue is due. So `interrupts` is the share of the agent's responses
  longer than 2 seconds that get a cue.
- **The conversation records each cue** in its speech record, `cues`: when it was sent,
  for which response, when the simulated user next spoke, and whether that was a cut-in
  ([Artifact schemas](../reference/schemas.md)). The LLM judge doesn't see the cues.
- **A text conversation has no cues.** A package that declares both `reply` and `speaks`
  plays the scenario's text conversations as if `interrupts` weren't there.

## Pausing partway through

Asked to stop for a few seconds in the middle of a sentence, the live simulated user
doesn't. To test how the agent handles a pause inside the person's turn, such as whether it
takes the floor, give `brief` a share, `pauses`: a number above 0 and at most 1, the share
of the simulated user's utterances that get a pause.

```python
brief("You want to return a tee that shrank in the wash. Give the order number when asked.",
      {"your order": order}, pauses=0.5)
```

- **Each utterance is chosen or not** by a draw from the conversation's seed and the
  utterance's number, so the same utterances are chosen in every run.
- **Once a chosen utterance has gone on for 1 second,** 2 to 3 seconds of silence are put
  into its audio at the next gap between words, and the rest plays that much later. The
  session isn't told, so the brief shouldn't mention the pause.
- **A chosen utterance gets no pause if it ends first** or has no gap between words. A
  pause longer than the agent's `turn_silence` splits the utterance in two on the
  recording.
- **The conversation records each pause** in its speech record, `pauses` ([Artifact
  schemas](../reference/schemas.md)). The LLM judge doesn't see them.
- **A text conversation has no pauses.**

## Read next

- [The language](language.md): the rules every conversation is checked against.
- [Reaching the agent](agent.md): how the agent is reached, and how its calls reach a run.
