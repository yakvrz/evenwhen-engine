"""The words a requirement is written with: ``requirement``, ``check``,
``judge``, ``records`` and ``changes``, beside ``conversation``; and
``reference``, a document the requirements' statements name.

A requirement is a ``def`` decorated with ``@requirement(statement=...)``,
taking no parameters. Its statement is the duty in plain words, and it holds
all of what the agent is held to: a word that reads two ways is clarified by
rewriting the statement. A docstring on the ``def`` is an ordinary
comment, which the engine never reads.

Its body is plain Python reading the conversation, and no model answers anything
in it. Code decides what it computes: ``check(truth)`` records one thing that
must hold, as yes or no, ``truth`` a ``bool``. Code also says when the
requirement applies: ``judge()``, reached, marks that the statement decides
there. It returns nothing; the run records where it was reached, and the judge
reads the statement against the whole conversation once, however many times the
run reached it. Given the events a moment the code measured is in, and what it
found there, ``judge(before, after, found="...")`` hands that moment on: the judge
answers for each moment the run handed on, and a flag rests on its moment. ``found``
names the agent ``{agent}`` and the person ``{person}``, as a standard's rule does, and the
prompt fills them with the package's ``AGENT_NAME`` and ``SIMULATED_USER_NAME``. Where what the
code measured can't settle the requirement and no judge could either, ``cant_tell(found)`` stops
the run: the requirement comes to can't tell on that conversation, ``found`` its reason, unless a
check before it was no.

``records(before=x)``, ``records(after=x)``, ``records(at="start")`` and
``records(at="end")`` are the records as they stood there. ``changes(a, b)``
lists the differences between two states of the records, each a
:class:`Change`, and ``changes(x)`` what the event ``x`` changed.

``reference(name, path)``, declared at module level, is a document the
requirements' statements name: a text, read from the file at ``path``, relative
to the package's directory, as the package loads (:func:`loading`), and ``name``
its label on the prompts. A requirement gives the references its statement names,
``given=(...)``, ``INSTRUCTIONS`` where what the operator told the agent is
evidence it needs, and ``RECORDING`` where it is judged by the audio judge on
a spoken conversation's recording; its prompt gives each under its name, and nothing it
is not given. Every prompt gives the tools' descriptions, so no requirement is
given them.

``standard(name, version, ...)``, declared at module level, takes ready-made
rules from one of the standards Evenwhen publishes (`evenwhen/standards/`):
``rules`` names the rules the package takes, or, where it names none,
the package takes every rule but those ``removed`` names; ``parameters`` sets
each value a rule it takes leaves open, the documents a rule names among them.
Each rule taken becomes one of the package's requirements. The declaration is
recorded as the package loads; the load checks it against the standard
(`package/standard_checks.py`).

``metric``, in ``metrics.py``, declares a quality metric: a ``def`` taking no parameters that reads
the conversation as a requirement does and returns a number, or None where it doesn't apply. It
can't reach ``check`` or ``judge``, so no outcome rests on it (`package/metrics.py`).
"""
from __future__ import annotations

import inspect
import itertools
import string
import sys
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evenwhen.authoring.conversation import UNGIVEN, Call, Message, Response, named, span
from evenwhen.authoring.reading import Unsettled, Where, current, noted, unrecorded

#: What a standard's rule and a moment's ``found`` name the agent and the person by,
#: ``{agent}`` and ``{person}``: each is filled with the package's ``AGENT_NAME`` and
#: ``SIMULATED_USER_NAME``.
AGENT, PERSON = "agent", "person"


@dataclass(frozen=True)
class Requirement:
    """One requirement: its ``name``, which identifies it in reports, its
    ``statement``, its ``function``, its body, and its ``section``: the name
    of the module of ``requirements/`` that declares it, empty for a package
    whose requirements are one file. The load sets the section. Its
    ``references`` are those its statement names, in the order the package
    declares them, ``instructions`` whether what the operator told the agent is
    given it, and ``recording`` whether a spoken conversation's recording is
    (``given=``)."""

    name: str
    statement: str
    function: Callable[[], None]
    section: str = ""
    references: tuple[Reference, ...] = ()
    instructions: bool = False
    recording: bool = False


@dataclass(frozen=True)
class Metric:
    """One quality metric: its ``name``, which identifies it in reports, the ``unit`` a report
    gives it in, and its ``function``, its body."""

    name: str
    unit: str
    function: Callable[[], Any]


