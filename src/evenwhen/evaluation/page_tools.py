"""The tools as a page shows them (:func:`declarations`): each tool of ``TOOLS``
by its name and its description, and, for each tool the episode called, what
each value it takes and returns means, a value already explained under an
earlier tool named as under it, and nothing where there are no tools.
"""
from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from typing import Any

from evenwhen.authoring.values import INDENT
from evenwhen.evaluation.page_text import ends_a_sentence

#: What the tools say of a value already explained under an earlier tool, by
#: the same name and in the same words, in place of explaining it again.
AS_UNDER = "(As under {tool}.)"

#: The parts of a tool's declaration whose values the page says the meaning
#: of, for a tool the episode called, and the words it heads each with.
MEANT = (("arguments", "It takes"), ("result", "It returns"))


def declarations(tools: Mapping[str, Mapping[str, Any]], called: Collection[str]) -> str:
    """The tools as the page shows them: each tool of
    ``tools``, the package's ``TOOLS``, by its name and its description;
    and beside each of ``called``, the tools the episode called, what each
    value it takes and returns means (:func:`_meanings`), a value already
    explained under an earlier tool, by the same name and in the same words,
    named as under it in place of its explanation. Nothing else of the
    schemas is shown, and with no tools nothing is."""
    shown = []
    explained: dict[tuple, str] = {}
    for name, tool in tools.items():
        within = []
        if name in called:
            for part, words in MEANT:
                declared = _alternatives(tool.get(part))
                within.append((words, _meant(declared), _meanings(declared, explained, name)))
        shown.append((name, " ".join(tool["description"].split()), _aligned(within)))
    return "\n".join(_aligned(shown))


def _alternatives(schema: Any) -> list[Mapping[str, Any]]:
    """A value's declaration, and every declaration its ``anyOf``, ``oneOf``
    and ``allOf`` give it, in turn."""
    if not isinstance(schema, Mapping):
        return []
    found = [schema]
    for word in ("anyOf", "oneOf", "allOf"):
        for inner in schema.get(word) or ():
            found += _alternatives(inner)
    return found


def _meant(declared: list[Mapping[str, Any]]) -> str:
    """What a value's declarations say it means: each description they give,
    and the values their ``enum`` allows, on one line."""
    said = list(dict.fromkeys(" ".join(one["description"].split()) for one in declared
                              if isinstance(one.get("description"), str)
                              and one["description"].strip()))
    allowed = list(dict.fromkeys(json.dumps(value, ensure_ascii=False) for one in declared
                                 if isinstance(one.get("enum"), list) for value in one["enum"]))
    if allowed:
        said.append(f"One of: {', '.join(allowed)}.")
    return " ".join(one if at == len(said) - 1 or ends_a_sentence(one) else f"{one}."
                    for at, one in enumerate(said))


def _meanings(declared: list[Mapping[str, Any]], explained: dict[tuple, str] | None = None,
              under: str = "") -> list[str]:
    """What each field of a value means, and in turn each field and list item
    within it, as lines: a field as ``name: what it means``, aligned as a
    record's fields are, what stands within it in under it, and a list's
    items under ``- ``. A field its declaration gives no description or
    ``enum``, and that holds nothing that has one, adds nothing. Where
    ``explained`` is given, a field that holds lines is entered in it, by its
    name, what it means and its lines, as explained under the tool ``under``;
    one entered already under another tool is named as under that tool in
    place of its lines."""
    fields: dict[str, list[Mapping[str, Any]]] = {}
    items: list[Mapping[str, Any]] = []
    for one in declared:
        properties = one.get("properties")
        if isinstance(properties, Mapping):
            for name, field in properties.items():
                fields.setdefault(str(name), []).extend(_alternatives(field))
        items += _alternatives(one.get("items"))
    entries = []
    for name, field in fields.items():
        meant, within = _meant(field), _meanings(field, explained, under)
        if explained is not None and within:
            earlier = explained.setdefault((name, meant, tuple(within)), under)
            if earlier != under:
                meant, within = f"{meant} {AS_UNDER.format(tool=earlier)}".strip(), []
        entries.append((name, meant, within))
    lines = _aligned(entries)
    if not items:
        return lines
    meant = _meant(items)
    held = ([meant] if meant else []) + _meanings(items, explained, under)
    return lines + [f"{'  ' if at else '- '}{line}" for at, line in enumerate(held)]


def _aligned(entries: list[tuple[str, str, list[str]]]) -> list[str]:
    """Entries ``(name, text, lines within it)`` as a record's fields are
    written: ``name: text``, aligned, with the lines within each standing in
    under it. An entry with neither text nor lines within is left out."""
    shown = [one for one in entries if one[1] or one[2]]
    width = max((len(name) for name, _, _ in shown), default=0) + 3
    lines: list[str] = []
    for name, text, within in shown:
        head = f"{name}:".ljust(width)
        lines.append(f"{head}{text}" if text else head.rstrip())
        lines += [f"{INDENT}{line}" for line in within]
    return lines
