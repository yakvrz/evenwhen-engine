"""An estimate as ``run`` and ``judge`` print it."""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from evenwhen.estimates import render


def _as_printed(value: Any) -> Any:
    """An estimate in the words the report uses: the simulated user for the counterpart."""
    if isinstance(value, Mapping):
        return {("simulated_user" if key == "counterpart" else key):
                ("simulated_user" if key == "stage" and one == "counterpart"
                 else _as_printed(one))
                for key, one in value.items()}
    return value


def print_the_estimate(estimate: Mapping[str, Any], *, verb: str, as_json: bool) -> None:
    """Print what the estimate costs in model calls, or, ``as_json``, the whole estimate as
    JSON."""
    if as_json:
        print(json.dumps(_as_printed(estimate), sort_keys=True))
    else:
        print(render.render_estimate(estimate["estimate"], verb=verb))
