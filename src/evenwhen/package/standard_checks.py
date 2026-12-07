"""The checks of the standards a package adopts with ``standard(...)``, and
the rules it takes from each, checked against the library's listing (`standards/listed.py`)."""
from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.authoring.voice import VoiceEndpoint
from evenwhen.authoring.words import Adoption, Requirement
from evenwhen.package.host import value_as_json
from evenwhen.package.layout import declared_at
from evenwhen.package.library import TakenRule
from evenwhen.package.loaded import Refused, RequirementData
from evenwhen.standards.kinds import AGENT, PERSON
from evenwhen.standards.listed import ListedStandard, Listing


def adopted(adoptions: Sequence[Adoption], own: Sequence[Requirement],
            tools: Mapping[str, Any], names: tuple[str, str],
            speaks: VoiceEndpoint | None, directory: Path, listing: Listing,
            copied: Collection[str] = ()) -> tuple[RequirementData, ...]:
    """The rules the package takes from each standard of ``listing``, each one of its
    requirements as data (:func:`taken`), as the module says; ``own`` its own requirements, by whose
    names no rule taken may be named, except those ``copied`` into the package,
    which are left out of what the declarations take. A declaration that names the rules it
    takes, ``rules=``, is checked as the one that removes every other rule, once
    each rule it names is one the standard holds. Everything the module says
    the load refuses of a declaration is refused, each naming where it is
    declared."""
    reasons: list[str] = []
    found: list[tuple[RequirementData, Adoption]] = []
    first: dict[str, str] = {}
    for one in adoptions:
        said = f"{declared_at(one, directory)}: standard({one.name!r}, {one.version})"
        if one.name in first:
            reasons.append(f"{said} takes rules from {one.name!r} again, as {first[one.name]} "
                           "does. A package declares a standard once, at one version, with every "
                           "rule it takes from it")
            continue
        first[one.name] = declared_at(one, directory)
        standard = listing.find(one.name, one.version)
        if standard is None:
            reasons.append(f"{said}: {listing.unpublished(one.name, one.version)}")
            continue
        held = [rule.name for rule in standard.rules]
        named = [f"takes the rule {name!r}, which {standard.label} doesn't have. Its rules are "
                 f"{', '.join(held)}" for name in dict.fromkeys(one.rules or ())
                 if name not in held]
        named += [f"takes the rule {name!r} twice" for name in dict.fromkeys(one.rules or ())
                  if one.rules.count(name) > 1]
        removed = (one.removed if one.rules is None
                   else tuple(name for name in held if name not in one.rules))
        refused = [*named, *standard.refused(removed, one.parameters, list(tools))]
        reasons += [f"{said} {reason}" for reason in refused]
        if speaks is None:
            reasons += [f"{said} takes the rule {rule.name!r}, which the audio judge judges on the "
                        "recording, but agent.py doesn't declare speaks = voice_endpoint(...), so "
                        "no conversation in the package has a recording. Remove the rule"
                        for rule in standard.rules
                        if rule.recording and rule.name not in removed]
        if not refused:
            found += [(requirement, one) for requirement
                      in taken(standard, removed, one.parameters, names)]
    ours = {one.name for one in own}
    found = [(one, declared) for one, declared in found
             if not (one.name in ours and one.name in copied)]
    reasons += [f"the rule {one.name} is both the package's own and a rule of {one.section} it "
                f"takes at {declared_at(declared, directory)}. A rule's name identifies it in "
                "reports, so if the package's own is a copy of it, take it out of that "
                "declaration: leave it out of rules=, or add it to removed=. Otherwise rename "
                "the package's own"
                for one, declared in found if one.name in ours]
    if reasons:
        raise Refused(reasons)
    return tuple(one for one, _ in found)


def taken(standard: ListedStandard, removed: Sequence[str], parameters: Mapping[str, Any],
          names: tuple[str, str]) -> tuple[RequirementData, ...]:
    """The rules of ``standard`` kept, every one but ``removed``, each the package's requirement
    as data: named as the rule, its statement the rule's sentence with the agent and the person
    named by ``names``, the package's ``AGENT_NAME`` and ``SIMULATED_USER_NAME``, and the values
    ``parameters`` set; its section the standard's label; given what the rule is given and the
    references its parameters name; and taken by name, with the values it is set, so its code
    is the standard's, not the package's."""
    named = dict(zip((AGENT, PERSON), names, strict=True))
    return tuple(
        RequirementData(one.name, one.said(named, parameters), standard.label,
                        one.references(parameters), one.instructions, one.recording,
                        one.reaches_judge, one.where,
                        TakenRule(one.name, standard.name, standard.version, value_as_json(
                            {name: parameters[name] for name in one.parameters})))
        for one in standard.rules if one.name not in removed)
