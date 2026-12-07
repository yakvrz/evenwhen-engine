"""The values that cross the library's interface (`package/library.py`) as JSON text, for a
library that answers in another process.

The listing is ``{"standards": [...]}``, each standard ``{"name", "version", "sections",
"text_sha256", "code_sha256", "changed"}``, each section ``{"heading", "rules"}`` and each rule
``{"name", "sentence", "parameters", "instructions", "recording", "reaches_judge", "where",
"pattern"}``, its parameters ``[[name, kind], ...]`` with each kind by its name
(:data:`~evenwhen.standards.kinds.KINDS`). A rule written out is ``{"copied": {"name",
"imports", "helpers", "rule"}}``, or ``{"not_copied": <why>}`` where it can't be. A dry run's
request and answer are their fields as they stand.
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.authoring.reading import Where
from evenwhen.core.json_contracts import parse_json_object, require_exact_fields
from evenwhen.core.typed_json import as_plain, from_plain
from evenwhen.package.library import CopyAsked, DryRunAsked, TakenDryRun
from evenwhen.standards.kinds import KINDS
from evenwhen.standards.listed import ListedRule, ListedStandard, Listing, Pattern
from evenwhen.standards.written import Copied, NotCopied


def _text(held: Any) -> str:
    return json.dumps(held, ensure_ascii=False, allow_nan=False)


def listing_as_json(listing: Listing) -> str:
    """``listing`` as JSON text."""
    return _text({"standards": [
        {"name": one.name, "version": one.version, "text_sha256": one.text_sha256,
         "code_sha256": one.code_sha256, "changed": one.changed,
         "sections": [{"heading": heading, "rules": [_rule_as_plain(rule) for rule in rules]}
                      for heading, rules in one.sections]}
        for one in listing.standards]})


def _rule_as_plain(rule: ListedRule) -> dict[str, Any]:
    return {"name": rule.name, "sentence": rule.sentence,
            "parameters": [[name, kind.name] for name, kind in rule.parameters.items()],
            "instructions": rule.instructions, "recording": rule.recording,
            "reaches_judge": rule.reaches_judge, "where": list(rule.where),
            "pattern": as_plain(rule.pattern)}


def listing_from_json(text: str) -> Listing:
    """The listing the JSON text ``text`` holds."""
    held = parse_json_object(text, "the listing of the standards")
    require_exact_fields(held, {"standards"}, "the listing of the standards")
    return Listing(tuple(
        ListedStandard(str(one["name"]), int(one["version"]),
                       tuple((str(section["heading"]),
                              tuple(_rule_from_plain(rule) for rule in section["rules"]))
                             for section in one["sections"]),
                       str(one["text_sha256"]), str(one["code_sha256"]), str(one["changed"]))
        for one in held["standards"]))


def _rule_from_plain(held: Mapping[str, Any]) -> ListedRule:
    unknown = [kind for _, kind in held["parameters"] if kind not in KINDS]
    if unknown:
        raise ValueError(f"the rule {held['name']} takes parameters of kinds this engine doesn't "
                         f"know: {unknown}")
    return ListedRule(str(held["name"]), str(held["sentence"]),
                      {str(name): KINDS[kind] for name, kind in held["parameters"]},
                      bool(held["instructions"]), bool(held["recording"]),
                      bool(held["reaches_judge"]), Where(*held["where"]),
                      from_plain(Pattern, held["pattern"], f"the patterns of {held['name']}"))


def copy_asked_as_json(asked: CopyAsked) -> str:
    """A rule to write out, as JSON text."""
    return _text(as_plain(asked))


def copy_asked_from_json(text: str) -> CopyAsked:
    """The rule to write out the JSON text ``text`` holds."""
    return from_plain(CopyAsked, parse_json_object(text, "the rule to copy"), "the rule to copy")


def copied_as_json(copied: Copied | NotCopied) -> str:
    """A rule written out, or why it can't be, as JSON text."""
    if isinstance(copied, NotCopied):
        return _text({"not_copied": str(copied)})
    return _text({"copied": {"name": copied.name,
                             "imports": sorted([module, name] for module, name in copied.imports),
                             "helpers": [list(one) for one in copied.helpers],
                             "rule": copied.rule}})


def copied_from_json(text: str) -> Copied:
    """The rule written out the JSON text ``text`` holds; why it can't be is raised as
    :class:`~evenwhen.standards.written.NotCopied`."""
    held = parse_json_object(text, "the rule copied")
    if "not_copied" in held:
        raise NotCopied(str(held["not_copied"]))
    made = held["copied"]
    return Copied(str(made["name"]), {(str(module), name) for module, name in made["imports"]},
                  [(str(name), str(source)) for name, source in made["helpers"]],
                  str(made["rule"]))


def dry_run_asked_as_json(asked: DryRunAsked) -> str:
    """The rules to run on a package's synthetic conversations, as JSON text."""
    return _text(as_plain(asked))


def dry_run_asked_from_json(text: str) -> DryRunAsked:
    """The rules to run on a package's synthetic conversations the JSON text ``text`` holds."""
    return from_plain(DryRunAsked, parse_json_object(text, "the dry run"), "the dry run")


def dry_run_as_json(found: Sequence[TakenDryRun]) -> str:
    """What the dry run found of each rule, as JSON text."""
    return _text({"rules": as_plain(tuple(found))})


def dry_run_from_json(text: str) -> tuple[TakenDryRun, ...]:
    """What the dry run found of each rule, from the JSON text ``text``."""
    held = parse_json_object(text, "what the dry run found")
    require_exact_fields(held, {"rules"}, "what the dry run found")
    return from_plain(tuple[TakenDryRun, ...], held["rules"], "what the dry run found")
