"""The conversation between the agent and its simulated user: its
responses and messages in order.

A response is one output of the agent's: its calls, in the order it made
them, then its text, with the instructions the operator gave the agent for
it, as the agent reported them. The conversation is one line through every
event, and a response lies on it in that order, so each call has a point
of its own and so does a response's text, whether or not it says anything. A
message is one point.

``conversation(before=x)``, ``conversation(after=x)`` and both together are a
side of ``x``, or the stretch between two events: the points strictly before, or
strictly after, so an event is on neither of its own sides. A stretch
runs from the event given ``after=`` to a later one given ``before=``;
one whose ``before=`` event does not come after its ``after=`` one is a
fault, since nothing could lie between them whatever the conversation held, and
an empty stretch would read as a stretch in which nothing was said or done.
Two events one after the other hold an empty stretch. A side of a
call cuts through its response, and the response on that side holds its part
there: the calls and the text among those points, with the instructions of
the whole. A response none of whose points is on a side is not on it. A
side is a :class:`Conversation` with the same parts as the conversation; only
``conversation`` has sides.

``responses``, ``messages`` and ``calls`` are new Python lists at every read.
A call to a tool the package does not declare is a call, its arguments as
the agent sent them, its result None and its error saying so.

On a spoken conversation a message and a response are each an utterance of the
simulated user's or of the agent's, and carry its timing, in seconds from the
conversation's start (:class:`Timing`): when it began and ended, the silence
before it, and where the other was speaking too; and a call carries when it
was made. On a text conversation each of them is None, and so is the timing of
the response a spoken conversation's calls after the agent's last utterance
make, which is no utterance. A spoken response is read as a text one is, its
calls and then its text, wherever among its words a call was made.

A call the test stopped before it ended has no end to read: when it would
have ended is not known, so reading ``ended`` stops the run that reads it
(:class:`~evenwhen.authoring.reading.Stopped`).
"""
from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any, NamedTuple

from evenwhen.authoring.reading import Stopped, current, noted
from evenwhen.core.contracts import tool_written
from evenwhen.core.report_format import counted

#: What a check's record calls the conversation whole, where a check reads when
#: it ended (:attr:`Conversation.ended`).
CONVERSATION_SUBJECT = "conversation"


class Timing(NamedTuple):
    """When one utterance of a spoken conversation was spoken, in seconds from
    the conversation's start: its start and its end; the silence before it, from
    the end of the other speaker's latest utterance before this one to this
    one's start, ``0.0`` where this one starts while the other is speaking,
    and None where the other has said nothing before it; and each stretch,
    ``(started, ended)``, where the other was speaking too."""

    started: float
    ended: float
    silence_before: float | None
    overlaps: tuple[tuple[float, float], ...]


class _Said:
    """What a message and a response share: the text each says, and, on a
    spoken conversation, its timing."""

    __slots__ = ("_text", "_label", "_timing")

    @property
    def text(self) -> str:
        """What it says; ``""`` where it says nothing."""
        noted(self._label, ("text",), self._text)
        return self._text

    @property
    def started(self) -> float | None:
        """When it began, in seconds from the conversation's start; None on a
        text conversation."""
        return self._timed("started")

    @property
    def ended(self) -> float | None:
        """When it ended, in seconds from the conversation's start; None on a
        text conversation."""
        return self._timed("ended")

    @property
    def silence_before(self) -> float | None:
        """The silence before it, in seconds: from the end of the other
        speaker's latest utterance begun by its start to its start, ``0.0``
        where it starts while the other is speaking or as the other starts;
        None on a text conversation, and where the other has said nothing before
        it."""
        return self._timed("silence_before")

    @property
    def overlaps(self) -> list[tuple[float, float]] | None:
        """Each stretch where the other speaker was speaking too, ``(started,
        ended)``, in seconds from the conversation's start, in order; None on a
        text conversation."""
        value = None if self._timing is None else list(self._timing.overlaps)
        noted(self._label, ("overlaps",), value)
        return value

    def _timed(self, name: str) -> float | None:
        value = None if self._timing is None else getattr(self._timing, name)
        noted(self._label, (name,), value)
        return value


