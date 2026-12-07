"""The checks of the JSON Schemas a package declares, in ``RECORDS`` and in
each tool's ``arguments`` and ``result``: that each is one a package may
declare, and that no title in them is labelled with a side's name."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from evenwhen.authoring.words import folded
from evenwhen.core.schema_validation import SchemaDefinitionError, validate_schema_keywords
from evenwhen.package.host import Uncarried, uncarried

#: What a package's declarations may hold, as a reason says it.
_JSON_HOLDS = "texts, numbers, True, False, None, lists, and dicts whose keys are texts"


def schema(schema: Any, where: str) -> list[str]:
    """Why ``schema`` is no JSON Schema a package may declare, or nothing."""
    if not isinstance(schema, (Mapping, bool)):
        return [f"{where} is not a JSON Schema"]
    try:
        validate_schema_keywords(schema, where)
    except SchemaDefinitionError as error:
        return [str(error)]
    return []


def titles(records: Mapping[str, Any], tools: Mapping[str, Mapping[str, Any]],
           names: tuple[str, str]) -> list[str]:
    """Each ``title`` in ``RECORDS``, or in a tool's ``result``, whose label is
    the agent's or the counterpart's name."""
    named = {folded(name): name for name in names}
    titled = [("RECORDS", title) for title in _titled(records)] + [
        (f"the result of the tool {name!r} in TOOLS", title)
        for name, tool in tools.items() for title in _titled(tool.get("result"))]
    found = []
    for where, title in titled:
        name = named.get(folded(f"the {title}"))
        if name is not None:
            found.append(f"{where} titles a value {title!r}, and its label, \"the {title}\", is "
                         f"the name of the agent or the simulated user, {name!r}. A label can't be "
                         "one of those names")
    return found


def _titled(schema: Any) -> list[str]:
    if not isinstance(schema, Mapping):
        return []
    found = [schema["title"]] if isinstance(schema.get("title"), str) else []
    for inner in (schema.get("properties") or {}).values():
        found += _titled(inner)
    for word in ("items", "additionalProperties"):
        found += _titled(schema.get(word))
    for word in ("anyOf", "oneOf", "allOf"):
        for inner in schema.get(word) or ():
            found += _titled(inner)
    return found


def unheld(tools: Mapping[str, Mapping[str, Any]], records: Mapping[str, Any]) -> list[str]:
    """Each place in ``TOOLS``, a tool's ``succeeded_when`` aside, and in ``RECORDS`` that holds
    what JSON can't carry, as the load refuses it: a declaration is read as JSON, wherever the
    package's code runs."""
    found = [one for name, tool in tools.items() for part, value in tool.items()
             if part != "succeeded_when"
             for one in uncarried(value, f"the tool {name!r} in TOOLS's {part}")]
    return [_said(one) for one in (*found, *uncarried(records, "RECORDS"))]


def _said(one: Uncarried) -> str:
    what = "has a key" if one.is_key else "holds a value"
    return (f"{one.where} {what} of type {type(one.held).__name__}, which JSON can't carry: a "
            f"declaration holds only {_JSON_HOLDS}")
