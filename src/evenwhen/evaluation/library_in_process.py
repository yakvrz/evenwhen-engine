"""The library of standards in the engine's process (:class:`~evenwhen.package.library.Library`):
the standards' own code, listed as plain data, written out as a package's own rule, and run on a
package's synthetic conversations, as the lab runs it and as Evenwhen's service answers it."""
from __future__ import annotations

from collections.abc import Callable

from evenwhen.authoring.reading import Where
from evenwhen.authoring.words import Requirement
from evenwhen.evaluation.taken_rules import requirement_of
from evenwhen.package.dry_run import ran_on, unconditional
from evenwhen.package.host import Succeeded, value_from_json
from evenwhen.package.library import CopyAsked, DryRunAsked, SyntheticRead, TakenDryRun
from evenwhen.package.recorded import Recorded
from evenwhen.package.running import can_reach_the_judge, fault_of
from evenwhen.standards.catalog import CHANGES, STANDARDS, find
from evenwhen.standards.copying import copied
from evenwhen.standards.listed import ListedRule, ListedStandard, Listing
from evenwhen.standards.patterns import PATTERNS
from evenwhen.standards.standard import Rule, Standard, bound
from evenwhen.standards.written import Copied, NotCopied


class InProcessLibrary:
    """The library whose code runs in this process."""

    def __init__(self) -> None:
        self._listing: Listing | None = None

    def listing(self) -> Listing:
        if self._listing is None:
            self._listing = Listing(tuple(_listed(one) for one in STANDARDS))
        return self._listing

    def copied(self, asked: CopyAsked) -> Copied:
        standard = find(asked.standard, asked.version)
        one = next((held for held in standard.rules if held.name == asked.rule),
                   None) if standard is not None else None
        if standard is None or one is None:
            raise NotCopied(f"{asked.standard}, version {asked.version}, has no rule "
                            f"{asked.rule}")
        return copied(standard, one, value_from_json(dict(asked.values)), asked.names,
                      dict(asked.references))

    def dry_run(self, asked: DryRunAsked) -> tuple[TakenDryRun, ...]:
        read = _reading(asked)
        recorded = [read(one) for one in asked.conversations]
        said, called = read(asked.said), [read(one) for one in asked.called]
        found = []
        for rule in asked.rules:
            requirement = requirement_of(rule)
            ran = ran_on(requirement, recorded)
            if ran.error is not None:
                found.append(TakenDryRun(rule.name, fault_of(rule.name, ran.error),
                                         ran.faulted_on, False))
                continue
            found.append(TakenDryRun(rule.name, None, None, ran.only_judged and unconditional(
                requirement, said, called)))
        return tuple(found)


def _reading(asked: DryRunAsked) -> Callable[[SyntheticRead], Recorded]:
    """How a synthetic conversation of ``asked`` is read: by its declarations, whether each call
    succeeded as the developer's side found it."""
    def read(one: SyntheticRead) -> Recorded:
        recorded = Recorded(one.turns, one.snapshots, asked.tools, asked.records,
                            ended=one.ended)
        recorded.reads = Succeeded(one.succeeded)
        return recorded

    return read


def _listed(standard: Standard) -> ListedStandard:
    """``standard`` as plain data: each rule with whether its code can reach ``judge()``, where
    its code is defined as a requirement's is, and its patterns; the fingerprints of its text and
    its code; and what it changed from the version before it."""
    return ListedStandard(
        standard.name, standard.version,
        tuple((heading, tuple(_rule(one) for one in rules))
              for heading, rules in standard.sections),
        standard.text_sha256, standard.code_sha256,
        CHANGES.get((standard.name, standard.version), ""))


def _rule(one: Rule) -> ListedRule:
    function = bound(one, {})
    code = function.__code__
    return ListedRule(one.name, one.sentence, dict(one.parameters), one.instructions,
                      one.recording, can_reach_the_judge(Requirement(one.name, "", function)),
                      Where(code.co_filename, code.co_firstlineno, code.co_firstlineno),
                      PATTERNS[one.name])
