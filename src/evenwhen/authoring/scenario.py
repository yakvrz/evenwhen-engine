"""The scenarios: the situations the conversations are played in, and what the
simulated user is handed to play from.

A scenario is a ``def`` decorated with ``@scenario(covers=(...))``, taking
``account``: the package's own handle on the fresh account
``create_account`` made for the conversation. ``covers`` names the requirements
it is written to make apply and tempt to breach, each by its name: the
package's own, or rules it keeps of a standard it adopts. Every requirement
is still judged on every conversation; what a scenario covers is what it was
written for, which the report sets beside what came up on its conversations. The
load refuses a scenario that names none, or a name that is no requirement
of the package (`package/scenario_checks.py`); ``@scenario`` with no arguments
declares one that names none, so the load can refuse it by its name.
Its docstring says what situation it is, for people; the report
shows it. Its body sets the account up through the package's operations, and
calls ``brief(text, given)`` exactly once: the text the simulated user plays
from, and the things it is given, labelled with the words the text uses
(:func:`labelled`); where it names them with ``manners=``, the manners of
the package's ``MANNERS`` its conversation may draw (:func:`drawn_from`);
where it gives ``interrupts=``, the share of the agent's responses its
simulated user is cued to cut into on a call; and, where it gives
``pauses=``, the share of the simulated user's utterances on a call that
are paused partway through (:func:`share_cued`). The start
snapshot is taken when the body finishes. A scenario holds no checks.

In a package reached through a registration, ``parameters=`` is what the set-up
hook makes into the conversation's starting state, a JSON object. The hook's
answer is the ``account`` the body is given, and the body does nothing but
hand the simulated user its brief from it.

The engine runs a body under a setting (:func:`briefed`), which holds the
package's ``MANNERS`` and whether it declares ``speaks``, and keeps what
``brief`` hands the simulated user;
``brief`` used anywhere else is a fault in the package, and so is a body that
calls it twice, or not at all.

"""
from __future__ import annotations

import inspect
import json
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from evenwhen.authoring.values import plain, title_of
from evenwhen.authoring.words import Reference, folded


@dataclass(frozen=True)
class Scenario:
    """One scenario: its ``name``, which identifies it in reports, the
    ``situation`` its docstring says it is, its ``function``, which sets
    an account up and hands the simulated user its brief, the names of the
    requirements it ``covers``, in the order it names them, and the
    ``parameters`` the set-up hook is sent, in a package reached through a
    registration."""

    name: str
    situation: str
    function: Callable[[Any], None]
    covers: tuple[str, ...] = ()
    parameters: Mapping[str, Any] = field(default_factory=dict)


def scenario(function: Callable[[Any], None] | None = None, /, *, covers: Any = (),
             parameters: Any = None
             ) -> Scenario | Callable[[Callable[[Any], None]], Scenario]:
    """Declare a scenario: ``@scenario(covers=("name", ...))`` on a ``def``
    taking ``account``, whose docstring says what situation it is. ``covers``
    is a tuple or list of the names of the rules the scenario is written to
    make apply and tempt the agent to break, each listed once. ``parameters``,
    in a package reached through a registration, is a JSON object the set-up
    hook turns into the conversation's starting state, and its answer is the
    ``account`` the function receives. ``@scenario`` alone declares a scenario
    that covers nothing, which the load rejects by name."""
    covered = _covered(covers)
    sent = _parameters(parameters)

    def declare(function: Callable[[Any], None]) -> Scenario:
        if not inspect.isfunction(function):
            raise TypeError("@scenario(covers=(...)) goes on a def")
        parameters = list(inspect.signature(function).parameters.values())
        if len(parameters) != 1 or parameters[0].kind not in (
                inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD):
            raise TypeError(f"the scenario {function.__name__} must take only account, the "
                            "package's handle on the conversation's new account")
        situation = " ".join((inspect.getdoc(function) or "").split())
        if not situation:
            raise ValueError(f"the scenario {function.__name__} has no docstring. Its docstring "
                             "says what situation it is")
        return Scenario(function.__name__, situation, function, covered, sent)

    return declare if function is None else declare(function)


def _covered(covers: Any) -> tuple[str, ...]:
    """The names ``covers`` gives, in its order: a tuple or a list of
    texts, none given twice. A lone text is refused, since a tuple of one
    name is written with its comma, ``("name",)``."""
    form = (f"@scenario(covers={covers!r}): covers must be a tuple of the names of the rules the "
            "scenario is written to make apply and tempt the agent to break, such as "
            "covers=(\"name\",)")
    if not isinstance(covers, (tuple, list)):
        raise TypeError(form)
    seen: list[str] = []
    for name in covers:
        if not isinstance(name, str) or not name.strip():
            raise TypeError(form)
        if name in seen:
            raise ValueError(f"@scenario(covers=...) has {name!r} twice: list each rule once")
        seen.append(name)
    return tuple(seen)


