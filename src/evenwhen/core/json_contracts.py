"""JSON text-level conventions shared everywhere in the system: a
stricter-than-stdlib parser, canonical/compact serialization for hashing and
caching, and the small "pull one validated field out of a dict" accessors
every stage payload needs.

Pure text/value functions only — nothing here touches a filesystem path
(that is `data.py`) or holds the shape of one specific payload (that is
`schema_validation.py`, for an author-declared JSON Schema). This module is the
layer that one is built out of.

`strict_json_loads` is the one parser every JSON-consuming path in the
system should route through, and it disagrees with stdlib `json.loads` in
four deliberate ways: duplicate object keys raise instead of silently
keeping the last one (`_object_without_duplicate_keys`), the
`NaN` / `Infinity` / `-Infinity` constants raise instead of silently parsing
(`_reject_json_constant` — they are not valid JSON and produce non-finite
floats downstream), and so does a number too large for a float, such as
`1e999`, which would read as infinity (`_finite_float`); a lone surrogate,
raw or escaped, raises (`_refuse_lone_surrogates` — it is no character, and
a value holding one cannot be written as UTF-8) or, where the caller asks,
is read as U+FFFD, and a parse failure is retried exactly once through
`repair_invalid_json_escapes`, which fixes one specific over-escaping pattern
models routinely produce (a backslash-escaped apostrophe inside a quoted
string) and touches nothing else.

Two serializers exist because they answer different questions. `canonical_json`
ASCII-escapes non-ASCII characters, the form safe to compare or hash
byte-for-byte across any encoding. `compact_json` preserves unicode instead,
which is what the prompts, the state rows and the keys questions are grouped
under want to look at. Picking the
wrong one does not raise an error — it silently changes a hash or a cache
key — so the choice is load-bearing, not stylistic.

`strict_json_dumps` is the writer that matches the parser: it refuses what
`strict_json_loads` would refuse to read back, so a value an agent hands a
run is refused where it arrives, never written as evidence no reader takes.

`require_exact_fields` and `required_str` are the accessors: the one place
each of those checks is implemented. A
private copy in another module drifts — accepting a whitespace-only value,
say — and the drift shows up as a reporting bug, never as a refusal.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any


def canonical_json(value: Mapping[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


#: The types a value JSON parses to holds, apart from objects and arrays.
_JSON_SCALARS = (str, int, float, bool, type(None))


def sorted_keys(value: Any) -> Any:
    """A value as JSON holds it, every object in it, at every depth, holding its
    keys in the order ``sort_keys`` writes them, each list in its own order. A
    plain dict, list or scalar, which is what parsed JSON holds, is told by its
    exact type before any ``isinstance`` check, since this runs on every value a
    recorded conversation holds."""
    kind = type(value)
    if kind is dict:
        return {key: sorted_keys(value[key]) for key in sorted(value)}
    if kind is list:
        return [sorted_keys(one) for one in value]
    if kind in _JSON_SCALARS:
        return value
    if isinstance(value, Mapping):
        return {key: sorted_keys(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [sorted_keys(one) for one in value]
    return value


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def strict_json_loads(raw: str, *, replace_lone_surrogates: bool = False) -> Any:
    """``replace_lone_surrogates`` reads a lone surrogate as U+FFFD, the
    character undecodable bytes become, instead of refusing the text: a
    model's completion is kept and read whatever it escaped."""
    if not isinstance(raw, str):
        raise ValueError("JSON text must be a string")
    stripped = raw.strip()
    if not stripped:
        raise ValueError("JSON text is empty")
    if replace_lone_surrogates:
        stripped = _LONE_SURROGATE.sub("\ufffd", stripped)
    _refuse_lone_surrogates(stripped)
    decoder = json.JSONDecoder(
        object_pairs_hook=_object_without_duplicate_keys,
        parse_constant=_reject_json_constant,
        parse_float=_finite_float,
    )
    try:
        value, end = decoder.raw_decode(stripped)
    except json.JSONDecodeError:
        repaired = repair_invalid_json_escapes(stripped)
        if repaired == stripped:
            raise
        value, end = decoder.raw_decode(repaired)
        stripped = repaired
    if stripped[end:].strip():
        raise ValueError("trailing content after JSON value")
    if "\\u" in stripped:
        if replace_lone_surrogates:
            value = without_lone_surrogates(value)
        _refuse_lone_surrogates(json.dumps(value, ensure_ascii=False))
    return value


