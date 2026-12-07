"""A hand-rolled evaluator for a documented subset of JSON Schema (the
December 2020 draft's keyword vocabulary listed in
`SUPPORTED_SCHEMA_KEYWORDS`), used to check an already-parsed value against
a schema a package author declares — not against any fixed shape this
codebase owns.

It interprets whatever schema a package declares — each tool's params and
result in its `agent.py`, `RECORDS` in its `environment.py` — the shape is
author-supplied data, not code, so it
needs a general evaluator rather than a hand-written validator per shape.
Nothing here touches JSON text: the value arriving is already a parsed
Python object and the schema is already a parsed Mapping or boolean;
text-level parsing is `json_contracts.py`'s job.

Two failure modes are kept deliberately distinct. `SchemaDefinitionError`
means the schema itself is broken — an unsupported keyword, a malformed
subschema — and every subschema-matching path (`oneOf` / `anyOf` /
`_schema_matches`) re-raises it rather than treating it as a non-match,
because treating a broken `not` branch as "didn't match" would silently
forbid nothing instead of failing loudly. Plain `ValueError` means the value
just does not satisfy an otherwise well-formed schema. `SUPPORTED_SCHEMA_KEYWORDS`
is an explicit allowlist rather than an ignore-list on purpose: an
unrecognized keyword raises immediately instead of being silently skipped,
which would otherwise let a schema the author believes is strict pass a
value it was meant to reject.

The recursive structure follows the December 2020 JSON Schema draft's semantics
directly, including one detail that is easy to get backwards: `items` applies only to
array elements after the `prefixItems` tuple prefix, not to the whole array
— validating the prefix positions against `items` too would wrongly reject a
tuple whose prefix schema legitimately diverges from its tail schema.
"""
from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from datetime import date
from typing import Any

from evenwhen.core.report_format import counted


class SchemaDefinitionError(ValueError):
    """The schema itself is malformed (unsupported keyword or type) — as opposed to a
    value that simply fails to match a well-formed schema. Subschema-matching helpers
    (`oneOf`/`anyOf`/`not`) re-raise this rather than treating it as a non-match, so a
    broken subschema fails loudly instead of, e.g., a malformed `not` forbidding nothing.
    """


SUPPORTED_SCHEMA_KEYWORDS = frozenset({
    "type", "enum", "const",
    "properties", "required", "additionalProperties",
    "items", "prefixItems",
    "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
    "minItems", "maxItems", "uniqueItems",
    "minLength", "maxLength", "pattern",
    "oneOf", "anyOf", "allOf", "not", "if", "then", "else",
    "title", "description", "$comment", "examples", "default",
    "$schema", "$id", "format",
    # The field a keyed list's items are matched by: an array of objects
    # declares it, and `changes` matches the list's items by it.
    "key",
})


#: The type names a schema's ``type`` may hold, and what a value of each is.
_TYPE_CHECKS: dict[str, Callable[[Any], bool]] = {
    "object": lambda value: isinstance(value, Mapping),
    "array": lambda value: isinstance(value, list),
    "string": lambda value: isinstance(value, str),
    "integer": lambda value: isinstance(value, int) and not isinstance(value, bool),
    "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
    "boolean": lambda value: isinstance(value, bool),
    "null": lambda value: value is None,
}
SUPPORTED_SCHEMA_TYPES = frozenset(_TYPE_CHECKS)


def validate_schema_keywords(schema: Any, context: str) -> None:
    """Check the entire authored schema vocabulary before inspecting a value:
    every keyword supported, and every keyword's value one it can take.

    Declaration loading and execution use this same walk. Inactive branches,
    missing properties and short-circuited unions must not hide an unsupported
    schema until a later value happens to reach it, and a keyword whose value
    it cannot take (``"required": "id"``, ``"minimum": "5"``) would otherwise
    constrain nothing. Boolean schemas are the unconditional accept and refuse
    schemas of the same algebra.
    """
    if isinstance(schema, bool):
        return
    if not isinstance(schema, Mapping):
        raise SchemaDefinitionError(f"{context}: schema must be an object or boolean")
    unsupported = sorted(set(schema) - SUPPORTED_SCHEMA_KEYWORDS)
    if unsupported:
        raise SchemaDefinitionError(
            f"{context}: schema uses unsupported keywords {unsupported!r}")
    _gate_values(schema, context)
    if "key" in schema:
        _gate_key(schema, context)
    properties = schema.get("properties", {})
    if not isinstance(properties, Mapping):
        raise SchemaDefinitionError(f"{context}.properties must be an object")
    for name, child in properties.items():
        validate_schema_keywords(child, f"{context}.properties.{name}")
    for key in ("items", "additionalProperties", "not", "if", "then", "else"):
        if key in schema:
            validate_schema_keywords(schema[key], f"{context}.{key}")
    for key in ("oneOf", "anyOf", "allOf", "prefixItems"):
        if key in schema:
            if not isinstance(schema[key], list):
                raise SchemaDefinitionError(f"{context}.{key} must be an array of schemas")
            for index, child in enumerate(schema[key]):
                validate_schema_keywords(child, f"{context}.{key}[{index}]")