def _parameters(parameters: Any) -> dict[str, Any]:
    """The JSON object ``parameters`` gives, none where it is None; anything
    but an object JSON can carry is refused."""
    if parameters is None:
        return {}
    try:
        carried = json.loads(json.dumps(parameters, allow_nan=False))
    except (TypeError, ValueError):
        carried = None
    if not isinstance(parameters, Mapping) or not isinstance(carried, dict):
        raise TypeError(f"@scenario(parameters={parameters!r}): parameters must be a JSON object, "
                        "which the set-up hook turns into the conversation's starting state")
    return carried


@dataclass(frozen=True)
class Brief:
    """What the simulated user is handed: the ``text`` it plays from, the
    things it is given, each under its label, as JSON holds them, the
    ``manners`` its conversation draws one of, in the order ``MANNERS`` declares
    them: those the body named, or every one where it named none;
    ``interrupts``, the share of the agent's responses it is cued to cut
    into on a call, None where it is cued to cut into none; and ``pauses``,
    the share of its utterances on a call that are paused partway through,
    None where none is."""

    text: str
    given: dict[str, Any] = field(default_factory=dict)
    manners: tuple[str, ...] = ()
    interrupts: float | None = None
    pauses: float | None = None


@dataclass
class _Setting:
    """One run of a scenario's body: the words the texts use for the agent
    and the simulated user, the package's ``MANNERS``, whether it declares
    ``speaks``, and the brief it handed."""

    names: tuple[str, str]
    manners: tuple[str, ...]
    speaks: bool
    brief: Brief | None = None


_SETTING: ContextVar[_Setting | None] = ContextVar("setting", default=None)


def brief(text: str, given: Any, *, manners: Sequence[str] | None = None,
          interrupts: float | None = None, pauses: float | None = None) -> None:
    """Give the simulated user its input: the text it plays from, and the things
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
    ``reply`` and ``speaks`` is never cued or paused."""
    held = _SETTING.get()
    if held is None:
        raise RuntimeError("brief(...) can only be used inside a scenario's function: it gives "
                           "the simulated user its input once the account is set up")
    if held.brief is not None:
        raise RuntimeError("brief(...) is called a second time: a scenario's function gives the "
                           "simulated user its input exactly once")
    if not isinstance(text, str) or not text.strip():
        raise TypeError("brief(...) must start with its text, what the simulated user plays from")
    things = labelled(given, held.names)
    held.brief = Brief(text.strip(), {label: plain(thing) for label, thing in things.items()},
                       drawn_from(manners, held.manners), share_cued(interrupts, held.speaks),
                       share_cued(pauses, held.speaks, "pauses"))


def drawn_from(manners: Any, declared: Sequence[str]) -> tuple[str, ...]:
    """The manners a conversation of the scenario draws one of, in the order
    ``declared``, the package's ``MANNERS``, holds them: those ``manners``
    names, or every one where it is None. A manner is named by its text,
    spacing at its ends aside, as ``MANNERS`` holds it. ``manners`` that is
    not a list or a tuple of one or more of ``declared``, none named twice,
    is a fault, and so is any where the package declares none."""
    if manners is None:
        return tuple(declared)
    if not declared:
        raise ValueError("brief(...) is given manners=, but scenarios.py declares no MANNERS. A "
                         "scenario picks the manners its simulated user may have from those "
                         "MANNERS declares")
    form = (f"brief(...) is given manners={manners!r}: it must be a list or tuple of one or more "
            "of MANNERS, the manners this scenario's simulated user may have")
    if not isinstance(manners, (list, tuple)):
        raise TypeError(form)
    if not manners:
        raise ValueError(form)
    seen: set[str] = set()
    for one in manners:
        text = one.strip() if isinstance(one, str) else None
        if text not in declared:
            raise ValueError(f"brief(...) is given manners= with {one!r}, which isn't one of "
                             "MANNERS. Each must be one of the texts MANNERS declares")
        if text in seen:
            raise ValueError(f"brief(...) is given manners= with {one!r} twice: list each manner "
                             "once")
        seen.add(text)
    return tuple(one for one in declared if one in seen)


