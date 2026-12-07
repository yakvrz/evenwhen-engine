"""Shared rendering for the text a run writes: one markdown-table builder,
so no renderer hand-rolls the same "| ".join(...) shape of its own, one
way to list names in a sentence, one way to say a length of time, and one way to say an
amount of dollars as it was given.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from decimal import ROUND_DOWN, Decimal
from typing import Any


def markdown_table(
    headers: Sequence[str], aligns: Sequence[str], rows: Iterable[Sequence[Any]]
) -> list[str]:
    """Header + separator + row lines for a GitHub-flavored markdown table.

    `aligns` is one character per column: "r" right-aligns a column (numeric
    columns), anything else left-aligns it. Cells are joined with `str()` —
    format values before passing them in.
    """
    lines = [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join("---:" if a == "r" else "---" for a in aligns) + "|",
    ]
    for row in rows:
        lines.append("| " + " | ".join(str(cell) for cell in row) + " |")
    return lines


def plain_table(headers: Sequence[str], rows: Iterable[Sequence[Any]]) -> list[str]:
    """A markdown table with every column left-aligned."""
    return markdown_table(headers, "l" * len(headers), rows)


def listed(names: Sequence[str]) -> str:
    """Names in a sentence: ``a``, ``a and b``, ``a, b and c``."""
    if len(names) < 2:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def counted(count: int, noun: str, plural: str | None = None) -> str:
    """A count as a sentence says it: ``1 conversation``, ``2 conversations``. ``plural`` is for a
    noun that doesn't take an s: ``2 breaches``."""
    return f"{count:,} {noun if count == 1 else (plural or noun + 's')}"


def seconds_said(seconds: float) -> str:
    """A length of time as a sentence says it: ``0.7 seconds``, ``1 second``."""
    return f"{seconds:g} second" + ("" if seconds == 1 else "s")


def price_said(usd: float) -> str:
    """A price as a sentence says it: to the cent, or in full where it has a part of a cent:
    ``$0.14``, ``$0.005``."""
    return f"${usd:.2f}" if round(usd, 2) == usd else f"${usd:g}"


def balance_said(usd: float) -> str:
    """A balance as a sentence says it: to the cent, rounded down, so it never says more than
    is there: ``$24.50`` for 24.502361."""
    return f"${Decimal(repr(float(usd))).quantize(Decimal('0.01'), rounding=ROUND_DOWN)}"


def dollars(usd: float) -> str:
    """An amount of dollars as it was given, every digit it has and no trailing zero:
    ``$0.080002``, ``$12.5``, ``$10``."""
    return f"${Decimal(repr(float(usd))).normalize():f}"
