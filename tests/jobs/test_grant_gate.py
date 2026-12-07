from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from conftest import refuses
from evenwhen.cli.main import build_parser
from evenwhen.cli.printed import PRINTED
from evenwhen.core import grants
from evenwhen.core.call_log import CallLog, CallRequest, call_record
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import UNITEMIZED_CALL_RECORD_SCHEMA
from evenwhen.core.data import read_jsonl, write_json_object
from evenwhen.jobs import grant_gate, in_process
from evenwhen.runs import lineage, lineage_schema
from lab_command import main

#: The models these tests price stand in the rate tables.
pytestmark = pytest.mark.usefixtures("tabled")


def _grant(tmp_path: Path, *, ceiling: float = 1.0, name: str = "run.budget.json") -> Path:
    path = tmp_path / name
    write_json_object(
        path,
        grants.mint_grant(
            approved_usd=ceiling,
            scope="one standalone scoring pass",
            granted="2026-08-04",
        ),
    )
    return path


def _estimate(usd: float) -> dict:
    return {"estimate": {"cost_usd": {"usd_reserved": usd}}}


def test_the_paid_commands_accept_a_grant_flag():
    parser = build_parser()
    run_args = parser.parse_args(
        [
            "run",
            "--package", "package",
            "--out-dir", "runs/baseline",
            "--agent-version", "client-endpoint-label",
            "--budget", "run.budget.json",
        ]
    )
    judge_args = parser.parse_args(
        [
            "judge",
            "--run", "runs/baseline",
            "--package", "package",
            "--budget", "judge.budget.json",
        ]
    )
    assert run_args.grant == "run.budget.json"
    assert judge_args.grant == "judge.budget.json"


def test_a_grant_is_never_overwritten_and_a_new_one_starts_its_own_bill(tmp_path):
    """A grant records an authorization that was given, so writing another
    to its path is refused, and the refusal says the new file's ledger is its
    own."""
    path = _grant(tmp_path)
    held = path.read_bytes()
    with refuses("A new budget starts its own ledger"):
        main(["budget", "--out", str(path), "--approved-usd", "2", "--scope", "a larger one"])
    assert path.read_bytes() == held


def test_standalone_gate_refuses_a_stage_its_remaining_budget_cannot_cover(tmp_path):
    """The refusal names all four figures the operator needs to act: this run's
    own estimate, what remains, what is billed, and what was approved."""
    run = tmp_path / "run"
    grant_path = _grant(tmp_path, ceiling=0.10)

    with pytest.raises(grants.GrantError) as raised:
        grant_gate.gate(observer=PRINTED,
            grant_path=str(grant_path),
            out_dir=run,
            estimate_report=_estimate(0.20),
            what="this run",
        )
    message = str(raised.value)
    assert "it reserves $0.2000 (the estimate's usd_reserved)" in message  # this stage's own
    assert "$0.1000 remains" in message            # the remainder it exceeds
    assert "$0.1000 approved" in message           # the approved total
    assert "$0.0000 billed so far" in message      # what the run has billed
    assert "No provider call was made." in message

    assert lineage_schema.load_lineage(run) is None


def test_the_gate_reserves_usd_reserved_and_never_the_projection(tmp_path):
    """The projection is the likely cost; the gate reserves the figure the
    estimate says to reserve, refuses where it does not fit, and names it."""
    estimate = {"estimate": {"cost_usd": {"usd_projected": 0.05, "usd_reserved": 0.20,
                                          "usd_at_the_token_cap": 1.0}}}
    with pytest.raises(grants.GrantError) as raised:
        grant_gate.gate(observer=PRINTED, grant_path=str(_grant(tmp_path, ceiling=0.10, name="short.json")),
                        out_dir=tmp_path / "refused", estimate_report=estimate,
                        what="this judging")
    assert "it reserves $0.2000 (the estimate's usd_reserved)" in str(raised.value)
    grant_path = _grant(tmp_path, ceiling=0.30)
    grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=tmp_path / "run",
                    estimate_report=estimate, what="this judging")
    [reserved] = [line for line in read_jsonl(grants.bill_path(grant_path)) if "reserves" in line]
    assert reserved["usd"] == 0.20
    with pytest.raises(grants.GrantError, match="usd_reserved"):
        grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=tmp_path / "unpriced",
                        estimate_report={"estimate": {"cost_usd": {"usd_projected": 0.05}}},
                        what="this judging")


def test_standalone_gate_records_citation_and_close_records_measured_spend(tmp_path):
    run = tmp_path / "run"
    grant_path = _grant(tmp_path, ceiling=1.0)

    loaded = grant_gate.gate(observer=PRINTED,
        grant_path=str(grant_path),
        out_dir=run,
        estimate_report=_estimate(0.20),
        what="this run",
    )
    launched = lineage_schema.load_lineage(run)
    assert launched["grant"]["cited"]["path"] == str(grant_path)
    assert "reconciliation" not in launched["grant"]

    log = CallLog(run / "call_logs" / "judge.jsonl")
    log.record(
        call_record(
            stage="judge",
            unit_id="c1:e1:r0",
            attempt=1,
            max_attempts=1,
            status="accepted",
            request=CallRequest("is this applicable?"),
            completion=ProviderCompletion(
                output='{"holds": true}',
                input_tokens=1_000,
                output_tokens=100,
                cache_miss_tokens=1_000,
                cache_hit_tokens=0,
                model="acme/judge-small",
                latency_ms=10.0,
            ),
        )
    )
    grant_gate.close(loaded, PRINTED)

    closed = lineage_schema.load_lineage(run)
    reconciliation = closed["grant"]["reconciliation"]
    assert reconciliation["measured_usd"] > 0
    assert reconciliation["measured_usd"] < reconciliation["approved_usd"]
    assert reconciliation["needs_reapproval"] is False


def test_a_replacement_grant_preserves_the_prior_grant(tmp_path):
    """A run judged again under a fresh grant keeps the one that paid for its
    first judging pass."""
    run = tmp_path / "run"
    first = _grant(tmp_path, name="first.budget.json")
    second = _grant(tmp_path, name="second.budget.json")
    first_loaded = grant_gate.gate(observer=PRINTED,
        grant_path=str(first), out_dir=run,
        estimate_report=_estimate(0.10), what="this run",
    )
    _log_spend(run, input_tokens=1_000)
    grant_gate.close(first_loaded, PRINTED)

    grant_gate.gate(observer=PRINTED,
        grant_path=str(second), out_dir=run,
        estimate_report=_estimate(0.10), what="this run, judged again",
    )

    grant = lineage_schema.load_lineage(run)["grant"]
    assert grant["cited"]["path"] == str(second)
    assert grant["prior_approvals"][0]["cited"]["path"] == str(first)
    assert grant["prior_approvals"][0]["reconciliation"]["measured_usd"] > 0


# --- the grant's ledger, under concurrency ----------------------------------