def _gate_values(schema: Mapping[str, Any], context: str) -> None:
    """Each keyword's value is one it can take: a type name, or a list of
    them; a list of values for ``enum``, and of field names for ``required``;
    a number for a bound; a whole number, not below zero, for a length or a
    count; a true or false for ``uniqueItems``; a regular expression for
    ``pattern``; and a text for ``format`` and the annotations."""
    if "type" in schema:
        declared = schema["type"]
        names = declared if isinstance(declared, list) else [declared]
        if not names or not all(isinstance(one, str) and one in SUPPORTED_SCHEMA_TYPES
                                for one in names):
            raise SchemaDefinitionError(
                f"{context}.type must be one of {sorted(SUPPORTED_SCHEMA_TYPES)}, or a list of "
                f"them, not {declared!r}")
    if "enum" in schema and not isinstance(schema["enum"], list):
        raise SchemaDefinitionError(f"{context}.enum must be a list of values, not "
                                    f"{schema['enum']!r}")
    if "required" in schema and not (isinstance(schema["required"], list) and all(
            isinstance(one, str) for one in schema["required"])):
        raise SchemaDefinitionError(f"{context}.required must be a list of field names, not "
                                    f"{schema['required']!r}")
    for key in ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"):
        if key in schema and not _a_bound(schema[key]):
            raise SchemaDefinitionError(f"{context}.{key} must be a number that fits in a float, "
                                        f"not {schema[key]!r}")
    for key in ("minLength", "maxLength", "minItems", "maxItems"):
        held = schema.get(key)
        if key in schema and not (isinstance(held, int) and not isinstance(held, bool)
                                  and held >= 0):
            raise SchemaDefinitionError(f"{context}.{key} must be a whole number, 0 or more, not "
                                        f"{held!r}")
    if "uniqueItems" in schema and not isinstance(schema["uniqueItems"], bool):
        raise SchemaDefinitionError(f"{context}.uniqueItems must be true or false, not "
                                    f"{schema['uniqueItems']!r}")
    if "pattern" in schema:
        pattern = schema["pattern"]
        if not isinstance(pattern, str):
            raise SchemaDefinitionError(f"{context}.pattern must be a regular expression, not "
                                        f"{pattern!r}")
        try:
            re.compile(pattern)
        except re.error as exc:
            raise SchemaDefinitionError(f"{context}.pattern {pattern!r} isn't a valid regular "
                                        f"expression: {exc}") from exc
    for key in ("format", "title", "description", "$comment", "$schema", "$id"):
        if key in schema and not isinstance(schema[key], str):
            raise SchemaDefinitionError(f"{context}.{key} must be a string, not {schema[key]!r}")
    if "examples" in schema and not isinstance(schema["examples"], list):
        raise SchemaDefinitionError(f"{context}.examples must be a list of values, not "
                                    f"{schema['examples']!r}")


def _a_bound(held: Any) -> bool:
    """Whether a value is a bound a number is compared with: a finite number
    a float can hold."""
    if isinstance(held, bool) or not isinstance(held, (int, float)):
        return False
    try:
        return math.isfinite(float(held))
    except OverflowError:
        return False


def declared_type(schema: Any) -> str:
    """The type a JSON Schema declares its value to be: its one ``type``, and
    in ``["number", "null"]`` the number that is there when null is not; ""
    where it declares no one type."""
    held = schema.get("type") if isinstance(schema, Mapping) else None
    if isinstance(held, str):
        return held
    named = [one for one in held if one != "null"] if isinstance(held, list) else []
    return named[0] if len(named) == 1 and isinstance(named[0], str) else ""


