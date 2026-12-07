"""Where the records of a package's versions are kept: the table of readings a judging pass
appends its models' answers to, the operator's approvals, the causes recorded of the judge's
disagreements, and the figures of what its judging was measured at."""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from evenwhen.core.contracts import APPROVALS_FILE, JUDGING_ERROR_FILE, READINGS_FILE, label_file
from evenwhen.evaluation.causes import CAUSES_FILE


@dataclass(frozen=True)
class PackageRecords:
    """The file of each record kept of a package's versions: ``readings``, the table of
    readings; ``approvals``; ``causes``; and ``judging_error``."""

    readings: Path
    approvals: Path
    causes: Path
    judging_error: Path

    @classmethod
    def beside(cls, package_dir: str | Path, readings: str | Path | None = None
               ) -> PackageRecords:
        """Each record in its file beside the package in ``package_dir``, the table of readings
        at ``readings`` where one is given."""
        directory = Path(package_dir)
        kept = cls(label_file(directory, READINGS_FILE), directory / APPROVALS_FILE,
                   directory / CAUSES_FILE, directory / JUDGING_ERROR_FILE)
        return kept if readings is None else replace(kept, readings=Path(readings))
