"""The checks of what ``environment.py`` declares: ``RECORDS``, and
``create_account``, ``snapshot`` and, where it declares one, ``delete_account`` where the package
has no registration."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from evenwhen.package.loaded import Refused
from evenwhen.package.modules import takes
from evenwhen.package.schema_checks import schema


def records(module: Any) -> Mapping[str, Any]:
    """``RECORDS``: the JSON Schema of the records, an object."""
    records = getattr(module, "RECORDS", None)
    if (not isinstance(records, Mapping) or records.get("type") != "object"
            or not isinstance(records.get("properties"), Mapping)):
        raise Refused(["environment.py has no `RECORDS`: the JSON Schema of the records, "
                       "{\"type\": \"object\", \"properties\": {...}}"])
    reasons = schema(records, "RECORDS")
    if reasons:
        raise Refused(reasons)
    return records


def function(module: Any, name: str, count: int, spelled: str) -> Callable[..., Any]:
    function = getattr(module, name, None)
    if not callable(function) or not takes(function, count):
        raise Refused([f"environment.py has no {spelled}"])
    return function


def optional(module: Any, name: str, count: int, spelled: str) -> Callable[..., Any] | None:
    """The function ``name`` of ``environment.py``, None where it declares none; refused where
    it is not in the form ``spelled`` says."""
    if not hasattr(module, name):
        return None
    function = getattr(module, name)
    if not callable(function) or not takes(function, count):
        raise Refused([f"environment.py's {name} must be a function, {spelled}"])
    return function