def _log_spend(out_dir: Path, *, input_tokens: int, append: bool = False) -> None:
    """Ledger a run for real, through the judge's own call log — so
    what the ledger holds is a measurement and not a made-up figure. ``append``
    adds to a log already there, as a run judged again does."""
    CallLog(out_dir / "call_logs" / "judge.jsonl", truncate=not append).record(
        call_record(
            stage="judge",
            unit_id="c1:e1:r0", attempt=1, max_attempts=1, status="accepted",
            request=CallRequest("is this applicable?"),
            completion=ProviderCompletion(
                output='{"holds": true}', input_tokens=input_tokens, output_tokens=100,
                cache_miss_tokens=input_tokens, cache_hit_tokens=0,
                model="acme/judge-small", latency_ms=10.0,
            ),
        )
    )


def test_close_writes_the_stage_measured_line_and_the_next_gate_reads_it(tmp_path):
    """The ledger is what a later gate reads — including a later gate against a
    different run, which a scan of one run could never see."""
    grant_path = _grant(tmp_path, ceiling=15.0)
    first = tmp_path / "run_a"
    loaded = grant_gate.gate(observer=PRINTED,
        grant_path=str(grant_path), out_dir=first,
        estimate_report=_estimate(0.05), what="the first run",
    )
    _log_spend(first, input_tokens=1_000_000)
    grant_gate.close(loaded, PRINTED)

    on_the_bill = grants.billed_usd(str(grant_path))
    assert on_the_bill > 0
    lines = grants.read_billing(str(grant_path))
    # gate() reserves before close() settles, so this run's own directory
    # names two lines — the reservation and the measured line that settles it —
    # both under the same directory.
    assert [line["run_dir"] for line in lines] == [str(first.resolve())] * 2
    assert [grants.is_reservation(line) for line in lines] == [True, False]
    assert lines[1]["settles"] == lines[0]["reserves"]

    # A second run still sees the first one's settled ledger, and its own
    # reservation does not disturb it: each reservation is named by its full
    # directory, never by a name two runs could share.
    second = tmp_path / "run_b"
    grant_gate.gate(observer=PRINTED,
        grant_path=str(grant_path), out_dir=second,
        estimate_report=_estimate(0.01), what="the second run",
    )
    assert grants.billed_usd(str(grant_path)) == pytest.approx(on_the_bill + 0.01)


def test_a_run_that_billed_before_its_bill_is_backfilled_into_it(tmp_path):
    """The first gate against a run with prior spend puts that spend in the
    ledger, so the run's logs are scanned for it once. A real run always carries
    its lineage — this test writes it the same way the gate itself does, because a
    spend-holding directory without one is a mis-shaped --out-dir the backfill refuses
    (its own test below)."""
    grant_path = _grant(tmp_path, ceiling=15.0)
    run = tmp_path / "run"
    _log_spend(run, input_tokens=1_000_000)
    lineage.record_grant(run, cite=grants.load_grant(str(grant_path)).cite())

    grant_gate.gate(observer=PRINTED,
        grant_path=str(grant_path), out_dir=run,
        estimate_report=_estimate(0.01), what="this run",
    )
    backfilled = grants.read_billing(str(grant_path))
    # The gate also reserves its own projection, so the backfill line (the run's
    # prior spend) is joined by this gate's own reservation.
    assert len(backfilled) == 2
    assert backfilled[0]["run_dir"] == str(run.resolve())
    assert backfilled[0]["usd"] > 0
    assert backfilled[1]["run_dir"] == str(run.resolve())
    assert grants.is_reservation(backfilled[1])

    # And a second gate on the same run does not backfill it again. The first
    # gate's reservation, which nothing closed, was a pass that is not
    # running: the second settles it at what the run spent since (nothing),
    # and adds its own reservation.
    grant_gate.gate(observer=PRINTED,
        grant_path=str(grant_path), out_dir=run,
        estimate_report=_estimate(0.01), what="this run, judged again",
    )
    lines = grants.read_billing(str(grant_path))
    assert [(grants.is_reservation(line), line["usd"]) for line in lines[2:]] == [
        (False, 0.0), (True, 0.01)]
    assert lines[2]["settles"] == lines[1]["reserves"]


def test_a_spend_holding_directory_without_lineage_refuses_to_backfill(tmp_path):
    """An --out-dir placed at the global runs directory makes the backfill's subject
    a directory holding every earlier run's spend and no lineage of its own.
    The backfill would then sweep all of it — dollars of unrelated spend — into
    the fresh grant's ledger as if the grant had paid it. Measurable spend +
    no lineage is that shape, and it refuses before any ledger line is
    written."""
    grant_path = _grant(tmp_path, ceiling=100.0)
    runs_dir = tmp_path / "runs"
    _log_spend(runs_dir / "some_old_run", input_tokens=1_000_000)

    with pytest.raises(grants.GrantError, match="no lineage.json"):
        grant_gate.gate(observer=PRINTED,
            grant_path=str(grant_path), out_dir=runs_dir,
            estimate_report=_estimate(0.01), what="this run",
        )
    assert not grants.read_billing(str(grant_path)), (
        "the refusal must precede any ledger line — a poisoned backfill is the bug")


def test_a_stage_that_dies_after_its_gate_settles_its_reservation(tmp_path):
    """A command that raises between `gate` and `close` would otherwise leave its
    estimate reserved against the grant, and every later gate would read money
    the run never spent. The block its gate ran in settles the reservation at
    what the dead attempt billed — nothing, here."""
    grant_path = _grant(tmp_path, ceiling=1.0)
    stage = tmp_path / "run"
    with pytest.raises(RuntimeError), grant_gate.settling(PRINTED):
        grant_gate.gate(observer=PRINTED,
            grant_path=str(grant_path), out_dir=stage,
            estimate_report=_estimate(0.40), what="this run",
        )
        assert grants.billed_usd(str(grant_path)) == 0.40, "the reservation counts until settled"
        raise RuntimeError("the stage died")
    assert grants.billed_usd(str(grant_path)) == 0.0
    lines = grants.read_billing(str(grant_path))
    assert [grants.is_reservation(line) for line in lines] == [True, False]
    assert lines[1]["settles"] == lines[0]["reserves"]
    assert lines[0]["run_dir"] == lines[1]["run_dir"] == str(stage.resolve())


def test_a_stage_that_closed_settles_nothing_more_as_its_block_ends(tmp_path):
    grant_path = _grant(tmp_path, ceiling=1.0)
    stage = tmp_path / "run"
    with grant_gate.settling(PRINTED):
        loaded = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=stage,
                                 estimate_report=_estimate(0.40), what="this run")
        grant_gate.close(loaded, PRINTED)
    assert [grants.is_reservation(line) for line in grants.read_billing(str(grant_path))] == [
        True, False]


def test_a_run_judged_again_settles_only_what_it_spent_since(tmp_path):
    """A run is measured cumulatively from its logs. Closing it twice — the run,
    then two requirements judged again over the same episodes — would write
    the cumulative measure both times and ledger the first pass twice. Each
    settle carries the run's spend since the ledger last accounted for it, so
    the ledger and the run's logs agree."""
    grant_path = _grant(tmp_path, ceiling=15.0)
    stage = tmp_path / "run"
    loaded = grant_gate.gate(observer=PRINTED,
        grant_path=str(grant_path), out_dir=stage,
        estimate_report=_estimate(0.05), what="this run",
    )
    _log_spend(stage, input_tokens=1_000_000)
    grant_gate.close(loaded, PRINTED)
    first = grants.billed_usd(str(grant_path))
    assert first > 0

    loaded = grant_gate.gate(observer=PRINTED,
        grant_path=str(grant_path), out_dir=stage,
        estimate_report=_estimate(0.05), what="this run, judged again",
    )
    _log_spend(stage, input_tokens=1_000_000, append=True)
    grant_gate.close(loaded, PRINTED)
    assert grants.billed_usd(str(grant_path)) == pytest.approx(2 * first)
    measured = [line["usd"] for line in grants.read_billing(str(grant_path)) if not grants.is_reservation(line)]
    assert measured == [pytest.approx(first), pytest.approx(first)]


