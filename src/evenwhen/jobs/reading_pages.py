"""The pages an annotator reads a sample's pairs on, written into the folder ``label --out``
names: the page a person reads and labels each pair on, the batches a coding agent reads, and
the recordings of spoken conversations, each with what the judge reads of its pair."""
from __future__ import annotations

import shlex
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from evenwhen.evaluation import forms, reader_batches, readings, record_readings
from evenwhen.package.loaded import Package


def written(table: Path, selection: Mapping[str, Any], package: Package,
            held: Mapping[str, Any], out: Path) -> dict[str, Any]:
    """Write the pages of ``selection``'s pairs into ``out``, each conversation as ``held``
    holds it, by its digest, the readings going to the label table ``table``. What was chosen
    and written, as the command prints it."""
    items = reader_batches.reader_items(selection, package, held)
    batches = reader_batches.write_batches(out, reader_batches.batches(selection, items))
    recordings = reader_batches.write_recordings(out, package, items, held)
    page = out / reader_batches.PAGE_FILE
    place = f"--labels {shlex.quote(str(table))}"
    page.write_text(forms.reading_page(
        selection["id"], items,
        record_with=(f"evenwhen label --record ~/Downloads/{record_readings.GIVEN_FILE} {place} "
                     f"--by <your name> --annotator {readings.PERSON}")), encoding="utf-8")
    return {"sample": selection["id"], "chosen": selection["chosen"],
            "pairs": len(items), "page": str(page),
            "batches": [str(one) for one in batches],
            "recordings": [str(one) for one in recordings], "table": str(table)}
