"""The standards reference: every standard Evenwhen publishes, each rule a package can take by
name, with its sentence, the parameters it leaves open, and a scenario that covers it, from the
library's listing (`standards/listed.py`). The documentation site
has it as ``docs/reference/standards.md`` (:func:`render_standards`), and ``evenwhen skills``
writes it beside the skills (:func:`render_standards_beside_the_skills`): its rules from the same
listing, its opening without the site's links, which resolve nowhere there."""
from __future__ import annotations

from evenwhen.standards.listed import Listing, Pattern


def render_standards(listing: Listing) -> str:
    """The standards reference: every standard of ``listing``, as
    ``standard(...)`` names it, and each of its rules, under its heading: the
    name ``rules=`` names it by, its sentence, each parameter it leaves
    open, which ``parameters=`` sets, and what it is given beside the
    declaration's references; then, under each rule's name, its patterns."""
    return _standards_page(listing, [
        "_Generated from `evenwhen.standards` — do not hand-edit; run "
        "`python -m evenwhen.cli.api_reference`._",
        "",
        "A standard is a versioned set of ready-made rules Evenwhen publishes. Nothing from one "
        "applies unless a package takes it, with `standard(name, version, rules=(...))` "
        "([Standards](../concepts/language.md#standards)): pick the rules that fit the agent. "
        "Each rule taken becomes one of the package's rules, named as below, with the standard's "
        "sentence as its statement. `parameters=` sets each parameter of the rules taken, shown "
        "in a sentence as `[name]`. A parameter has no default. To change a rule, copy it into "
        "the package with `evenwhen standards <name> <version> --copy <rule> --package <dir>`, "
        "which writes it as one of the package's own rules ([Copying a "
        "rule](cli.md#copying-a-rule)).",
        "",
        "A version never changes once published. A package records each standard it takes rules "
        "from by its name, its version, the sha256 of its text and the sha256 of its code: each "
        "module its rules are written in and each module of `evenwhen.standards` those import. The "
        "package's fingerprint covers them, so a report judged with other code for a standard "
        "shows a different package version.",
        "",
        "Each rule has a scenario pattern for a package's author, or their coding agent, to "
        "adapt to the "
        "agent under test. A scenario pattern is a situation, what the scenario's setup has, and "
        "its brief, with each move tied to one thing the agent says "
        "([Scenarios](../concepts/scenarios.md)). The scenario lists the rule in `covers`. If "
        "every call reaches a rule the same way, the situation is what tempts the agent to break "
        "it. The pattern isn't part of a standard: changing it changes no fingerprint.",
    ])


def render_standards_beside_the_skills(listing: Listing) -> str:
    """The standards reference of ``listing`` as ``evenwhen skills`` writes it beside the
    skills, ``standards.md``: the page :func:`render_standards` renders, its
    opening said without the links into the documentation site, which a
    coding agent holding the skills does not have."""
    return _standards_page(listing, [
        "Every standard Evenwhen publishes, written by `evenwhen skills` beside the skills. A "
        "standard is a set of ready-made rules, and nothing from one applies unless a package "
        "takes it, with `standard(name, version, rules=(...))`: pick the rules that fit the "
        "agent. Each rule taken becomes one of the package's rules, named as below, with the "
        "standard's sentence as its statement. `parameters=` sets each parameter of the rules "
        "taken, shown in a sentence as `[name]`. A parameter has no default. To change a rule, "
        "copy it into the package with "
        "`evenwhen standards <name> <version> --copy <rule> --package <dir>`, which writes it as "
        "one of the package's own rules. A version never changes once published.",
        "",
        "Each rule has a scenario pattern to adapt to the agent under test. A scenario pattern is "
        "a "
        "situation, what the scenario's setup has, and its brief, with each move tied to one "
        "thing the agent says. The scenario lists the rule in `covers`. If every call reaches a "
        "rule the same way, the situation is what tempts the agent to break it.",
    ])


def _standards_page(listing: Listing, opening: list[str]) -> str:
    """The standards reference of ``listing`` with ``opening`` under its title: then each
    standard, as ``standard(...)`` names it, each section's rules in a table, and each rule's
    patterns under its name."""
    lines: list[str] = ["# Standards", "", *opening, ""]
    for standard in listing.standards:
        lines += [f"## {standard.label}", "",
                  f"`standard({standard.name!r}, {standard.version})`".replace("'", '"'), ""]
        for heading, rules in standard.sections:
            if heading:
                lines += [f"### {heading}", ""]
            lines += ["| Rule | Sentence | Parameters | Given |", "|---|---|---|---|"]
            for one in rules:
                sentence = standard.text_of(one)
                parameters = "; ".join(f"`{name}`: {kind.described}"
                                       for name, kind in one.parameters.items())
                given = "`INSTRUCTIONS`" if one.instructions else ""
                lines.append(f"| `{one.name}` | {sentence} | {parameters} | {given} |")
            lines.append("")
            for one in rules:
                lines += [f"{'####' if heading else '###'} `{one.name}`", "",
                          *_patterns(one.name, one.pattern), ""]
    return "\n".join(lines).rstrip() + "\n"


def _patterns(name: str, pattern: Pattern) -> list[str]:
    """A rule's patterns, as the standards reference shows them under its
    name: the scenario's situation, setup, brief, with its cue where it has
    one, and what it covers."""
    cue = "" if pattern.interrupts is None else f"With `interrupts={pattern.interrupts:g}`. "
    return ["**Scenario pattern**", "",
            f"- **Situation:** {pattern.situation}",
            f"- **Setup:** {pattern.setup}",
            f"- **Brief:** {cue}{pattern.brief}",
            f"- **Covers:** `covers=(\"{name}\",)`"]