def test_two_gates_launched_at_once_cannot_both_pass_a_grant_that_covers_one(tmp_path):
    """Each gate reads what the grant has billed, decides and reserves as one
    step. Two $6 launches against a $10 grant, both reading before either
    reserves, would each find $10 of room; held as one step, the second reads
    the first's reservation and is refused."""
    import threading

    from evenwhen.core.data import locked

    grant_path = _grant(tmp_path, ceiling=10.0)
    both_read = threading.Barrier(2)
    reconcile = grants.reconcile

    def reading_together(*args, **kwargs):
        # Where the step is not held, both gates meet here having read the
        # same sum; where it is, the second never arrives in time.
        try:
            both_read.wait(timeout=1)
        except threading.BrokenBarrierError:
            pass
        return reconcile(*args, **kwargs)

    outcomes: list[str] = []
    both_gated = threading.Barrier(2)

    def launch(name: str) -> None:
        # Each holds its run's lock, as a pass does, until both have gated.
        with locked(tmp_path / name / ".run.lock"):
            try:
                grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=tmp_path / name,
                                estimate_report=_estimate(6.0), what=name)
                outcomes.append("passed")
            except grants.GrantError:
                outcomes.append("refused")
            both_gated.wait(timeout=30)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(grants, "reconcile", reading_together)
        threads = [threading.Thread(target=launch, args=(name,)) for name in ("a", "b")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
    assert sorted(outcomes) == ["passed", "refused"]
    assert grants.billed_usd(str(grant_path)) == 6.0


def test_a_later_stage_that_dies_settles_its_own_reservation_at_what_it_spent(tmp_path):
    """A run settled once and judged again, the judging dying after its gate:
    that reservation is the run's second, and is settled — at what the run
    spent since its first settle, never the run's whole measure again."""
    grant_path = _grant(tmp_path, ceiling=15.0)
    stage = tmp_path / "run"
    loaded = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=stage,
                             estimate_report=_estimate(0.05), what="this run")
    _log_spend(stage, input_tokens=1_000_000)
    grant_gate.close(loaded, PRINTED)
    first = grants.billed_usd(str(grant_path))

    with pytest.raises(RuntimeError), grant_gate.settling(PRINTED):
        grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=stage,
                        estimate_report=_estimate(5.0), what="this run, judged again")
        _log_spend(stage, input_tokens=1_000_000, append=True)
        raise RuntimeError("the judging died")
    assert grants.billed_usd(str(grant_path)) == pytest.approx(2 * first)
    assert grants.unsettled_reservations(grants.read_billing(str(grant_path))) == []


def test_a_run_forced_into_a_directory_a_run_already_settled_bills_its_own_spend(tmp_path):
    """--force moves the earlier run aside and starts a new one in its
    directory. The new run is billed its own spend: what the earlier run
    settled under that directory is the earlier run's."""
    from evenwhen.core.data import prepare_out_dir

    grant_path = _grant(tmp_path, ceiling=15.0)
    stage = tmp_path / "run"
    loaded = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=stage,
                             estimate_report=_estimate(0.05), what="this run")
    _log_spend(stage, input_tokens=1_000_000)
    grant_gate.close(loaded, PRINTED)
    first = grants.billed_usd(str(grant_path))

    prepare_out_dir(stage, force=True, observer=PRINTED)
    loaded = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=stage,
                             estimate_report=_estimate(0.05), what="this run, again")
    _log_spend(stage, input_tokens=1_000_000)
    grant_gate.close(loaded, PRINTED)
    assert grants.billed_usd(str(grant_path)) == pytest.approx(2 * first)


def test_a_forced_run_takes_billed_jsonl_aside_with_the_call_logs_it_accounts_for(tmp_path):
    """What grants billed of a pass goes where its call logs go: beside them
    in ``<run>.replaced<n>``, never into the backup, so a backup restored
    holds neither, and the new run in the directory is billed its own
    spend under a grant of its own."""
    from evenwhen.core.data import backup_path, prepare_out_dir

    first = _grant(tmp_path, name="first.budget.json")
    second = _grant(tmp_path, name="second.budget.json")
    stage = tmp_path / "run"
    loaded = grant_gate.gate(observer=PRINTED, grant_path=str(first), out_dir=stage,
                             estimate_report=_estimate(0.5), what="this run")
    _charge(stage, 0.5)
    grant_gate.close(loaded, PRINTED)
    prepare_out_dir(stage, force=True, observer=PRINTED)
    assert (tmp_path / "run.replaced1" / "billed.jsonl").is_file()
    assert not (backup_path(stage) / "billed.jsonl").exists()
    loaded = grant_gate.gate(observer=PRINTED, grant_path=str(second), out_dir=stage,
                             estimate_report=_estimate(0.3), what="this run, again")
    _charge(stage, 0.3)
    grant_gate.close(loaded, PRINTED)
    assert grants.billed_usd(str(second)) == pytest.approx(0.3)


def test_a_backup_restored_and_judged_again_under_its_grant_bills_what_it_spends(tmp_path):
    """A forced run moves the call logs and ``billed.jsonl`` aside; the
    backup restored holds neither, so nothing on the grant's ledger stands for
    its calls, and what it spends after is billed."""
    from evenwhen.core.data import backup_path, prepare_out_dir

    grant_path = _grant(tmp_path)
    stage = tmp_path / "run"
    loaded = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=stage,
                             estimate_report=_estimate(0.5), what="this run")
    _charge(stage, 0.5)
    grant_gate.close(loaded, PRINTED)
    prepare_out_dir(stage, force=True, observer=PRINTED)
    shutil.rmtree(stage)
    backup_path(stage).rename(stage)
    loaded = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=stage,
                             estimate_report=_estimate(0.3), what="judging it again")
    _charge(stage, 0.3)
    grant_gate.close(loaded, PRINTED)
    assert grants.billed_usd(str(grant_path)) == pytest.approx(0.5 + 0.3)


@pytest.mark.parametrize("spent", [0.3, 0.7])
def test_billed_jsonl_without_the_call_logs_it_accounts_for_credits_nothing(tmp_path, spent):
    """A copy made without the call logs holds a ``billed.jsonl`` whose calls
    are not there: it credits nothing, and what the copy spends is billed,
    less than the original spent or more."""
    first = _grant(tmp_path, name="first.budget.json")
    second = _grant(tmp_path, name="second.budget.json")
    original = tmp_path / "r"
    loaded = grant_gate.gate(observer=PRINTED, grant_path=str(first), out_dir=original,
                             estimate_report=_estimate(0.5), what="this run")
    _charge(original, 0.5)
    grant_gate.close(loaded, PRINTED)
    copy = tmp_path / "r_copy"
    shutil.copytree(original, copy)
    shutil.rmtree(copy / "call_logs")
    loaded = grant_gate.gate(observer=PRINTED, grant_path=str(second), out_dir=copy,
                             estimate_report=_estimate(spent), what="judging the copy")
    _charge(copy, spent)
    grant_gate.close(loaded, PRINTED)
    assert grants.billed_usd(str(second)) == pytest.approx(spent)