class Message(_Said):
    """One message of the simulated user's."""

    __slots__ = ("_point",)

    def __init__(self, text: str, timing: Timing | None = None) -> None:
        self._text = text
        self._timing = timing
        self._label = "a message"
        self._point = -1

    def __repr__(self) -> str:
        return f"<{self._label}: {self._text!r}>"


class Instructions:
    """What the operator told the agent for a response, as the agent
    reported it: its words, ``told``, and the tools it was given, ``tools``,
    each ``{"name", "description", "parameters"}``, a parameter ``{"name",
    "description"}``. Its ``text`` is the words, then each tool as
    :func:`tool_written` writes it. It is no event: it has no point on
    the line, and a read of it is kept as a read of its response's."""

    __slots__ = ("_text", "_told", "_tools", "_label")

    def __init__(self, told: str, tools: Sequence[Mapping[str, Any]] = ()) -> None:
        self._told = told
        self._tools = tuple(tools)
        self._text = "\n\n".join(part for part in (told, *map(tool_written, self._tools))
                                 if part.strip())
        self._label = "a response"

    @property
    def text(self) -> str:
        """What the operator told the agent: its words, then its tools;
        ``""`` where the agent reported nothing."""
        noted(self._label, ("instructions", "text"), self._text)
        return self._text

    def __repr__(self) -> str:
        return f"<the instructions of {self._label}: {self._text!r}>"


def told_apart(instructions: Instructions) -> tuple[str, tuple[str, ...]]:
    """A response's instructions apart: the operator's words, and the names
    of the tools the agent was given, in the order it reported them."""
    return instructions._told, tuple(tool["name"] for tool in instructions._tools)


class Call:
    """One call the agent made to a tool: ``name``, ``arguments``, ``result``,
    ``error``, ``succeeded`` and, on a spoken conversation, ``at``, when it was
    made, each as the agent reported it, whether or not the package declares
    the tool. Whether it succeeded is worked out from its tool's ``succeeded_when``,
    or is given as ``succeeded``, already worked out, an error being what working
    it out raised."""

    __slots__ = ("_name", "_arguments", "_result", "_error", "_succeeded_when", "_succeeded",
                 "_label", "_point", "_made")

    def __init__(self, *, name: str, arguments: Any, result: Any, error: str,
                 succeeded_when: Callable[[Any], Any] | None, at: float | None = None,
                 succeeded: bool | Exception | None = None) -> None:
        self._name = name
        self._arguments = arguments
        self._result = None if error else result
        self._error = error
        self._succeeded_when = succeeded_when
        self._succeeded: bool | Exception | None = succeeded
        self._label = "a call"
        self._point = -1
        self._made = at

    @property
    def name(self) -> str:
        """The tool, by the name the agent called it."""
        noted(self._label, ("name",), self._name)
        return self._name

    @property
    def arguments(self) -> Any:
        """What the call was sent."""
        if not isinstance(self._arguments, (dict, list)):
            noted(self._label, ("arguments",), self._arguments)
        return self._arguments

    @property
    def result(self) -> Any:
        """What came back; None where the call failed."""
        if not isinstance(self._result, (dict, list)):
            noted(self._label, ("result",), self._result)
        return self._result

    @property
    def error(self) -> str:
        """The text of the error the tool reported; ``""`` where it reported
        none."""
        noted(self._label, ("error",), self._error)
        return self._error

    @property
    def at(self) -> float | None:
        """When the agent made it, in seconds from the conversation's start; None
        on a text conversation."""
        noted(self._label, ("at",), self._made)
        return self._made

    @property
    def succeeded(self) -> bool:
        """Whether the call reported no error and passed its tool's
        ``succeeded_when``."""
        if self._succeeded is None:
            self._succeeded = self._passed()
        if isinstance(self._succeeded, Exception):
            raise self._succeeded
        noted(self._label, ("succeeded",), self._succeeded)
        return self._succeeded

    def _passed(self) -> bool:
        if self._error:
            return False
        if self._succeeded_when is None:
            return True
        passed = self._succeeded_when(self._result)
        if not isinstance(passed, bool):
            raise TypeError(f"succeeded_when of the tool {self._name} returned "
                            f"{type(passed).__name__}, not a bool")
        return passed

    def __repr__(self) -> str:
        return f"<{self._label}: {self._name}>"


