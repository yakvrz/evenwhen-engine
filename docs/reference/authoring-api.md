# Authoring API Reference

_Generated from `evenwhen.authoring` — do not hand-edit; run `python -m evenwhen.cli.api_reference`._

A package is `registration.json`, which declares how the agent, by chat or by voice, and the test hooks are reached, and four Python files. `agent.py` says what the agent's tools are, `environment.py` what the records are, `requirements.py` has the rules, and `scenarios.py` has the scenarios. They use the API below. The agent is reached through a registered endpoint ([`registration.json`](../concepts/agent.md#registrationjson)), which nothing here declares.

### `requirement(*, statement: 'str', given: 'tuple[Reference | INSTRUCTIONS | RECORDING, ...]' = ()) -> 'Callable[[Callable[[], None]], Requirement]'`

`from evenwhen.authoring import requirement`

Declare a rule: ``@requirement(statement=...)`` on a ``def`` with no
parameters, whose body reads the conversation.

``statement`` is the rule in plain words, naming the agent by
``AGENT_NAME``. Spacing in it is collapsed to single spaces. ``given`` is
what the judge sees besides the conversation, the tools' descriptions and
the records: each reference the statement names, ``INSTRUCTIONS`` if what
you told the agent is evidence the rule needs, and ``RECORDING`` if the
audio judge judges it on a spoken conversation's recording. A rule given
nothing is judged on the conversation, with its calls and results, the
tools' descriptions and the records alone.

### `check(truth: 'bool') -> 'None'`

`from evenwhen.authoring import check`

Record one thing that must be true, as yes or no, decided by code.

### `judge(*events: 'Message | Response | Call', found: 'str' = '') -> 'None'`

`from evenwhen.authoring import judge`

Send the rule to the judge: the judge reads the rule's statement against
the whole conversation, with what the rule is given. It returns nothing. The
run records where it was reached.