def test_a_judging_pass_that_dies_after_its_gate_settles_its_reservation(tmp_path):
    """The command line settles what a dead paid command reserved, and a
    judging pass names its run with --run."""
    from unittest import mock

    from evenwhen.cli import judge as judge_cli
    from evenwhen.jobs import judge_again

    grant_path = _grant(tmp_path, ceiling=1.0)
    stage = tmp_path / "run"

    def dies_after_its_gate(request):
        grant_gate.gate(observer=request.observer, grant_path=request.grant,
                        out_dir=request.run_dir, estimate_report=_estimate(0.40),
                        what="this judging")
        raise RuntimeError("the judge went away")

    args = build_parser().parse_args(["judge", "--run", str(stage), "--package", "package",
                                       "--budget", str(grant_path)])
    args.deadline = None
    args.services = in_process.services()
    with mock.patch.object(judge_again, "_judged", dies_after_its_gate), \
            pytest.raises(RuntimeError, match="the judge went away"):
        judge_cli.run(args)
    assert grants.billed_usd(str(grant_path)) == 0.0
    assert grants.unsettled_reservations(grants.read_billing(str(grant_path))) == []


def _log_unitemized_spend(run: Path, *, counterpart_usd: float, judge_usd: float) -> None:
    """A run's call logs as a record stating its charge without the parts
    writes them: the agent's turn with no usage, and a call of the
    counterpart's model and of the judge, each holding its charge."""
    logs = run / "call_logs"
    logs.mkdir(parents=True)
    common = {"schema": UNITEMIZED_CALL_RECORD_SCHEMA, "attempt": 1, "max_attempts": 1,
              "status": "accepted"}
    usage = {"model": "acme/judge-small", "input_tokens": 1_000, "output_tokens": 100}
    for stage, row in (("agent", {"model": "the deployment"}),
                       ("counterpart", {**usage, "charge_usd": counterpart_usd}),
                       ("judge", {**usage, "charge_usd": judge_usd})):
        (logs / f"{stage}.jsonl").write_text(
            json.dumps({**common, "stage": stage, "unit_id": f"e1:{stage}:1", **row}) + "\n",
            encoding="utf-8")


def test_a_copied_runs_spend_one_grant_billed_is_billed_by_no_other(tmp_path, capsys):
    """A copy's call logs hold the calls of the run it was copied from, which
    no ledger holds. The first grant cited for the copy brings that spend onto
    its ledger at its recorded charge, named unitemized, and the copy's
    ``billed.jsonl`` says so; the gate refuses on it plus the estimate, and
    names the least grant that runs it: the estimate alone, since a later
    grant takes on none of what this one billed. At that, the judging runs."""
    original = tmp_path / "original"
    _log_unitemized_spend(original, counterpart_usd=0.05, judge_usd=0.50)
    first = _grant(tmp_path, name="original.budget.json")
    lineage.record_grant(original, cite=grants.load_grant(str(first)).cite())
    copy = tmp_path / "copy"
    shutil.copytree(original, copy)

    short = _grant(tmp_path, ceiling=0.8499, name="short.budget.json")
    with pytest.raises(grants.GrantError) as raised:
        grant_gate.gate(observer=PRINTED, grant_path=str(short), out_dir=copy,
                        estimate_report=_estimate(0.30), what="this judging")
    message = raised.value.cli_text
    assert "($0.5500 billed so far)" in message
    assert "$0.5500 of it is unitemized" in message
    assert "No provider call was made." in message
    assert "write a budget of at least $0.3000 to a new file" in message
    assert "takes on" not in message
    (backfilled,) = grants.read_billing(str(short))
    assert (backfilled["usd"], backfilled["unitemized_usd"]) == (0.55, 0.55)
    assert not grants.is_reservation(backfilled)
    assert lineage_schema.load_lineage(copy)["grant"]["cited"]["path"] == str(first)
    assert grants.read_billing(str(first)) is None
    (noted,) = read_jsonl(copy / "billed.jsonl")
    assert (noted["grant"], noted["usd"], noted["unitemized_usd"]) == (
        str(short.resolve()), 0.55, 0.55)

    enough = _grant(tmp_path, ceiling=0.30, name="enough.budget.json")
    capsys.readouterr()
    loaded = grant_gate.gate(observer=PRINTED, grant_path=str(enough), out_dir=copy,
                             estimate_report=_estimate(0.30), what="this judging")
    assert "unitemized" not in capsys.readouterr().err
    assert [grants.is_reservation(line) for line in grants.read_billing(str(enough))] == [True]

    grant_gate.close(loaded, PRINTED)
    reconciliation = lineage_schema.load_lineage(copy)["grant"]["reconciliation"]
    assert (reconciliation["measured_usd"], reconciliation["unitemized_usd"]) == (0.0, 0.0)


# --- a run's reservations and its recorded spend, pass after pass ------------


def _charge(run: Path, usd: float, *, stage: str = "judge", model: str = "acme/judge-small",
            input_tokens: int = 1_000, charge: bool = True) -> None:
    """One call appended to the run's log of ``stage``, billed at the
    provider's stated charge ``usd`` (or, without ``charge``, from the rate
    table)."""
    CallLog(run / "call_logs" / f"{stage}.jsonl", truncate=False).record(call_record(
        stage=stage, unit_id=f"{stage}_{usd}", attempt=1, max_attempts=1,
        status="accepted", request=CallRequest(f"prompt {usd}"),
        completion=ProviderCompletion(
            output="{}", input_tokens=input_tokens, output_tokens=10,
            cache_miss_tokens=input_tokens, cache_hit_tokens=0, model=model,
            latency_ms=1.0, charge_usd=usd if charge else None)))


def test_a_command_refused_on_the_run_lock_settles_nothing_of_the_pass_working_on_it(tmp_path):
    """A pass working on a run holds its lock and its reservation. The
    same command repeated in a second shell is refused at the lock, and
    settles nothing: the pass's reservation stays unsettled, so a third launch
    finds no room, and when the pass closes its settle closes its own
    reservation and no later one."""
    from evenwhen.core.data import locked
    from evenwhen.runs import artifacts as run_artifacts

    grant_path = _grant(tmp_path, ceiling=10.0)
    run = tmp_path / "run"
    resumed = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                               estimate_report=_estimate(8.0), what="the pass going on")
    with locked(run / run_artifacts.RUN_LOCK):
        with refuses("is locked"):
            main(["judge", "--run", str(run), "--package", str(tmp_path / "package"),
                  "--budget", str(grant_path), "--env-file", str(tmp_path / "absent.env")])
        assert grants.billed_usd(str(grant_path)) == 8.0
        with pytest.raises(grants.GrantError, match="needs a larger budget"):
            grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=tmp_path / "another",
                            estimate_report=_estimate(8.0), what="a third launch")

    _charge(run, 5.0)
    grant_gate.close(resumed, PRINTED)
    assert grants.billed_usd(str(grant_path)) == 5.0
    grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                    estimate_report=_estimate(4.0), what="a later judging")
    held = grants.unsettled_reservations(grants.read_billing(str(grant_path)))
    assert [line["usd"] for line in held] == [4.0]
    assert grants.billed_usd(str(grant_path)) == 9.0


