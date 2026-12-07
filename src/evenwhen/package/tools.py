"""``evenwhen tools --import``: ``TOOLS`` in ``agent.py`` written from a
file of a framework's function-calling schemas, or from the answer an MCP
server gives to ``tools/list``.

Each tool the file declares is written with its description and its
``arguments``, and its ``result`` where the file gives what the tool
returns. A tool ``agent.py`` already declares keeps its ``result`` where the
file gives none, and its ``succeeded_when`` and ``read_only``, as they are
written; a tool the file does not declare is left as it is.
"""
from __future__ import annotations

import ast
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from evenwhen.core.json_contracts import strict_json_loads
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.schema_validation import validate_schema_keywords

#: Where ``TOOLS`` is declared.
AGENT_FILE = "agent.py"
TOOLS_NAME = "TOOLS"

#: The file ``--import`` reads, and how to write it from tools declared in Python.
_FILE_EXPECTED = (
    "The file must be JSON: a list of function schemas, each {\"name\", \"description\", "
    "\"parameters\"} or {\"type\": \"function\", \"function\": {...}}, with a \"result\" "
    "schema where you have one, or an MCP server's tools/list response, {\"tools\": [...]}. "
    "If your tools are declared in Python, write them out as JSON first: "
    "python -c \"import json; from <your module> import <your tools>; "
    "print(json.dumps(<your tools>))\" > tools.json")

#: What a tool already declared keeps where the file does not give it.
_KEPT = ("result", "succeeded_when", "read_only")


def imported_tools(schemas: Any) -> dict[str, dict[str, Any]]:
    """Tool declarations from a file of function-calling schemas — a list
    whose entries are ``{"type": "function", "function": {"name",
    "description", "parameters"}}`` or plain ``{"name", "description",
    "parameters"}``, either with a ``result`` schema where it has one — or from an MCP
    server's answer to ``tools/list``,
    ``{"tools": [{"name", "description", "inputSchema", "outputSchema"}]}``.
    Each becomes ``{"description", "arguments"}``, and ``result`` where the
    schema gives what the tool returns."""
    if isinstance(schemas, Mapping) and isinstance(schemas.get("tools"), list):
        entries = [(one.get("name"), one.get("description"), one.get("inputSchema"),
                    one.get("outputSchema")) if isinstance(one, Mapping) else (None,) * 4
                   for one in schemas["tools"]]
    elif isinstance(schemas, list):
        entries = []
        for entry in schemas:
            function = (entry.get("function") if isinstance(entry, Mapping)
                        and entry.get("type") == "function" else entry)
            if not isinstance(function, Mapping):
                entries.append((None,) * 4)
                continue
            entries.append((function.get("name"), function.get("description"),
                            function.get("parameters"), function.get("result")))
    else:
        entries = []
    if not entries:
        raise RefusedValue("a tools file must be a non-empty JSON list of function schemas, or an "
                           "MCP server's tools/list response: {\"tools\": [...]}")
    out: dict[str, dict[str, Any]] = {}
    for number, (name, description, parameters, returns) in enumerate(entries, start=1):
        if not isinstance(name, str) or not name.strip():
            raise RefusedValue(f"tool {number} of the tools file has no name")
        if not isinstance(description, str) or not description.strip():
            raise RefusedValue(f"tool {name!r} has no description, and a declared tool must say "
                               "what it does")
        if not isinstance(parameters, Mapping):
            raise RefusedValue(f"tool {name!r} has no parameters schema")
        validate_schema_keywords(parameters, f"tool {name!r} parameters")
        if name.strip() in out:
            raise RefusedValue(f"the tools file has {name!r} twice")
        one: dict[str, Any] = {"description": description.strip(),
                               "arguments": dict(parameters)}
        if isinstance(returns, Mapping) and returns:
            validate_schema_keywords(returns, f"tool {name!r} output schema")
            one["result"] = dict(returns)
        out[name.strip()] = one
    return out


