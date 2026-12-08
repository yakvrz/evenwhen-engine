"""An estimate as ``run`` and ``judge`` print it."""
from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from typing import Any

from evenwhen.estimates import render


def print_the_estimate(estimate: Mapping[str, Any]) -> None:
    """Print what the estimate costs in model calls on stderr, and the estimate as JSON on
    stdout."""
    shown = estimate["estimate"]
    print(render.render_estimate(shown), file=sys.stderr)
    print(json.dumps(render.estimate_as_printed({"estimate": shown}), sort_keys=True))
