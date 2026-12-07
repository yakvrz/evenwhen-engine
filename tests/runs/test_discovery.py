"""The single run-discovery crawl (runs/discovery) every reader of a root uses."""
from __future__ import annotations

import json
from pathlib import Path

from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import discovery


def _judged_run(base: Path, name: str, *, package_name: str | None = None) -> Path:
    """A run that has been judged: its report is on disk."""
    run = base / name
    run.mkdir(parents=True, exist_ok=True)
    report: dict[str, object] = {"schema": "evenwhen.report.v1"}
    if package_name is not None:
        report["package_name"] = package_name
    (run / run_artifacts.REPORT).write_text(json.dumps(report), encoding="utf-8")
    return run


def _unjudged_run(base: Path, name: str) -> Path:
    """A run whose episodes were held but never judged."""
    run = base / name
    run.mkdir(parents=True, exist_ok=True)
    (run / run_artifacts.LINEAGE).write_text(
        json.dumps({"schema": "evenwhen.run.v4"}), encoding="utf-8")
    return run


def test_discovery_includes_the_root_and_the_nested_evenwhen(tmp_path):
    _judged_run(tmp_path, "run_a")
    _judged_run(tmp_path / ".evenwhen", "run_b")
    runs = discovery.discover_runs(tmp_path)
    names = {r.run_dir.name for r in runs}
    assert names == {"run_a", "run_b"}
    assert all(r.judged for r in runs)


def test_the_root_itself_is_discovered_when_it_holds_a_report(tmp_path):
    _judged_run(tmp_path.parent, tmp_path.name)
    runs = discovery.discover_runs(tmp_path)
    assert [r.run_dir.name for r in runs] == [tmp_path.resolve().name]


def test_ordering_is_by_package_name_then_run_name(tmp_path):
    _judged_run(tmp_path, "z_run", package_name="a_package")
    _judged_run(tmp_path, "a_run", package_name="z_package")
    _judged_run(tmp_path, "m_run", package_name="a_package")
    # a_package group first (z_run, m_run ordered by run name), then z_package (a_run)
    assert [r.run_dir.name for r in discovery.discover_runs(tmp_path)][:3] == ["m_run", "z_run", "a_run"]


def test_a_run_held_but_not_judged_is_still_a_run(tmp_path):
    _judged_run(tmp_path, "judged")
    _unjudged_run(tmp_path, "held")
    found = {r.run_dir.name: r.judged for r in discovery.discover_runs(tmp_path)}
    assert found == {"judged": True, "held": False}


def test_archived_runs_are_excluded(tmp_path):
    _unjudged_run(tmp_path / ".archive", "old_run")
    runs = discovery.discover_runs(tmp_path)
    assert all("old_run" not in r.run_dir.name for r in runs)


def test_package_tier_runs_are_discovered(tmp_path):
    # The organized shape: .evenwhen/runs/<package>/<run>/ — each package dir
    # is one discovery base.
    widget = _judged_run(tmp_path / ".evenwhen" / "runs" / "widget_co", "2026-07-16_recal")
    dev = _judged_run(tmp_path / ".evenwhen" / "runs" / "dev_yardstick", "2026-07-16_recal")
    found = {r.run_dir for r in discovery.discover_runs(tmp_path)}
    assert {widget.resolve(), dev.resolve()} <= found


def test_archive_under_evenwhen_is_invisible(tmp_path):
    # Archiving runs is one move: .evenwhen/.archive/<batch>/<run> is
    # invisible to discovery, judged or not.
    _judged_run(tmp_path / ".evenwhen" / ".archive" / "pre_v6", "old_judged")
    _unjudged_run(tmp_path / ".evenwhen" / ".archive" / "pre_v6", "old_held")
    runs = discovery.discover_runs(tmp_path)
    assert all("old_judged" not in r.run_dir.name and "old_held" not in r.run_dir.name for r in runs)


def test_run_package_name_falls_back_to_dir_name(tmp_path):
    run = _judged_run(tmp_path, "no_package_run")
    assert discovery.run_package_name(run) == "no_package_run"


def test_the_organized_layout_names_the_package_when_the_report_does_not(tmp_path):
    """A run whose report names no package is still identified: the package tier of
    `.evenwhen/runs/<package>/<run>/` is written by Evenwhen and is already a
    discovery base, so it identifies the run; the directory name is a display label
    and stays the last resort."""
    run = _judged_run(tmp_path / ".evenwhen" / "runs" / "real_package", "2026-07-23_reread")
    assert discovery.run_package_name(run) == "real_package"