def test_a_block_that_fails_before_its_gate_settles_nothing(tmp_path):
    grant_path = _grant(tmp_path, ceiling=10.0)
    run = tmp_path / "run"
    grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                    estimate_report=_estimate(6.0), what="the pass going on")
    with pytest.raises(RuntimeError), grant_gate.settling(PRINTED):
        raise RuntimeError("no key for the judge")
    assert grants.billed_usd(str(grant_path)) == 6.0
    assert len(grants.read_billing(str(grant_path))) == 1


def test_a_gate_settles_what_a_killed_pass_left_open_at_what_the_run_billed(tmp_path):
    """A pass killed after its gate leaves its reservation open, and its
    logs may hold more than it reserved. Resuming the run, the gate
    settles that reservation at what the logs measure, and decides on it: an
    estimate that the stale reservation would have let through is refused."""
    grant_path = _grant(tmp_path, ceiling=1.0)
    run = tmp_path / "run"
    grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                    estimate_report=_estimate(0.30), what="this run")
    _charge(run, 0.90)
    with pytest.raises(grants.GrantError, match=r"\$0\.9000 billed so far"):
        grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                        estimate_report=_estimate(0.30), what="resuming this run")
    assert grants.billed_usd(str(grant_path)) == pytest.approx(0.90)
    assert grants.unsettled_reservations(grants.read_billing(str(grant_path))) == []
    resumed = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                               estimate_report=_estimate(0.05), what="a small judging")
    grant_gate.close(resumed, PRINTED)
    assert grants.billed_usd(str(grant_path)) == pytest.approx(0.90)


def test_a_resume_after_a_kill_leaves_no_reservation_unsettled(tmp_path):
    """Killed after spending $1 of a $6 reservation, then resumed under
    a $3 reservation that spends $1.50 and closes: the ledger bills the
    $2.50 the run spent and holds nothing."""
    grant_path = _grant(tmp_path, ceiling=10.0)
    run = tmp_path / "run"
    grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                    estimate_report=_estimate(6.0), what="this run")
    _charge(run, 1.0)
    resumed = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                               estimate_report=_estimate(3.0), what="resuming this run")
    _charge(run, 1.5)
    grant_gate.close(resumed, PRINTED)
    assert grants.billed_usd(str(grant_path)) == pytest.approx(2.5)
    assert grants.unsettled_reservations(grants.read_billing(str(grant_path))) == []


def test_the_gate_takes_on_spend_the_runs_logs_hold_beyond_the_journal(tmp_path):
    """A run judged without --budget spends beyond what its grant's ledger
    holds. The next gate under the grant takes that spend on before it
    decides."""
    grant_path = _grant(tmp_path, ceiling=10.0)
    run = tmp_path / "run"
    loaded = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                             estimate_report=_estimate(0.10), what="this run")
    _charge(run, 1.0)
    grant_gate.close(loaded, PRINTED)
    _charge(run, 9.0)
    with pytest.raises(grants.GrantError, match=r"\$10\.0000 billed so far"):
        grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                        estimate_report=_estimate(5.0), what="this judging")
    assert grants.billed_usd(str(grant_path)) == pytest.approx(10.0)


def test_a_run_judged_again_under_a_new_grant_bills_it_only_what_it_spends_since(tmp_path):
    """What one grant billed of a run, its ``billed.jsonl`` records, and a
    later grant bills only what the run spends beyond it: each call is on one
    ledger, and the bills together hold what the run spent."""
    first = _grant(tmp_path, name="first.budget.json")
    second = _grant(tmp_path, ceiling=0.5, name="second.budget.json")
    run = tmp_path / "run"
    loaded = grant_gate.gate(observer=PRINTED, grant_path=str(first), out_dir=run,
                             estimate_report=_estimate(0.6), what="this run")
    _charge(run, 0.6)
    grant_gate.close(loaded, PRINTED)
    loaded = grant_gate.gate(observer=PRINTED, grant_path=str(second), out_dir=run,
                             estimate_report=_estimate(0.4), what="judging it again")
    _charge(run, 0.4)
    grant_gate.close(loaded, PRINTED)
    assert grants.billed_usd(str(first)) == pytest.approx(0.6)
    assert grants.billed_usd(str(second)) == pytest.approx(0.4)
    assert [(line["grant"], line["usd"]) for line in read_jsonl(run / "billed.jsonl")] == [
        (str(first.resolve()), 0.6), (str(second.resolve()), 0.4)]


def test_copies_of_a_run_are_each_accounted_against_their_own_logs(tmp_path):
    """A copy keeps the run's id. Each directory is accounted against its own
    call logs: what the copy spends never stands for what the original
    spends. The calls the copy holds from the original are billed already,
    as the ``billed.jsonl`` it holds from the original says, and its gate
    takes on none of them: the grant bills each call once."""
    grant_path = _grant(tmp_path, ceiling=100.0)
    original = tmp_path / "r"
    loaded = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=original,
                             estimate_report=_estimate(0.1), what="this run")
    _charge(original, 1.0)
    grant_gate.close(loaded, PRINTED)
    copy = tmp_path / "r_copy"
    shutil.copytree(original, copy)

    loaded = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=copy,
                             estimate_report=_estimate(0.1), what="judging the copy")
    _charge(copy, 2.0)
    grant_gate.close(loaded, PRINTED)
    loaded = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=original,
                             estimate_report=_estimate(0.1), what="judging the original")
    _charge(original, 2.0)
    grant_gate.close(loaded, PRINTED)

    settled = [line["usd"] for line in grants.read_billing(str(grant_path))
               if line.get("settles") and line["run_dir"] == str(original.resolve())]
    assert settled == [1.0, 2.0]
    assert grants.billed_usd(str(grant_path)) == pytest.approx(1.0 + 2.0 + 2.0)


def test_a_call_no_rate_prices_refuses_the_gate(tmp_path, monkeypatch):
    """A run whose counterpart's model is priced by the operator's rate card
    alone is measured under it; from a shell without that card, its spend
    cannot be measured, and the gate refuses rather than take it for
    nothing."""
    from evenwhen.core import model_rates

    run = tmp_path / "run"
    first = _grant(tmp_path, ceiling=100.0, name="first.budget.json")
    monkeypatch.setenv(model_rates.MODEL_RATES_ENV, "acme/direct-model=3,3,15")
    loaded = grant_gate.gate(observer=PRINTED, grant_path=str(first), out_dir=run,
                             estimate_report=_estimate(1.0), what="this run")
    _charge(run, 0.0, stage="counterpart", model="acme/direct-model",
            input_tokens=2_000_000, charge=False)
    grant_gate.close(loaded, PRINTED)
    assert grants.billed_usd(str(first)) == pytest.approx(6.00015)

    monkeypatch.delenv(model_rates.MODEL_RATES_ENV)
    second = _grant(tmp_path, ceiling=100.0, name="second.budget.json")
    with pytest.raises(grants.GrantError, match="can't be measured"):
        grant_gate.gate(observer=PRINTED, grant_path=str(second), out_dir=run,
                        estimate_report=_estimate(1.0), what="this judging")
    assert grants.read_billing(str(second)) is None