class Response(_Said):
    """One output of the agent's: ``calls``, in the order it made them, then
    ``text``, with ``instructions``, what the operator told the agent for
    it."""

    __slots__ = ("_calls", "_instructions", "_text_point")

    def __init__(self, text: str, calls: Sequence[Call], instructions: Instructions,
                 timing: Timing | None = None) -> None:
        self._text = text
        self._timing = timing
        self._calls = tuple(calls)
        self._instructions = instructions
        self._label = "a response"
        self._text_point: int | None = -1

    @property
    def calls(self) -> list[Call]:
        """Its calls, in the order it made them."""
        return list(self._calls)

    @property
    def instructions(self) -> Instructions:
        """What the operator told the agent for it, as the agent reported it;
        a part of a response carries those of the whole."""
        return self._instructions

    @property
    def _points(self) -> list[int]:
        return [one._point for one in self._calls] + (
            [self._text_point] if self._text_point is not None else [])

    def _part(self, start: int, stop: int) -> Response | None:
        """This response's part among the points ``start`` to ``stop``: itself
        where it lies whole among them, and None where none of it does."""
        points = self._points
        inside = [start <= point < stop for point in points]
        if all(inside):
            return self
        if not any(inside):
            return None
        text_inside = self._text_point is not None and start <= self._text_point < stop
        part = Response(self._text if text_inside else "",
                        [one for one in self._calls if start <= one._point < stop],
                        self._instructions, self._timing)
        part._label = self._label
        part._text_point = self._text_point if text_inside else None
        return part

    def __repr__(self) -> str:
        return f"<{self._label}: {self._text!r}, {counted(len(self._calls), 'call')}>"