class _Instructions:
    """What you told the agent, given to a rule that needs it as evidence:
    ``@requirement(statement=..., given=(INSTRUCTIONS,))``. The prompt then
    shows the instructions the agent reported and, before each response they
    changed for, what changed. A rule not given it is judged without them."""

    def __repr__(self) -> str:
        return "INSTRUCTIONS"


#: What the operator told the agent, given to a requirement that needs it as
#: evidence: ``@requirement(statement=..., given=(INSTRUCTIONS,))``.
INSTRUCTIONS = _Instructions()


class _Recording:
    """A spoken conversation's recording, given to a rule judged by the audio
    judge: ``@requirement(statement=..., given=(RECORDING,))``. The prompt
    then includes the recording, with the agent's track and the simulated
    user's, and a flag can quote a span of it by its times and the words heard
    there. A rule not given it is judged on the transcript. A package with no
    voice endpoint can't use it."""

    def __repr__(self) -> str:
        return "RECORDING"


#: A spoken conversation's recording, given to a requirement judged by the
#: audio judge: ``@requirement(statement=..., given=(RECORDING,))``.
RECORDING = _Recording()

#: What a requirement may be given beside its references.
_GIVEN = (_Instructions, _Recording)


def requirement(*declared: Any, statement: Any = UNGIVEN,
                given: Any = ()) -> Callable[[Callable[[], None]], Requirement]:
    """Declare a rule: ``@requirement(statement=...)`` on a ``def`` with no
    parameters, whose body reads the conversation.

    ``statement`` is the rule in plain words, naming the agent by
    ``AGENT_NAME``. Spacing in it is collapsed to single spaces. ``given`` is
    what the judge sees besides the conversation, the tools' descriptions and
    the records: each reference the statement names, ``INSTRUCTIONS`` if what
    you told the agent is evidence the rule needs, and ``RECORDING`` if the
    audio judge judges it on a spoken conversation's recording. A rule given
    nothing is judged on the conversation, with its calls and results, the
    tools' descriptions and the records alone."""
    if declared:
        raise TypeError("@requirement needs a statement: @requirement(statement=\"...\") on a def "
                        "with no parameters")
    if statement is UNGIVEN:
        raise TypeError("@requirement(...) needs statement=, the rule in plain words")
    if not isinstance(statement, str) or not statement.strip():
        raise ValueError(f"@requirement(statement={statement!r}): a statement must be a non-empty "
                         "text, the rule in plain words")
    said = " ".join(statement.split())
    if isinstance(given, (Reference, *_GIVEN)):
        given = (given,)
    if not isinstance(given, (tuple, list)):
        raise TypeError(f"@requirement(given={given!r}): given must be a tuple of the references "
                        "the statement names, plus INSTRUCTIONS if what you told the agent is "
                        "evidence it needs, and RECORDING if the audio judge judges it")
    for one in given:
        if not isinstance(one, (Reference, *_GIVEN)):
            raise TypeError(f"@requirement(given=...) has {one!r}: each thing given must be a "
                            "reference, declared with reference(name, path), INSTRUCTIONS or "
                            "RECORDING")
    repeated = [one for at, one in enumerate(given) if any(one is other for other in given[:at])]
    if repeated:
        raise ValueError(f"@requirement(given=...) gives {repeated[0]!r} twice")
    references = tuple(one for one in given if isinstance(one, Reference))
    instructions = any(one is INSTRUCTIONS for one in given)
    recording = any(one is RECORDING for one in given)

    def declare(function: Callable[[], None]) -> Requirement:
        if not inspect.isfunction(function):
            raise TypeError("@requirement(...) goes on a def")
        if inspect.signature(function).parameters:
            raise TypeError(f"the rule {function.__name__} takes parameters. A rule's function "
                            "takes none, and reads the conversation through the authoring API")
        return Requirement(function.__name__, said, function, references=references,
                           instructions=instructions, recording=recording)

    return declare


#: What ``requirement`` takes, as its reference shows it. It is called bare,
#: ``@requirement`` on a def, only to be refused naming ``statement=``, so
#: that is not among what it takes.
requirement.__signature__ = inspect.Signature([  # type: ignore[attr-defined]
    inspect.Parameter("statement", inspect.Parameter.KEYWORD_ONLY, annotation="str"),
    inspect.Parameter("given", inspect.Parameter.KEYWORD_ONLY, default=(),
                      annotation="tuple[Reference | INSTRUCTIONS | RECORDING, ...]")],
    return_annotation="Callable[[Callable[[], None]], Requirement]")


