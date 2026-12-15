"""The kinds of agent `evenwhen init --agent` names: for each common way a chat agent is served, a
package whose `agent.py` reaches the agent as it is, with two rules and two scenarios that work
with any agent.

Each kind is a scaffold with no mocks. Its `agent.py` is written from the template under
`templates/agents/<name>/`, and the files every kind shares from `templates/agents/package/`.
"""
from __future__ import annotations

from dataclasses import dataclass

from evenwhen.package.skeleton import README, Scaffold, templates


@dataclass(frozen=True)
class AgentKind:
    """A kind of agent `init --agent` names: what it is, and the scaffold that reaches it."""

    name: str
    summary: str
    scaffold: Scaffold


def _kind(name: str, summary: str) -> AgentKind:
    """The kind ``name``: its `agent.py`, the files every kind shares, and the engine's ruff
    configuration."""
    shared = ("environment.py", "requirements.py", "scenarios.py")
    package = (*templates(f"agents/{name}/agent.py"),
               *templates(*(f"agents/package/{file}" for file in shared)),
               *templates("package/ruff.toml", f"agents/package/{README}"))
    return AgentKind(name, summary, Scaffold(package=package, mocks=()))


AGENT_KINDS = {one.name: one for one in (
    _kind("http", "an HTTP endpoint of your own that takes a message and returns a reply"),
    _kind("agno", "an Agno agent on an AgentOS server"),
    _kind("langgraph", "a graph on a LangGraph server"),
    _kind("mastra", "a Mastra agent on a Mastra server"),
    _kind("openai-agents", "an OpenAI Agents SDK agent, run in Evenwhen's own process"),
    _kind("vercel-ai", "a route that streams Vercel AI SDK UI messages"),
)}
