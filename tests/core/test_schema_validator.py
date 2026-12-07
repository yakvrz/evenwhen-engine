from __future__ import annotations

import unittest

from evenwhen.core.schema_validation import SchemaDefinitionError, validate_json_schema_value


class SchemaValidatorTest(unittest.TestCase):
    def assertValid(self, value, schema, context="value"):
        validate_json_schema_value(value, schema, context)

    def assertInvalid(self, value, schema, pattern, context="value"):
        with self.assertRaisesRegex(ValueError, pattern):
            validate_json_schema_value(value, schema, context)

    # Type + enum + const ------------------------------------------------

    def test_type_mismatch(self):
        self.assertInvalid(1, {"type": "string"}, "wrong type")

    def test_const(self):
        self.assertValid("DELIVER", {"const": "DELIVER"})
        self.assertInvalid("HOLD", {"const": "DELIVER"}, "must equal const")

    def test_enum(self):
        self.assertValid("a", {"enum": ["a", "b"]})
        self.assertInvalid("c", {"enum": ["a", "b"]}, "must be one of")

    # Numeric -----------------------------------------------------------

    def test_minimum(self):
        self.assertValid(1, {"type": "integer", "minimum": 1})
        self.assertInvalid(0, {"type": "integer", "minimum": 1}, ">= 1")

    def test_maximum(self):
        self.assertInvalid(11, {"type": "integer", "maximum": 10}, "<= 10")

    def test_exclusive_minimum(self):
        self.assertInvalid(1, {"type": "integer", "exclusiveMinimum": 1}, "> 1")

    def test_exclusive_maximum(self):
        self.assertInvalid(10, {"type": "integer", "exclusiveMaximum": 10}, "< 10")

    # String ------------------------------------------------------------

    def test_min_max_length(self):
        self.assertValid("abc", {"type": "string", "minLength": 1, "maxLength": 5})
        self.assertInvalid("", {"type": "string", "minLength": 1}, "length >= 1")
        self.assertInvalid("toolong", {"type": "string", "maxLength": 3}, "length <= 3")

    def test_pattern(self):
        self.assertValid("ABC-123", {"type": "string", "pattern": r"^[A-Z]+-\d+$"})
        self.assertInvalid("abc", {"type": "string", "pattern": r"^[A-Z]+$"}, "must match pattern")

    # Array -------------------------------------------------------------

    def test_min_items(self):
        self.assertValid([1, 2], {"type": "array", "minItems": 2, "items": {"type": "integer"}})
        self.assertInvalid([1], {"type": "array", "minItems": 2, "items": {"type": "integer"}}, "at least 2 item")

    def test_max_items(self):
        self.assertInvalid([1, 2, 3], {"type": "array", "maxItems": 2, "items": {"type": "integer"}}, "at most 2 item")

    def test_unique_items(self):
        self.assertValid([1, 2, 3], {"type": "array", "uniqueItems": True, "items": {"type": "integer"}})
        self.assertInvalid([1, 1], {"type": "array", "uniqueItems": True, "items": {"type": "integer"}}, "must be unique")

    def test_items_recurse(self):
        schema = {"type": "array", "items": {"type": "integer", "minimum": 0}}
        self.assertValid([1, 2], schema)
        self.assertInvalid([1, -1], schema, ">= 0")

    def test_items_applies_only_beyond_prefix_items(self):
        # JSON Schema 2020-12: `items` governs elements after the prefix; the prefix
        # positions are validated by their own tuple schemas, not by `items`.
        schema = {
            "type": "array",
            "prefixItems": [{"type": "string"}],
            "items": {"type": "integer"},
        }
        self.assertValid(["hi", 5, 6], schema)  # index 0 -> prefix(str), 1.. -> items(int)
        self.assertInvalid([5, 6], schema, r"\[0\] has wrong type")  # prefix wants a string
        self.assertInvalid(["hi", "x"], schema, r"\[1\] has wrong type")  # tail wants an int

    # Object ------------------------------------------------------------

    def test_required(self):
        schema = {"type": "object", "required": ["a"], "properties": {"a": {"type": "string"}}}
        self.assertInvalid({}, schema, "missing required")

    def test_additional_properties_false(self):
        schema = {"type": "object", "additionalProperties": False, "properties": {"a": {"type": "string"}}}
        self.assertInvalid({"a": "x", "b": "y"}, schema, "unexpected fields")

    def test_additional_properties_schema_enforces_the_type(self):
        # additionalProperties as a schema (not just `false`) — every property not
        # declared in `properties` must still validate against it, a typed open object.
        schema = {"type": "object", "properties": {"a": {"type": "string"}},
                  "additionalProperties": {"type": "integer"}}
        self.assertValid({"a": "x", "extra": 1}, schema)
        self.assertInvalid({"a": "x", "extra": "not an int"}, schema, r"value\.extra has wrong type")

    def test_additional_properties_schema_recurses_into_nested_extra_properties(self):
        schema = {"type": "object", "additionalProperties": {"type": "integer", "minimum": 0}}
        self.assertInvalid({"extra": -1}, schema, ">= 0")

    def test_property_recursion(self):
        schema = {"type": "object", "properties": {"a": {"type": "integer", "minimum": 0}}}
        self.assertValid({"a": 1}, schema)
        self.assertInvalid({"a": -1}, schema, ">= 0")

    # Combinators -------------------------------------------------------

    def test_one_of(self):
        schema = {"oneOf": [{"type": "string"}, {"type": "integer"}]}
        self.assertValid("x", schema)
        self.assertValid(1, schema)
        self.assertInvalid(True, schema, "oneOf branch")

    def test_one_of_rejects_multiple_matches(self):
        # A non-bool integer matches both branches.
        schema = {"oneOf": [{"type": "integer"}, {"type": "number"}]}
        self.assertInvalid(1, schema, "exactly one oneOf branch")

    def test_any_of(self):
        schema = {"anyOf": [{"type": "string"}, {"type": "integer"}]}
        self.assertValid("x", schema)
        self.assertInvalid([], schema, "anyOf branch")

    def test_all_of(self):
        schema = {"allOf": [{"type": "integer"}, {"minimum": 0}]}
        self.assertValid(1, schema)
        self.assertInvalid(-1, schema, ">= 0")
        self.assertInvalid("x", schema, "wrong type")

    def test_not(self):
        schema = {"not": {"type": "string"}}
        self.assertValid(1, schema)
        self.assertInvalid("x", schema, "must not match")

    def test_conditional_success_requires_evidence_without_requiring_it_on_decline(self):
        schema = {"allOf": [{
            "if": {"properties": {"outcome": {"const": "done"}}, "required": ["outcome"]},
            "then": {"required": ["before"]},
            "else": {"required": ["reason"]},
        }]}
        self.assertValid({"outcome": "done", "before": "ready"}, schema)
        self.assertInvalid({"outcome": "done"}, schema, "missing required.*before")
        self.assertValid({"outcome": "declined", "reason": "unavailable"}, schema)
        self.assertInvalid({"outcome": "declined"}, schema, "missing required.*reason")
        self.assertValid({"reason": "no outcome"}, schema)

    def test_if_selects_a_branch_but_is_not_itself_a_constraint(self):
        self.assertValid("text", {"if": {"type": "integer"}, "then": {"minimum": 2}})
        self.assertInvalid(1, {"if": {"type": "integer"}, "then": {"minimum": 2}}, ">= 2")
        self.assertValid(1, {"if": {"type": "integer"}, "else": False})
        self.assertInvalid("text", {"if": {"type": "integer"}, "else": False}, "false schema")
        self.assertValid(1, {"then": False, "else": False})
        self.assertValid(1, {"allOf": [{"if": True}, {"then": False}]})

    def test_boolean_schemas_compose_at_each_schema_position(self):
        self.assertValid(None, True)
        self.assertInvalid(None, False, "false schema")
        self.assertValid({}, {"if": False, "then": False})
        self.assertInvalid({}, {"if": True, "then": False}, "false schema")
        self.assertValid(1, {"anyOf": [False, True]})
        self.assertValid(1, {"oneOf": [False, True]})
        self.assertInvalid(1, {"allOf": [True, False]}, "false schema")
        self.assertValid(1, {"not": False})
        self.assertInvalid(1, {"not": True}, "forbidden")
        self.assertInvalid({"x": 1}, {"properties": {"x": False}}, "false schema")
        self.assertValid([1], {"prefixItems": [True], "items": False})
        self.assertInvalid([1, 2], {"prefixItems": [True], "items": False}, "false schema")
        self.assertInvalid([1], {"prefixItems": [False]}, "false schema")

    def test_unsupported_schemas_refuse_even_on_unvisited_paths(self):
        for schema in (
            {"if": True, "else": {"unknown": 1}},
            {"anyOf": [True, {"unknown": 1}]},
            {"properties": {"absent": {"unknown": 1}}},
            {"additionalProperties": {"unknown": 1}},
            {"prefixItems": [{"unknown": 1}]},
            {"if": 1},
            {"allOf": [1]},
        ):
            with self.subTest(schema=schema), self.assertRaises(SchemaDefinitionError):
                validate_json_schema_value({}, schema, "value")

    # Unsupported keywords ---------------------------------------------

    def test_a_keyword_whose_value_it_cannot_take_is_refused_even_on_unvisited_paths(self):
        for schema in (
            {"type": "object", "required": "id"},
            {"type": "object", "required": [1]},
            {"type": "integer", "minimum": "5"},
            {"type": "number", "maximum": float("inf")},
            {"type": "integer", "minimum": 10**400},
            {"type": "string", "minLength": "3"},
            {"type": "string", "maxLength": -1},
            {"type": "array", "maxItems": 2.0},
            {"type": "array", "minItems": True},
            {"type": "array", "uniqueItems": "yes"},
            {"type": "string", "pattern": "("},
            {"type": "string", "pattern": 5},
            {"enum": "a"},
            {"type": ["integer", "foo"]},
            {"type": "foo"},
            {"type": []},
            {"type": "string", "format": 1},
            {"type": "object", "title": ["order"]},
            {"type": "object", "properties": {"unvisited": {"type": "strin"}}},
            {"type": "array", "items": {"type": "obj"}},
        ):
            with self.subTest(schema=schema), self.assertRaises(SchemaDefinitionError):
                validate_json_schema_value([] if schema.get("type") == "array" else {},
                                           schema, "value")

    def test_enum_and_const_tell_a_truth_from_a_number(self):
        self.assertInvalid(True, {"enum": [1]}, "must be one of")
        self.assertInvalid(False, {"const": 0}, "must equal const")
        self.assertInvalid(1, {"enum": [True]}, "must be one of")
        self.assertInvalid({"a": True}, {"const": {"a": 1}}, "must equal const")
        self.assertValid(True, {"enum": [True, 1]})

    def test_enum_and_const_take_a_number_as_its_value(self):
        self.assertValid(1.0, {"enum": [1]})
        self.assertValid(1, {"const": 1.0})
        self.assertValid([1, {"b": 2.0, "a": 1}], {"const": [1.0, {"a": 1.0, "b": 2}]})

    def test_unique_items_compares_json_values(self):
        self.assertInvalid([1, 1.0], {"type": "array", "uniqueItems": True}, "must be unique")
        self.assertInvalid([{"a": 1, "b": 2}, {"b": 2, "a": 1.0}],
                           {"type": "array", "uniqueItems": True}, "must be unique")
        self.assertValid([1, True, "1", None, 0, False], {"type": "array", "uniqueItems": True})

    def test_rejects_unsupported_keyword(self):
        self.assertInvalid(1, {"type": "integer", "multipleOf": 2}, "unsupported keywords.*multipleOf")
        self.assertInvalid({}, {"type": "object", "patternProperties": {}}, "unsupported keywords.*patternProperties")

    def test_malformed_subschema_in_combinator_surfaces_not_swallowed(self):
        # A broken subschema inside not/oneOf/anyOf must raise (it is a schema bug),
        # not be silently read as a non-match. The worst case is `not`: a malformed
        # forbidden subschema would "never match", so the constraint would forbid nothing.
        with self.assertRaises(SchemaDefinitionError):
            validate_json_schema_value("hi", {"not": {"type": "frobnicate"}}, "value")
        with self.assertRaises(SchemaDefinitionError):
            validate_json_schema_value("hi", {"anyOf": [{"type": "string", "multipleOf": 3}]}, "value")
        with self.assertRaises(SchemaDefinitionError):
            validate_json_schema_value(1, {"oneOf": [{"badKeyword": 1}]}, "value")

    def test_date_format_requires_a_canonical_calendar_date(self):
        schema = {"type": "string", "format": "date"}
        for value in ("2024-02-29", "2026-09-08", "0001-01-01", "9999-12-31"):
            with self.subTest(value=value):
                self.assertValid(value, schema)
        for value in ("2026-02-29", "2026-02-30", "2026-13-01", "0000-01-01",
                      "20260908", "2026-W37-2", "2026-9-8", "tomorrow", "",
                      "2026-09-08T00:00:00", " 2026-09-08"):
            with self.subTest(value=value):
                self.assertInvalid(value, schema, "calendar-valid date in YYYY-MM-DD")

    def test_date_formats_preserve_nullable_and_annotation_semantics(self):
        self.assertValid(None, {"type": ["string", "null"], "format": "date"})
        self.assertValid("2024-02-29", {"type": ["string", "null"], "format": "date"})
        self.assertInvalid("2026-02-29", {"type": ["string", "null"], "format": "date"}, "calendar-valid")
        self.assertValid("not a timestamp", {"type": "string", "format": "date-time"})
        self.assertValid("arbitrary", {"type": "string", "format": "package-annotation"})
        self.assertValid(3, {"format": "date"})

    def test_date_format_participates_in_schema_composition(self):
        date_schema = {"type": "string", "format": "date"}
        self.assertValid(None, {"anyOf": [date_schema, {"type": "null"}]})
        self.assertInvalid("2026-02-30", {"anyOf": [date_schema, {"type": "null"}]}, "anyOf")
        self.assertInvalid("2024-02-29", {"not": date_schema}, "forbidden")
        self.assertValid("2026-02-30", {"not": date_schema})


if __name__ == "__main__":
    unittest.main()
