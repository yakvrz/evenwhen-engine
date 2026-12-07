"""The package's values, as the language holds them: real Python values,
typed by the package's JSON Schemas.

``string``, ``integer``, ``number``, ``boolean`` and ``null`` are ``str``,
``int``, ``float``, ``bool`` and ``None``; ``array`` and ``object`` are
``list`` and ``dict``; a ``string`` with ``format`` ``date``, ``time``,
``date-time`` or ``duration`` is a ``datetime.date``, ``datetime.time``,
``datetime.datetime`` or ``datetime.timedelta``. A schema without a ``type``
leaves its value as JSON has it.

The records and a call's arguments and result are held in :class:`ReadDict`
and :class:`ReadList`: a ``dict`` and a ``list`` in every way Python sees,
which also keep each field the author's code reads for the next check's
record, and a value's ``title`` in ``RECORDS`` or a tool's ``result``, which
is its kind when it is given in a list.

:func:`written` is how a prompt shows a value, the judge's and the
simulated user's alike.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator, Mapping
from datetime import date, datetime, time, timedelta
from typing import Any

from evenwhen.authoring.reading import keep_read, noted, recording, unrecorded
from evenwhen.core.schema_validation import validate_json_schema_value

#: The formats a ``string`` carries a date or a time in, and the type each is
#: read as.
FORMATS = {"date": date.fromisoformat, "time": time.fromisoformat,
           "date-time": datetime.fromisoformat}
DURATION = "duration"

#: An ISO 8601 duration in the units a ``timedelta`` holds: weeks, days, hours,
#: minutes and seconds. Years and months have no fixed length, so a duration
#: in them is none.
_DURATION = re.compile(
    r"(?P<sign>-)?P(?:(?P<weeks>\d+(?:\.\d+)?)W)?(?:(?P<days>\d+(?:\.\d+)?)D)?"
    r"(?:T(?:(?P<hours>\d+(?:\.\d+)?)H)?(?:(?P<minutes>\d+(?:\.\d+)?)M)?"
    r"(?:(?P<seconds>\d+(?:\.\d+)?)S)?)?")


def typed(value: Any, schema: Any, at: str = "") -> Any:
    """``value``, as JSON holds it, as the Python value ``schema`` types it.
    A value the schema does not allow raises :class:`ValueError`, saying
    where."""
    if not isinstance(schema, Mapping) or "type" not in schema:
        return value
    declared = schema["type"]
    kinds = [declared] if isinstance(declared, str) else list(declared)
    for kind in kinds:
        try:
            return _as(kind, value, schema, at)
        except ValueError:
            if len(kinds) == 1:
                raise
    raise ValueError(f"{at or 'the value'} has {value!r}, which isn't any of {kinds}")


def fitted(value: Any, schema: Any) -> Any:
    """``value`` typed by ``schema`` where it fits, and as JSON holds it where
    it does not: records the agent left in a shape ``RECORDS`` did not foresee
    are read as they were taken, and the rest as ``RECORDS`` types them."""
    try:
        return typed(value, schema)
    except ValueError:
        pass
    if isinstance(schema, Mapping) and isinstance(value, list):
        return [fitted(one, schema.get("items")) for one in value]
    if isinstance(schema, Mapping) and isinstance(value, Mapping):
        fields = schema.get("properties") or {}
        return {name: fitted(one, fields.get(name)) for name, one in value.items()}
    return value


def misfits(snapshot: Any, schema: Any, at: str = "") -> list[tuple[str, str]]:
    """Where a snapshot, as JSON holds it, does not fit ``RECORDS``,
    ``schema``: each field it declares that an object of it does not hold, and
    each value it does not allow, as its path, the items of a list as ``[]``,
    and what is wrong there."""
    value = snapshot
    if not isinstance(schema, Mapping):
        return []
    try:
        typed(value, {key: one for key, one in schema.items()
                      if key not in ("properties", "items")}, at)
    except ValueError as why:
        return [(at or "the records", str(why))]
    found: list[tuple[str, str]] = []
    if isinstance(value, list):
        for one in value:
            found += misfits(one, schema.get("items"), f"{at}[]")
    elif isinstance(value, Mapping):
        for name, inner in (schema.get("properties") or {}).items():
            path = f"{at}.{name}" if at else name
            if name in value:
                found += misfits(value[name], inner, path)
            else:
                found.append((path, "RECORDS declares it, and the snapshot doesn't have it"))
    return found


def records_misfits(states: Iterable[Any], schema: Any) -> dict[str, int]:
    """Where records, ``states``, each as JSON holds it, don't fit ``RECORDS``, ``schema``: each
    finding once, as :func:`misfits` says it or as JSON Schema refuses the records, with how many
    of ``states`` it holds for. Each distinct state is checked once, since snapshots repeat the
    same records often."""
    found: dict[str, int] = {}
    checked: dict[str, list[str]] = {}
    for state in states:
        written = json.dumps(state, sort_keys=True)
        if written not in checked:
            said = [f"at {path}: {why}" for path, why in misfits(state, schema)]
            if not said:
                try:
                    validate_json_schema_value(state, schema, "the records")
                except ValueError as why:
                    said = [str(why)]
            checked[written] = list(dict.fromkeys(said))
        for one in checked[written]:
            found[one] = found.get(one, 0) + 1
    return found


def _as(kind: Any, value: Any, schema: Mapping[str, Any], at: str) -> Any:
    where = at or "the value"
    number = isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "null" and value is None:
        return None
    if kind == "boolean" and isinstance(value, bool):
        return value
    if kind == "integer" and number and float(value).is_integer():
        return int(value)
    if kind == "number" and number:
        return float(value)
    if kind == "string" and isinstance(value, str):
        return _formatted(value, schema.get("format"), where)
    if kind == "array" and isinstance(value, list):
        return [typed(one, schema.get("items"), f"{at}[{index}]")
                for index, one in enumerate(value)]
    if kind == "object" and isinstance(value, Mapping):
        fields = schema.get("properties") or {}
        return {name: typed(one, fields.get(name), f"{at}.{name}" if at else name)
                for name, one in value.items()}
    raise ValueError(f"{where} has {value!r}, which isn't {_a(kind)}")


def _a(kind: Any) -> str:
    return f"an {kind}" if str(kind)[:1] in "aeiou" else f"a {kind}"


def _formatted(value: str, spelled: Any, where: str) -> Any:
    """A string as its format reads it: a date, a time, a moment or a length
    of time; any other string as itself."""
    if spelled in FORMATS:
        try:
            return FORMATS[spelled](value)
        except ValueError:
            raise ValueError(f"{where} has {value!r}, which isn't a {spelled}") from None
    if spelled == DURATION:
        return _length(value, where)
    return value


def _length(value: str, where: str) -> timedelta:
    """An ISO 8601 duration as a ``timedelta``."""
    found = _DURATION.fullmatch(value.strip())
    parts = {name: float(held) for name, held in (found.groupdict().items() if found else ())
             if name != "sign" and held is not None}
    if not parts or value.strip().endswith("T"):
        raise ValueError(f"{where} has {value!r}, which isn't a duration in weeks, days, hours, "
                         "minutes and seconds")
    length = timedelta(**parts)
    return -length if found["sign"] else length


def plain(value: Any) -> Any:
    """A typed value as JSON holds it: dates and times in ISO 8601, a length of
    time as an ISO 8601 duration."""
    if isinstance(value, Mapping):
        return {name: plain(one) for name, one in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(one) for one in value]
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return _spelled(value)
    return value


def as_json(value: Any) -> Any:
    """A value as JSON carries it: dates and times written out, and anything
    JSON cannot hold as its representation."""
    return json.loads(json.dumps(plain(value), default=repr))


def _spelled(length: timedelta) -> str:
    """A length of time as an ISO 8601 duration: ``P1DT2H30M``, its seconds
    a decimal to the microsecond, ``PT0.000001S``."""
    sign = "-" if length < timedelta(0) else ""
    length = abs(length)
    hours, rest = divmod(length.seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    clock = "".join(f"{amount}{unit}" for amount, unit in ((hours, "H"), (minutes, "M")) if amount)
    if seconds or length.microseconds:
        clock += f"{seconds}.{length.microseconds:06d}".rstrip("0").rstrip(".") + "S"
    spelled = (f"{length.days}D" if length.days else "") + (f"T{clock}" if clock else "")
    return f"{sign}P{spelled or 'T0S'}"


class ReadDict(dict):
    """A ``dict`` of the package's data whose reads are kept for the next
    check's record, with the ``title`` its schema gives it.

    A field taken out of it, by ``[]``, ``get``, ``values`` or ``items``, is
    kept where it holds a value of its own, not a record or a list, which
    keeps its own reads; a field ``get`` looks for and does not find is kept
    as missing. Reading it whole, by its field names, ``in``, ``len``,
    truth, ``==`` or ``!=``, keeps it whole (:func:`_whole`)."""

    __slots__ = ("_subject", "_path", "_title")

    def __getitem__(self, key: Any) -> Any:
        value = dict.__getitem__(self, key)
        _leaf(self, key, value)
        return value

    def get(self, key: Any, default: Any = None) -> Any:
        if not dict.__contains__(self, key):
            keep_read(self._subject, (*self._path, key), missing=True)
            return default
        return self[key]

    def values(self) -> Any:
        for key, value in dict.items(self):
            _leaf(self, key, value)
        return dict.values(self)

    def items(self) -> Any:
        for key, value in dict.items(self):
            _leaf(self, key, value)
        return dict.items(self)

    def keys(self) -> Any:
        _whole(self)
        return dict.keys(self)

    def __iter__(self) -> Iterator[Any]:
        _whole(self)
        return dict.__iter__(self)

    def __contains__(self, key: Any) -> bool:
        _whole(self)
        return dict.__contains__(self, key)

    def __len__(self) -> int:
        _whole(self)
        return dict.__len__(self)

    def __eq__(self, other: Any) -> bool:
        return _compared(dict.__eq__, self, other)

    def __ne__(self, other: Any) -> bool:
        return _compared(dict.__ne__, self, other)


class ReadList(list):
    """A ``list`` of the package's data whose reads are kept for the next
    check's record, with the ``title`` its schema gives it.

    An item taken out of it, by ``[]``, a slice or going through it, is kept
    where it holds a value of its own, not a record or a list, which keeps
    its own reads, by its place from the start. Reading it whole, by ``in``,
    ``len``, truth, ``==``, ``!=``, ``index`` or ``count``, keeps it whole
    (:func:`_whole`)."""

    __slots__ = ("_subject", "_path", "_title")

    def __getitem__(self, index: Any) -> Any:
        value = list.__getitem__(self, index)
        if isinstance(index, slice):
            for at in range(*index.indices(list.__len__(self))):
                _leaf(self, at, list.__getitem__(self, at))
        else:
            _leaf(self, index + list.__len__(self) if index < 0 else index, value)
        return value

    def __iter__(self) -> Iterator[Any]:
        for at, value in enumerate(list.__iter__(self)):
            _leaf(self, at, value)
            yield value

    def __reversed__(self) -> Iterator[Any]:
        for at in reversed(range(list.__len__(self))):
            value = list.__getitem__(self, at)
            _leaf(self, at, value)
            yield value

    def __contains__(self, item: Any) -> bool:
        _whole(self)
        with unrecorded():
            return list.__contains__(self, item)

    def __len__(self) -> int:
        _whole(self)
        return list.__len__(self)

    def index(self, *args: Any) -> int:
        _whole(self)
        with unrecorded():
            return list.index(self, *args)

    def count(self, item: Any) -> int:
        _whole(self)
        with unrecorded():
            return list.count(self, item)

    def __eq__(self, other: Any) -> bool:
        return _compared(list.__eq__, self, other)

    def __ne__(self, other: Any) -> bool:
        return _compared(list.__ne__, self, other)


def _compared(compare: Any, one: ReadDict | ReadList, other: Any) -> bool:
    """``compare(one, other)``, ``==`` or ``!=``: both sides read whole
    (:func:`_whole`), and nothing the comparison reads inside them kept."""
    if not recording():
        return compare(one, other)
    _whole(one, other)
    with unrecorded():
        return compare(one, other)


def _leaf(within: ReadDict | ReadList, key: Any, value: Any) -> None:
    """Keep a read that reaches a value: a field that holds no record or
    list of its own."""
    if not isinstance(value, (dict, list)):
        noted(within._subject, (*within._path, key), value)


#: The most fields, items and values, at any depth, a list or a record read
#: whole may hold for its read to keep all it holds; a larger one's read keeps
#: how many items or fields it holds.
WHOLE_READ_HOLDS = 20


def _whole(*read: Any) -> None:
    """Keep each record or list read whole, once a check, at its path: all
    it holds, where that is at most :data:`WHOLE_READ_HOLDS` things, and
    otherwise how many items a list holds, or fields a record."""
    if not recording():
        return
    for one in read:
        if not isinstance(one, (ReadDict, ReadList)):
            continue
        if _holds_at_most(one, WHOLE_READ_HOLDS):
            keep_read(one._subject, one._path, _bare(one), whole=True)
        elif isinstance(one, ReadList):
            keep_read(one._subject, one._path, whole=True, items=list.__len__(one))
        else:
            keep_read(one._subject, one._path, whole=True, fields=dict.__len__(one))


def _holds_at_most(value: Any, most: int) -> bool:
    """Whether a list or a record holds at most ``most`` fields, items and
    values, at any depth, counted no further than ``most``."""
    pending, held = [value], 0
    while pending:
        one = pending.pop()
        if isinstance(one, dict):
            held += dict.__len__(one)
            inner: Any = dict.values(one)
        elif isinstance(one, list):
            held += list.__len__(one)
            inner = list.__iter__(one)
        else:
            continue
        if held > most:
            return False
        pending.extend(inner)
    return True


def _bare(value: Any) -> Any:
    """A value with its records and lists made plain ``dict`` and ``list``,
    read without keeping the reads."""
    if isinstance(value, dict):
        return {key: _bare(one) for key, one in dict.items(value)}
    if isinstance(value, list):
        return [_bare(one) for one in list.__iter__(value)]
    return value


def title_of(value: Any) -> str | None:
    """The ``title`` a record's or a list's schema gives it, or None for any
    other value."""
    return value._title if isinstance(value, (ReadDict, ReadList)) else None


def held(value: Any, schema: Any, subject: str, path: tuple[Any, ...] = ()) -> Any:
    """A typed value in :class:`ReadDict` and :class:`ReadList`, each read of
    it kept under ``subject`` and its path from there. An item of a list whose
    schema names its ``key`` is on the path by its key, and any other by its
    place."""
    fields = schema if isinstance(schema, Mapping) else {}
    if isinstance(value, dict):
        within = fields.get("properties") or {}
        made = ReadDict({name: held(one, within.get(name), subject, (*path, name))
                         for name, one in value.items()})
        made._subject, made._path, made._title = subject, path, fields.get("title")
        return made
    if isinstance(value, list):
        key = fields.get("key")
        made_list = ReadList(
            held(one, fields.get("items"), subject,
                 (*path, one[key] if isinstance(one, dict) and key in one else index))
            for index, one in enumerate(value))
        made_list._subject, made_list._path = subject, path
        made_list._title = fields.get("title")
        return made_list
    return value


#: How far a value's lines under a label, and a record's fields inside
#: another, stand in.
INDENT = "   "

#: What a page shows for a value or a declaration that holds nothing.
NOTHING = "(nothing)"


def written(value: Any) -> str:
    """A value as a prompt shows it: a text as itself; a list of texts one to a
    line; a record as its fields, one to a line, a record or a list of records
    in a field standing in under it, and empty fields left out; anything else
    as its JSON."""
    held = plain(value)
    if isinstance(held, str):
        return indented(held)
    if isinstance(held, list) and held and all(isinstance(one, str) for one in held):
        return "\n".join(f"- {' '.join(one.split())}" for one in held)
    return "\n".join(_record_lines(held)) or NOTHING


def indented(text: str) -> str:
    """A text, each line standing in."""
    return "\n".join(f"{INDENT}{line}" if line.strip() else "" for line in text.splitlines())


def _record_lines(record: Any) -> list[str]:
    """A record as aligned ``field: value`` lines."""
    if not isinstance(record, Mapping):
        return [_one_line(record)]
    names = [name for name in record if not _empty(record[name])]
    width = max((len(str(name)) for name in names), default=0) + 3
    lines: list[str] = []
    for name in names:
        held, head = record[name], f"{name}:".ljust(width)
        if isinstance(held, Mapping):
            lines.append(head.rstrip())
            lines += [f"{INDENT}{line}" if line else "" for line in _record_lines(held)]
        elif isinstance(held, list) and any(isinstance(one, Mapping) for one in held):
            lines.append(head.rstrip())
            for one in held:
                lines += [f"{INDENT}{'- ' if not at else '  '}{line}" if line else ""
                          for at, line in enumerate(_record_lines(one))]
        elif isinstance(held, list):
            lines.append(f"{head}{', '.join(_one_line(one) for one in held)}")
        else:
            lines.append(f"{head}{_one_line(held)}")
    return lines


def _empty(held: Any) -> bool:
    return held is None or (isinstance(held, (str, list, tuple, Mapping)) and not held)


def _one_line(held: Any) -> str:
    """A value on one line: a text as itself, a truth as true or false,
    anything else as its JSON."""
    if isinstance(held, str):
        return " ".join(held.split())
    if isinstance(held, bool):
        return "true" if held else "false"
    return json.dumps(held, ensure_ascii=False, separators=(", ", ": "))