def test_an_estimate_that_is_not_a_finite_amount_refuses_before_any_line(tmp_path):
    grant_path = _grant(tmp_path, ceiling=10.0)
    for projected in (float("nan"), float("inf"), -1.0):
        with pytest.raises(grants.GrantError, match="not a finite number"):
            grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=tmp_path / "run",
                            estimate_report=_estimate(projected), what="this run")
    assert grants.read_billing(str(grant_path)) is None


def test_grant_refuses_an_amount_or_a_date_it_could_not_cite(tmp_path):
    """What `grant` writes, `run --budget` can use: an amount that is not
    finite and a date the calendar does not have are refused, and nothing is
    written."""
    out = tmp_path / "g.json"
    for flags in (["--approved-usd", "inf"], ["--approved-usd", "nan"],
                  ["--approved-usd", "1", "--approved-on", "2026-13-45"]):
        with refuses("error:"):
            main(["budget", "--out", str(out), "--scope", "a question", *flags])
        assert not out.exists()


def test_a_close_that_cannot_measure_the_run_keeps_its_reservation_unsettled(tmp_path, capsys):
    """A call naming a model no rate prices: the close says the spend cannot
    be measured and leaves the reservation unsettled, and the run's next gate
    refuses until a rate prices it."""
    grant_path = _grant(tmp_path, ceiling=10.0)
    run = tmp_path / "run"
    loaded = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                             estimate_report=_estimate(1.0), what="this run")
    _charge(run, 0.0, stage="counterpart", model="acme/unpriced", charge=False)
    grant_gate.close(loaded, PRINTED)
    assert "can't be measured" in capsys.readouterr().err
    assert grants.billed_usd(str(grant_path)) == 1.0
    assert "reconciliation" not in lineage_schema.load_lineage(run)["grant"]
    with pytest.raises(grants.GrantError, match="can't be measured"):
        grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                        estimate_report=_estimate(1.0), what="this judging")


def test_calls_that_reported_no_usage_and_no_charge_are_never_billed_as_nothing(
        tmp_path, capsys):
    """A stage whose provider returned neither usage nor a charge spent what
    no figure says: the close leaves the reservation unsettled, saying why,
    and the run's next gate refuses."""
    grant_path = _grant(tmp_path, ceiling=10.0)
    run = tmp_path / "run"
    loaded = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                             estimate_report=_estimate(1.0), what="this run")
    CallLog(run / "call_logs" / "judge.jsonl", truncate=False).record(call_record(
        stage="judge", unit_id="judge_0001", attempt=1, max_attempts=1, status="accepted",
        request=CallRequest("page"),
        completion=ProviderCompletion(output="{}", model="acme/judge-small")))
    grant_gate.close(loaded, PRINTED)
    err = capsys.readouterr().err
    assert "can't be measured" in err
    assert "the calls of the judge reported neither usage nor a charge" in err
    assert grants.billed_usd(str(grant_path)) == 1.0
    with pytest.raises(grants.GrantError, match="reported neither usage nor a charge"):
        grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                        estimate_report=_estimate(1.0), what="this judging")


def test_a_run_whose_name_holds_replaced_is_billed_what_it_spent(tmp_path):
    """A run named ``baseline.replaced-prompt`` is no pass a forced run
    carried out: its gate bills its spend like any run's."""
    grant_path = _grant(tmp_path, ceiling=10.0)
    run = tmp_path / "baseline.replaced-prompt"
    loaded = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                             estimate_report=_estimate(1.0), what="this run")
    _charge(run, 0.5)
    grant_gate.close(loaded, PRINTED)
    assert grants.billed_usd(str(grant_path)) == pytest.approx(0.5)


def test_a_killed_pass_a_forced_run_replaced_is_billed_what_it_spent(tmp_path):
    """Killed after spending $2 of a $0.50 reservation, the pass is replaced
    by `--force`, which carries its call logs and its lineage out beside the
    run. The forced run's gate settles the replaced pass's reservation at
    what its logs record, and run discovery lists no run for the pass
    carried out."""
    from evenwhen.core.data import prepare_out_dir
    from evenwhen.runs.discovery import discover_runs

    grant_path = _grant(tmp_path, ceiling=10.0)
    run = tmp_path / "runs" / "pkg" / "r"
    grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                    estimate_report=_estimate(0.5), what="this run")
    _charge(run, 2.0)
    prepare_out_dir(run, force=True, observer=PRINTED)
    forced = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                             estimate_report=_estimate(0.5), what="this run, again")
    _charge(run, 0.4)
    grant_gate.close(forced, PRINTED)
    assert grants.billed_usd(str(grant_path)) == pytest.approx(2.4)
    assert grants.unsettled_reservations(grants.read_billing(str(grant_path))) == []
    carried = run.parent / "r.replaced1"
    assert (carried / "lineage.json").is_file()
    assert carried.resolve() not in {found.run_dir for found in discover_runs(tmp_path / "runs")}


def test_an_open_reservation_without_an_id_is_settled_by_the_runs_next_gate(tmp_path):
    """A ledger whose reservations are marked provisional and carry no id: the
    one a killed pass of the
    run left open is settled by stage name at what the run billed."""
    grant_path = _grant(tmp_path, ceiling=10.0)
    run = tmp_path / "run"
    lineage.record_grant(run, cite=grants.load_grant(str(grant_path)).cite())
    run_id = lineage_schema.load_lineage(run)["run_id"]
    grants.bill_path(str(grant_path)).write_text(json.dumps({
        "stage": str(run.resolve()), "out_dir": str(run.resolve()), "run_id": run_id,
        "usd": 3.0, "provisional": True, "recorded_at": "2026-08-04T00:00:00+00:00"}) + "\n")
    _charge(run, 1.0)
    resumed = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                               estimate_report=_estimate(0.5), what="resuming this run")
    _charge(run, 0.5)
    grant_gate.close(resumed, PRINTED)
    assert grants.billed_usd(str(grant_path)) == pytest.approx(1.5)
    assert grants.unsettled_reservations(grants.read_billing(str(grant_path))) == []


def test_a_close_that_cannot_measure_says_so_once(tmp_path, capsys):
    grant_path = _grant(tmp_path, ceiling=10.0)
    run = tmp_path / "run"
    with grant_gate.settling(PRINTED):
        loaded = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                                 estimate_report=_estimate(0.5), what="this run")
        _charge(run, 0.0, model="acme/unpriced", charge=False)
        grant_gate.close(loaded, PRINTED)
    assert capsys.readouterr().err.count("can't be measured") == 1


def test_an_unpriced_call_of_a_replaced_pass_does_not_stop_the_gate(tmp_path):
    """The gate measures the live run; a pass a forced run replaced is
    another run, and a call of it no rate prices is none of the gate's."""
    from evenwhen.core.data import prepare_out_dir

    grant_path = _grant(tmp_path, ceiling=10.0)
    run = tmp_path / "run"
    lineage.record_run(out_dir=run)
    _charge(run, 0.0, model="acme/unpriced", charge=False)
    prepare_out_dir(run, force=True, observer=PRINTED)
    lineage.record_run(out_dir=run)
    _charge(run, 1.0)
    grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                    estimate_report=_estimate(0.5), what="this judging")
    assert grants.billed_usd(str(grant_path)) == pytest.approx(1.5)


