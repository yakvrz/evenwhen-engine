"""The most a command may spend, ``--max-cost``: ``run`` and ``judge`` need one unless they only
estimate, refuse to start where the estimate's upper bound is above it, and stop once what they
have spent reaches it (`runs/spending.py`). Every model is scripted."""
from __future__ import annotations

import contextlib
import io
import json

import order_desk_run as desk
from deadline_run import command, package_of, play, price_and_shorten
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import AGENT_STAGE, CALL_RECORD_SCHEMA, COUNTERPART_STAGE
from evenwhen.runs.spending import Spending
from order_desk_run import Customer


def _logged(run, stage, *charges, partial=False):
    """Rows of ``stage``'s call log in ``run``, one a call charged each of ``charges``, and,
    where ``partial``, a row still being written."""
    log = run / "call_logs" / f"{stage}.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    rows = "".join(json.dumps({"schema": CALL_RECORD_SCHEMA, "model": "acme/unpriced",
                               "input_tokens": 10, "output_tokens": 5, "charge_usd": usd}) + "\n"
                   for usd in charges)
    with log.open("a", encoding="utf-8") as held:
        held.write(rows + ('{"schema": "' if partial else ""))


def test_spending_counts_the_calls_made_since_it_began_and_never_the_agents(tmp_path):
    run = tmp_path / "run"
    _logged(run, COUNTERPART_STAGE, 0.5)
    spending = Spending(run, 1.0)
    assert spending.spent() == 0 and spending.reached() is None
    _logged(run, COUNTERPART_STAGE, 0.25, partial=True)
    _logged(run, AGENT_STAGE, 5.0)
    assert spending.spent() == 0.25 and spending.reached() is None
    _logged(run, "judge", 0.75)
    assert spending.spent() == 1.0
    assert spending.reached() == "it spent $1.0000, reaching its limit of $1"


def test_spending_asks_the_callers_reason_to_stop_first(tmp_path):
    run = tmp_path / "run"
    _logged(run, COUNTERPART_STAGE)
    spending = Spending(run, 0.1)
    assert spending.after(lambda: "asked to stop")() == "asked to stop"
    assert spending.after(None)() is None
    _logged(run, COUNTERPART_STAGE, 0.2)
    assert spending.after(lambda: None)() == "it spent $0.2000, reaching its limit of $0.1"


def test_a_command_that_would_spend_needs_a_limit_and_an_estimate_does_not(tmp_path):
    package = package_of(tmp_path)
    out = desk.runs_of(tmp_path) / "unlimited"
    for argv in (["run", "--package", str(package), "--out-dir", str(out),
                  "--agent-version", "desk-v1"],
                 ["judge", "--package", str(package), "--run", str(out)]):
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            code = desk.exited([*argv, *desk.profiled(tmp_path)])
        assert code not in (0, None)
        assert (f"{argv[0]} needs --max-cost USD, the most it may spend, or --estimate to see "
                f"what it would cost first") in f"{code}{said.getvalue()}"
    assert not out.exists()
    estimated = command(tmp_path, ["run", "--package", str(package), "--out-dir", str(out),
                                   "--per-scenario", "4", "--estimate", "--json"])
    assert estimated["code"] in (0, None), estimated["stderr"]
    assert not out.exists()


def test_a_run_its_estimate_could_cost_more_than_its_limit_is_not_started(tmp_path):
    out = desk.runs_of(tmp_path) / "refused"
    customer = Customer()
    refused = play(tmp_path, out, "--max-cost", "0.01", customer=customer)
    assert refused["code"] == 1
    assert "above --max-cost 0.01, so nothing was started" in refused["stderr"]
    assert "raise --max-cost to" in refused["stderr"]
    assert customer.prompts == []
    assert not out.exists() or not any(out.iterdir())


class _Dear(Customer):
    """The customer, each of its calls billing a dollar."""

    def complete_with_metadata(self, prompt, *, system, session=None, cached_prefix=0):
        drawn = super().complete_with_metadata(prompt, system=system, session=session)
        return ProviderCompletion(output=drawn.output, model=self.model,
                                  input_tokens=5_000_000, output_tokens=10)


def test_a_run_stops_once_what_it_spent_reaches_its_limit(tmp_path, monkeypatch):
    price_and_shorten(monkeypatch)
    out = desk.runs_of(tmp_path) / "stopped"
    priced = command(tmp_path, ["run", "--package", str(package_of(tmp_path)), "--out-dir",
                                str(out), "--per-scenario", "4", "--estimate", "--json"])
    high = json.loads(priced["stdout"])["estimate"]["cost_usd"]["usd_reserved"]
    limit = f"{high + 2:.2f}"
    customer = _Dear()
    stopped = play(tmp_path, out, "--max-cost", limit, customer=customer)
    assert stopped["code"] == 1, stopped["stderr"]
    printed = json.loads(stopped["stdout"].splitlines()[-1])
    cancelled = printed["run_summary"]["cancelled"]
    assert cancelled["during"] == "playing" and cancelled["not_played"] > 0
    assert cancelled["reason"].endswith(f"reaching its limit of ${float(limit):g}")
    # Played one conversation at a time, it stops at the first call after the limit is reached.
    assert float(limit) <= printed["cost"]["usd"] < float(limit) + 1.01
    assert len(customer.prompts) == printed["cost"]["calls"]
    assert "nothing was judged" in stopped["stderr"]
    assert not (out / "report.json").exists()