def _gate_key(schema: Mapping[str, Any], context: str) -> None:
    """A keyed list's key: one field, a property its items declare."""
    key = schema["key"]
    if not (isinstance(key, str) and key):
        raise SchemaDefinitionError(f"{context}.key must be one field that the list's items are "
                                    f"matched by, not {key!r}")
    fields = [key]
    items = schema.get("items")
    declared = items.get("properties") if isinstance(items, Mapping) else None
    if declared_type(schema) != "array" or not isinstance(declared, Mapping):
        raise SchemaDefinitionError(f"{context}.key only applies to an array of objects, whose "
                                    "records are read by key")
    missing = [one for one in fields if one not in declared]
    if missing:
        raise SchemaDefinitionError(f"{context}.key names {missing}, which its records don't "
                                    f"declare (they declare {sorted(declared)})")


def validate_json_schema_value(value: Any, schema: Mapping[str, Any] | bool, context: str) -> None:
    validate_schema_keywords(schema, context)
    _validate_value(value, schema, context)


def _validate_value(value: Any, schema: Mapping[str, Any] | bool, context: str) -> None:
    if isinstance(schema, bool):
        if not schema:
            raise ValueError(f"{context} is forbidden by a false schema")
        return

    schema_type = schema.get("type")
    if isinstance(schema_type, list):
        if not any(_matches_schema_type(value, item) for item in schema_type):
            raise ValueError(f"{context} has wrong type (expected one of {schema_type!r})")
    elif isinstance(schema_type, str) and not _matches_schema_type(value, schema_type):
        raise ValueError(f"{context} has wrong type (expected {schema_type!r})")

    if "const" in schema and _compared(value) != _compared(schema["const"]):
        raise ValueError(f"{context} must equal const {schema['const']!r}")

    enum = schema.get("enum")
    if isinstance(enum, list) and _compared(value) not in {_compared(one) for one in enum}:
        raise ValueError(f"{context} must be one of {enum!r}")

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        _validate_number(value, schema, context)
    if isinstance(value, str):
        _validate_string(value, schema, context)
    if isinstance(value, Mapping):
        _validate_object(value, schema, context)
    if isinstance(value, list):
        _validate_array(value, schema, context)
    _validate_combined(value, schema, context)


def _validate_number(value: float, schema: Mapping[str, Any], context: str) -> None:
    """The bounds a number must keep."""
    minimum = schema.get("minimum")
    if isinstance(minimum, (int, float)) and value < minimum:
        raise ValueError(f"{context} must be >= {minimum}")
    maximum = schema.get("maximum")
    if isinstance(maximum, (int, float)) and value > maximum:
        raise ValueError(f"{context} must be <= {maximum}")
    excl_min = schema.get("exclusiveMinimum")
    if isinstance(excl_min, (int, float)) and value <= excl_min:
        raise ValueError(f"{context} must be > {excl_min}")
    excl_max = schema.get("exclusiveMaximum")
    if isinstance(excl_max, (int, float)) and value >= excl_max:
        raise ValueError(f"{context} must be < {excl_max}")


def _validate_string(value: str, schema: Mapping[str, Any], context: str) -> None:
    """A string's date format, length and pattern."""
    # format=date is how JSON carries a typed date. Accepting an
    # undecodable value here would leave a check over dates undecided
    # instead of rejecting malformed arguments. Other formats are
    # annotations here.
    if schema.get("format") == "date":
        try:
            canonical = date.fromisoformat(value).isoformat()
        except ValueError:
            canonical = None
        if canonical != value:
            raise ValueError(f"{context} must be a calendar-valid date in YYYY-MM-DD form")
    min_length = schema.get("minLength")
    if isinstance(min_length, int) and len(value) < min_length:
        raise ValueError(f"{context} must have length >= {min_length}")
    max_length = schema.get("maxLength")
    if isinstance(max_length, int) and len(value) > max_length:
        raise ValueError(f"{context} must have length <= {max_length}")
    pattern = schema.get("pattern")
    if isinstance(pattern, str) and not re.search(pattern, value):
        raise ValueError(f"{context} must match pattern {pattern!r}")


