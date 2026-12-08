"""An estimate as ``run`` and ``judge`` print it."""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from evenwhen.estimates import render


def print_the_estimate(estimate: Mapping[str, Any], *, verb: str, as_json: bool) -> None:
    """Print what the estimate costs in model calls, or, ``as_json``, the whole estimate as
    JSON."""
    if as_json:
        print(json.dumps(estimate, sort_keys=True))
    else:
        print(render.render_estimate(estimate["estimate"], verb=verb))
