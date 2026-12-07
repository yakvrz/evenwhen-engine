"""What every package is allowed to do, as a table.

The defect this closes. A package boundary that is only prose rots, and a gate
written after the boundary has already been breached pins the breach. A
package chartered "the spend stages" accumulates modules that spend nothing; one
chartered "read-only projections over runs" accumulates a module that constructs
a provider and calls it. Nothing notices either; both are found by hand, months
late, by someone who happens to look.

So the charter is a table, declared once for every package, over the two
properties that actually decide where a module belongs:

  Spends     does it reach a model? A step that costs money is a stage, not a
             projection, and belongs where an operator expects to pay.
  Reads runs does it need a finished run? A derivation that needs only the
             compiled program is free and belongs below the stages that pay.

Those two answer "which layer is this" for every module in the system, which is
why they are the two. Anything finer is package-specific and lives in that
package's own file; this file is the general law.

Counts, not booleans. Each cell is the exact number of modules with the property.
A boolean would let a package that legitimately has one spending module quietly
grow a second. The count makes every addition a deliberate edit to this table,
which is the whole mechanism: not "is this allowed" but "did someone decide".
"""
from __future__ import annotations

import ast
from pathlib import Path

from tree import SRC

#: Reaching a model: calling one, or building the provider of one. `core`
#: owns the providers themselves, which is why it spends at layer 0 — it is
#: the mechanism, not a caller of one.
_SPEND = ("complete_with_metadata", "provider_for", "OpenAICompatibleProvider",
          "AnthropicProvider")

#: Needing a finished run: its lineage, the crawl that finds runs, the audit
#: over a run's artifacts, and the two reports over a finished run's call
#: logs. Artifact names alone are not a marker — `core/contracts` declares
#: the shared producer/consumer vocabulary (what a report is called), which
#: is not the same as reading one, and `runs/artifacts` is that vocabulary
#: for a run's own files.
_READS_RUN = ("load_lineage", "read_lineage", "run_artifacts.LINEAGE", "discover_runs",
              "verify_run", "discover_call_records", "discover_replaced_records",
              "analyze_cost")

#: package -> (modules that spend, modules that read a run). Every number is
#: measured; changing one means a module changed what it fundamentally does.
CHARTER: dict[str, tuple[int, int]] = {
    # Only `core` may hold a provider, because `core` is where the provider
    # lives (`model_provider`), beside the protocols of the clients the engine
    # calls (`model_clients`).
    "core": (2, 0),
    # A finished run: its lineage, read (`lineage_schema`), recorded (`lineage`) and
    # verified (`verification`), the crawl that finds runs, and the two free
    # reports over its own call logs (`call_health`, `cost_report`) that
    # `health` and `cost` are. `artifacts` only names a run's files, and
    # `evidence` reads the files it is handed.
    "runs": (0, 6),
    # The words a package is written in. It can neither spend nor read a run.
    "authoring": (0, 0),
    # The standards Evenwhen publishes, written in those words. They neither
    # spend nor read a run.
    "standards": (0, 0),
    # A package read: the loader, its dry run on synthetic episodes, and
    # what a requirement runs on.
    "package": (0, 0),
    # Each episode's account, set up by its scenario's body, and the
    # snapshots the runner writes. It reaches no model: the account, the body
    # and the snapshot are the package's own code over the client's systems.
    # It reads no finished run and must not start to — its accounts are live
    # while a run runs, and what it leaves behind is read by the layers above.
    "environment": (0, 0),
    # The spend stage: `sources` builds the providers the counterpart's model
    # speaks through.
    "episodes": (1, 0),
    # A run played and judged. Two spending modules: `outcome`, which asks
    # the judge each requirement's page where its code reaches judge(), and
    # `logged_provider`, the wrapper that writes each of those calls into a
    # call log; a third speaks the judge's interface and reaches no model:
    # `answered`, which answers in the judge's place from an answers file.
    # Eight modules need a run: the executor writes the run's own run summary
    # before it pays for an episode, and judging episodes already on disk (`judging`)
    # reads that run summary again; `run_cost` reads the lineage of the run it gives the cost
    # of; `scored_runs` reads the runs it measures; `results_run`
    # reads the run it writes the results report of; and `versions` reads the lineage of each
    # run a command combines, for the version that played and judged it;
    # `carried` copies a recorded run forward, reading its lineage and rows; and
    # `charged_so_far` reads what a run holds to price it, and whether it was carried.
    "evaluation": (3, 8),
    # What a run or a judging pass will cost: it reaches no model and needs no
    # finished run.
    "estimates": (0, 0),
    # The jobs: the clients that call the providers directly (`direct_clients`);
    # `play`, `judge_again`, `judging_pass`, `resume` and `grant_gate` read the
    # run a job that plays or judges works on, `judged_with` what a run was judged with,
    # `run_price` the run it prices, and
    # `compare` the runs it is given; `listing`, `show` and `verify` read a run's
    # lineage; `run_files` audits a run before a job reads its evidence; `export` writes
    # a judged run as a record checked without Evenwhen, and `export_withheld` rewrites
    # the copy's lineage for a customer; and `approve` reads the runs judged under the
    # version it approves.
    "jobs": (1, 15),
    # The command surface reaches no model. `cost` reads a run's call logs, and `run_dir`
    # resolves the run a command names.
    "cli": (0, 2),
}