@pytest.mark.parametrize("estimate, admitted", [(0.5, True), (8.5, False)])
def test_a_forced_run_settles_the_killed_pass_it_replaces_under_that_pass_id(
        tmp_path, estimate, admitted):
    """The forced run's gate decides with the killed pass still standing in
    the directory: that pass's reservation is settled at what its logs
    record, under its own id, and only a run the grant admits moves it
    aside and reserves under its own new id."""
    from evenwhen.core.data import backup_path, prepare_out_dir

    grant_path = _grant(tmp_path, ceiling=10.0)
    run = tmp_path / "runs" / "pkg" / "r"
    killed = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                             estimate_report=_estimate(0.5), what="this run")
    _charge(run, 2.0)
    try:
        forced = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                                 estimate_report=_estimate(estimate), what="this run, again",
                                 afresh=lambda: prepare_out_dir(run, force=True, observer=PRINTED),
                                 standing=killed.run_id)
    except grants.GrantError:
        forced = None
    assert (forced is not None) is admitted
    lines = grants.read_billing(str(grant_path))
    [settled] = [line for line in lines if line.get("settles") == killed.id]
    assert (settled["run_id"], settled["usd"]) == (killed.run_id, pytest.approx(2.0))
    if not admitted:
        assert lineage_schema.load_lineage(run)["run_id"] == killed.run_id
        assert not backup_path(run).exists()
        assert grants.unsettled_reservations(lines) == []
        return
    assert forced.run_id != killed.run_id
    assert lineage_schema.load_lineage(run)["run_id"] == forced.run_id
    assert lineage_schema.load_lineage(backup_path(run))["run_id"] == killed.run_id
    _charge(run, 0.4)
    grant_gate.close(forced, PRINTED)
    lines = grants.read_billing(str(grant_path))
    assert grants.billed_usd(str(grant_path)) == pytest.approx(2.4)
    assert grants.unsettled_reservations(lines) == []
    assert sum(float(line["usd"]) for line in lines if not grants.is_reservation(line)
               and line["run_id"] == forced.run_id) == pytest.approx(0.4)


def test_a_pass_of_another_run_under_the_grant_is_settled_only_once_it_is_not_running(
        tmp_path):
    """Two runs share one grant. While the first holds its run's lock, its
    reservation stays unsettled against the second's gate; once its lock is free,
    the second's gate settles it at what the first's logs record."""
    from evenwhen.core.data import locked

    grant_path = _grant(tmp_path, ceiling=10.0)
    first, second = tmp_path / "runs" / "a", tmp_path / "runs" / "b"
    held = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=first,
                           estimate_report=_estimate(8.0), what="the first run")
    _charge(first, 1.0)
    with locked(first / ".run.lock"):
        with pytest.raises(grants.GrantError, match="needs a larger budget"):
            grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=second,
                            estimate_report=_estimate(3.0), what="the second run")
        assert held.id in {line["reserves"] for line in grants.unsettled_reservations(
            grants.read_billing(str(grant_path)))}
    admitted = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=second,
                               estimate_report=_estimate(3.0), what="the second run")
    lines = grants.read_billing(str(grant_path))
    [settled] = [line for line in lines if line.get("settles") == held.id]
    assert (settled["run_id"], settled["usd"]) == (held.run_id, pytest.approx(1.0))
    _charge(second, 2.0)
    grant_gate.close(admitted, PRINTED)
    assert grants.billed_usd(str(grant_path)) == pytest.approx(3.0)
    assert grants.unsettled_reservations(grants.read_billing(str(grant_path))) == []


def _without_ids(grant_path: Path) -> None:
    """The grant's ledger with each reservation marked provisional and carrying
    no id, and each line naming its run's directory as its stage."""
    bill = grants.bill_path(str(grant_path))
    lines = [json.loads(line) for line in bill.read_text().splitlines()]
    for line in lines:
        line["stage"] = line["out_dir"] = line.pop("run_dir")
        line["provisional"] = line.pop("reserves", None) is not None
    bill.write_text("".join(json.dumps(line) + "\n" for line in lines))


@pytest.mark.parametrize("replaced_by", ["a forced run's gate", "the next gate"])
def test_an_id_less_reservation_of_a_run_a_forced_run_replaces_is_settled(
        tmp_path, replaced_by):
    """A reservation marked provisional and written without an id, of a pass killed
    after spending $2: a forced run replacing it settles it by its stage
    name under the killed pass's own id, at what its logs record, whether
    its own gate does so or the next gate of the run, from the logs carried
    out beside it."""
    from evenwhen.core.data import prepare_out_dir

    grant_path = _grant(tmp_path, ceiling=10.0)
    run = tmp_path / "runs" / "pkg" / "r"
    killed = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                             estimate_report=_estimate(0.5), what="this run")
    _charge(run, 2.0)
    _without_ids(grant_path)
    if replaced_by == "a forced run's gate":
        forced = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                                 estimate_report=_estimate(0.5), what="this run, again",
                                 afresh=lambda: prepare_out_dir(run, force=True, observer=PRINTED),
                                 standing=killed.run_id)
    else:
        prepare_out_dir(run, force=True, observer=PRINTED)
        forced = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                                 estimate_report=_estimate(0.5), what="this run, again")
    lines = grants.read_billing(str(grant_path))
    [settled] = [line for line in lines if line.get("settles") == str(run.resolve())]
    assert (settled["run_id"], settled["usd"]) == (killed.run_id, pytest.approx(2.0))
    _charge(run, 0.4)
    grant_gate.close(forced, PRINTED)
    assert grants.billed_usd(str(grant_path)) == pytest.approx(2.4)
    assert grants.unsettled_reservations(grants.read_billing(str(grant_path))) == []


def test_a_forced_run_refuses_where_another_run_now_stands_in_its_directory(tmp_path):
    """The forced run looked at its directory and locked the run standing
    there; another run written there since is refused, before anything is
    written, and its reservation is left unsettled."""
    from evenwhen.core.data import prepare_out_dir

    grant_path = _grant(tmp_path, ceiling=10.0)
    run = tmp_path / "runs" / "pkg" / "r"
    other = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                            estimate_report=_estimate(0.5), what="this run")
    before = grants.read_billing(str(grant_path))
    with pytest.raises(grants.GrantError, match="written after this command started"):
        grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=run,
                        estimate_report=_estimate(0.5), what="this run, again",
                        afresh=lambda: prepare_out_dir(run, force=True, observer=PRINTED), standing=None)
    assert grants.read_billing(str(grant_path)) == before
    assert lineage_schema.load_lineage(run)["run_id"] == other.run_id


@pytest.mark.parametrize("lineage_text", [
    "not json", json.dumps({"schema": "evenwhen.lineage.v0", "run_id": "X"})])