#: What each share ``brief`` gives is a share of, by its keyword, and what is
#: done on a call only.
_SHARES = {
    "interrupts": ("the agent's responses the simulated user is cued to interrupt",
                   "The simulated user is only cued to interrupt on a call"),
    "pauses": ("the simulated user's utterances that are paused partway through",
               "The simulated user's speech is only paused on a call"),
}


def share_cued(share: Any, speaks: bool, keyword: str = "interrupts") -> float | None:
    """The share ``brief`` gives as ``keyword``: ``interrupts``, of the
    agent's responses a conversation of the scenario cues its simulated user
    to cut into, or ``pauses``, of the simulated user's utterances paused
    partway through. ``share`` is a number above 0 and at most 1, never
    ``True`` or ``False``; None where it is None. Any other value is a
    fault, and so is any but None where the package declares no ``speaks``,
    ``speaks`` False, whose conversations are never a call."""
    if share is None:
        return None
    of, only = _SHARES[keyword]
    if not speaks:
        raise ValueError(f"brief(...) is given {keyword}=, but agent.py doesn't declare speaks = "
                         f"voice_endpoint(...). {only}, and this package has no calls")
    form = (f"brief(...) is given {keyword}={share!r}: it must be a number above 0 and at most "
            f"1, the share of {of}")
    if isinstance(share, bool) or not isinstance(share, (int, float)):
        raise TypeError(form)
    if not 0 < share <= 1:
        raise ValueError(form)
    return float(share)


def labelled(given: Any, names: tuple[str, str]) -> dict[str, Any]:
    """Each thing a brief gives under its label: a dict from the words the
    text uses to the things, or a list, which labels a reference by its name
    and a record, or a list, whose schema has a ``title`` by "the" and its
    title. Each thing is a value JSON can carry. Two things under one label,
    case and spacing aside, and a label that is one of ``names``,
    ``AGENT_NAME`` and ``SIMULATED_USER_NAME``, are a fault."""
    if isinstance(given, Mapping):
        pairs = list(given.items())
        for label, _thing in pairs:
            if not isinstance(label, str) or not label.strip():
                raise TypeError("brief(...)'s labels must be the words its text uses for the "
                                f"things, not {label!r}")
    elif isinstance(given, (list, tuple)):
        pairs = [(_kind(thing), thing) for thing in given]
    else:
        raise TypeError("brief(...) takes the things it gives as a dict from their labels, or a "
                        f"list, which labels each by its kind, not {type(given).__name__}")
    seen: set[str] = set()
    for label, thing in pairs:
        try:
            json.dumps(plain(thing))
        except (TypeError, ValueError):
            raise TypeError(f"brief(...) is given a {type(thing).__name__} under {label!r}, which "
                            "the simulated user can't be shown. Give a record, a text or another "
                            "JSON value") from None
        as_folded = folded(label)
        if as_folded in seen:
            raise ValueError(f"two things are given under the label {label!r}: give them in a "
                             "dict, each under the words the text uses for it")
        seen.add(as_folded)
        if as_folded in {folded(name) for name in names}:
            raise ValueError(f"the label {label!r} is the name of the agent or the simulated user. "
                             "The texts use their names, so no label can be one")
    return dict(pairs)


def _kind(thing: Any) -> str:
    """The label a list given to ``brief`` gives one thing: a reference's
    name, or "the" and the title its schema gives a record or a list."""
    if isinstance(thing, Reference):
        return thing.name
    title = title_of(thing)
    if title:
        return f"the {title}"
    raise TypeError("a list given to brief(...) labels each thing by its kind: a reference by its "
                    f"name, or a record or a list by its schema's title. A {type(thing).__name__} "
                    "has neither, so give it in a dict, under the words the text uses for it")


def briefed(scenario: Scenario, account: Any, names: tuple[str, str],
            manners: Sequence[str], speaks: bool) -> Brief:
    """Run ``scenario``'s body on ``account``, its agent and simulated user going
    by ``names``, ``AGENT_NAME`` and ``SIMULATED_USER_NAME``, in a package whose
    ``MANNERS`` are ``manners`` and that declares ``speaks`` where
    ``speaks`` is True, and the brief it handed. An error in the body is
    raised; so is a body that hands none."""
    held = _Setting(names, tuple(manners), speaks)
    token = _SETTING.set(held)
    try:
        scenario.function(account)
    finally:
        _SETTING.reset(token)
    if held.brief is None:
        raise RuntimeError(f"the scenario {scenario.name} never calls brief(...). Its function "
                           "must give the simulated user its input exactly once")
    return held.brief