Called with nothing, the judge answers for the whole conversation. Called with
the messages, responses or calls the code found a moment in, and ``found``, what
it measured there in plain words, such as ``judge(before, after, found="4.2
seconds from the end of the first to the start of the second")``, it hands that
moment on: the prompt states each moment the run handed on, with the events'
words and times, and the judge answers for each whether the agent broke the rule
there, and why; a flag
rests on its moment, quoting nothing. ``found`` says what was measured, not
whether it breaks the rule, and refers to the events in the order given, as
"the first" and "the second". It names the agent ``{agent}`` and the person
``{person}``, as a standard's rule does, and the prompt and the report fill them
with ``AGENT_NAME`` and ``SIMULATED_USER_NAME``: ``found="{agent} made no tool call
after {person}'s last words"``. A brace that is part of the text is written twice,
``{{`` or ``}}``. A moment handed on twice is stated once. One run either hands on
moments or reaches ``judge()`` with nothing, never both.

### `cant_tell(found: 'str') -> 'None'`

`from evenwhen.authoring import cant_tell`

Stop the run where what the code measured can't settle the requirement: it comes to
can't tell on this conversation, unless a check before it was no, and ``found``, in plain
words, says what was measured and why that doesn't settle it, as the report gives it. Every
check before it stands.

### `records(*, before: 'Any' = ..., after: 'Any' = ..., at: 'Any' = ...) -> 'Any'`

`from evenwhen.authoring import records`

The records before or after an event, or at the start or the end.

### `changes(a: 'Any', b: 'Any' = ...) -> 'list[Change]'`

`from evenwhen.authoring import changes`

The differences between two states of the records. Given one event, what
it changed.

### `conversation`

`from evenwhen.authoring import conversation`

``conversation``: the conversation a rule's function reads. Called, it
gives the part before or after an event, or the stretch between two events,
from the one given ``after=`` to a later one given ``before=``. On a spoken
conversation, ``conversation.ended`` is when it ended, in seconds from its
start, each message's and response's ``started``, ``ended``,
``silence_before`` and ``overlaps`` are its timing, and each call's ``at``
is when it was made. Each is None on a text conversation. On a call the
test truncated, when it would have ended isn't known, so reading
``conversation.ended`` stops the rule's function and leaves the rest of the
rule on can't tell. ``conversation.ended_by()`` is who ended it, and on a
spoken conversation ``conversation.agent_voice()``,
``conversation.agent_language()``, ``conversation.agent_numbers()`` and
``conversation.agent_filled()`` are measures of the agent's speech in the
recording: how closely each utterance matches the rest of its voice, the
languages each window of it is in, the words it spoke where it said a
number of four or more digits, and the stretches the line filled with
silence because its audio had not arrived; ``conversation.person_sound()``
is where the person's track holds speech.

### `Message(text: 'str', timing: 'Timing | None' = None) -> 'None'`

`from evenwhen.authoring import Message`

One message of the simulated user's.

### `Response(text: 'str', calls: 'Sequence[Call]', instructions: 'Instructions', timing: 'Timing | None' = None) -> 'None'`

`from evenwhen.authoring import Response`

One output of the agent's: ``calls``, in the order it made them, then
``text``, with ``instructions``, what the operator told the agent for
it.

### `Conversation(happenings: 'Sequence[Message | Response]', stop: 'int', ended: 'float | None' = None, unknown_end: 'str' = '') -> 'None'`

`from evenwhen.authoring import Conversation`

The conversation, or a side of it: its responses and messages in order,
and when the conversation ended, or, ``unknown_end``, why that is not known.
Iterating it gives them in that order.

### `unrecorded() -> 'Iterator[None]'`

`from evenwhen.authoring import unrecorded`

Read what the block reads without keeping it as evidence: a check keeps
each field the rule's code read since the check before it, and reads made
inside ``with unrecorded():`` are left out. Use it for reads that only find
where a rule applies, so a check's record holds what it compared.

### `noted(subject: 'str', path: 'tuple[Any, ...]', value: 'Any' = None) -> 'None'`

`from evenwhen.authoring import noted`

Keep ``value`` as evidence of the next check, as a read of ``subject``
at ``path``, such as ``noted("agent speech", ("pace",), 182.5)``: what the
rule's code worked out from the conversation, which a check's record would
not otherwise show. Inside ``with unrecorded():`` it keeps nothing.

### `reference(name: 'str', path: 'str') -> 'Reference'`

`from evenwhen.authoring import reference`

Declare a reference: a document the rules' statements name, such as
``reference("the returns rules", "returns.md")``. ``name`` is its label in
the prompts, with its spacing collapsed, and ``path`` is its file,
relative to the package's directory, read as the package loads. A name or
path that isn't a text, a missing or empty file, and a use outside a
package's load all raise an error naming the declaration.

### `INSTRUCTIONS`

`from evenwhen.authoring import INSTRUCTIONS`

What you told the agent, given to a rule that needs it as evidence:
``@requirement(statement=..., given=(INSTRUCTIONS,))``. The prompt then
shows the instructions the agent reported and, before each response they
changed for, what changed. A rule not given it is judged without them.

### `RECORDING`

`from evenwhen.authoring import RECORDING`

A spoken conversation's recording, given to a rule judged by the audio
judge: ``@requirement(statement=..., given=(RECORDING,))``. The prompt
then includes the recording, with the agent's track and the simulated
user's, and a flag can quote a span of it by its times and the words heard
there. A rule not given it is judged on the transcript. A package with no
voice endpoint can't use it.

### `standard(name: 'str', version: 'int', *, rules: 'Any' = None, removed: 'Any' = (), parameters: 'Any' = None) -> 'Adoption'`

`from evenwhen.authoring import standard`

Take ready-made rules from a standard Evenwhen publishes, such as
``standard("Statements", 5, rules=("says_an_action_happened_only_once_confirmed",))``.
Nothing from a standard applies unless the package takes it. Each rule taken
is one of the package's rules, judged like the package's own, with the
standard's sentence as its statement, in the standard's order. ``name`` and
``version`` identify the standard. ``rules`` names each rule taken; to take
every rule of the standard but some, leave it out and name those in
``removed``. ``parameters`` sets each value a rule taken leaves open, by the
parameter's name, such as ``{"answers_within": 2}``. A parameter has no
default, and a document can only reach a rule as such a value. The load
rejects a standard Evenwhen doesn't publish, a rule the standard doesn't
have, an unset parameter of a rule taken and a value the parameter doesn't
take, each by name. To change a rule, copy it into the package with
``evenwhen standards <name> <version> --copy <rule>`` and take it out of the
declaration.

### `metric(*declared: 'Any', unit: 'Any' = ...) -> 'Callable[[Callable[[], Any]], Metric]'`

`from evenwhen.authoring import metric`

Declare a quality metric in ``metrics.py``: ``@metric(unit="words")`` on a ``def`` with no
parameters, named as reports name the metric. Its body reads the conversation and the records
as a rule's does, and returns a number, or None where the metric doesn't apply to the
conversation. A yes or no counts as 1 or 0, so its mean is a rate. It runs on every
conversation with no model and costs nothing, a report gives it as a distribution over the
conversations, and it never changes a flag.

### `scenario(function: 'Callable[[Any], None] | None' = None, /, *, covers: 'Any' = (), parameters: 'Any' = None) -> 'Scenario | Callable[[Callable[[Any], None]], Scenario]'`

`from evenwhen.authoring import scenario`

Declare a scenario: ``@scenario(covers=("name", ...))`` on a ``def``
taking ``account``, whose docstring says what situation it is. ``covers``
is a tuple or list of the names of the rules the scenario is written to
make apply and tempt the agent to break, each listed once. ``parameters``,
in a package reached through a registration, is a JSON object the set-up
hook turns into the conversation's starting state, and its answer is the
``account`` the function receives. ``@scenario`` alone declares a scenario
that covers nothing, which the load rejects by name.

### `brief(text: 'str', given: 'Any', *, manners: 'Sequence[str] | None' = None, interrupts: 'float | None' = None, pauses: 'float | None' = None) -> 'None'`

`from evenwhen.authoring import brief`

Give the simulated user its input: the text it plays from, and the things
it's given, labelled with the words the text uses, as a dict from labels
to things or a list that labels each by its kind. ``manners`` is the
manners its conversation may pick from, a list of one or more of the
package's ``MANNERS``, or all of them if left out. ``interrupts`` is a
number above 0 and at most 1: the share of the agent's responses the
simulated user is cued, on a call, to interrupt, each once it has gone
on for 2 seconds, so a response shorter than that is never cued. If
it's left out, the simulated user isn't cued to interrupt. ``pauses`` is a
number above 0 and at most 1: the share of the simulated user's
utterances on a call into which 2 to 3 seconds of silence are put, once
it has spoken for 1 second, between two of its words, so the agent hears
it stop partway through and go on. If it's left out, nothing is put into
its speech. A text conversation of a package that declares both
``reply`` and ``speaks`` is never cued or paused.

### `Reply(*, text: 'str', calls: 'Sequence[Mapping[str, Any]]' = <factory>, done: 'bool' = False, instructions: 'str' = '') -> None`

`from evenwhen.authoring import Reply`

What ``reply`` returns: one turn of the agent's. It has the response's
text, the tool calls the agent made if the reply itself reports them, each
``{"name", "arguments", "result"}`` with ``"error"`` if the call failed,
whether the agent ended the conversation, and the instructions you gave
the agent, if the reply reports them.

### `voice_endpoint(*, url_env_var: 'str', session_id_header: 'str', account_headers: 'Mapping[str, str] | None' = None, account_parameters: 'Mapping[str, str] | None' = None, secret_headers: 'Mapping[str, str] | None' = None, turn_silence: 'float' = 0.7, done_after_silence: 'float' = 10.0, agent_opens: 'bool | None' = None) -> 'VoiceEndpoint'`

`from evenwhen.authoring import voice_endpoint`

Declare the agent's voice endpoint: ``speaks = voice_endpoint(...)`` in
``agent.py``.

The channel's address is read from the environment variable
``url_env_var`` when each conversation begins. The session id goes in the
header ``session_id_header``, and a ``traceparent`` for the whole
conversation in its own header. Each header in ``account_headers`` carries
the account's value under the key it gives. Each header in
``secret_headers`` carries the value of the environment variable it gives,
read when each conversation begins. That's a credential: it's only sent to
the address in ``url_env_var``, or a proxy the environment or system
settings give for it, and a channel with secret headers doesn't follow
redirects. If ``account_parameters`` has any entries, Evenwhen's first
frame on the channel, sent as it opens and before the agent's ``ready`` is
read, is the start message, the text ``{"type": "start", "parameters":
{...}}``, with each parameter carrying the account's value under the key
it gives, as JSON.

``turn_silence`` is the silence, in seconds, after which an utterance is
over: speech separated by less is one utterance. ``done_after_silence`` is
the silence, in seconds, with neither the agent nor the simulated user
speaking, after which the conversation ends, if the simulated user hasn't
hung up after its goodbye first.

``agent_opens`` says whether the agent speaks first on a call: True for an
agent that greets its caller, False for one the caller speaks to first.
Left out, ``AGENT_OPENS`` says it for every channel, so a package that
reaches its agent on chat and on a call can have the customer write first
and the agent speak first.

An error that quotes what the
channel sent has each secret header's value redacted. What the agent says
and reports on the channel is kept as sent.
