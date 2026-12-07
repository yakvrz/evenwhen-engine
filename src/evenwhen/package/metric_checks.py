"""The checks of a package's quality metrics, as ``metrics.py`` declares them."""
from __future__ import annotations

import ast
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from evenwhen.authoring.words import Metric
from evenwhen.package import layout
from evenwhen.package.layout import METRICS_FILE, in_the_package
from evenwhen.package.speech_figures import FIGURES

#: The names a metric can't take, each the first step of a built-in metric's path.
_BUILT_IN_METRICS = frozenset(name.split(".")[0] for name, _unit in FIGURES)


def metrics(module: Any, others: Sequence[Any], files: Sequence[Path],
            directory: Path) -> tuple[tuple[Metric, ...], list[str]]:
    """The metrics ``metrics.py``, ``module``, holds, in its order, none where the package has no
    such file; and why the load refuses them, each by name: a metric another of its files,
    ``others``, holds, or one named as a built-in metric, and a file of ``files`` that imports
    ``metrics.py``, whose code would then reach a rule with no fingerprint to show it."""
    held = layout.held(module, Metric) if module is not None else []
    reasons = [f"{Path(one.__file__).name} holds the metric {found.name}. Declare it in "
               f"{METRICS_FILE}, which the package's fingerprint doesn't cover"
               for one in others for found in layout.held(one, Metric)]
    reasons += [f"{METRICS_FILE}: the metric {one.name} has the name of a built-in metric of a "
                "call, so a report couldn't tell them apart. Give it another name"
                for one in held if one.name in _BUILT_IN_METRICS]
    if module is not None:
        reasons += [f"{in_the_package(path, directory)} imports {METRICS_FILE}. Nothing a rule "
                    "or a scenario reads can depend on it, since the package's fingerprint "
                    "doesn't cover it"
                    for path in files if path != directory / METRICS_FILE
                    and _imports(path, Path(METRICS_FILE).stem)]
    return tuple(held), reasons


def _imports(path: Path, name: str) -> bool:
    """Whether the Python file at ``path`` imports the top-level module ``name``."""
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        roots = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                 else [node.module or ""] if isinstance(node, ast.ImportFrom) and not node.level
                 else [])
        if any(root.split(".")[0] == name for root in roots):
            return True
    return False
