"""The types the package's schemas give, written as a stub an author's editor
reads, for completion on the records' fields and the calls' arguments and
results.

:func:`stub` writes ``evenwhen.authoring`` as a stub whose ``records``
gives the records as ``RECORDS`` types them, and whose calls are one class
for each tool, its ``name`` the tool's name, its ``arguments`` and ``result``
typed by the tool's schemas, so an editor narrows a call by its name.
:func:`write_stub` writes it into the package's own directory, at
``typings/evenwhen/authoring/__init__.pyi``: ``typings`` is where Pyright
and Pylance look for stubs, under the project's root, and a stub there
stands in for the installed module for that project alone. So the editor
reads it with the package's directory open as its project, and not with a
directory above it open.

The stub of a package with a voice endpoint also gives ``voice_endpoint``,
and the timing a message and a response carry on a spoken conversation.

The stub is for the editor. The load checks no types: Python means what it
means, and a check runs on the conversation's real values.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

#: Where the stub is written, under the package's directory.
STUB = Path("typings") / "evenwhen" / "authoring" / "__init__.pyi"

#: The Python type each string format is read as.
_FORMATS = {"date": "datetime.date", "time": "datetime.time",
            "date-time": "datetime.datetime", "duration": "datetime.timedelta"}

#: The JSON Schema types that map to a Python type of their own.
_KINDS = {"string": "str", "integer": "int", "number": "float", "boolean": "bool",
          "null": "None"}

_WORDS = '''
class Reply:
    def __init__(self, *, text: str, calls: Sequence[Mapping[str, Any]] = ...,
                 done: bool = ..., instructions: str = ...) -> None: ...


def chat_endpoint(*, url_env_var: str, session_id_header: str, message_field: str,
                  text_field: str, sends_history: bool,
                  account_headers: Mapping[str, str] | None = ...,
                  secret_headers: Mapping[str, str] | None = ...,
                  done_field: str | None = ...,
                  instructions_field: str | None = ...) -> Callable[..., Reply]: ...


class Message:
    text: str


class Instructions:
    text: str


class Response:
    text: str
    calls: list[Call]
    instructions: Instructions


Event = Message | Response | Call


class Conversation:
    responses: list[Response]
    messages: list[Message]
    calls: list[Call]
    def __iter__(self) -> Iterator[Message | Response]: ...
    def __call__(self, *, before: Event = ..., after: Event = ...) -> Conversation: ...
    def ended_by(self) -> str | None: ...
    def agent_voice(self) -> Sequence[Any]: ...
    def agent_language(self) -> Sequence[Any]: ...
    def agent_numbers(self) -> Sequence[Any]: ...
    def agent_filled(self) -> Sequence[tuple[float, float]]: ...
    def person_sound(self) -> Sequence[tuple[float, float]]: ...


class Change:
    path: list[Any]
    before: list[Any]
    after: list[Any]


class Requirement:
    name: str
    statement: str
    readings: tuple[str, ...]
    section: str


class Scenario:
    name: str
    situation: str
    covers: tuple[str, ...]


class Reference(str):
    name: str


class Adoption:
    name: str
    version: int
    rules: tuple[str, ...] | None
    removed: tuple[str, ...]
    parameters: Mapping[str, Any]


class Metric:
    name: str
    unit: str


conversation: Conversation


def records(*, before: Event = ..., after: Event = ...,
            at: Literal["start", "end"] = ...) -> Records: ...
@overload
def changes(a: Event, /) -> list[Change]: ...
@overload
def changes(a: Records, b: Records, /) -> list[Change]: ...
def check(truth: bool) -> None: ...
def judge(*events: Event, found: str = ...) -> None: ...
def cant_tell(found: str) -> None: ...
def requirement(*, statement: str,
                given: Any = ...) -> Callable[[Callable[[], object]], Requirement]: ...
def metric(*, unit: str) -> Callable[[Callable[[], int | float | None]], Metric]: ...
def reference(name: str, path: str) -> Reference: ...
def standard(name: str, version: int, *, rules: Sequence[str] | None = ...,
             removed: Sequence[str] = ...,
             parameters: Mapping[str, Any] = ...) -> Adoption: ...
def noted(subject: str, path: tuple[Any, ...], value: Any = ...) -> None: ...
def unrecorded() -> contextlib.AbstractContextManager[None]: ...
def scenario(*, covers: Sequence[str], parameters: Mapping[str, Any] = ...
             ) -> Callable[[Callable[[Any], object]], Scenario]: ...
def brief(text: str, given: Any, *,
          manners: Sequence[str] | None = ...,
          interrupts: float | None = ...,
          pauses: float | None = ...) -> None: ...
'''


#: What the stub of a package with a voice endpoint gives beside the rest.
_SPOKEN = '''
class VoiceEndpoint: ...


def voice_endpoint(*, url_env_var: str, session_id_header: str,
                   account_headers: Mapping[str, str] | None = ...,
                   account_parameters: Mapping[str, str] | None = ...,
                   secret_headers: Mapping[str, str] | None = ...,
                   turn_silence: float = ...,
                   done_after_silence: float = ...) -> VoiceEndpoint: ...


class _Timed:
    started: float | None
    ended: float | None
    silence_before: float | None
    overlaps: list[tuple[float, float]] | None
'''


def write_stub(directory: Path, tools: Mapping[str, Mapping[str, Any]],
               records: Mapping[str, Any], *, spoken: bool = False) -> Path:
    """Write the stub of the package in ``directory`` whose ``TOOLS`` and
    ``RECORDS`` are ``tools`` and ``records``, and which declares a voice
    endpoint where it is ``spoken``, and return where it is."""
    path = Path(directory) / STUB
    path.parent.mkdir(parents=True, exist_ok=True)
    (path.parent.parent / "__init__.pyi").write_text("", encoding="utf-8")
    path.write_text(stub(tools, records, spoken=spoken), encoding="utf-8")
    return path


def stub(tools: Mapping[str, Mapping[str, Any]], records: Mapping[str, Any], *,
         spoken: bool = False) -> str:
    """``evenwhen.authoring``'s words, typed by ``RECORDS`` and ``TOOLS``,
    as a stub; with ``voice_endpoint``, the timing of a spoken conversation's
    messages and responses, when each call was made, and when it ended,
    where the package is ``spoken``."""
    made = "\n    at: float | None" if spoken else ""
    typing = _Types()
    spelled = typing.of(records, "Records")
    if spelled != "Records":
        typing.classes.append(f"Records = {spelled}")
    calls = []
    for name, declared in tools.items():
        spelled = typing.named(name, "Call")
        arguments = typing.of(declared.get("arguments"), spelled + "Arguments")
        result = typing.of(declared.get("result"), spelled + "Result")
        typing.classes.append(
            f"class {spelled}:\n    name: Literal[{name!r}]\n    arguments: {arguments}\n"
            f"    result: {result}\n    error: str\n    succeeded: bool{made}")
        calls.append(spelled)
    typing.classes.append("class UndeclaredCall:\n    name: str\n    arguments: Any\n"
                          f"    result: None\n    error: str\n    succeeded: bool{made}")
    calls.append("UndeclaredCall")
    head = ("import contextlib\nimport datetime\n"
            "from typing import (Any, Callable, Iterator, Literal, Mapping, "
            "Sequence, TypedDict,\n                    overload)\n")
    words = (_WORDS if not spoken else _SPOKEN + _WORDS.replace(
        "class Message:", "class Message(_Timed):").replace(
        "class Response:", "class Response(_Timed):").replace(
        "class Conversation:\n", "class Conversation:\n    ended: float | None\n"))
    return "\n\n".join([head, *typing.classes, f"Call = {' | '.join(calls)}", words])


class _Types:
    """The Python types of JSON Schemas, and the classes they need."""

    def __init__(self) -> None:
        self.classes: list[str] = []
        self.taken: set[str] = set()

    def named(self, *parts: str) -> str:
        """A class name made of ``parts``, used once."""
        spelled = "".join(word[:1].upper() + word[1:] for part in parts
                          for word in re.split(r"[^0-9A-Za-z]+", part) if word) or "Value"
        if spelled[0].isdigit():
            spelled = f"T{spelled}"
        made, at = spelled, 1
        while made in self.taken:
            at += 1
            made = f"{spelled}{at}"
        self.taken.add(made)
        return made

    def of(self, schema: Any, name: str) -> str:
        """The Python type of ``schema``, a class named after ``name`` where it
        needs one."""
        if not isinstance(schema, Mapping):
            return "Any"
        if "const" in schema:
            return _literal([schema["const"]])
        if isinstance(schema.get("enum"), list) and schema["enum"]:
            return _literal(schema["enum"])
        branches = schema.get("anyOf") or schema.get("oneOf")
        if isinstance(branches, list) and branches:
            return _union([self.of(one, f"{name}{at}") for at, one in enumerate(branches, 1)])
        declared = schema.get("type")
        kinds = [declared] if isinstance(declared, str) else (
            [one for one in declared if isinstance(one, str)] if isinstance(declared, list)
            else [])
        if not kinds:
            kinds = ["object"] if "properties" in schema else ["array"] if "items" in schema \
                else []
        if not kinds:
            return "Any"
        return _union([self._kind(kind, schema, name) for kind in kinds])

    def _kind(self, kind: str, schema: Mapping[str, Any], name: str) -> str:
        if kind == "object":
            fields = schema.get("properties")
            if not isinstance(fields, Mapping) or not fields:
                return "dict[str, Any]"
            spelled = self.named(name)
            typed = ", ".join(f"{field!r}: {self.of(inner, f'{spelled} {field}')}"
                              for field, inner in fields.items())
            self.classes.append(f"{spelled} = TypedDict({spelled!r}, {{{typed}}})")
            return spelled
        if kind == "array":
            return f"list[{self.of(schema.get('items'), f'{name} item')}]"
        if kind == "string" and schema.get("format") in _FORMATS:
            return _FORMATS[schema["format"]]
        return _KINDS.get(kind, "Any")


def _literal(values: list[Any]) -> str:
    """A literal type of JSON values, or ``Any`` where one cannot be."""
    held = [one for one in values if one is not None]
    if not all(isinstance(one, (str, int, bool)) for one in held):
        return "Any"
    spelled = [f"Literal[{', '.join(repr(one) for one in held)}]"] if held else []
    return _union(spelled + (["None"] if None in values else []))


def _union(types: list[str]) -> str:
    return " | ".join(dict.fromkeys(types)) or "Any"
