"""A paid run's lineage: the grant it cites, beside what else writes it, and
the calls its logs gain after it is recorded."""
from __future__ import annotations

import pytest

from conftest import write_file as _write
from evenwhen.core.contracts import READING_SCHEMA
from evenwhen.core.data import sha256_file
from evenwhen.evaluation.selections import append
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs.lineage import record_artifacts, record_run
from evenwhen.runs.lineage_schema import load_lineage
from evenwhen.runs.verification import verify_run


def test_two_writers_on_one_run_both_survive(tmp_path):
    """The lost update. Writing the lineage is load-it, add-my-fields,
    write-it-back: two writers both read the same document, both add their own,
    and whichever writes second erases the other. Held under a lock inside
    `record_artifacts` and `record_grant`, so this is a property of the writers
    and not of every caller remembering."""
    import threading

    from evenwhen.core.grants import GRANT_SCHEMA
    from evenwhen.runs.lineage import record_grant

    run = tmp_path / "run"
    record_run(out_dir=run)
    report = _write(run / run_artifacts.REPORT, "{}")
    cite = {"schema": GRANT_SCHEMA, "path": "g.json", "approved_usd": 1.0,
            "scope": "one run", "approved_on": "2026-08-06"}
    ready = threading.Barrier(2)

    def write_the_artifacts() -> None:
        ready.wait()
        record_artifacts(run, {"report": report})

    def write_the_grant() -> None:
        ready.wait()
        record_grant(run, cite=cite)

    threads = [threading.Thread(target=write_the_artifacts),
               threading.Thread(target=write_the_grant)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    lineage = load_lineage(run)
    assert lineage["artifacts"]["report"]["sha256"] == sha256_file(report)
    assert lineage["grant"]["cited"] == cite


def test_a_replacement_grant_preserves_the_prior_grant(tmp_path):
    from evenwhen.core.grants import GRANT_SCHEMA
    from evenwhen.runs.lineage import record_grant

    run = tmp_path / "run"
    first = {"schema": GRANT_SCHEMA, "path": "first.json", "approved_usd": 0.09,
             "scope": "a run", "approved_on": "2026-08-20"}
    second = {"schema": GRANT_SCHEMA, "path": "second.json", "approved_usd": 0.11,
              "scope": "a run, judged again", "approved_on": "2026-08-20"}
    first_reconciliation = {"approved_usd": 0.09, "measured_usd": 0.0569}

    record_grant(run, cite=first, reconciliation=first_reconciliation)
    record_grant(run, cite=second)

    grant = load_lineage(run)["grant"]
    assert grant["cited"] == second
    assert grant["prior_approvals"] == [
        {"cited": first, "reconciliation": first_reconciliation}
    ]


def _label(reason: str) -> dict:
    """One label of can't tell, giving ``reason``."""
    return {"schema": READING_SCHEMA, "conversation": "c", "requirement": "r",
            "value": "can't tell", "reason": reason, "reader_kind": "person", "reader": "Ana"}


@pytest.mark.parametrize("text", ["line one\u2028line two", "a\u2029b", "x\u0085y"])
def test_a_row_appended_to_a_log_holds_any_line_separator_in_its_text(tmp_path, text):
    run = tmp_path / "run"
    log = run / run_artifacts.READINGS
    log.parent.mkdir(parents=True)
    append(log, [_label("first")])
    record_run(out_dir=run)
    record_artifacts(run, {"labels": log})
    append(log, [_label(text)])
    assert text.encode("utf-8") in log.read_bytes()
    verdict = verify_run(run)
    assert verdict["lineage"] == "verified" and verdict["counts"]["appended"] == 1
