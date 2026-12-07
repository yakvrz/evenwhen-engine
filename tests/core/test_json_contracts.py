from __future__ import annotations

import pytest

from evenwhen.core.json_contracts import (
    parse_json_object,
    repair_invalid_json_escapes,
    strict_json_loads,
)


def test_repair_invalid_json_escapes_fixes_bare_escaped_quote():
    # \' is not a valid JSON escape (the grammar reserves backslash for
    # exactly " \ / b f n r t u) but models routinely emit it when writing
    # a possessive/contraction inside a nested 'quoted excerpt'.
    text = r'''{"a": "24 hours\' notice"}'''
    assert repair_invalid_json_escapes(text) == '{"a": "24 hours\' notice"}'


def test_repair_invalid_json_escapes_preserves_valid_escaped_backslash_then_quote():
    # A real \\ (escaped backslash) followed by a literal ' needs no further
    # escaping — must survive the repair untouched, not get treated as \'.
    text = r'{"a": "back\\slash then quote\' after"}'
    repaired = repair_invalid_json_escapes(text)
    assert repaired == r'{"a": "back\\slash then quote'"'"' after"}'


def test_repair_invalid_json_escapes_is_a_noop_on_valid_json():
    text = '{"a": "no escapes here", "b": 1, "c": true}'
    assert repair_invalid_json_escapes(text) == text


def test_strict_json_loads_recovers_an_over_escaped_apostrophe_in_a_judge_answer():
    raw = (
        r'''{"1": {"answer": "no"}, "2": {"answer": '''
        r'''"The desk says \'You can reschedule at any time, even '''
        r'''with less than 24 hours\' notice\'."}}'''
    )
    value = strict_json_loads(raw)
    assert value["1"]["answer"] == "no"
    assert "24 hours' notice" in value["2"]["answer"]


def test_strict_json_loads_still_rejects_genuinely_malformed_json():
    with pytest.raises(ValueError):
        strict_json_loads('{"a": tru}')


def test_parse_json_object_benefits_from_the_same_repair():
    raw = r'''{"next": "continue", "message": "it\'s not resolved yet"}'''
    value = parse_json_object(raw, "test")
    assert value["message"] == "it's not resolved yet"


def test_strict_json_loads_rejects_a_lone_surrogate_raw_or_escaped():
    assert strict_json_loads('{"a": "\\ud83d\\ude00"}') == {"a": "\U0001F600"}
    for raw in ('{"a": "\\ud83d."}', '{"a": "\ud83d."}'):
        with pytest.raises(ValueError, match="lone surrogate"):
            strict_json_loads(raw)


@pytest.mark.parametrize("raw", ['{"a": 1e999}', "[-1E400]", '{"a": {"b": 2.5e308}}'])
def test_strict_json_loads_refuses_a_number_too_large_for_a_float(raw):
    with pytest.raises(ValueError, match="too large for a float"):
        strict_json_loads(raw)


def test_strict_json_loads_reads_a_large_finite_number_and_a_long_integer():
    assert strict_json_loads("[1e308, 1.5e3, 100000000000000000000000]") == [
        1e308, 1500.0, 100000000000000000000000]
