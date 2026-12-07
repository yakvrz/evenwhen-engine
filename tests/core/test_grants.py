"""The grant: the approved amount a paid command cites.

These cover the file — what this system will and will not accept as a
grant, and the arithmetic that reconciles a run against one. What a
paid command does with it (the launch refusal, the citation, the reservation and
its settling) is pinned in tests/jobs/test_grant_gate.py.

Every refusal is asserted on its reason, not just on the exception: a grant
that fails without naming what is wrong with it sends the payer
looking in the wrong place, which is exactly the failure a grant exists to
prevent."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from evenwhen.core import grants
from evenwhen.core.data import write_json_object


def _body(**over):
    base = dict(schema=grants.GRANT_SCHEMA, approved_usd=1.5,
                scope="the harvest run", approved_on="2026-08-01")
    base.update(over)
    return base


class LoadGrantTest(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def _write(self, body, name="run.budget.json"):
        path = self.dir / name
        if isinstance(body, str):
            path.write_text(body, encoding="utf-8")
        else:
            write_json_object(path, body)
        return path

    def test_a_well_formed_grant_loads_with_its_path(self):
        path = self._write(_body(note="approved in the thread"))
        grant = grants.load_grant(path)
        self.assertEqual(grant.approved_usd, 1.5)
        self.assertEqual(grant.scope, "the harvest run")
        self.assertEqual(grant.granted, "2026-08-01")
        self.assertEqual(grant.note, "approved in the thread")
        # The path travels on the grant so a run cites the file, not a copy of its
        # contents that later drifts from it.
        self.assertEqual(grant.path, str(path))

    def test_a_budget_of_the_earlier_schema_reads_with_its_date(self):
        grant = grants.load_grant(self._write({
            "schema": "evenwhen.grant.v3", "approved_usd": 1.5, "scope": "the harvest run",
            "granted": "2026-08-01"}))
        self.assertEqual(grant.granted, "2026-08-01")

    def test_a_ledger_under_the_earlier_name_goes_on_counting(self):
        path = self._write(_body())
        self.assertEqual(grants.bill_path(path).name, "run.budget.json.ledger.jsonl")
        earlier = self.dir / "run.budget.json.bill.jsonl"
        earlier.write_text("", encoding="utf-8")
        self.assertEqual(grants.bill_path(path), earlier)

    def test_the_citation_carries_the_ceiling_and_the_scope(self):
        grant = grants.load_grant(self._write(_body()))
        cited = grant.cite()
        self.assertEqual(cited["schema"], grants.GRANT_SCHEMA)
        self.assertEqual(cited["approved_usd"], 1.5)
        self.assertEqual(cited["scope"], "the harvest run")
        self.assertEqual(cited["granted"], "2026-08-01")
        self.assertNotIn("note", cited)  # absent, not null

    def test_a_missing_grant_names_the_file_and_the_command_that_writes_one(self):
        with self.assertRaises(grants.GrantError) as cm:
            grants.load_grant(self.dir / "absent.json")
        self.assertIn("no budget at", cm.exception.cli_text)
        self.assertIn("evenwhen budget", cm.exception.cli_text)

    def test_unparseable_json_is_refused_as_unreadable(self):
        with self.assertRaises(grants.GrantError) as cm:
            grants.load_grant(self._write("{not json"))
        self.assertIn("isn't readable as JSON", str(cm.exception))

    def test_a_foreign_schema_is_refused_by_name(self):
        with self.assertRaises(grants.GrantError) as cm:
            grants.load_grant(self._write(_body(schema="evenwhen.run_summary.v2")))
        self.assertIn(f"expected {grants.GRANT_SCHEMA!r}", str(cm.exception))

    def test_a_grant_whose_amount_is_forecast_usd_is_refused_saying_how_to_read_it(self):
        path = self._write({"schema": "evenwhen.grant.v2", "forecast_usd": 1.5,
                            "scope": "the harvest run", "approved_on": "2026-08-01"})
        with self.assertRaises(grants.GrantError) as cm:
            grants.load_grant(path)
        said = str(cm.exception)
        self.assertIn(f'set "schema" to "{grants.GRANT_SCHEMA}"', said)
        self.assertIn('rename "forecast_usd" to "approved_usd"', said)
        body = json.loads(path.read_text(encoding="utf-8"))
        body["schema"] = grants.GRANT_SCHEMA
        body["approved_usd"] = body.pop("forecast_usd")
        path.write_text(json.dumps(body), encoding="utf-8")
        self.assertEqual(grants.load_grant(path).approved_usd, 1.5)

    def test_a_non_numeric_ceiling_is_refused(self):
        with self.assertRaises(grants.GrantError) as cm:
            grants.load_grant(self._write(_body(approved_usd="1.50")))
        self.assertIn("no numeric approved_usd", str(cm.exception))

    def test_a_zero_or_negative_ceiling_authorizes_nothing(self):
        for ceiling in (0, -1.0):
            with self.subTest(ceiling=ceiling):
                with self.assertRaises(grants.GrantError) as cm:
                    grants.load_grant(self._write(_body(approved_usd=ceiling)))
                self.assertIn("has to be a finite number above zero", str(cm.exception))

    def test_a_ceiling_that_is_not_finite_authorizes_nothing(self):
        for ceiling in ("Infinity", "NaN"):
            with self.subTest(ceiling=ceiling):
                with self.assertRaises(grants.GrantError) as cm:
                    grants.load_grant(self._write(
                        json.dumps(_body(approved_usd=float(ceiling)))))
                self.assertIn("has to be a finite number above zero", str(cm.exception))

    def test_an_empty_scope_is_refused_because_nothing_else_says_what_it_covers(self):
        with self.assertRaises(grants.GrantError) as cm:
            grants.load_grant(self._write(_body(scope="   ")))
        self.assertIn("has no scope", str(cm.exception))

    def test_a_date_in_any_other_spelling_is_refused(self):
        with self.assertRaises(grants.GrantError) as cm:
            grants.load_grant(self._write(_body(approved_on="Aug 1 2026")))
        self.assertIn("YYYY-MM-DD", str(cm.exception))

    def test_a_date_the_calendar_does_not_have_is_refused(self):
        for granted in ("2026-13-45", "2026-02-30"):
            with self.subTest(granted=granted):
                with self.assertRaises(grants.GrantError) as cm:
                    grants.load_grant(self._write(_body(approved_on=granted)))
                self.assertIn("YYYY-MM-DD", str(cm.exception))

    def test_a_json_array_is_not_a_grant(self):
        with self.assertRaises(grants.GrantError) as cm:
            grants.load_grant(self._write("[]"))
        self.assertIn("is one object", str(cm.exception))


class MintGrantTest(unittest.TestCase):
    def test_a_minted_grant_is_one_this_reader_accepts(self):
        # The minter checks its fields with the loader's own code, so the command that
        # writes a grant cannot write one `run --budget` will refuse.
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "g.json"
            body = grants.mint_grant(
                approved_usd=0.75, scope="one refill run", granted="2026-08-01")
            write_json_object(path, body)
            grant = grants.load_grant(path)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), body)
        self.assertEqual(grant.approved_usd, 0.75)
        self.assertEqual(grant.scope, "one refill run")

    def test_minting_refuses_the_same_things_loading_does(self):
        with self.assertRaises(grants.GrantError) as cm:
            grants.mint_grant(approved_usd=0.0, scope="anything", granted="2026-08-01")
        self.assertIn("has to be a finite number above zero", str(cm.exception))
        with self.assertRaises(grants.GrantError):
            grants.mint_grant(approved_usd=float("inf"), scope="anything", granted="2026-08-01")
        with self.assertRaises(grants.GrantError):
            grants.mint_grant(approved_usd=1.0, scope="anything", granted="2026-13-45")


class ReconcileTest(unittest.TestCase):
    def _grant(self, ceiling=1.0):
        return grants.Grant(approved_usd=ceiling, scope="the run", granted="2026-08-01",
                            path="/tmp/g.json")

    def test_measured_plus_pending_is_what_the_ceiling_is_checked_against(self):
        r = grants.reconcile(self._grant(1.0), measured_usd=0.4624, estimate_usd=0.11)
        self.assertAlmostEqual(r.total_usd, 0.5724)
        self.assertAlmostEqual(r.remaining_usd, 0.4276)
        self.assertFalse(r.needs_reapproval)

    def test_the_sum_no_single_gate_can_see_is_what_trips_it(self):
        # Each run's own share is small and passes on its own; only the sum exceeds
        # the ceiling.
        r = grants.reconcile(self._grant(0.25), measured_usd=0.24, estimate_usd=0.05)
        self.assertTrue(r.needs_reapproval)
        self.assertAlmostEqual(r.remaining_usd, -0.04)

    def test_an_approved_displayed_total_ignores_hidden_rate_tails(self):
        r = grants.reconcile(self._grant(0.94), measured_usd=0.53870001, estimate_usd=0.4013)
        self.assertFalse(r.needs_reapproval)
        self.assertEqual(r.total_usd, 0.94)
        self.assertEqual(r.remaining_usd, 0.0)

    def test_an_excess_at_the_approval_precision_still_requires_reapproval(self):
        r = grants.reconcile(self._grant(0.94), measured_usd=0.53875, estimate_usd=0.4013)
        self.assertTrue(r.needs_reapproval)

    def test_the_rendered_line_states_both_numbers_and_the_scope(self):
        line = grants.render(
            grants.reconcile(self._grant(1.0), measured_usd=0.5, estimate_usd=0.25),
            what="this judging")
        self.assertIn("$0.5000 billed", line)
        self.assertIn("$1.0000 approved", line)
        self.assertIn("the run", line)
        self.assertIn("This judging reserves $0.2500 (the estimate's usd_reserved), $0.7500 in total",
                      line)
        self.assertIn("$0.2500 would remain", line)
        self.assertNotIn("forecast", line.lower())

    def test_an_exceeded_line_names_the_remainder_and_that_the_spend_stops(self):
        line = grants.render(
            grants.reconcile(self._grant(0.25), measured_usd=0.24, estimate_usd=0.05),
            what="this judging")
        self.assertIn("$0.0100 remains", line)
        self.assertIn("needs a budget with $0.0400 more", line)
        self.assertIn("This command won't run", line)

    def test_the_remainder_shrinks_by_the_billed_figure_alone(self):
        """The running budget a paid command gates against: the approved amount less
        what the run has billed, untouched by this command's estimate. `remaining_usd`
        answers the other question — what would be left once this stage has spent."""
        before = grants.reconcile(self._grant(1.0), measured_usd=0.0, estimate_usd=0.30)
        after = grants.reconcile(self._grant(1.0), measured_usd=0.28, estimate_usd=0.30)
        self.assertEqual(before.budget_remaining_usd, 1.0)
        self.assertEqual(after.budget_remaining_usd, 0.72)
        self.assertEqual(after.remaining_usd, 0.42)
        # A stage whose own estimate fits the remainder runs; one that does not, stops.
        self.assertFalse(after.needs_reapproval)
        self.assertTrue(
            grants.reconcile(
                self._grant(1.0), measured_usd=0.90, estimate_usd=0.30).needs_reapproval)

    def test_the_written_reconciliation_keeps_the_measurement_and_the_projection_apart(self):
        written = grants.reconcile(
            self._grant(1.0), measured_usd=0.4624, estimate_usd=0.0).to_dict()
        self.assertEqual(written, {"approved_usd": 1.0, "measured_usd": 0.4624,
                                   "unitemized_usd": 0.0, "remaining_usd": 0.5376,
                                   "needs_reapproval": False})


class BillTest(unittest.TestCase):
    """The grant's append-only ledger the gate reads instead of scanning finished work.

    The arithmetic is the whole mechanism: a reservation counts against the
    approved amount at its estimate from the moment a command is launched, and
    stops counting the moment a measured line settles it. That is what lets two
    stages start at the same time without either of them reading a figure that
    leaves the other's spend out."""

    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.grant = Path(self._tmp.name) / "battery.budget.json"
        write_json_object(
            self.grant,
            grants.mint_grant(approved_usd=1.0, scope="one battery", granted="2026-08-06"),
        )

    def tearDown(self):
        self._tmp.cleanup()

    def test_a_grant_with_no_bill_reports_none_not_zero(self):
        """`None` sends the caller to the run-root scan; `0.0` would claim a grant
        that has spent money has spent none."""
        self.assertIsNone(grants.billed_usd(self.grant))
        self.assertIsNone(grants.read_billing(self.grant))

    def test_the_bill_lives_beside_the_grant_it_bills_and_its_lock_is_hidden(self):
        grants.append_billing(self.grant, run_dir="0:draft", usd=0.02)
        self.assertTrue(grants.bill_path(self.grant).is_file())
        self.assertEqual(grants.bill_path(self.grant).parent, self.grant.parent)
        with grants.bill_lock(self.grant):
            pass
        self.assertEqual(sorted(path.name for path in self.grant.parent.iterdir()),
                         [".battery.budget.json.ledger.jsonl.lock", "battery.budget.json",
                          "battery.budget.json.ledger.jsonl"])

    def test_measured_lines_sum(self):
        grants.append_billing(self.grant, usd=0.02, run_dir="/runs/a/01")
        grants.append_billing(self.grant, usd=0.03, run_dir="/runs/b/01")
        self.assertAlmostEqual(grants.billed_usd(self.grant), 0.05, places=6)

    def _unsettled(self, stage: str) -> bool:
        lines = grants.read_billing(self.grant) or []
        return any(line.get("run_dir") == stage
                   for line in grants.unsettled_reservations(lines))

    def test_a_reservation_counts_at_its_upper_until_a_measured_line_settles_it(self):
        held = grants.append_billing(self.grant, run_dir="0:draft", usd=0.40, reserves=True)
        self.assertAlmostEqual(grants.billed_usd(self.grant), 0.40, places=6)
        self.assertTrue(self._unsettled("0:draft"))

        grants.append_billing(self.grant, usd=0.11, run_dir="/runs/a/01",
                              settles=held["reserves"])
        # The estimate stops counting; the measurement takes its place.
        self.assertAlmostEqual(grants.billed_usd(self.grant), 0.11, places=6)
        self.assertFalse(self._unsettled("0:draft"))

    def test_two_reservations_are_both_held_and_settle_independently(self):
        grants.append_billing(self.grant, run_dir="0:draft", usd=0.30, reserves=True)
        second = grants.append_billing(self.grant, run_dir="1:draft", usd=0.30, reserves=True)
        self.assertAlmostEqual(grants.billed_usd(self.grant), 0.60, places=6)

        grants.append_billing(self.grant, run_dir="1:draft", usd=0.05,
                              settles=second["reserves"])
        self.assertAlmostEqual(grants.billed_usd(self.grant), 0.35, places=6)

    def test_a_settle_closes_the_reservation_it_names_and_no_other(self):
        """Two reservations of one run: a settle naming the second leaves
        the first unsettled, and a second settle naming the same one closes
        nothing more, so a later reservation of the run stays unsettled."""
        first = grants.append_billing(self.grant, run_dir="r", usd=6.0, reserves=True)
        second = grants.append_billing(self.grant, run_dir="r", usd=3.0, reserves=True)
        grants.append_billing(self.grant, run_dir="r", usd=1.0, settles=second["reserves"])
        grants.append_billing(self.grant, run_dir="r", usd=0.0, settles=second["reserves"])
        later = grants.append_billing(self.grant, run_dir="r", usd=4.0, reserves=True)
        open_ = grants.unsettled_reservations(grants.read_billing(self.grant))
        self.assertEqual([line["reserves"] for line in open_],
                         [first["reserves"], later["reserves"]])
        self.assertAlmostEqual(grants.billed_usd(self.grant), 11.0, places=6)

    def test_a_bill_whose_reservations_carry_no_id_pairs_its_settles_by_stage(self):
        """A reservation marked provisional with no id is settled by count per
        stage: each settle naming a stage closes one of that stage's
        reservations, oldest first."""
        lines = [{"stage": "r", "usd": 6.0, "provisional": True},
                 {"stage": "r", "usd": 3.0, "provisional": True},
                 {"stage": "r", "usd": 1.0, "provisional": False, "settles": "r"},
                 {"stage": "s", "usd": 2.0, "provisional": True}]
        grants.bill_path(self.grant).write_text(
            "".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
        open_ = grants.unsettled_reservations(grants.read_billing(self.grant))
        self.assertEqual([(line["stage"], line["usd"]) for line in open_],
                         [("r", 3.0), ("s", 2.0)])
        self.assertAlmostEqual(grants.billed_usd(self.grant), 6.0, places=6)

    def test_an_unsettled_reservation_keeps_counting(self):
        """A command that died counts at its estimate rather than being
        forgotten — the conservative direction, chosen deliberately."""
        grants.append_billing(self.grant, run_dir="0:draft", usd=0.40, reserves=True)
        settled = grants.append_billing(self.grant, run_dir="1:draft", usd=0.30,
                                        reserves=True)
        grants.append_billing(self.grant, run_dir="1:draft", usd=0.05,
                              settles=settled["reserves"])
        self.assertAlmostEqual(grants.billed_usd(self.grant), 0.45, places=6)

    def test_every_line_records_when_and_what(self):
        line = grants.append_billing(
            self.grant, usd=0.0225, run_dir="/runs/a/01_author")
        written = grants.read_billing(self.grant)
        self.assertEqual(written, [line])
        self.assertEqual(set(written[0]), {"run_dir", "usd", "recorded_at"})
        self.assertEqual(written[0]["run_dir"], "/runs/a/01_author")
        self.assertEqual(written[0]["usd"], 0.0225)
        self.assertFalse(grants.is_reservation(written[0]))

    def test_appends_from_many_threads_all_land(self):
        """One line, one write: the property the ledger's honesty rests on."""
        import threading

        def append(index: int) -> None:
            grants.append_billing(self.grant, run_dir=f"{index}:draft", usd=0.001)

        threads = [threading.Thread(target=append, args=(i,)) for i in range(40)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(grants.read_billing(self.grant)), 40)
        self.assertAlmostEqual(grants.billed_usd(self.grant), 0.04, places=6)

    def test_a_bill_of_provisional_lines_is_read_as_the_lines_it_holds(self):
        """A ledger whose reservations are marked provisional, each with its id
        in `reservation` and its run's directory in `out_dir` and `stage`,
        is read as reservations and settlements of those runs, and takes new
        lines after them."""
        lines = [{"stage": "/runs/a/01", "out_dir": "/runs/a/01", "run_id": "A",
                  "usd": 0.4, "provisional": True, "reservation": "r1"},
                 {"stage": "/runs/a/01", "out_dir": "/runs/a/01", "run_id": "A",
                  "usd": 0.1, "provisional": False, "settles": "r1"},
                 {"stage": "/runs/b/01", "out_dir": "/runs/b/01", "run_id": "B",
                  "usd": 0.3, "provisional": True, "reservation": "r2"},
                 {"stage": "/runs/c/01", "out_dir": "/runs/c/01",
                  "backfilled_from": "/runs/c/01", "run_id": "C", "usd": 0.05,
                  "provisional": False}]
        grants.bill_path(self.grant).write_text(
            "".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
        read = grants.read_billing(self.grant)
        self.assertEqual([(line.get("reserves"), line.get("settles"), line["run_dir"])
                          for line in read],
                         [("r1", None, "/runs/a/01"), (None, "r1", "/runs/a/01"),
                          ("r2", None, "/runs/b/01"), (None, None, "/runs/c/01")])
        self.assertEqual([line["reserves"] for line in grants.unsettled_reservations(read)],
                         ["r2"])
        self.assertAlmostEqual(grants.billed_usd(self.grant), 0.45, places=6)
        grants.append_billing(self.grant, run_dir="/runs/b/01", run_id="B", usd=0.2,
                              settles="r2")
        self.assertAlmostEqual(grants.billed_usd(self.grant), 0.35, places=6)

    def test_a_bill_line_that_is_not_json_refuses_rather_than_undercounting(self):
        grants.append_billing(self.grant, run_dir="0:draft", usd=0.02)
        with grants.bill_path(self.grant).open("a", encoding="utf-8") as handle:
            handle.write("not json\n")
        with self.assertRaises(grants.GrantError):
            grants.billed_usd(self.grant)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