class Conversation:
    """The conversation, or a side of it: its responses and messages in order,
    and when the conversation ended, or, ``unknown_end``, why that is not known.
    Iterating it gives them in that order."""

    __slots__ = ("_happenings", "_stop", "_ended", "_unknown_end")

    def __init__(self, happenings: Sequence[Message | Response], stop: int,
                 ended: float | None = None, unknown_end: str = "") -> None:
        self._happenings = tuple(happenings)
        self._stop = stop
        self._ended = ended
        self._unknown_end = unknown_end

    @property
    def ended(self) -> float | None:
        """When the conversation ended, in seconds from its start: how long its
        recording lasts; a side of it gives the conversation's. None on a text
        conversation. Where when it ended is not known, reading it stops the
        run, saying why."""
        if self._unknown_end:
            raise Stopped(self._unknown_end)
        noted(CONVERSATION_SUBJECT, ("ended",), self._ended)
        return self._ended

    def ended_by(self) -> str | None:
        """Who ended the conversation: ``"agent"`` or ``"simulated_user"``, the side
        that said it was done or hung up; None where it ended some other way, as
        when the line went silent or the test stopped it. A side of it gives the
        conversation's."""
        return current("conversation.ended_by()").ended_by()

    def agent_voice(self) -> Sequence[Any]:
        """Each utterance of the agent's on a spoken conversation, by the
        transcriber's word times, in order, with its ``started``, its ``ended``,
        its ``similarity``, how closely its voice matches the rest of the agent's
        speech in the call, as a cosine similarity of speaker embeddings, None
        where it isn't compared, and the ``windows`` of a long utterance, each
        with its own ``started``, ``ended`` and ``similarity``; none on a text
        conversation. It needs the ``voice`` extra. Where the recording isn't at
        hand, reading it stops the rule's function and leaves the rest of the
        rule on can't tell."""
        return current("conversation.agent_voice()").agent_voice()

    def agent_language(self) -> Sequence[Any]:
        """Each three-second window of the agent's utterances of three seconds or
        more on a spoken conversation, in order, with its ``utterance``, numbered
        among the agent's utterances from 1, its ``started``, its ``ended`` and
        its ``languages``: the probability of each language in it, by the
        language's name, such as ``"English"``; none on a text conversation. It
        needs the ``voice`` extra. Where the recording isn't at hand, reading it
        stops the rule's function and leaves the rest of the rule on can't
        tell."""
        return current("conversation.agent_language()").agent_language()

    def agent_numbers(self) -> Sequence[Any]:
        """Each number of four or more digits the agent said on a spoken
        conversation, by the transcriber's words, however it wrote them, in
        order, with its ``started`` and ``ended``, its words as the transcriber
        wrote them, ``transcribed``, its ``digits``, up to two of the agent's
        words just ``before`` it, every word a speech recogniser that writes
        numbers as they were said ``heard`` on the agent's track from a second
        before it to a second after, None for an amount of money or a year in a
        date, which aren't heard, and the ``words`` of those that say the
        number, None where they don't hold it; ``said()`` gives those words,
        and where they don't hold the number, reading them stops the rule's
        function and leaves the rest of the rule on can't tell. None on a text
        conversation. It needs the ``voice`` extra. Where the recording isn't
        at hand, reading it stops the rule's function and leaves the rest of
        the rule on can't tell."""
        return current("conversation.agent_numbers()").agent_numbers()

    def agent_filled(self) -> Sequence[tuple[float, float]]:
        """Each stretch of the agent's track on a spoken conversation that the
        line filled with silence because the agent's audio had not arrived,
        ``(started, ended)`` in seconds from the conversation's start, in order;
        none on a text conversation."""
        return current("conversation.agent_filled()").agent_filled()

    def person_sound(self) -> Sequence[tuple[float, float]]:
        """Each stretch of the person's track on a spoken conversation that holds
        speech, frame by frame, with no pause bridged: ``(started, ended)`` in
        seconds from the conversation's start, in order; none on a text
        conversation. An utterance runs on across its speaker's short pauses, so
        this says whether the person was making sound at a moment inside one.
        Where the recording isn't at hand, reading it stops the rule's function
        and leaves the rest of the rule on can't tell."""
        return current("conversation.person_sound()").person_sound()

    @property
    def responses(self) -> list[Response]:
        """Its responses, in order."""
        return [one for one in self._happenings if isinstance(one, Response)]

    @property
    def messages(self) -> list[Message]:
        """Its messages, in order."""
        return [one for one in self._happenings if isinstance(one, Message)]

    @property
    def calls(self) -> list[Call]:
        """Every call in every response, in order."""
        return [call for one in self.responses for call in one._calls]

    def __iter__(self) -> Iterator[Message | Response]:
        return iter(self._happenings)

    def _side(self, start: int, stop: int) -> Conversation:
        held: list[Message | Response] = []
        for one in self._happenings:
            part = one._part(start, stop) if isinstance(one, Response) else (
                one if start <= one._point < stop else None)
            if part is not None:
                held.append(part)
        return Conversation(held, max(start, stop), self._ended, self._unknown_end)

    def __repr__(self) -> str:
        said = counted(len(self._happenings), "response or message", "responses and messages")
        return f"<conversation with {said}>"


def whole(happenings: Sequence[Message | Response],
          ended: float | None = None, unknown_end: str = "") -> Conversation:
    """The conversation: ``happenings`` in order, placed on its line and named for
    the records a check keeps of them — ``message 2``, ``response 1``,
    ``call 3`` — and ``ended``, when it ended, on a spoken conversation, or,
    ``unknown_end``, why when it would have ended is not known."""
    point = 0
    counted = {"message": 0, "response": 0, "call": 0}
    for one in happenings:
        if isinstance(one, Message):
            counted["message"] += 1
            one._label, one._point = f"message {counted['message']}", point
            point += 1
            continue
        counted["response"] += 1
        one._label = one._instructions._label = f"response {counted['response']}"
        for call in one._calls:
            counted["call"] += 1
            call._label, call._point = f"call {counted['call']}", point
            point += 1
        one._text_point = point
        point += 1
    return Conversation(happenings, point, ended, unknown_end)


def named(happening: Message | Response | Call) -> str:
    """What a check's record calls an event: ``message 2``, ``response 1``,
    ``call 3``."""
    return happening._label


def span(happening: Any, word: str) -> tuple[int, int]:
    """The first and last points of a message, a response or a call; any
    other value is not an event, and ``word`` names what was given it."""
    if not isinstance(happening, (Message, Response, Call)):
        raise TypeError(f"{word} must be a message, a response or a call, not "
                        f"{type(happening).__name__}")
    if isinstance(happening, Response):
        points = happening._points
        return points[0], points[-1]
    return happening._point, happening._point