class Reference(str):
    """A document the requirements' statements name, as a text: what its
    file holds. ``name`` is its label on the prompts, ``path`` its file as
    declared, relative to the package's directory, and ``where`` where it is
    declared."""

    name: str
    path: str
    where: Where

    def __new__(cls, text: str, *, name: str, path: str, where: Where) -> Reference:
        held = super().__new__(cls, text)
        held.name, held.path, held.where = name, path, where
        return held


@dataclass(frozen=True)
class Adoption:
    """The rules a package takes from a standard, as ``standard(...)`` declares
    them: the standard's ``name`` and ``version``; the ``rules`` it takes, by
    their names, None where it takes every rule but those ``removed``; the value
    set for each parameter of the rules it takes, ``parameters``, by the
    parameter's name; and ``where`` it is declared."""

    name: str
    version: int
    rules: tuple[str, ...] | None
    removed: tuple[str, ...]
    parameters: Mapping[str, Any]
    where: Where


@dataclass(frozen=True)
class Declared:
    """What a package's modules declare as they are imported: its
    references, each read from its file, and the standards it adopts, each
    in the order declared."""

    references: list[Reference]
    standards: list[Adoption]


#: The directory of the package whose modules are being imported, where a
#: reference's file is read from, and what they have declared.
_LOADING: ContextVar[tuple[Path, Declared] | None] = ContextVar("loading", default=None)


@contextmanager
def loading(directory: Path) -> Iterator[Declared]:
    """Import a package's modules from ``directory`` within the block: each
    reference they declare, in any file they import, is read from there and
    kept, and each standard they adopt is kept, in the order declared, in
    what the block is given."""
    declared = Declared([], [])
    token = _LOADING.set((Path(directory), declared))
    try:
        yield declared
    finally:
        _LOADING.reset(token)


def reference(name: str, path: str) -> Reference:
    """Declare a reference: a document the rules' statements name, such as
    ``reference("the returns rules", "returns.md")``. ``name`` is its label in
    the prompts, with its spacing collapsed, and ``path`` is its file,
    relative to the package's directory, read as the package loads. A name or
    path that isn't a text, a missing or empty file, and a use outside a
    package's load all raise an error naming the declaration."""
    where = _where()
    said = f"reference({name!r}, {path!r})"
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"{said}: a reference's name must be a non-empty text, its label in the "
                         "prompts, such as \"the returns rules\"")
    if not isinstance(path, str) or not path.strip():
        raise ValueError(f"{said}: a reference's file must be a path relative to the package's "
                         "directory, such as \"returns.md\"")
    held = _LOADING.get()
    if held is None:
        raise RuntimeError(f"{said} can only be used at module level in a package: its file is "
                           "read from the package's directory as the package loads")
    directory, declared = held
    file = directory / path
    if not file.is_file():
        raise ValueError(f"{said}: there's no file {path} beside the package's modules")
    try:
        text = file.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"{said}: {path} isn't UTF-8 text: {error}") from None
    if not text.strip():
        raise ValueError(f"{said}: {path} has no text")
    made = Reference(text, name=" ".join(name.split()), path=path, where=where)
    declared.references.append(made)
    return made


def metric(*declared: Any, unit: Any = UNGIVEN) -> Callable[[Callable[[], Any]], Metric]:
    """Declare a quality metric in ``metrics.py``: ``@metric(unit="words")`` on a ``def`` with no
    parameters, named as reports name the metric. Its body reads the conversation and the records
    as a rule's does, and returns a number, or None where the metric doesn't apply to the
    conversation. A yes or no counts as 1 or 0, so its mean is a rate. It runs on every
    conversation with no model and costs nothing, a report gives it as a distribution over the
    conversations, and it never changes a flag."""
    if declared:
        raise TypeError("@metric needs a unit: @metric(unit=\"words\") on a def with no parameters")
    if unit is UNGIVEN:
        raise TypeError("@metric(...) needs unit=, what its number counts, such as \"words\"")
    if not isinstance(unit, str) or not unit.strip():
        raise ValueError(f"@metric(unit={unit!r}): a unit must be a non-empty text, such as "
                         "\"words\"")

    def declare(function: Callable[[], Any]) -> Metric:
        if not inspect.isfunction(function):
            raise TypeError("@metric(...) goes on a def")
        if inspect.signature(function).parameters:
            raise TypeError(f"the metric {function.__name__} takes parameters. A metric's "
                            "function takes none, and reads the conversation through the "
                            "authoring API")
        return Metric(function.__name__, " ".join(unit.split()), function)

    return declare


