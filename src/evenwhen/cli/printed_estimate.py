"""An estimate as a command that plays or judges prints it."""
from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from typing import Any

from evenwhen.estimates import render


def print_the_estimate(estimate: Mapping[str, Any],
                       grant: tuple[Mapping[str, Any], str] | None) -> None:
    """Print the estimate: what it costs in model calls on stderr, then, under ``--budget``,
    the line that says where the grant stands for it
    (:func:`~evenwhen.jobs.grant_gate.standing_of`); and the estimate as JSON on stdout, with the
    grant's standing under ``budget`` where one was given."""
    shown = estimate["estimate"]
    print(render.render_estimate(shown), file=sys.stderr)
    if grant is not None:
        print(grant[1], file=sys.stderr)
    budget = ({"budget": {("path" if key == "grant" else key): value
                          for key, value in grant[0].items()}} if grant is not None else {})
    print(json.dumps({**render.estimate_as_printed({"estimate": shown}), **budget},
                     sort_keys=True))
