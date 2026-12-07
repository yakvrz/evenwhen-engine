"""The checks of what ``agent.py`` declares: how the agent is reached, the
words the texts use for each side, whether the agent speaks first, and
``TOOLS``."""
from __future__ import annotations

import inspect
from collections.abc import Callable, Mapping
from typing import Any

from evenwhen.authoring.voice import VoiceEndpoint
from evenwhen.package import registration as registered
from evenwhen.package.loaded import Refused
from evenwhen.package.modules import takes
from evenwhen.package.schema_checks import schema

#: What a tool in ``TOOLS`` declares, and what it must.
_TOOL_FIELDS = frozenset({"description", "arguments", "result", "succeeded_when", "read_only"})
_TOOL_NEEDS = ("description", "arguments", "result")


def agent(module: Any, registers: bool) -> tuple[Callable[..., Any] | None, str, str, bool,
                                                 VoiceEndpoint | None]:
    """``reply``, ``AGENT_NAME``, ``SIMULATED_USER_NAME``, ``AGENT_OPENS``,
    False where agent.py does not bind it, and ``speaks``: ``reply`` or
    ``speaks`` None where agent.py does not bind it, and refused where it
    binds neither, or, in a package that ``registers``, either."""
    reply = getattr(module, "reply", None)
    speaks = getattr(module, "speaks", None)
    if speaks is not None and not isinstance(speaks, VoiceEndpoint):
        raise Refused([f"agent.py sets speaks to {speaks!r}: it must be the agent's voice "
                       "endpoint: speaks = voice_endpoint(...)"])
    if registers and speaks is not None:
        raise Refused([f"agent.py declares speaks = voice_endpoint(...), and {registered.FILE} "
                       "reaches the agent. A package reaches its agent one way, so remove one"])
    if registers and reply is not None:
        raise Refused([f"agent.py defines reply, and {registered.FILE} reaches the agent. A "
                       "package reaches its agent one way, so remove one"])
    if reply is None and speaks is None and not registers:
        raise Refused(["agent.py defines neither reply(messages, session_id, account, "
                       "traceparent), the function that sends the conversation so far to the "
                       "agent and returns its response, nor speaks = voice_endpoint(...), the "
                       "agent's voice endpoint. A package reaches its agent with one or both of "
                       f"those, or with a {registered.FILE} beside its files"])
    if reply is not None and (not callable(reply) or not takes(reply, 4)):
        raise Refused(["agent.py has no reply(messages, session_id, account, traceparent), the "
                       "function that sends the conversation so far to the agent and returns its "
                       "response"])
    names = []
    for variable in ("AGENT_NAME", "SIMULATED_USER_NAME"):
        name = getattr(module, variable, None)
        if not isinstance(name, str) or not name.strip():
            raise Refused([f"agent.py sets {variable} to {name!r}: it must be the words the texts "
                           "use for that side, such as \"the agent\""])
        names.append(name)
    opens = getattr(module, "AGENT_OPENS", False)
    if not isinstance(opens, bool):
        raise Refused([f"agent.py sets AGENT_OPENS to {opens!r}: it must be True if the agent "
                       "speaks first, and False or left out if the simulated user does"])
    return reply, names[0], names[1], opens, speaks


def tools(module: Any) -> dict[str, Mapping[str, Any]]:
    """``TOOLS``: each tool's ``description``, and its ``arguments`` and
    ``result`` in JSON Schema, with ``succeeded_when`` and ``read_only``
    where given."""
    declared = getattr(module, "TOOLS", None)
    if not isinstance(declared, Mapping):
        raise Refused(["agent.py has no TOOLS: a dict from each tool's name to its description, "
                       "arguments and result"])
    reasons = []
    for name, tool in declared.items():
        where = f"the tool {name!r} in TOOLS"
        if not isinstance(name, str) or not isinstance(tool, Mapping):
            reasons.append(f"{where} isn't a dict under the tool's name")
            continue
        unknown = sorted(set(tool) - _TOOL_FIELDS)
        if unknown:
            reasons.append(f"{where} declares {unknown}, which a tool doesn't have. A tool has "
                           f"{sorted(_TOOL_FIELDS)}")
        reasons += [f"{where} has no {part}" for part in _TOOL_NEEDS if part not in tool]
        if "description" in tool and (not isinstance(tool["description"], str)
                                      or not tool["description"].strip()):
            reasons.append(f"{where} has a description that is not text")
        for part in ("arguments", "result"):
            if part in tool:
                reasons += schema(tool[part], f"{where}'s {part}")
        judged = tool.get("succeeded_when")
        if judged is not None and (not inspect.isfunction(judged) or judged.__name__ == "<lambda>"
                                   or not takes(judged, 1)):
            reasons.append(f"{where} has a succeeded_when that is not a named function of the "
                           "result")
        if "read_only" in tool and not isinstance(tool["read_only"], bool):
            reasons.append(f"{where} has a read_only that is not True or False")
    if reasons:
        raise Refused(reasons)
    return dict(declared)