def standard(name: str, version: int, *, rules: Any = None, removed: Any = (),
             parameters: Any = None) -> Adoption:
    """Take ready-made rules from a standard Evenwhen publishes, such as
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
    declaration."""
    where = _where()
    said = f"standard({name!r}, {version!r})"
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"{said}: a standard's name must be a text, such as \"Statements\"")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ValueError(f"{said}: a standard's version must be a whole number, 1 or more")
    if rules is not None and (isinstance(rules, str) or not isinstance(rules, (tuple, list))
                              or not all(isinstance(one, str) for one in rules)):
        raise TypeError(f"{said}: rules= must be a tuple of the names of the rules taken, such "
                        "as (\"says_an_action_happened_only_once_confirmed\",)")
    if rules is not None and not rules:
        raise ValueError(f"{said}: rules= names no rule. Name each rule the package takes, or "
                         "leave the standard out")
    if isinstance(removed, str) or not isinstance(removed, (tuple, list)) or not all(
            isinstance(one, str) for one in removed):
        raise TypeError(f"{said}: removed= must be a tuple of the names of the rules removed, such "
                        "as (\"limits_asking_again\",)")
    if rules is not None and removed:
        raise TypeError(f"{said} gives both rules= and removed=. Name the rules the package takes "
                        "with rules=, or take every rule but some with removed=")
    if parameters is None:
        parameters = {}
    if not isinstance(parameters, Mapping) or not all(isinstance(one, str)
                                                      for one in parameters):
        raise TypeError(f"{said}: parameters= must be a dict from each parameter's name to its "
                        "value, such as {\"answers_within\": 2}")
    held = _LOADING.get()
    if held is None:
        raise RuntimeError(f"{said} can only be used at module level in the package's requirements")
    made = Adoption(" ".join(name.split()), version, None if rules is None else tuple(rules),
                    tuple(removed), dict(parameters), where)
    held[1].standards.append(made)
    return made


def check(truth: bool) -> None:
    """Record one thing that must be true, as yes or no, decided by code."""
    held = current("check(...)")
    if not isinstance(truth, bool):
        raise TypeError(f"check(...) takes a bool, True or False, not {type(truth).__name__}")
    held.check(truth, _where())


def cant_tell(found: str) -> None:
    """Stop the run where what the code measured can't settle the requirement: it comes to
    can't tell on this conversation, unless a check before it was no, and ``found``, in plain
    words, says what was measured and why that doesn't settle it, as the report gives it. Every
    check before it stands."""
    current("cant_tell(...)")
    if not isinstance(found, str) or not found.strip():
        raise TypeError("cant_tell(...) takes a text: what was measured and why it doesn't "
                        "settle the rule")
    raise Unsettled(found)


def judge(*events: Message | Response | Call, found: str = "") -> None:
    """Send the rule to the judge: the judge reads the rule's statement against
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
    moments or reaches ``judge()`` with nothing, never both."""
    held = current("judge(...)")
    if not isinstance(found, str):
        raise TypeError(f"judge(found=...) takes a text, what the code measured, not "
                        f"{type(found).__name__}")
    try:
        fields = [(field, spec, conversion) for _, field, spec, conversion
                  in string.Formatter().parse(found) if field is not None]
    except ValueError as error:
        raise ValueError(f"judge(found={found!r}): {error}. A brace that is part of the text is "
                         "written twice, {{ or }}") from None
    unknown = [f"{{{field}}}" for field, spec, conversion in fields
               if field not in (AGENT, PERSON) or spec or conversion]
    if unknown:
        raise ValueError(f"judge(found={found!r}) names {', '.join(unknown)}: it names the agent "
                         "{agent} and the person {person}, and nothing else. A brace that is "
                         "part of the text is written twice, {{ or }}")
    if found.strip() and not events:
        raise TypeError("judge(found=...) names no event: give the messages, responses or calls "
                        "the moment is in, such as judge(before, after, found=\"...\")")
    for event in events:
        span(event, "each event judge(...) is given")
    held.judge(_where(), tuple(named(event) for event in events), " ".join(found.split()))


