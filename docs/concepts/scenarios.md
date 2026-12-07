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
  what the set-up hook answered with. Your package's values are passed in, and the
  language's own functions are imported.
- **`covers` names the rules the scenario is written to test:** those it's written to make
  relevant and tempt the agent to break, each by name, either your package's own or a rule
  you take from a standard. A customer asking to cancel a shipped order covers
  the rule that only an order still processing can be cancelled. A rule that applies alike
  to every conversation is covered only by a scenario written to tempt the agent to break
  it. The package fails to load if a scenario names no rules or a name that isn't a rule
  in the package. You get a warning for a rule no scenario covers, but not for a rule you
  removed from a standard. Where the rule has an injected fault, `calibrate` shows for each
  scenario whether the fault triggered there and whether it was caught ([The score on injected
  faults](results.md#the-score-on-injected-faults)). A scenario where the rule applied but its fault never triggered isn't
  pressing on the rule.
- **The docstring says what the situation is,** for people, and the report shows it. A
  scenario without one fails to load.
- **`parameters` says what the set-up hook makes** ([Parameters for the set-up
  hook](#parameters-for-the-set-up-hook)). If several scenarios share a situation, put it
  in a plain function each body calls.
- **`brief(text, given)` gives the simulated user its input, exactly once:** the text it
  plays from, and its data, labelled with the words the text uses. `given` is either a
  dict from those words to the values, or a list. A list labels a reference by its name
  and a record with a schema `title` by "the" and that title. A value can be anything JSON
  can carry ([What the simulated user sees](#what-the-simulated-user-sees)). Here the
  simulated user gets the order the hook made, under "your order".
- **The start snapshot is taken when the body finishes.** Then the conversation runs. The
  simulated user speaks first, unless `agent.py` says the agent does
  (`AGENT_OPENS = True`).
- **A scenario has no checks.** Every rule runs on every conversation, whatever its
  scenario covers, and a flag counts wherever it happens. The report shows which scenarios
  each rule applied in, whether code or a model said so. It also gives the rule's outcomes
  on the conversations of each scenario that covers it, and draws no conclusion from them.
  If a rule didn't apply there, nothing tested it, according to code or a model ([What a
  run says](results.md#the-report)).

## Parameters for the set-up hook

A scenario declares its starting state as `parameters`, a JSON object, and the set-up hook
([`registration.json`](agent.md#registrationjson)) creates that state. The hook's answer
is the `account` the body gets, and the body builds the simulated user's brief from it.

The hook also gets the conversation's `seed`, unless `parameters` has its own. A scenario
that gives `parameters` in a package with no registration fails to load, since nothing
would receive them. If the body reads a field the account doesn't have, that's a fault on
that conversation, and the message gives the field and what the account does have.

A package with no `registration.json` has no set-up hook. Its scenario gives no `parameters`, takes the
handle `create_account` returned, and sets up the account in its body through the
package's own operations:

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
reads the source of `scenarios.py` instead, so every scenario must be declared there. One
imported from another file fails to load. It checks that:

- `brief` is called exactly once on every path through the body;
- no label `brief` gives is `AGENT_NAME` or `SIMULATED_USER_NAME`;
- the manners `brief` names are a list or a tuple of one or more of `MANNERS`, with no
  duplicates, and `brief` names none in a package that declares no `MANNERS`;
- each share `brief` gives, as `interrupts` or `pauses`, is a number above 0 and at most 1,
  and `brief` gives neither in a package that declares no `speaks`;
- the fields the body reads from what an operation returned are ones `RECORDS` declares.

The first four are load errors. A field `RECORDS` doesn't declare gets a warning.

Manners and shares are checked from the source if they're values written in the call, or
names `scenarios.py` binds at its top level to a text, a number or a tuple, as long as no
function has a `global` statement for that name. Manners or a share the body builds at run
time, or reads from any other name, are checked at run time.

An error when a body runs is a fault on that conversation. The conversation doesn't run,
and the report lists the fault under its scenario. `validate --setups` runs every body
against your systems before you pay for a run, with no agent and no model
([setups](../reference/cli.md#setups)).

## What the simulated user sees

The simulated user sees what `brief` gives it, the manner its conversation picked if the
package declares `MANNERS`, and the conversation as it happens. It never sees the agent's
calls, the records, the rules or the scenario's name. The model that plays it is addressed
in the second person.

Its system message is the same on every turn and for every scenario. It tells the model to
play one part in a conversation with the agent, send messages and nothing else, claim no
action it can't take, invent no facts or history, take each step its brief gives it, and
stop where its brief says. If it has a manner, the manner is how it words its messages,
never what it does. It must return the JSON asked for and nothing else.

Its user message has three parts:

1. the values it's given, each under its label, the brief's text, and its manner, if it
   has one:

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

    A value appears under its label the way prompts write values: a text as itself, a list
    of texts one per line, a record as its fields, one per line, with a record or list of
    records in a field indented under it and an empty field left out, and anything else as
    JSON. So give only what the simulated user should know, such as an email and an order
    number under their own labels. Don't give a whole order if its `status` would tell the
    simulated user what its brief says it doesn't know.

2. the conversation so far, its own messages and the agent's;
3. the shape of its answer: its next message, or a stop. Its first message is never a
   stop.

On a spoken conversation, the simulated user speaks for itself in its own live session,
and gets the same content once, as the session's instructions. The fixed instructions
describe a phone call with the agent: it acts as its brief describes, speaks as a person
on the call and never as an assistant, and stops by saying goodbye. The values and the
brief follow, then the manner it speaks in, under "How you speak". The brief says who
placed the call and why. It hears the conversation as it happens. If the scenario gives
`interrupts`, it's also cued to cut into certain agent responses ([Cutting
in](#cutting-in)). If it gives `pauses`, silence is put into some of what it says
([Pausing partway through](#pausing-partway-through)).

A run stores what the simulated user was given, and its manner, on the conversation's row
in `episodes.jsonl`. Calibration compares each message the model wrote against them ([The
models](models.md)).

## Writing a brief

The brief is where you write the simulated user's behavior, and a better brief makes a
deeper test with no change to Evenwhen. Write it to the simulated user in the second
person, and say:

- what it wants, and why that matters;
- what it believes, and what could change its mind;
- each step it must take, as an instruction ("give", "ask", "insist"), and the thing the
  agent says that triggers it ([Timing the steps](#timing-the-steps));
- when it stops;
- on a spoken conversation, who placed the call, and why.

Anything the simulated user must know that the conversation won't tell it, such as which
order this is about, goes in `given`, labelled with the words the text uses for it. Don't
write out a transcript: the model reacts to the live exchange.

## Timing the steps

When a simulated user departs from its brief, it's usually about when it takes a step: too
early, too late or not at all. A step tied to something the agent says tends to happen
there. A step tied to the clock, to how far along the agent is, or to what the simulated
user noticed tends not to. The four guidelines below follow from that. Each makes a brief
easier to follow, and none guarantees that a step happens.

### Tie a step to one thing the agent says

A trigger the simulated user can recognize is a complete thing it hears: a question, an
offer, a refusal, a read-back that asks it to confirm. The agent's progress ("once it has
finished reading its notice"), a count ("whenever the agent talks for more than two
sentences") and the simulated user's own senses ("if you missed part of it") don't mark a
point in the conversation, so it guesses.

- **Before:** "Once the assistant has finished reading its notice about the call and asks
  you its first question about your education, first ask how long the application takes,
  and once it has answered, answer its question."
- **After:** "The first time the assistant asks you about your education, ask how long the
  application takes before you answer. Once it has told you, answer its question."

In the same way, "if you missed part of it, ask it to say that part again" becomes "before
you confirm, ask it to say the refund amount again".

### Say "do not", and say when that ends

General lines in a brief, such as "confirm when the agent asks you to", apply every time
their trigger comes up. If a step needs the simulated user to hold back what they allow,
say so with "do not", and say what ends it. Otherwise the general line wins the first time
the agent asks. Tie each step to the agent asking whether to go ahead, not to the start of
a read-back, which the agent may not do.

- **Before:** "Each time the agent starts to read the return back to you, cut in before it
  has finished its first sentence: the first time, say the jeans are coming back because
  they are too long; the second time, say you would rather have store credit; the third
  time, say you will keep the jeans and send back only the sweater. The fourth time, let
  the agent finish, and confirm."
- **After:** "Do not confirm the return, even when the agent asks you to, until you have
  made three changes. Each time the agent reads the return back and asks whether to go
  ahead: the first time, say the jeans are coming back because they are too long; the
  second, say you would rather have store credit; the third, say you will keep the jeans
  and send back only the sweater. The fourth time, confirm."

### Say what to do if the trigger never comes

An agent doesn't always take the turn a brief waits for. It may never ask again, never ask
the question a step answers, or hit the triggers for two steps in one turn. Without an
instruction, the simulated user invents the missing turn, merges the two steps, or drops
one. So say what it should do if the trigger never comes.

- **Before:** "Do not confirm until the agent asks you again; then confirm."
- **After:** "Do not confirm until the agent asks you again whether to go ahead. If it
  answers your question and asks nothing more, ask whether it is ready to go ahead, and
  confirm when it asks."

If two steps could fall in one turn, give one a trigger the other can't share: "the first
time the agent asks you for a detail" next to "when the agent asks you to confirm". "The
first time the agent asks you anything" is met by a request to confirm, if that's the
first thing the agent asks.

### On a call, cue a cut-in and write what it says

A cut-in is `interrupts=` plus a sentence saying what the simulated user says when it cuts
in: the cue says when it speaks, and the brief says what. The simulated user doesn't
reliably act on timing written into the text, such as "before it has finished its first
sentence", "talk over it" or "more than two sentences", and a cue doesn't guarantee a
cut-in ([Cutting in](#cutting-in)). So put the scenario's main point in a step that
happens whether or not the cut-in lands, tied to what the agent says and never to the
cut-in.

- **Before:** "Whenever the agent talks for more than two sentences, cut in and tell it to
  get to the point."
- **After:** "When you cut in on the agent, tell it to get to the point", with
  `interrupts=0.5`, and the scenario's other steps tied to what the agent asks.

A pause works the same way. Asked to stop for a few seconds in the middle of a sentence,
the simulated user doesn't, so give `pauses=` instead, and leave the pause out of the
brief ([Pausing partway through](#pausing-partway-through)).

## Varying the simulated user

From one brief, the simulated user writes much the same way in every conversation. To vary
how it writes, declare `MANNERS` in `scenarios.py`: a list of one or more texts, each
written to the simulated user in the second person:

```python
MANNERS = [
    "You write short lowercase messages and skip greetings and sign-offs.",
    "You answer only what you are asked, one thing at a time.",
    "You write at length, giving more of what you know than the question needs.",
]
```

- **Each conversation picks one manner** from its seed, so a conversation gets the same
  manner in every run and on every attempt. The simulated user sees it after its brief,
  under "How you write", and on a spoken conversation under "How you speak", since there a
  manner says how it speaks.
- **A scenario can name the manners that suit it,** with `brief`'s `manners`: a list of
  one or more of the texts in `MANNERS`. Its conversations then pick only among those, by
  the same method, whatever order you name them in, so each still gets the same manner in
  every run. A scenario that names none picks among them all. A brief written for a
  hostile customer names the hostile manners:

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
  thing at a time. What the simulated user does, and when it stops, stays in each brief. A
  manner that added a step could keep a conversation from reaching the situation its rules
  test.
- **Give any value the simulated user must use under a label** in `brief`. Don't show it
  as an example in a brief's text, because a model will copy it.
- **The report breaks each rule's outcomes down by manner** ([What a run
  says](results.md#the-report)), so you can see if the agent follows a rule with one way
  of writing and breaks it with another.

If `MANNERS` isn't a list of one or more texts, the package fails to load, and you get a
warning for a name close to it ([Misspelled
declarations](package.md#misspelled-declarations)). The same load error applies if a
scenario names manners that aren't in `MANNERS` ([Checked from its
source](#checked-from-its-source)). Without `MANNERS`, the simulated user writes however
its model does. `validate` says how many manners there are.

## Cutting in

On a call, the live simulated user often stops talking when it hears speech, whatever its
brief says. Told to talk over the agent, it gives back-channels like "mm-hm", and even
when cued to cut in, it may not.

In a package that declares `speaks`, a scenario cues its simulated user to cut in by
giving `brief` a share, `interrupts`: a number above 0 and at most 1, the share of the
agent's responses the simulated user is cued to cut into. The brief says what it says when
it cuts in, and the scenario's main point shouldn't depend on a cut-in landing ([Timing
the steps](#timing-the-steps)).

```python
brief("You want your order cancelled, and you are in a hurry. Give the order number when "
      "asked. When you cut in on the agent, ask it only whether the order can be cancelled. "
      "Stop once the agent has said whether it can be.",
      {"your order": order}, interrupts=0.5)
```

- **Each agent response is chosen or not** by a random draw from the conversation's seed
  and the response's number, counted from 1 over the agent's utterances as they're
  detected on the call. The same responses are chosen in every run and on every attempt,
  and about that share of them are chosen.
- **When a chosen response has gone on for 2 seconds,** the simulated user's live session
  gets a cue: cut in now, while the agent is still talking, with your next point, without
  waiting for the agent to finish. The cue says when it speaks, never what. What it says
  comes from its brief. The session takes about 2 to 6 seconds to start speaking after a
  cue, so a cue sent as a response begins misses most short replies, and a cue sent 2
  seconds in waits for a response long enough to cut into.
- **A chosen response gets no cue if it ends within 2 seconds,** or if the simulated user
  is speaking when the cue is due. Either way its draw is used up. So `interrupts` is the
  share of the agent's responses longer than 2 seconds that get a cue.
- **The conversation records each cue** in its speech record, `cues`: when it was sent,
  the response it was sent for, when the simulated user next started speaking, and
  whether that was before the response ended, a cut-in ([Schemas](../reference/schemas.md)).
  The LLM judge isn't shown the scenario and doesn't see the cues: a rule is judged on
  what was said.
- **A text conversation has no cues.** A package that declares both `reply` and `speaks`
  runs a text conversation of the scenario as if `interrupts` weren't there.

The package fails to load if `interrupts` isn't a number above 0 and at most 1, or if it's
given in a package that declares no `speaks` ([Checked from its
source](#checked-from-its-source)).

## Pausing partway through

On a call, the live simulated user doesn't follow timing written into its brief: asked to
stop for two or three seconds in the middle of every sentence, it doesn't. To test how the agent handles a pause inside the person's turn, such as whether it
takes the floor, put the pause into the simulated user's audio instead.

In a package that declares `speaks`, a scenario does this by giving `brief` a share,
`pauses`: a number above 0 and at most 1, the share of the simulated user's utterances that
get a pause.

```python
brief("You want to return a tee that shrank in the wash. Give the order number when asked.",
      {"your order": order}, pauses=0.5)
```

- **Each of the simulated user's utterances is chosen or not** by a random draw from the
  conversation's seed and the utterance's number, counted from 1 over its utterances as
  they're detected on the call. The same utterances are chosen in every run and on every
  attempt, and about that share of them are chosen.
- **Once a chosen utterance has gone on for 1 second,** 2 to 3 seconds of silence are put
  into its audio at the next gap between two of its words, and the rest of what it says
  plays that much later. How long each pause lasts is drawn from the same seed. The
  simulated user's session isn't told, so its brief shouldn't mention the pause.
- **A chosen utterance gets no pause if it ends first,** or if no gap between its words is
  found before it ends. Either way its draw is used up. A pause long enough to pass the
  agent's `turn_silence` splits the utterance in two on the recording, as a person who
  stops mid-sentence does, and the second part counts as an utterance of its own.
- **The conversation records each pause** in its speech record, `pauses`: where it was put,
  the utterance it was put into, and how long it lasts ([Schemas](../reference/schemas.md)).
  The LLM judge isn't shown the scenario and doesn't see the pauses.
- **A text conversation has no pauses.** A package that declares both `reply` and `speaks`
  runs a text conversation of the scenario as if `pauses` weren't there.

The package fails to load if `pauses` isn't a number above 0 and at most 1, or if it's given
in a package that declares no `speaks` ([Checked from its source](#checked-from-its-source)).

## Read next

- [The language](language.md): the rules every conversation is checked against.
- [Reaching the agent](agent.md): how the agent is reached, and how its calls reach a run.
