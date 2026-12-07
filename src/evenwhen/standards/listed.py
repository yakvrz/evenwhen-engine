"""The standards Evenwhen publishes, as plain data: each version's rules, their sentences, the
values they leave open and their patterns, without any rule's code.

This is what a package needs to take rules by name: to check the rules and values a declaration
names (:meth:`ListedStandard.refused`), to say each rule's statement (:meth:`ListedRule.said`),
and to record the standard by its fingerprints (:attr:`ListedStandard.fingerprint`). The rules'
code runs in the engine's process (`standards/standard.py`).
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from evenwhen.authoring.reading import Where
from evenwhen.core.report_format import listed
from evenwhen.standards.kinds import REFERENCES, Kind, published, rules_of, said, standard_text


@dataclass(frozen=True)
class Pattern:
    """One rule's patterns: the scenario's ``situation``, what its ``setup``
    holds, and its ``brief``, with ``interrupts``, the share of the agent's
    responses the counterpart is cued to cut into, where the rule turns on a
    cut-in; and the ``mutant``."""

    situation: str
    setup: str
    brief: str
    mutant: str
    interrupts: float | None = None


@dataclass(frozen=True)
class ListedRule:
    """One rule of a standard: its ``name``, which names the rule a package takes; its
    ``sentence``; each parameter's :class:`~evenwhen.standards.kinds.Kind`, by name, in the
    order its code takes them; whether it is given ``INSTRUCTIONS`` and ``RECORDING``; whether
    its code can reach ``judge()`` on some conversation, ``reaches_judge``; where its code is
    defined, ``where``, its file and its first line as a requirement's is; and its ``pattern``."""

    name: str
    sentence: str
    parameters: Mapping[str, Kind]
    instructions: bool
    recording: bool
    reaches_judge: bool
    where: Where
    pattern: Pattern

    def said(self, names: Mapping[str, str], values: Mapping[str, Any]) -> str:
        """The sentence with the agent and the person named by ``names`` and each parameter's
        value written, its first letter a capital."""
        return said(self.sentence, self.parameters, names, values)

    def references(self, values: Mapping[str, Any]) -> tuple[Any, ...]:
        """The references its parameters of the kind :data:`~evenwhen.standards.kinds.REFERENCES`
        name among ``values``: exactly those the rule is given."""
        return tuple(held for name, kind in self.parameters.items()
                     if kind is REFERENCES for held in values[name])


@dataclass(frozen=True)
class ListedStandard:
    """One version of a standard: its ``name``, its ``version``, its rules under its headings,
    in its order, ``sections`` each ``(heading, rules)``, the heading empty where it has one
    section; the fingerprints of its text and its code; and what it ``changed`` from the
    version before it, empty for a standard's first."""

    name: str
    version: int
    sections: tuple[tuple[str, tuple[ListedRule, ...]], ...]
    text_sha256: str
    code_sha256: str
    changed: str = ""

    @property
    def label(self) -> str:
        """The standard as a report names it: its name and its version."""
        return f"{self.name}, version {self.version}"

    @property
    def rules(self) -> tuple[ListedRule, ...]:
        """Every rule, in the standard's order."""
        return rules_of(self.sections)

    @property
    def text(self) -> str:
        """The document (:func:`~evenwhen.standards.kinds.standard_text`)."""
        return standard_text(self.label, self.sections)

    @property
    def fingerprint(self) -> dict[str, Any]:
        """What a package records of the standard it takes rules from: its name, its version,
        and the fingerprints of its text and its code."""
        return {"name": self.name, "version": self.version,
                "text_sha256": self.text_sha256, "code_sha256": self.code_sha256}

    def text_of(self, one: ListedRule) -> str:
        """One rule's sentence as the standard's text says it."""
        return published(one.sentence, one.parameters)

    def refused(self, removed: Sequence[str], parameters: Mapping[str, Any],
                tools: Sequence[str]) -> list[str]:
        """Why taking every rule but ``removed`` with ``parameters`` set is refused, each by
        name, ``tools`` the package's tool names: a rule removed the standard does not hold, or
        removed twice; a parameter of a rule kept that is not set; a parameter set that no rule
        kept takes; and a value that is not one its parameter takes."""
        held = [one.name for one in self.rules]
        reasons = [f"removes the rule {name!r}, which {self.label} doesn't have. Its rules are "
                   f"{', '.join(held)}" for name in dict.fromkeys(removed) if name not in held]
        reasons += [f"removes the rule {name!r} twice" for name in dict.fromkeys(removed)
                    if removed.count(name) > 1]
        kept = [one for one in self.rules if one.name not in removed]
        taken: dict[str, Kind] = {}
        for one in kept:
            for name, kind in one.parameters.items():
                taken.setdefault(name, kind)
                if name not in parameters:
                    reasons.append(f"keeps the rule {one.name!r} but sets no value for its "
                                   f"parameter {name!r}, {kind.described}. A parameter has no "
                                   "default, so set it or remove the rule")
        reasons += [f"sets the parameter {name!r}, which no rule it keeps uses"
                    for name in parameters if name not in taken]
        reasons += [f"sets the parameter {name!r} to {parameters[name]!r}, and it must be "
                    f"{kind.described}" for name, kind in taken.items()
                    if name in parameters and not kind.accepts(parameters[name], tools)]
        return reasons


@dataclass(frozen=True)
class Listing:
    """Every standard Evenwhen publishes, each version, in the order a reader meets them."""

    standards: tuple[ListedStandard, ...]

    def find(self, name: str, version: int) -> ListedStandard | None:
        """The standard of ``name`` at ``version``; None where Evenwhen publishes none."""
        return next((one for one in self.standards
                     if one.name == name and one.version == version), None)

    def names(self) -> list[str]:
        """Each standard's name, once, in the order a reader meets them."""
        return list(dict.fromkeys(one.name for one in self.standards))

    def unpublished(self, name: str, version: int | None) -> str:
        """Why ``name`` at ``version`` can't be taken, where :meth:`find` finds none: the
        versions of ``name`` Evenwhen publishes, or, where it publishes no standard of that
        name, at any version, the standards it does."""
        versions = [str(one.version) for one in self.standards if one.name == name]
        if not versions:
            return (f"Evenwhen publishes no standard {name!r}. Its standards are "
                    f"{listed([repr(one) for one in self.names()])}")
        return (f"Evenwhen publishes no version {version} of {name!r}. It publishes "
                f"{'version' if len(versions) == 1 else 'versions'} {listed(versions)}")

    def current(self) -> dict[str, ListedStandard]:
        """The newest version of each standard, by its name, in the order a reader meets
        them."""
        newest: dict[str, ListedStandard] = {}
        for one in self.standards:
            if one.name not in newest or one.version > newest[one.name].version:
                newest[one.name] = one
        return newest
