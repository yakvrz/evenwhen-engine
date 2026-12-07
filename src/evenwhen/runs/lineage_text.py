"""How far a run's lineage verifies, in one line."""
from __future__ import annotations

from evenwhen.core.report_format import counted
from evenwhen.runs import verification
from evenwhen.runs.artifacts import LINEAGE


def the_lineage_line(verdict: str | None, counts: dict[str, int] | None) -> str:
    """One line naming which verdict and over how many edges: an unverifiable
    count that is not printed is a count nobody has."""
    if verdict is None or counts is None:
        return f"no {LINEAGE}"
    recorded = counts["artifacts"]
    if verdict == verification.MISMATCH:
        return f"broken: {counts['mismatch']} of {recorded} artifacts don't match"
    if verdict == verification.UNVERIFIABLE:
        if not recorded:
            return "unverifiable: no artifacts recorded"
        return (f"unverifiable: {counts['unverifiable']} of {recorded} artifacts couldn't be "
                f"read ({counts['verified']} verified)")
    grown = counts.get("appended") or 0
    return f"verified: all {recorded} artifacts" + (
        f", plus {counted(grown, 'row')} a later pass added to their logs" if grown else "")