#: The packages below every one that pays or plays: none of them reaches a
#: model, and of them, those that are pure functions of the package and the
#: program read no run either.
FREE = ("runs", "authoring", "package", "environment")
PURE = ("package", "environment")

#: The floor the table's totals hold, ``(spending, run-reading)``: a scan that
#: finds less broke.
MEASURED_FLOOR = (7, 12)


def _modules(package: str) -> list[Path]:
    return [p for p in sorted((SRC / package).glob("*.py")) if p.name != "__init__.py"]


def _count(package: str, markers: tuple[str, ...]) -> tuple[int, list[str]]:
    hits = [p.stem for p in _modules(package)
            if any(m in p.read_text(encoding="utf-8") for m in markers)]
    return len(hits), hits


def test_every_package_is_in_the_table():
    """A new package with no charter row fails here, so its two properties are
    decided when it is created rather than discovered when it misbehaves."""
    present = {p.name for p in SRC.iterdir() if (p / "__init__.py").is_file()}
    assert present == set(CHARTER), (
        f"packages missing a charter row: {sorted(present - set(CHARTER))}; "
        f"rows naming no package: {sorted(set(CHARTER) - present)}"
    )


def test_no_package_spends_more_than_its_charter_says():
    """A package that gains a module reaching a model has changed what it is,
    and that must be an edit to this table."""
    drift = []
    for package, (expected, _) in sorted(CHARTER.items()):
        actual, modules = _count(package, _SPEND)
        if actual != expected:
            drift.append(f"{package}: charter says {expected} spending module(s), "
                         f"found {actual} — {sorted(modules)}")
    assert not drift, "\n  ".join(["spend drift:"] + drift)


def test_no_package_reads_runs_beyond_its_charter():
    """The other half. A module that starts needing a finished run has moved up
    the stack whether or not its file did, and the inverse is just as
    invisible."""
    drift = []
    for package, (_, expected) in sorted(CHARTER.items()):
        actual, modules = _count(package, _READS_RUN)
        if actual != expected:
            drift.append(f"{package}: charter says {expected} run-reading module(s), "
                         f"found {actual} — {sorted(modules)}")
    assert not drift, "\n  ".join(["run-reading drift:"] + drift)


def test_the_free_layers_are_actually_free():
    """The load-bearing claim, stated as a law rather than as separate
    numbers: everything below the stages that pay runs without a provider,
    and what is a pure function of the package and the program runs without a
    run. The property is worth asserting directly so it survives a careless
    table edit."""
    for package in FREE:
        spends, modules = _count(package, _SPEND)
        assert spends == 0, f"{package} reaches a model in {sorted(modules)} — it is free"
    for package in PURE:
        reads, modules = _count(package, _READS_RUN)
        assert not reads, (
            f"{package} needs a finished run in {sorted(modules)}. It is a pure "
            "function of the package and the program; needing a run means the module "
            "belongs above it."
        )


def test_the_charter_numbers_were_measured_not_guessed():
    """A table of zeros would pass every test above and mean nothing. Hold the
    floor: the system really does spend somewhere and really does read runs."""
    total_spend = sum(s for s, _ in CHARTER.values())
    total_reads = sum(r for _, r in CHARTER.values())
    spending, reading = MEASURED_FLOOR
    assert total_spend >= spending, f"only {total_spend} spending modules — the scan broke"
    assert total_reads >= reading, f"only {total_reads} run-reading modules — the scan broke"


def test_every_package_states_its_charter_where_a_reader_will_look():
    """A gate nobody can find is a gate nobody obeys. Every package's `__init__`
    says what the package is; the two with extra laws also name the file that
    enforces them."""
    missing = []
    for package in sorted(CHARTER):
        doc = ast.get_docstring(ast.parse((SRC / package / "__init__.py").read_text()))
        if not (doc or "").strip():
            missing.append(package)
    assert not missing, (
        f"package(s) whose __init__ says nothing about what they are: {missing}. "
        "This tree's prose is its map — a package with no line is the one an annotator "
        "guesses about."
    )