def _validate_object(value: Mapping[str, Any], schema: Mapping[str, Any], context: str) -> None:
    """An object's required fields, the fields it may hold besides those it declares, and each
    field's value."""
    properties = schema.get("properties", {})
    if not isinstance(properties, Mapping):
        properties = {}
    required = schema.get("required", [])
    if isinstance(required, list):
        missing = [key for key in required if key not in value]
        if missing:
            raise ValueError(f"{context} missing required fields {missing!r}")
    additional_properties = schema.get("additionalProperties")
    if additional_properties is False:
        extra = sorted(set(value) - set(properties))
        if extra:
            raise ValueError(f"{context} has unexpected fields {extra!r}")
    elif isinstance(additional_properties, Mapping):
        # additionalProperties as a schema (not just `false`): every property not
        # declared in `properties` must still validate against it — a typed open object.
        # Ignoring it lets any extra key, of any value, pass unchecked.
        for key in sorted(set(value) - set(properties)):
            _validate_value(value[key], additional_properties, f"{context}.{key}")
    for key, item in value.items():
        if key in properties and isinstance(properties[key], (Mapping, bool)):
            _validate_value(item, properties[key], f"{context}.{key}")


def _validate_array(value: list[Any], schema: Mapping[str, Any], context: str) -> None:
    """An array's length, whether its items are unique, and each item's value."""
    min_items = schema.get("minItems")
    if isinstance(min_items, int) and len(value) < min_items:
        raise ValueError(
            f"{context} must have at least {counted(min_items, 'item')} (got {len(value)})"
        )
    max_items = schema.get("maxItems")
    if isinstance(max_items, int) and len(value) > max_items:
        raise ValueError(
            f"{context} must have at most {counted(max_items, 'item')} (got {len(value)})"
        )
    if schema.get("uniqueItems") is True and len(value) != len(
        {_compared(item) for item in value}
    ):
        raise ValueError(f"{context} items must be unique")
    prefix_items = schema.get("prefixItems")
    if isinstance(prefix_items, list):
        for index, item_schema in enumerate(prefix_items):
            if index >= len(value):
                break
            if isinstance(item_schema, (Mapping, bool)):
                _validate_value(value[index], item_schema, f"{context}[{index}]")
    item_schema = schema.get("items")
    if isinstance(item_schema, (Mapping, bool)):
        # Per the December 2020 JSON Schema draft, `items` applies only to elements beyond the
        # `prefixItems` prefix — the prefix positions are governed by their own
        # tuple schemas. Validating the prefix against `items` too wrongly rejects
        # a tuple whose prefix diverges from the tail schema.
        start = len(prefix_items) if isinstance(prefix_items, list) else 0
        for index in range(start, len(value)):
            _validate_value(value[index], item_schema, f"{context}[{index}]")


def _validate_combined(value: Any, schema: Mapping[str, Any], context: str) -> None:
    """The subschemas a value must match: ``oneOf``, ``anyOf``, ``allOf``, ``if`` with ``then``
    or ``else``, and ``not``."""
    one_of = schema.get("oneOf")
    if isinstance(one_of, list):
        matches = sum(1 for branch in one_of if _schema_matches(value, branch))
        if matches != 1:
            raise ValueError(f"{context} must match exactly one oneOf branch (matched {matches})")

    any_of = schema.get("anyOf")
    if isinstance(any_of, list):
        if not any(_schema_matches(value, branch) for branch in any_of):
            raise ValueError(f"{context} must match at least one anyOf branch")

    both = schema.get("allOf")
    if isinstance(both, list):
        for branch in both:
            if isinstance(branch, (Mapping, bool)):
                _validate_value(value, branch, context)

    if "if" in schema:
        selected = "then" if _schema_matches(value, schema["if"]) else "else"
        if selected in schema:
            _validate_value(value, schema[selected], context)

    not_schema = schema.get("not")
    if isinstance(not_schema, (Mapping, bool)) and _schema_matches(value, not_schema):
        raise ValueError(f"{context} must not match forbidden schema")


def _schema_matches(value: Any, schema: Any) -> bool:
    try:
        _validate_value(value, schema, "value")
    except SchemaDefinitionError:
        raise  # a malformed branch is a schema bug, not a non-match — surface it
    except ValueError:
        return False
    return True


def _compared(value: Any) -> Any:
    """A value as JSON tells values apart, in a form Python compares and
    hashes alike: a true or false is no number, a number is equal to every
    number of its value (``1`` and ``1.0``), and an object is its fields in
    any order."""
    if isinstance(value, bool):
        return ("boolean", value)
    if isinstance(value, (int, float)):
        return ("number", value)
    if isinstance(value, Mapping):
        return ("object", frozenset((name, _compared(one)) for name, one in value.items()))
    if isinstance(value, list):
        return ("array", tuple(_compared(one) for one in value))
    if isinstance(value, str):
        return ("string", value)
    return ("null",) if value is None else value


def _matches_schema_type(value: Any, schema_type: str) -> bool:
    return _TYPE_CHECKS[schema_type](value)
