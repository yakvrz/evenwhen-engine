"""A budget a run cites, written: the amount its payer approved, its scope and the date."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evenwhen.core import grants
from evenwhen.core.data import write_json_object
from evenwhen.core.refusal import RefusedValue


@dataclass(frozen=True)
class BudgetRequest:
    """A budget to write at ``out``: ``approved_usd`` approved on ``granted``, a date as
    YYYY-MM-DD, for what ``scope`` says, with ``note`` beside it where one is given."""

    out: str
    approved_usd: float
    scope: str
    granted: str
    note: str | None = None


def write_budget(request: BudgetRequest) -> dict[str, Any]:
    """Write the budget, minted through the same reader that loads one, so a budget written here
    can't be one `run --budget` refuses. Nothing registers it; the ledger beside it holds what
    every run citing it has drawn. A path already there is refused, and so is a budget the reader
    refuses. What was written."""
    out = Path(request.out)
    if out.exists():
        raise RefusedValue(
            f"{out} already exists. A budget is an approval that was given; "
            "write the new one to its own path rather than replacing it. A new budget "
            f"starts its own ledger; {out} keeps what the runs citing it drew.")
    try:
        body = grants.mint_grant(approved_usd=request.approved_usd, scope=request.scope,
                                 granted=request.granted, note=request.note)
    except grants.GrantError as exc:
        raise RefusedValue(exc.statement, exc.advice, cli_statement=exc.cli_statement) from None
    write_json_object(out, body)
    return body
