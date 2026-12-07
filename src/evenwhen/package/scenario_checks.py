"""The checks of what ``scenarios.py`` declares: each scenario's place and the
rules it covers, and ``MANNERS``."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from evenwhen.authoring.scenario import Scenario
from evenwhen.package.layout import in_the_package
from evenwhen.package.loaded import Refused


def manners(module: Any) -> tuple[str, ...]:
    """``MANNERS``: the manners the counterpart writes in, each a text; none
    where scenarios.py does not bind it."""
    if "MANNERS" not in vars(module):
        return ()
    manners = vars(module)["MANNERS"]
    if not isinstance(manners, list) or not manners:
        raise Refused([f"scenarios.py sets MANNERS to {manners!r}: it must be left out, or be a "
                       "list of one or more texts, each a manner the simulated user may write in, "
                       "with one picked for each conversation"])
    unwritten = [one for one in manners if not isinstance(one, str) or not one.strip()]
    if unwritten:
        raise Refused([f"MANNERS in scenarios.py has {one!r}. Each manner must be a text, such as "
                       "\"You answer only what you are asked, one thing at a time.\""
                       for one in unwritten])
    return tuple(one.strip() for one in manners)


def imported_scenarios(scenarios: Sequence[Scenario], module: Any,
                       directory: Path) -> list[str]:
    """Each scenario ``scenarios.py``, ``module``, holds that another file
    declares, naming where. The source checks read ``scenarios.py`` alone
    (`package/scenario_source.py`), so a scenario declared elsewhere would be
    played unchecked."""
    return [f"{in_the_package(Path(one.function.__code__.co_filename), directory)}:"
            f"{one.function.__code__.co_firstlineno}: "
            f"the scenario {one.name} is imported into scenarios.py. Declare it in scenarios.py, "
            "the only file whose source the load checks"
            for one in scenarios if one.function.__module__ != module.__name__]


def unpressing(scenarios: Sequence[Scenario], names: Sequence[str] | None,
               directory: Path) -> list[str]:
    """Each scenario that names no requirement it covers, and each name a
    scenario covers that is not in ``names``, the package's requirements,
    its own and the rules it keeps of the standards it adopts; None where an
    adoption was refused, so only a scenario that names none is refused
    here. Each names the scenario and where it is declared."""
    reasons = []
    for one in scenarios:
        where = (f"{in_the_package(Path(one.function.__code__.co_filename), directory)}:"
                 f"{one.function.__code__.co_firstlineno}: the scenario {one.name}")
        if not one.covers:
            reasons.append(f"{where} doesn't say which rules it covers. Declare it "
                           "@scenario(covers=(\"name\", ...)), naming each rule the scenario is "
                           "written to make apply and tempt the agent to break")
        reasons += [f"{where} covers {name!r}, which isn't one of the package's rules. A scenario "
                    "covers the package's own rules, by the name of the def, or a rule it keeps "
                    "from a standard it adopts, by the rule's name"
                    for name in one.covers if names is not None and name not in names]
    return reasons
