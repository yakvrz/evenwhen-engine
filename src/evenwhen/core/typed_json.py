"""Frozen dataclasses and named tuples as JSON values and back, by their declared field types.

A dataclass or a named tuple becomes an object of its fields, a tuple or a list an array, and a
mapping an object; every other value is written as it stands. Reading back follows the type each
field declares: a dataclass, a named tuple, a tuple of one type or of several, a union, of which
a dataclass member is read from an object, and a plain value, which is checked against its type.
A field typed ``Any``, or a mapping, is read as the JSON holds it.
"""
from __future__ import annotations

import dataclasses
import types
import typing
from collections.abc import Mapping
from typing import Any, TypeVar

T = TypeVar("T")

_PLAIN = (str, int, float, bool, type(None))


def as_plain(value: Any) -> Any:
    """``value`` as a JSON value: dataclasses and named tuples as objects of their fields,
    tuples and lists as arrays, mappings as objects."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {one.name: as_plain(getattr(value, one.name)) for one in dataclasses.fields(value)}
    if isinstance(value, tuple) and hasattr(value, "_fields"):
        return {name: as_plain(one) for name, one in value._asdict().items()}
    if isinstance(value, Mapping):
        return {str(key): as_plain(one) for key, one in value.items()}
    if isinstance(value, (list, tuple)):
        return [as_plain(one) for one in value]
    if isinstance(value, _PLAIN):
        return value
    raise TypeError(f"{type(value).__name__} has no JSON form")


def from_plain(kind: type[T], value: Any, where: str = "the value") -> T:
    """The value of type ``kind`` the JSON value ``value`` holds, as :func:`as_plain` wrote it;
    a value that does not hold one is refused, naming ``where`` it is, as a ValueError."""
    return _read(kind, value, where)


def _fields(kind: type) -> dict[str, Any]:
    return typing.get_type_hints(kind)


def _record(kind: type, value: Any, where: str) -> Any:
    """A dataclass or a named tuple of type ``kind`` from the object ``value``."""
    if not isinstance(value, Mapping):
        raise ValueError(f"{where} must be an object, not {type(value).__name__}")
    hints = _fields(kind)
    names = ([one.name for one in dataclasses.fields(kind)] if dataclasses.is_dataclass(kind)
             else list(kind._fields))
    unknown = set(value) - set(names)
    if unknown:
        raise ValueError(f"{where} holds fields it has none of: {sorted(unknown)}")
    return kind(**{name: _read(hints[name], value[name], f"{where}.{name}")
                   for name in names if name in value})


def _read(kind: Any, value: Any, where: str) -> Any:
    if kind is Any:
        return value
    origin = typing.get_origin(kind)
    if origin in (typing.Union, types.UnionType):
        return _union(typing.get_args(kind), value, where)
    if origin is tuple:
        return _tuple(typing.get_args(kind), value, where)
    if origin in (Mapping, dict) or kind in (Mapping, dict):
        if not isinstance(value, Mapping):
            raise ValueError(f"{where} must be an object, not {type(value).__name__}")
        args = typing.get_args(kind)
        return ({key: _read(args[1], one, f"{where}.{key}") for key, one in value.items()}
                if args else dict(value))
    if isinstance(kind, type) and (dataclasses.is_dataclass(kind) or hasattr(kind, "_fields")):
        return _record(kind, value, where)
    if kind is float and isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(kind, type) and isinstance(value, kind) and not (
            kind is int and isinstance(value, bool)):
        return value
    raise ValueError(f"{where} must be {getattr(kind, '__name__', kind)}, not {value!r}")


def _union(members: tuple[Any, ...], value: Any, where: str) -> Any:
    if value is None:
        if type(None) in members:
            return None
        raise ValueError(f"{where} must not be null")
    records = [one for one in members if isinstance(one, type)
               and (dataclasses.is_dataclass(one) or hasattr(one, "_fields"))]
    if isinstance(value, Mapping) and len(records) == 1:
        return _record(records[0], value, where)
    for member in members:
        if member is type(None) or member in records:
            continue
        try:
            return _read(member, value, where)
        except ValueError:
            continue
    raise ValueError(f"{where} holds none of its types: {value!r}")


def _tuple(args: tuple[Any, ...], value: Any, where: str) -> tuple[Any, ...]:
    if not isinstance(value, list):
        raise ValueError(f"{where} must be an array, not {type(value).__name__}")
    if len(args) == 2 and args[1] is Ellipsis:
        return tuple(_read(args[0], one, f"{where}[{at}]") for at, one in enumerate(value))
    if len(args) != len(value):
        raise ValueError(f"{where} must hold {len(args)} values, not {len(value)}")
    return tuple(_read(kind, one, f"{where}[{at}]")
                 for at, (kind, one) in enumerate(zip(args, value, strict=True)))
