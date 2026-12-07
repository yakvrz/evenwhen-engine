"""An episode's transcript (`package/transcript.py`) written as text."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.package.spoken import clock


def render_transcript(shown: Sequence[Mapping[str, Any]]) -> str:
    """An episode's transcript as text: a line for each message, response
    and call, headed by its name, and by when it was spoken where it was."""
    lines = []
    for one in shown:
        if "tool" in one:
            came = (f"error: {one['error']}" if one.get("error")
                    else f"returned {json.dumps(one['result'], ensure_ascii=False)}")
            lines.append(f"[{one['name']}] {one['tool']}"
                         f"({json.dumps(one['arguments'], ensure_ascii=False)}) {came}")
        elif "started" in one:
            lines.append(f"[{one['name']}, {clock(one['started'])}–{clock(one['ended'])}] "
                         f"{one['text']}")
        else:
            lines.append(f"[{one['name']}] {one['text']}")
    return "\n".join(lines)
