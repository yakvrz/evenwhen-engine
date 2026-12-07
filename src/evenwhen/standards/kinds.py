"""What the values a standard's rule leaves open are, how its sentence is said with them, and a
standard's text and rules from its sections, whether its rules hold their code or not.

A rule's sentence names the agent ``{agent}`` and the person it talks with ``{person}``, and each
value it leaves open by the parameter's name, ``{answers_within}``. Each parameter has a
:class:`Kind`, which says whether a value is one and how the sentence writes it. A package checks
the values it sets against these, and its statements say the sentences with them, without any of
the rules' code.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from evenwhen.authoring.words import Reference
from evenwhen.core.report_format import seconds_said

#: What a rule's sentence names the agent and the person by, and what its
#: published text says for each.
AGENT, PERSON = "agent", "person"
PUBLISHED = {AGENT: "the agent", PERSON: "the person"}


@dataclass(frozen=True)
class Kind:
    """What a parameter's value is: ``name``, by which the library names it; ``described``, as a
    refusal says it; ``accepts``, whether a value is one, given the package's tool names;
    ``written``, the value as the rule's sentence says it; and ``unit``, what the standard's text
    says after the parameter, where the value written carries its unit."""

    name: str
    described: str
    accepts: Callable[[Any, Sequence[str]], bool]
    written: Callable[[Any], str]
    unit: str = ""


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def _times(value: int) -> str:
    return {1: "once", 2: "twice"}.get(value, f"{value} times")


def _either(value: Sequence[str]) -> str:
    return " or ".join([", ".join(value[:-1]), value[-1]] if len(value) > 1 else value)


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _spaced(value: str) -> str:
    return " ".join(value.split())


#: A number of seconds above 0.
SECONDS = Kind("seconds", "a number of seconds above 0", lambda value, _tools: _number(value),
               seconds_said, "seconds")
#: How many times, a whole number of 1 or more.
TIMES = Kind("times", "a whole number of 1 or more",
             lambda value, _tools: isinstance(value, int) and not isinstance(value, bool)
             and value >= 1, _times, "times")
#: A number of words a minute, above 0.
WORDS_A_MINUTE = Kind("words_a_minute", "a number of words a minute above 0",
                      lambda value, _tools: _number(value), lambda value: f"{value:g}")
#: A language, by its name.
LANGUAGE = Kind("language", "a language's name, such as \"English\"",
                lambda value, _tools: _text(value), _spaced)
#: A text the rule's sentence says as it is written.
TEXT = Kind("text", "a non-empty text", lambda value, _tools: _text(value), _spaced)
#: One or more of the package's tools, by name.
TOOLS = Kind("tools", "a list of one or more of the tools agent.py declares in TOOLS, by name",
             lambda value, tools: isinstance(value, (list, tuple)) and bool(value)
             and all(isinstance(one, str) and one in tools for one in value)
             and len(set(value)) == len(value), _either)
#: One or more of the package's references, written by their names. A rule's
#: requirement is given exactly those.
REFERENCES = Kind("references", "a list of one or more of the package's references, each "
                  "declared with reference(name, path)",
                  lambda value, _tools: isinstance(value, (list, tuple)) and bool(value)
                  and all(isinstance(one, Reference) for one in value)
                  and len({one.name for one in value}) == len(value),
                  lambda value: _either([one.name for one in value]))

#: Every kind, by its name.
KINDS: dict[str, Kind] = {one.name: one for one in (SECONDS, TIMES, WORDS_A_MINUTE, LANGUAGE,
                                                     TEXT, TOOLS, REFERENCES)}


def said(sentence: str, parameters: Mapping[str, Kind], names: Mapping[str, str],
         values: Mapping[str, Any]) -> str:
    """A rule's ``sentence`` with the agent and the person named by ``names`` and each of its
    ``parameters``' value written, its first letter a capital."""
    written = sentence.format(**names, **{name: kind.written(values[name])
                                          for name, kind in parameters.items()})
    written = " ".join(written.split())
    return written[:1].upper() + written[1:]


def published(sentence: str, parameters: Mapping[str, Kind]) -> str:
    """A rule's ``sentence`` as its standard's text says it: the agent and the person named as
    such and each of its ``parameters`` as ``[name]``, followed by its unit where the value
    carries one."""
    written = sentence.format(**PUBLISHED, **{
        name: " ".join((f"[{name}]", kind.unit)).strip() for name, kind in parameters.items()})
    return written[:1].upper() + written[1:]


def standard_text(label: str, sections: Sequence[tuple[str, Sequence[Any]]]) -> str:
    """A standard's document: its title, ``label``, then each heading of ``sections`` and each
    rule's sentence under it, as :func:`published` says it; each rule has its ``sentence`` and
    its ``parameters``."""
    lines = [f"# {label}", ""]
    for heading, rules in sections:
        if heading:
            lines += [f"## {heading}", ""]
        lines += [f"- {published(one.sentence, one.parameters)}" for one in rules]
        lines.append("")
    return "\n".join(lines)


def rules_of(sections: Sequence[tuple[str, Sequence[Any]]]) -> tuple[Any, ...]:
    """Every rule of a standard's ``sections``, in its order."""
    return tuple(one for _, rules in sections for one in rules)