def test_a_stale_lineage_schema_never_aborts_the_crawl(tmp_path):
    """A run whose lineage has a stale schema is crawled as a run without
    lineage — its staleness must not abort discovering every other run. The
    schema gate still refuses the stale run itself when a command selects it."""
    _judged_run(tmp_path / ".evenwhen", "good_run", package_name="real_package")
    stale = _judged_run(tmp_path / ".evenwhen", "stale_run")
    (stale / run_artifacts.LINEAGE).write_text(
        json.dumps({"schema": "evenwhen.run.v0"}), encoding="utf-8")
    names = {r.run_dir.name for r in discovery.discover_runs(tmp_path)}
    assert {"good_run", "stale_run"} <= names


def test_a_forced_runs_backup_is_not_a_run(tmp_path):
    from evenwhen.cli.printed import PRINTED
    from evenwhen.core.data import prepare_out_dir
    from evenwhen.runs.lineage import record_run

    root = tmp_path / "runs"
    run = _judged_run(root, "2026-01-01_baseline")
    record_run(out_dir=run)
    prepare_out_dir(run, force=True, observer=PRINTED)
    _judged_run(root, "2026-01-01_baseline")
    record_run(out_dir=run)
    found = [(r.run_dir.name, r.judged) for r in discovery.discover_runs(root)]
    assert found == [("2026-01-01_baseline", True)]


def test_the_episodes_summary_names_the_package_of_a_run_not_judged(tmp_path):
    run = _unjudged_run(tmp_path / "scratch", "live1")
    (run / run_artifacts.EPISODES_SUMMARY).write_text(
        json.dumps({"package_name": "order_desk"}), encoding="utf-8")
    assert discovery.run_package_name(run) == "order_desk"


def _cli(argv):
    import contextlib
    import io

    from lab_command import main

    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(argv)
        except SystemExit as exited:
            code, err = exited.code, io.StringIO(str(exited.code))
    return code, out.getvalue(), err.getvalue()


def test_a_run_whose_lineage_cannot_be_read_is_passed_over_and_named(tmp_path):
    from evenwhen.runs.lineage import record_run
    from evenwhen.runs.lineage_schema import load_lineage

    runs = tmp_path / ".evenwhen" / "runs" / "pkg"
    good = runs / "good"
    record_run(out_dir=good)
    stale = runs / "old"
    stale.mkdir(parents=True)
    (stale / run_artifacts.LINEAGE).write_text(
        json.dumps({"schema": "evenwhen.lineage.v12", "run_id": "OLD"}), encoding="utf-8")
    broken = runs / "torn"
    broken.mkdir()
    (broken / run_artifacts.LINEAGE).write_text('{"schema": ', encoding="utf-8")
    code, listed, said = _cli(["ls", "--root", str(tmp_path), "--json"])
    assert code in (0, None)
    assert [row["dir"] for row in json.loads(listed)] == [".evenwhen/runs/pkg/good"]
    assert "evenwhen.lineage.v12" in said and str(broken / run_artifacts.LINEAGE) in said
    run_id = load_lineage(good)["run_id"]
    code, shown, _ = _cli(["show", run_id, "--root", str(tmp_path), "--json"])
    assert json.loads(shown)["run_dir"] == str(good.resolve())
    code, _, said = _cli(["show", "NO_SUCH_RUN", "--root", str(tmp_path)])
    assert "2 runs there skipped" in said


def test_ls_names_the_runs_it_does_not_list_under_a_dot_named_directory(tmp_path):
    from evenwhen.cli.printed import PRINTED
    from evenwhen.core.data import prepare_out_dir
    from evenwhen.runs.lineage import record_run

    record_run(out_dir=tmp_path / ".evals" / "r1")
    record_run(out_dir=tmp_path / ".claude" / "worktrees" / "w" / ".evenwhen" / "runs" / "r")
    record_run(out_dir=tmp_path / ".evenwhen" / ".archive" / "old")
    forced = tmp_path / ".evenwhen" / "runs" / "pkg" / "r2"
    record_run(out_dir=forced)
    prepare_out_dir(forced, force=True, observer=PRINTED)
    record_run(out_dir=forced)
    code, listed, said = _cli(["ls", "--root", str(tmp_path), "--json"])
    assert code in (0, None)
    assert [row["dir"] for row in json.loads(listed)] == [".evenwhen/runs/pkg/r2"]
    assert ("note: not listing 1 run under a directory whose name starts with a dot: "
            ".evals/r1") in said