def escape_lone_surrogates(text: str) -> str:
    """``text`` with each lone surrogate written as its escape, ``\\udXXX``:
    text UTF-8 can write, whatever it was handed."""
    return text.encode("utf-8", "backslashreplace").decode("utf-8")


def strict_json_dumps(value: Any) -> str:
    """``value`` as JSON text, its keys sorted, that :func:`strict_json_loads`
    reads. Raises ValueError where JSON cannot carry it: a number that is
    not finite, text holding a lone surrogate, a key JSON cannot write, keys
    that cannot be sorted, or two keys that write alike."""
    try:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)
    except TypeError as exc:
        raise ValueError(str(exc)) from exc
    strict_json_loads(text)
    return text


_LONE_SURROGATE = re.compile("[\ud800-\udfff]")


def without_lone_surrogates(value: Any) -> Any:
    """``value``, a parsed JSON value, with each lone surrogate in its
    strings and keys read as U+FFFD: a lone surrogate is no character, and
    no text holding one can be written."""
    if isinstance(value, str):
        return _LONE_SURROGATE.sub("\ufffd", value)
    if isinstance(value, dict):
        return {without_lone_surrogates(key): without_lone_surrogates(one)
                for key, one in value.items()}
    if isinstance(value, list):
        return [without_lone_surrogates(one) for one in value]
    return value


def _refuse_lone_surrogates(text: str) -> None:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError(f"JSON text has {exc.object[exc.start]!r}, a lone surrogate, which isn't "
                         "a valid character") from exc


def repair_invalid_json_escapes(text: str) -> str:
    """Models routinely over-escape an apostrophe inside a quoted JSON string
    (``\\'``, e.g. when the evidence field nests a 'quoted excerpt' containing
    a possessive/contraction) — ``\\'`` is not a valid JSON escape (the JSON
    grammar reserves backslash for exactly ``" \\ / b f n r t u``), so it
    fails strict parsing even though the model's intent is unambiguous: a
    literal apostrophe. Repairs only that pattern, leaving every valid escape
    (including a real ``\\\\`` followed by a literal ``'``, which needs no
    escaping either way) untouched — a single pass, no other heuristics, and
    only ever called as a fallback after strict parsing has already failed."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            nxt = text[i + 1]
            if nxt == "'":
                out.append("'")
                i += 2
                continue
            out.append(ch)
            out.append(nxt)
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def load_json_object(path: str | Path, context: str) -> Mapping[str, Any]:
    value = strict_json_loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, Mapping):
        raise ValueError(f"{context} must be a JSON object")
    return value


def parse_json_object(raw_response: str, context: str) -> dict[str, Any]:
    try:
        value = strict_json_loads(raw_response)
    except (json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"{context} response did not parse: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{context} response must be a JSON object")
    return value


def require_exact_fields(
    data: Mapping[str, Any], expected: set[str], context: str, *, optional: set[str] | None = None
) -> None:
    optional = optional or set()
    actual = set(data)
    if actual - optional != expected:
        missing = sorted(expected - actual)
        extra = sorted(actual - expected - optional)
        details = []
        if missing:
            details.append(f"missing={missing}")
        if extra:
            details.append(f"extra={extra}")
        suffix = f" ({'; '.join(details)})" if details else ""
        raise ValueError(f"{context} fields must be exactly {sorted(expected)}{suffix}")


def required_str(data: Mapping[str, Any], key: str, context: str) -> str:
    """The one "this key must be a non-empty string" reader.

    Duplicated private copies of this check drift silently — e.g. accepting a
    whitespace-only value, or returning it unstripped."""
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{context}.{key} must be a non-empty string")
    return value.strip()


def nonblank(value: Any) -> str | None:
    """``value`` where it is a string that isn't blank; None otherwise."""
    return value if isinstance(value, str) and value.strip() else None


def compact_json(value: Any) -> str:
    """Compact, deterministic JSON with unicode preserved — the canonical form
    for keying or writing a payload (``canonical_json`` escapes non-ASCII; this
    keeps it, which is what the prompts, the state rows and the grouping keys
    want)."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _object_without_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {}
    for key, item in pairs:
        if key in value:
            raise ValueError(f"duplicate JSON object key {key!r}")
        value[key] = item
    return value


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant {value!r}")


def _finite_float(value: str) -> float:
    """A JSON number with a fraction or an exponent, as a float, refused
    where it is too large for one."""
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"JSON number {value} is too large for a float")
    return number
