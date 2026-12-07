"""The files a comparison of two runs leaves behind (:func:`write_comparison`)."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from evenwhen.core.data import write_json

#: The files :func:`write_comparison` leaves behind.
COMPARISON_FILE = "comparison.json"


COMPARISON_RENDERED = "comparison.md"


def write_comparison(comparison: Mapping[str, Any], rendered: str,
                     out_dir: str | Path) -> dict[str, str]:
    """A comparison in ``out_dir``: all of it as JSON, and ``rendered`` to read."""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    write_json(out_path / COMPARISON_FILE, comparison)
    (out_path / COMPARISON_RENDERED).write_text(rendered, encoding="utf-8")
    return {"comparison": COMPARISON_FILE, "rendered": COMPARISON_RENDERED}
