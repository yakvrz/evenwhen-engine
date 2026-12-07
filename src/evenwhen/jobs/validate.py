"""A package checked before anything is spent: that it loads, what it holds and warns of, and,
where asked, that every scenario sets an account up and that the agent and its systems are
reached; no model is called."""
from __future__ import annotations

import importlib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from evenwhen.authoring.reply import Variables, variables_from
from evenwhen.core.refusal import Refusal
from evenwhen.package.loader import DEFAULT_LOADING, PackageLoading
from evenwhen.package.wiring import validation

#: The module of the rows that reach the agent and its systems
#: (:func:`~evenwhen.episodes.connection.setups_row`,
#: :func:`~evenwhen.episodes.connection.connect_row`), loaded only for them: it plays the
#: first turn of a conversation as a run does.
CONNECTION = "evenwhen.episodes.connection"
#: The channels a package reaches its agent on: chat, by ``reply``, and a call, by its voice
#: endpoint, ``speaks``.
CHAT, CALL = "chat", "call"


@dataclass(frozen=True)
class ValidateRequest:
    """A package to check, by its directory: with ``setups``, whether every scenario sets an
    account up; with ``connect``, whether the agent and its systems are reached on ``channel``,
    :data:`CHAT` or :data:`CALL`, or, where it is None, on every channel the package reaches its
    agent on, a row each; ``origin``
    reaching its registration's agent and hooks there, None for the addresses it gives;
    ``loading``, how the package is loaded (:class:`~evenwhen.package.loader.PackageLoading`);
    ``variables``,
    the value of each variable the package names, None where there is none; and with
    ``write_stub``, the stub for the author's editor written into the package's directory,
    the one thing a check writes there."""

    package: str
    variables: Variables
    setups: bool = False
    connect: bool = False
    channel: str | None = None
    origin: str | None = None
    loading: PackageLoading = DEFAULT_LOADING
    write_stub: bool = False


def validate(request: ValidateRequest) -> Mapping[str, Any]:
    """The verdict on a package, in rows: it loads, with its fingerprint, what the load warns
    of, what a run uses of its files, and the stub written for the author's editor where asked;
    the setups, with no agent and no model; the connection, with no model, last. A refused load
    fails the verdict, as does a setup or a connection that fails; a warning flags its row and
    fails nothing."""
    with variables_from(request.variables):
        return _validated(request)


def _validated(request: ValidateRequest) -> Mapping[str, Any]:
    report, package = validation(request.package, request.origin, request.loading,
                                 request.write_stub)
    if not (request.setups or request.connect):
        return report
    try:
        connection = importlib.import_module(CONNECTION)
    except ModuleNotFoundError as missing:
        if not (missing.name or "").startswith("evenwhen."):
            raise
        reach = ("reach your systems and your agent as a run does, and this install of Evenwhen "
                 "doesn't include running a package")
        raise Refusal(f"checking the set-ups and the connection {reach}",
                      cli_statement=f"--setups and --connect {reach}") from missing
    rows = [connection.setups_row(package)] if request.setups else []
    if request.connect:
        rows += [connection.connect_row(package, spoken=spoken, channel=channel)
                 for channel, spoken in _channels(package, request.channel)]
    for row in rows:
        report["rows"].append(row)
        if row["status"] == "failed":
            report["status"] = "failed"
    return report


def _channels(package: Any, named: str | None) -> list[tuple[str | None, bool]]:
    """Each channel the connection is checked on, by its name where the package reaches its
    agent on both and None where on one, with whether it is a call: the one ``named``, or every
    channel the package reaches its agent on where it names none. Refused where it names one the
    package doesn't reach its agent on. A package that didn't load is checked once, its row
    skipped."""
    if package is None:
        return [(None, named == CALL)]
    held = [*([CHAT] if package.reply is not None else []),
            *([CALL] if package.speaks is not None else [])]
    if named is not None and named not in held:
        declares = ("speaks, its voice endpoint" if named == CALL else "reply")
        raise Refusal(f"the connection is checked on {'a call' if named == CALL else 'chat'}, "
                      f"and the package reaches its agent only "
                      f"{'on a call' if held == [CALL] else 'on chat'}: agent.py declares no "
                      f"{declares}", cli_statement=f"--connect {named} checks the agent on "
                      f"{'a call' if named == CALL else 'chat'}, and agent.py declares no "
                      f"{declares}")
    chosen = [named] if named is not None else held
    return [(one if len(held) > 1 else None, one == CALL) for one in chosen]