def test_another_run_that_cannot_be_read_never_stops_a_gate(tmp_path, lineage_text):
    """A run under the grant, killed with its reservation open, whose lineage
    is now no lineage or another schema's: another run's gate leaves that
    reservation unsettled and decides."""
    grant_path = _grant(tmp_path, ceiling=10.0)
    first, second = tmp_path / "runs" / "a", tmp_path / "runs" / "b"
    killed = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=first,
                             estimate_report=_estimate(1.0), what="the first run")
    _charge(first, 0.5)
    (first / "lineage.json").write_text(lineage_text)
    admitted = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=second,
                               estimate_report=_estimate(1.0), what="the second run")
    held = {line["reserves"] for line in grants.unsettled_reservations(
        grants.read_billing(str(grant_path)))}
    assert held == {killed.id, admitted.id}


@pytest.mark.parametrize("forced_spent", [0.7, 0.0], ids=["forced-ended", "forced-going-on"])
def test_another_runs_lock_is_held_while_its_logs_are_read_and_let_go_before_writing(
        tmp_path, monkeypatch, forced_spent):
    """A gate reads a killed run's logs under that run's lock, so a forced
    run under no grant, which never waits on this grant's ledger, cannot
    replace the run while they are read: the killed pass is settled at what
    it spent, under its own id. The lock is let go before the ledger is
    written."""
    from evenwhen.core.data import locked, prepare_out_dir

    grant_path = _grant(tmp_path, ceiling=10.0)
    first, second = tmp_path / "runs" / "a", tmp_path / "runs" / "b"
    killed = grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=first,
                             estimate_report=_estimate(1.0), what="the first run")
    (first / ".run.lock").touch()
    _charge(first, 2.0)
    measured, append = grant_gate._measured, grants.append_billing
    forcing, writing = [], []

    def measuring(run, **kwargs):
        if run == first.resolve() and not kwargs.get("replaced") and not forcing:
            # A forced run under no grant, launched while the logs are read.
            try:
                with locked(first / ".run.lock", wait=False):
                    prepare_out_dir(first, force=True, observer=PRINTED)
                    lineage.record_run(out_dir=first)
                    _charge(first, forced_spent)
                    forcing.append("replaced the run")
            except BlockingIOError:
                forcing.append("refused")
        return measured(run, **kwargs)

    def appending(path, **line):
        if line.get("settles") == killed.id:
            writing.append(lineage.pass_working_on(first))
        return append(path, **line)

    monkeypatch.setattr(grant_gate, "_measured", measuring)
    monkeypatch.setattr(grant_gate.grants, "append_billing", appending)
    grant_gate.gate(observer=PRINTED, grant_path=str(grant_path), out_dir=second,
                    estimate_report=_estimate(1.0), what="the second run")
    assert forcing == ["refused"]
    assert writing == [False]
    [settled] = [line for line in grants.read_billing(str(grant_path))
                 if line.get("settles") == killed.id]
    assert (settled["run_id"], settled["usd"]) == (killed.run_id, pytest.approx(2.0))


def test_a_bill_line_whose_usd_cannot_be_read_is_an_error_not_a_refusal(tmp_path, capsys,
                                                                        monkeypatch):
    """A hand-edited ledger line is no refusal Evenwhen wrote: it is printed
    with its class and the hint to set EVENWHEN_DEBUG."""
    grant, run = _grant(tmp_path, ceiling=5.0), tmp_path / "run"
    opened = grant_gate.gate(observer=PRINTED, grant_path=str(grant), out_dir=run,
                             estimate_report=_estimate(0.1), what="the run")
    CallLog(run / "call_logs" / "judge.jsonl", truncate=False).record(call_record(
        stage="judge", unit_id="u", attempt=1, max_attempts=1, request=CallRequest("p"),
        status="accepted",
        completion=ProviderCompletion(output="{}", input_tokens=10, output_tokens=1,
                                      cache_miss_tokens=10, cache_hit_tokens=0,
                                      model="acme/x", latency_ms=1.0, charge_usd=0.2)))
    grant_gate.close(opened, PRINTED)
    bill = grants.bill_path(grant)
    lines = [json.loads(line) for line in bill.read_text().splitlines()]
    lines[-1]["usd"] = "0.2 usd"
    bill.write_text("".join(json.dumps(line) + "\n" for line in lines))

    def gated(args):
        grant_gate.gate(observer=PRINTED, grant_path=str(grant), out_dir=run, estimate_report=_estimate(0.1),
                        what="judging the run")

    parser = build_parser
    monkeypatch.setattr("evenwhen.cli.main.build_parser",
                        lambda *given: _dispatching("cost", parser(*given), gated))
    monkeypatch.delenv("EVENWHEN_DEBUG", raising=False)
    capsys.readouterr()
    assert main(["cost", str(run)]) == 1
    said = capsys.readouterr().err
    assert said.startswith("error: ValueError: could not convert string to float")
    assert "EVENWHEN_DEBUG=1" in said


def _dispatching(command, parser, func):
    """``parser`` with ``command`` dispatching to ``func``."""
    import argparse
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            action.choices[command].set_defaults(func=func)
    return parser


@pytest.mark.parametrize("ceiling, fits", [(1.0, True), (0.3001, False)])
def test_an_estimate_under_a_grant_says_what_the_grant_has_left_and_whether_the_run_fits(
        tmp_path, monkeypatch, ceiling, fits):
    """``run --estimate --budget`` says what the grant approved, what it has
    billed, the part a command not settled yet reserves, what it has left,
    and whether what the run would reserve fits; it writes nothing on the
    ledger and makes no call."""
    from deadline_run import command, package_of, price_and_shorten

    price_and_shorten(monkeypatch)
    grant_path = _grant(tmp_path, ceiling=ceiling)
    grants.append_billing(grant_path, usd=0.25, run_dir=tmp_path / "earlier", run_id="r1")
    grants.append_billing(grant_path, usd=0.05, run_dir=tmp_path / "working", run_id="r2",
                          reserves=True)
    bill = grants.bill_path(grant_path).read_bytes()
    out = tmp_path / "runs" / "next"
    priced = command(tmp_path, ["run", "--package", str(package_of(tmp_path)), "--out-dir",
                                str(out), "--agent-version", "desk-v1", "--brief-check-model", "none", "--second-pass-model", "none", "--estimate",
                                "--budget", str(grant_path)])
    assert priced["code"] in (0, None), priced["stderr"]
    printed = json.loads(priced["stdout"].splitlines()[-1])
    reserves = printed["estimate"]["cost_usd"]["usd_reserved"]
    assert printed["budget"] == {
        "path": str(grant_path), "approved_usd": ceiling, "billed_usd": 0.3,
        "reserved_open_usd": 0.05, "left_usd": round(ceiling - 0.3, 4),
        "reserves_usd": round(reserves, 4), "fits": fits}
    assert (reserves <= ceiling - 0.3) is fits
    said = priced["stderr"]
    assert (f"Budget: $0.3000 billed of ${ceiling:.4f} approved, ${ceiling - 0.3:.4f} left"
            in said)
    assert "$0.0500 of that is reserved by a command that hasn't finished" in said
    assert f"This run would reserve ${reserves:.4f}" in said
    assert ("that fits" if fits else "that doesn't fit") in said
    assert grants.bill_path(grant_path).read_bytes() == bill
    assert not out.exists()