class _Ungiven:
    """What a keyword holds where it is not given; a signature shows it as
    ``...``."""

    def __repr__(self) -> str:
        return "..."


#: What a keyword holds where it is not given.
UNGIVEN: Any = _Ungiven()


class TheConversation:
    """``conversation``: the conversation a rule's function reads. Called, it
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
    is where the person's track holds speech."""

    __slots__ = ()

    def __call__(self, *, before: Any = UNGIVEN, after: Any = UNGIVEN) -> Conversation:
        held = _held()
        if before is UNGIVEN and after is UNGIVEN:
            raise TypeError("conversation(...) takes before=, after= or both, each an event")
        start = 0 if after is UNGIVEN else span(after, "after=")[1] + 1
        stop = held._stop if before is UNGIVEN else span(before, "before=")[0]
        if start > stop:
            raise ValueError(f"conversation(after={named(after)}, before={named(before)}) isn't a "
                             f"valid stretch: {named(before)} doesn't come after {named(after)}. A "
                             "stretch runs from the event given after= to a later one given "
                             "before=")
        return held._side(start, stop)

    @property
    def responses(self) -> list[Response]:
        """The conversation's responses, in order."""
        return _held().responses

    @property
    def messages(self) -> list[Message]:
        """The conversation's messages, in order."""
        return _held().messages

    @property
    def calls(self) -> list[Call]:
        """Every call in every response, in order."""
        return _held().calls

    @property
    def ended(self) -> float | None:
        """When the conversation ended, in seconds from its start: how long its
        recording lasts. None on a text conversation."""
        return _held().ended

    def ended_by(self) -> str | None:
        """Who ended the conversation: ``"agent"`` or ``"simulated_user"``; None where
        it ended some other way (:meth:`Conversation.ended_by`)."""
        return _held().ended_by()

    def agent_voice(self) -> Sequence[Any]:
        """How closely each utterance of the agent's matches the rest of its voice
        in the call (:meth:`Conversation.agent_voice`)."""
        return _held().agent_voice()

    def agent_language(self) -> Sequence[Any]:
        """The languages of each window of the agent's speech
        (:meth:`Conversation.agent_language`)."""
        return _held().agent_language()

    def agent_numbers(self) -> Sequence[Any]:
        """Each number of four or more digits the agent said, with the words
        heard there (:meth:`Conversation.agent_numbers`)."""
        return _held().agent_numbers()

    def agent_filled(self) -> Sequence[tuple[float, float]]:
        """Each stretch the line filled with silence for the agent
        (:meth:`Conversation.agent_filled`)."""
        return _held().agent_filled()

    def person_sound(self) -> Sequence[tuple[float, float]]:
        """Each stretch of the person's track that holds speech
        (:meth:`Conversation.person_sound`)."""
        return _held().person_sound()

    def __iter__(self) -> Iterator[Message | Response]:
        return iter(_held())

    def __repr__(self) -> str:
        return "conversation"


def quotable(happening: Message | Response) -> tuple[str, ...]:
    """The texts of a message or a response a quote may be taken from, in
    order: for a response, what each of its calls' tools returned — the text
    values of its result, or the text of the error the agent reported for
    it — then what it says. A blank text,
    empty or only whitespace, holds nothing to quote."""
    returned = ([text for call in happening.calls for text in (
        *_texts(call.result), *_texts(call.error))]
        if isinstance(happening, Response) else [])
    return (*returned, *((happening.text,) if happening.text.strip() else ()))


def _texts(value: Any) -> tuple[str, ...]:
    """The text values in a value, at any depth, in order."""
    if isinstance(value, str):
        return (value,) if value.strip() else ()
    if isinstance(value, Mapping):
        return tuple(text for one in value.values() for text in _texts(one))
    if isinstance(value, list):
        return tuple(text for one in value for text in _texts(one))
    return ()


def _held() -> Conversation:
    """The conversation the run in progress reads."""
    return current("conversation").conversation


conversation = TheConversation()