def import_tools(package: str | Path, schemas_path: str | Path) -> dict[str, Any]:
    """Write the tools a file declares into ``TOOLS`` in ``<package>/agent.py``.
    ``TOOLS`` is written in place of the one ``agent.py`` holds, or after its
    last line where it holds none. A tool ``TOOLS`` declares that the file doesn't is kept as it
    is. Returns what was written; which of the tools imported still declare no ``result``, no
    ``succeeded_when`` and no ``read_only``, which a file of schemas never gives; and which tools
    ``TOOLS`` declared that the file doesn't, ``not_in_file``."""
    path = Path(package) / AGENT_FILE
    if not path.is_file():
        raise RefusedValue(f"there's no {path} to write the tools into. Write agent.py first")
    try:
        schemas = strict_json_loads(Path(schemas_path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise RefusedValue(f"{schemas_path} has no readable JSON: {exc}") from exc
    except ValueError as exc:
        raise RefusedValue(f"{schemas_path} isn't JSON ({exc}). {_FILE_EXPECTED}") from exc
    incoming = imported_tools(schemas)
    source = path.read_text(encoding="utf-8")
    assigned = _tools_assignment(source, path)
    held = _declared(source, assigned, path) if assigned is not None else {}
    tools: dict[str, dict[str, str]] = {name: dict(fields) for name, fields in held.items()}
    for name, one in incoming.items():
        kept = {field: text for field, text in held.get(name, {}).items()
                if field in _KEPT and field not in one}
        tools[name] = {**{field: python_literal(value, 8, len(field) + 4)
                          for field, value in one.items()}, **kept}
    written = f"{TOOLS_NAME} = {{\n" + "".join(
        f"    {json.dumps(name, ensure_ascii=False)}: {{\n"
        + "".join(f"        {json.dumps(field)}: {text},\n" for field, text in fields.items())
        + "    },\n" for name, fields in tools.items()) + "}"
    lines = source.splitlines()
    if assigned is None:
        lines += ["", "", written]
    else:
        lines[assigned.lineno - 1:assigned.end_lineno] = written.splitlines()
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"agent": str(path), "imported": sorted(incoming),
            "not_in_file": sorted(name for name in held if name not in incoming),
            **{f"without_{field}": sorted(name for name, fields in tools.items()
                                          if name in incoming and field not in fields)
               for field in _KEPT}}


def _declared(source: str, assigned: ast.Assign, path: Path) -> dict[str, dict[str, str]]:
    """Each tool ``TOOLS`` declares, and each of its fields, as it is
    written."""
    value = assigned.value
    entries = (list(zip(value.keys, value.values, strict=True)) if isinstance(value, ast.Dict)
               else None)
    if entries is None or not all(
            isinstance(name, ast.Constant) and isinstance(name.value, str)
            and isinstance(tool, ast.Dict) and all(
                isinstance(field, ast.Constant) and isinstance(field.value, str)
                for field in tool.keys) for name, tool in entries):
        raise RefusedValue(f"{path} assigns {TOOLS_NAME} something other than a dict of each "
                           "tool's fields, so the import can't keep what it declares. Write it as "
                           "a dict")
    return {name.value: {field.value: ast.get_source_segment(source, text) or ""
                         for field, text in zip(tool.keys, tool.values, strict=True)}
            for name, tool in entries}


#: The widest line :func:`python_literal` writes a value on whole.
_LITERAL_WIDTH = 96


def python_literal(value: Any, indent: int = 0, lead: int = 0) -> str:
    """``value`` — JSON's kinds — as a Python literal a reader can read: laid
    out as JSON is, four spaces a level, each string whole in double quotes,
    and a dict or list that fits on its line written on it. ``indent`` is the
    level's indentation, and ``lead`` how far into its line the value starts."""
    flat = _flat(value)
    if not isinstance(value, (dict, list)) or not value \
            or indent + lead + len(flat) <= _LITERAL_WIDTH:
        return flat
    inner = " " * (indent + 4)
    if isinstance(value, dict):
        parts = []
        for key, one in value.items():
            named = f"{json.dumps(key, ensure_ascii=False)}: "
            parts.append(inner + named + python_literal(one, indent + 4, len(named)))
        opening, closing = "{", "}"
    else:
        parts = [inner + python_literal(one, indent + 4) for one in value]
        opening, closing = "[", "]"
    return opening + "\n" + ",\n".join(parts) + ",\n" + " " * indent + closing


def _flat(value: Any) -> str:
    """``value`` as a Python literal on one line."""
    if isinstance(value, dict):
        return "{" + ", ".join(f"{json.dumps(key, ensure_ascii=False)}: {_flat(one)}"
                               for key, one in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(_flat(one) for one in value) + "]"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    return repr(value)


def _tools_assignment(source: str, path: Path) -> ast.Assign | None:
    """The top-level ``TOOLS = ...`` of ``agent.py``, or None."""
    for node in ast.parse(source, filename=str(path)).body:
        if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == TOOLS_NAME
                for target in node.targets):
            return node
    return None
