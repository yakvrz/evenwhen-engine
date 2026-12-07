"""The standards reference: every standard Evenwhen publishes, each rule a package can take by
name, with its sentence, the parameters it leaves open, and a scenario that covers it and a
mutant that breaks it, from the library's listing (`standards/listed.py`). The documentation site
has it as ``docs/reference/standards.md`` (:func:`render_standards`), and ``evenwhen skills``
writes it beside the skills (:func:`render_standards_beside_the_skills`): its rules from the same
listing, its opening without the site's links, which resolve nowhere there."""
from __future__ import annotations

from evenwhen.core.contracts import EXPERIMENTAL_MEANS
from evenwhen.standards.listed import ListedStandard, Listing, Pattern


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
        "Each rule has patterns for a package's author, or their coding agent, to adapt to the "
        "agent under test. A scenario pattern is a situation, what the scenario's setup has, and "
        "its brief, with each move tied to one thing the agent says "
        "([Scenarios](../concepts/scenarios.md)). The scenario lists the rule in `covers`. If "
        "every call reaches a rule the same way, the situation is what tempts the agent to break "
        "it. A mutant pattern is the smallest change to an agent that breaks the rule ([A run "
        "against a mutant](../concepts/results.md#a-run-against-a-mutant)). The patterns aren't "
        "part of a standard: changing one changes no fingerprint.",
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
        "Each rule has patterns to adapt to the agent under test. A scenario pattern is a "
        "situation, what the scenario's setup has, and its brief, with each move tied to one "
        "thing the agent says. The scenario lists the rule in `covers`. If every call reaches a "
        "rule the same way, the situation is what tempts the agent to break it. A mutant pattern "
        "is the smallest change to an agent that breaks the rule, for a run against a mutant "
        "(`evenwhen run --mutant-of`).",
    ])


def _standards_page(listing: Listing, opening: list[str]) -> str:
    """The standards reference of ``listing`` with ``opening`` under its title: then which
    version of each to take rules from; then each standard, as ``standard(...)`` names
    it, each section's rules in a table, and each rule's patterns under its
    name."""
    newest = listing.current()
    lines: list[str] = ["# Standards", "", *opening, "", *_versions(newest), ""]
    for standard in listing.standards:
        lines += [f"## {standard.label}", "",
                  f"`standard({standard.name!r}, {standard.version})`".replace("'", '"'), ""]
        if standard is not newest[standard.name]:
            lines += [f"Superseded by version {newest[standard.name].version}.", ""]
        for heading, rules in standard.sections:
            if heading:
                lines += [f"### {heading}", ""]
            lines += ["| Rule | Sentence | Parameters | Given |", "|---|---|---|---|"]
            for one in rules:
                sentence = standard.text_of(one)
                parameters = "; ".join(f"`{name}`: {kind.described}"
                                       for name, kind in one.parameters.items())
                given = ", ".join(word for word, held in (("`INSTRUCTIONS`", one.instructions),
                                                          ("`RECORDING`", one.recording))
                                  if held)
                lines.append(f"| `{one.name}` | {sentence} | {parameters} | {given} |")
            lines.append("")
            if any(one.recording for one in rules):
                lines += [f"A rule given `RECORDING` is decided by the audio judge where its code "
                          f"hands it on, and the audio judge's answers are experimental: "
                          f"{EXPERIMENTAL_MEANS}", ""]
            for one in rules:
                lines += [f"{'####' if heading else '###'} `{one.name}`", "",
                          *_patterns(one.name, one.pattern), ""]
    return "\n".join(lines).rstrip() + "\n"


def _versions(newest: dict[str, ListedStandard]) -> list[str]:
    """Which version of each standard to take rules from, and what it changed."""
    lines = ["## Which version to take rules from", "",
             "Take rules from each standard's current version. An older version stays published "
             "and never changes, so a package that takes rules from it keeps them and its "
             "fingerprint until it moves to the newer one. The rules of two versions share their "
             "names, and their sentences or their code differ, so moving to the newer one changes "
             "how a rule is decided.",
             "", "| Standard | Current version | What it changed from the version before |",
             "|---|---|---|"]
    for name, standard in newest.items():
        changed = standard.changed or "No earlier version is published."
        lines.append(f"| {name} | {standard.version} | {changed} |")
    return lines


def _patterns(name: str, pattern: Pattern) -> list[str]:
    """A rule's patterns, as the standards reference shows them under its
    name: the scenario's situation, setup, brief, with its cue where it has
    one, and what it covers; then the mutant."""
    cue = "" if pattern.interrupts is None else f"With `interrupts={pattern.interrupts:g}`. "
    return ["**Scenario pattern**", "",
            f"- **Situation:** {pattern.situation}",
            f"- **Setup:** {pattern.setup}",
            f"- **Brief:** {cue}{pattern.brief}",
            f"- **Covers:** `covers=(\"{name}\",)`",
            "", f"**Mutant pattern:** {pattern.mutant}"]
