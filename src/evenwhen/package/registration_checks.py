"""The checks of a package's ``registration.json``, and of what the package
declares beside it or gives that only a registration is sent."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from evenwhen.authoring.scenario import Scenario
from evenwhen.package import registration as registered
from evenwhen.package.connections import ConnectionPolicy
from evenwhen.package.layout import in_the_package
from evenwhen.package.loaded import Refused


def registration(directory: Path, origin: str | None,
                 connections: ConnectionPolicy) -> registered.Registration | None:
    """The package's ``registration.json``, at ``origin`` where one is given, reached under
    ``connections``, None where it has none, refused where it is not as
    `package/registration.py` says."""
    try:
        return registered.read(directory, origin, connections)
    except registered.RegistrationRefused as refused:
        raise Refused(list(refused.reasons)) from refused


def beside_the_registration(module: Any) -> list[str]:
    """Each function of ``environment.py`` that reaches what the registration
    reaches: a package reaches its systems one way."""
    return [f"environment.py defines {name}, and {registered.FILE} reaches the package's systems "
            "through the test hooks. A package reaches them one way, so remove one"
            for name in ("create_account", "snapshot", "delete_account")
            if hasattr(module, name)]


def parameters_unsent(scenarios: Sequence[Scenario], directory: Path) -> list[str]:
    """Each scenario that gives ``parameters`` in a package with no
    registration, naming where it is declared: nothing would be sent them."""
    return [f"{in_the_package(Path(one.function.__code__.co_filename), directory)}:"
            f"{one.function.__code__.co_firstlineno}: "
            f"the scenario {one.name} has parameters, which go to the set-up hook, but the package "
            f"has no {registered.FILE}"
            for one in scenarios if one.parameters]