def records(*, before: Any = UNGIVEN, after: Any = UNGIVEN, at: Any = UNGIVEN) -> Any:
    """The records before or after an event, or at the start or the end."""
    held = current("records(...)")
    given = [(word, value) for word, value in (("before", before), ("after", after),
                                                ("at", at)) if value is not UNGIVEN]
    if len(given) != 1:
        raise TypeError("records(...) takes one of before=, after= and at=")
    word, value = given[0]
    if word == "at" and value not in ("start", "end"):
        raise ValueError(f"records(at=...) must be \"start\" or \"end\", not {value!r}")
    if word != "at":
        span(value, f"records({word}=...)")
    return held.records((word, value))


@dataclass(frozen=True)
class Change:
    """One difference between two states of the records: where it is, and
    what stood there in each, as a list of one, or empty where nothing did."""

    path: list[Any]
    before: list[Any]
    after: list[Any]


def changes(a: Any, b: Any = UNGIVEN) -> list[Change]:
    """The differences between two states of the records. Given one event, what
    it changed."""
    held = current("changes(...)")
    if b is UNGIVEN:
        span(a, "changes(x)")
        subject = f"what {named(a)} changed"
        a, b = records(before=a), records(after=a)
    else:
        subject = "the changes between two states of the records"
    for state in (a, b):
        if not isinstance(state, Mapping):
            raise TypeError("changes(a, b) takes two states of the records, as records(...) "
                            f"gives them, not {type(state).__name__}")
    with unrecorded():
        found = _differences(a, b, held.schema)
    for change in found:
        noted(subject, tuple(change.path), {"before": change.before, "after": change.after})
    return found


def _differences(before: Mapping[str, Any], after: Mapping[str, Any],
                 schema: Mapping[str, Any]) -> list[Change]:
    """Each difference, in the order ``RECORDS`` declares its fields: a keyed
    list's records matched by their key and compared field by field, a
    top-level object compared field by field, and anything else whole."""
    fields = schema.get("properties") or {}
    found: list[Change] = []
    for name in _in_order(fields, before, after):
        declared = fields.get(name) if isinstance(fields.get(name), Mapping) else {}
        was, now = before.get(name), after.get(name)
        key = declared.get("key")
        if key and isinstance(was, list) and isinstance(now, list):
            found += _keyed(name, key, was, now)
        elif isinstance(was, Mapping) and isinstance(now, Mapping):
            found += _fields([name], was, now)
        elif name not in before or name not in after or was != now:
            found.append(Change([name], _one(before, name), _one(after, name)))
    return found


def _keyed(name: str, key: str, was: list[Any], now: list[Any]) -> list[Change]:
    before, after = _by_key(name, key, was), _by_key(name, key, now)
    found: list[Change] = []
    for value in dict.fromkeys([*before, *after]):
        if value not in after:
            found.append(Change([name, value], [before[value]], []))
        elif value not in before:
            found.append(Change([name, value], [], [after[value]]))
        else:
            found += _fields([name, value], before[value], after[value])
    return found


def _by_key(name: str, key: str, items: list[Any]) -> dict[Any, Any]:
    held: dict[Any, Any] = {}
    for item in items:
        if not isinstance(item, Mapping) or key not in item:
            raise ValueError(f"an item of {name} has no {key!r}, the key its records are "
                             "matched by")
        if item[key] in held:
            raise ValueError(f"two items of {name} have the key {item[key]!r}")
        held[item[key]] = item
    return held


def _fields(path: list[Any], was: Mapping[str, Any], now: Mapping[str, Any]) -> list[Change]:
    return [Change([*path, name], _one(was, name), _one(now, name))
            for name in dict.fromkeys([*was, *now])
            if name not in was or name not in now or was[name] != now[name]]


def _one(state: Mapping[str, Any], name: str) -> list[Any]:
    return [state[name]] if name in state else []


def _in_order(fields: Mapping[str, Any], *states: Mapping[str, Any]) -> list[str]:
    return list(dict.fromkeys([*fields, *(name for state in states for name in state)]))


def folded(label: str) -> str:
    """A label as labels are told apart: case and spacing aside."""
    return " ".join(label.split()).casefold()


def _where() -> Where:
    """Where the word that calls this was called from: the file, and the
    first and last lines of the call."""
    frame = sys._getframe(2)
    code = frame.f_code
    line, end_line, _start, _end = next(
        itertools.islice(code.co_positions(), frame.f_lasti // 2, None),
        (frame.f_lineno, frame.f_lineno, None, None))
    return Where(code.co_filename, line or frame.f_lineno, end_line or line or frame.f_lineno)
