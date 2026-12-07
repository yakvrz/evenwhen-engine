"""A customer's copy of a judged run leaves out what its model calls cost, and nothing else a
customer reads: the export of a scripted run played under a budget, its judge's calls charged by
the provider, passes its own ``check.py`` in a fresh interpreter, which names what it was not
given, and neither it nor the customer's report and its rendering holds a field that states a
model cost, or any of the run's cost figures as text. The lab's own export of the same run keeps
them. The customer's copy of everything else a job gives of the run, its comparison, its
calibration and validation, its causes page, its results page, its labelling page, its
approval, its summary and its recheck, holds no model cost either; and each names the run and the
package by the names the caller gives them and never by a path of the machine, and names no form
of a command. The results page and the report beside it, compared with an earlier version and read
through a second pass, say in words which runs and settings their figures rest on."""
from __future__ import annotations

import dataclasses
import html
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

import order_desk_run as desk
from collected import Collected
from evenwhen.core.completion import ProviderCompletion
from evenwhen.episodes.reported_system import NO_SPANS_EXPORTED, NO_SPANS_EXPORTED_TO_A_CUSTOMER
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.jobs import in_process, reading_pages
from evenwhen.jobs.approve import ApproveRequest, approve
from evenwhen.jobs.calibrate import CalibrateRequest, calibrate
from evenwhen.jobs.compare import CompareRequest, compare
from evenwhen.jobs.export import ExportRequest, export
from evenwhen.jobs.label import ChooseRequest, PairChoice, choose_pairs
from evenwhen.jobs.recheck import RecheckRequest, recheck
from evenwhen.jobs.report import ReportRequest, write_report
from evenwhen.jobs.show import ShowRequest, show
from evenwhen.package.loader import load
from evenwhen.runs.withheld import CustomerCopy
from order_desk import Judge
from test_the_second_pass import SECOND_PASS, STRONGER, _played

#: The scripted models' rates, so the run's calls are priced.
RATES = "scripted-customer=0.2,0.02,0.9;scripted-judge=0.2,0.02,1.2"
#: What the provider says it charged for each of the judge's calls, and what the charge is made
#: of: figures no other number in the run comes to.
CHARGED = {"charge_usd": 0.00731913, "cost_usd": 0.00694127, "is_byok": False,
           "upstream_cost_usd": 0.00037786}

#: Each field of a call record that states a model cost.
CALL_RECORD_COST = {"charge_usd", "cost_usd", "upstream_cost_usd", "is_byok"}
#: Each field of a run's cost that states money, in the report's and the lineage's ``cost``, and
#: in each of its lines.
COST_TOTALS = {"usd", "why", "billed_from", "earlier_usd"}
COST_LINE = {"usd", "why", "billed_from"}
COST_LINES = ("simulated_user", "transcriber", "agent")


class Charged(Judge):
    """The scripted judge, each of its calls charged by the provider."""

    def complete_with_metadata(self, page: str, **given: Any) -> ProviderCompletion:
        return dataclasses.replace(super().complete_with_metadata(page, **given), **CHARGED)


@pytest.fixture(scope="module")
def copies(tmp_path_factory) -> dict[str, Path]:
    """The scripted order desk, played and judged under a budget, its cost written by `cost`;
    and its export and its report, each as the lab keeps it and as a customer reads it."""
    tmp_path = tmp_path_factory.mktemp("customer")
    out = desk.runs_of(tmp_path) / "judged"
    budget = tmp_path / "run.budget.json"
    with mock.patch.dict(os.environ, {"EVENWHEN_MODEL_RATES": RATES}):
        desk.printed(["budget", "--out", str(budget), "--approved-usd", "5",
                      "--scope", "one run of the order desk", "--approved-on", "2026-10-01"])
        played = desk.run(tmp_path, out, the_judge=Charged(*desk.judge().script),
                          extra=("--budget", str(budget)))
        assert desk.exited(["cost", str(out)]) in (0, None)
        found = {}
        for name, customer in (("lab", False), ("customer", True)):
            found[f"{name}_export"] = tmp_path / f"{name}-record"
            export(ExportRequest(run=str(out), out=str(found[f"{name}_export"]),
                                 observer=Collected(), package=str(played["package"]),
                                 customer=customer))
            found[f"{name}_report"] = tmp_path / f"{name}-report"
            write_report(ReportRequest(run=str(out), out=str(found[f"{name}_report"]),
                                       observer=Collected(),
                                       customer=CustomerCopy() if customer else None))
    return {"run": out, "package": played["package"], **found}


def _checked(record: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", "-S", str(record / "check.py")],
                          capture_output=True, text=True, cwd=record.parent, timeout=120)


def _rows(path: Path) -> Iterator[dict[str, Any]]:
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            yield json.loads(line)


def _costs_named(path: Path) -> list[str]:
    """Each field of the file at ``path`` that states a model cost, by where it is."""
    if path.name.endswith(".jsonl"):
        return [f"{path.name}: {field}" for row in _rows(path)
                for field in CALL_RECORD_COST & set(row)]
    held = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(held, dict):
        return []
    found = [f"{path.name}: grant"] if "grant" in held else []
    estimate = (held.get("config") or {}).get("estimate") or {}
    found += [f"{path.name}: config.estimate.{key}" for key in estimate
              if key not in ("price", "conversations")]
    cost = held.get("cost") or {}
    found += [f"{path.name}: cost.{field}" for field in COST_TOTALS & set(cost)]
    lines = [*(("models[]", one) for one in cost.get("models") or ()),
             *((name, cost[name]) for name in COST_LINES if isinstance(cost.get(name), dict)),
             *(("conversations[].agent", one["agent"]) for one in held.get("conversations") or ()
               if isinstance(one.get("agent"), dict))]
    return found + [f"{path.name}: {where}.{field}" for where, line in lines
                    for field in COST_LINE & set(line)]


def _figures(run: Path) -> set[str]:
    """The run's cost figures as text, as JSON holds them and as a page shows them: every
    non-zero amount in its report's and its lineage's cost, its lineage's budget and estimate,
    and its call logs' charges; but those its estimate's price states as what the models will
    be charged, which is the customer's to see."""
    report = json.loads((run / "report.json").read_text(encoding="utf-8"))
    lineage = json.loads((run / "lineage.json").read_text(encoding="utf-8"))
    estimate = {key: value for key, value in lineage["config"]["estimate"].items()
                if key not in ("price", "conversations")}
    amounts = {value for held in (report["cost"], lineage["cost"], lineage["grant"], estimate)
               for value in _numbers(held)}
    amounts |= {row[field] for log in (run / "call_logs").glob("*.jsonl") for row in _rows(log)
                for field in ("charge_usd", "cost_usd", "upstream_cost_usd")
                if isinstance(row.get(field), float)}
    charged = set(_numbers(lineage["config"]["estimate"]["price"].get("models") or {}))
    amounts = {value for value in amounts if value and value != 5.0 and value not in charged}
    assert len(amounts) >= 5, amounts
    return {str(value) for value in amounts} | {f"${value:.4f}" for value in amounts}


def _numbers(value: Any) -> Iterator[float]:
    if isinstance(value, dict):
        for key, one in value.items():
            if "usd" in key or key == "billed_from" or isinstance(one, (dict, list)):
                yield from _numbers(one)
    elif isinstance(value, list):
        for one in value:
            yield from _numbers(one)
    elif isinstance(value, float):
        yield value


def _files(folder: Path) -> list[Path]:
    return sorted(path for path in folder.rglob("*") if path.is_file())


def test_the_lab_keeps_the_model_cost(copies):
    """The run and the lab's export and report of it state the model cost, so the checks below
    have something to find."""
    assert _costs_named(copies["run"] / "report.json")
    assert _costs_named(copies["run"] / "lineage.json")
    assert _costs_named(copies["run"] / "call_logs" / "judge.jsonl")
    assert "Model cost" in (copies["run"] / "report.md").read_text(encoding="utf-8")
    lab = json.loads((copies["lab_export"] / "manifest.json").read_text(encoding="utf-8"))
    assert lab["withheld"] == {}
    assert any(_costs_named(path) for path in _files(copies["lab_export"] / "run")
               if path.suffix in (".json", ".jsonl"))


def test_a_customers_export_passes_its_own_check_and_says_what_it_leaves_out(copies):
    checked = _checked(copies["customer_export"])
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert "check: all checks passed" in checked.stdout
    assert "this record leaves out" in checked.stdout
    assert "run/call_logs" not in checked.stdout
    manifest = json.loads((copies["customer_export"] / "manifest.json").read_text(
        encoding="utf-8"))
    assert set(manifest["withheld"]) >= {"run/report.json", "run/report.md", "run/lineage.json"}
    assert "call_logs/judge.jsonl" in manifest["files_left_out"]
    assert not {"costs.json", "costs.md", "billed.jsonl", "pass_estimates.jsonl"} & {
        path.name for path in _files(copies["customer_export"])}


def test_a_customers_export_says_what_its_check_cant_establish_without_a_command(copies):
    """The lab's export names the commands that work a code check out again and that gave the
    manifest's sha256; a customer's says the same without them, in its check's output and its
    README."""
    lab, customer = _checked(copies["lab_export"]), _checked(copies["customer_export"])
    assert "`evenwhen recheck`" in lab.stdout and "`evenwhen export` printed" in lab.stdout
    assert "which needs Evenwhen. Here" in customer.stdout
    assert "the one given when the export was made" in customer.stdout
    readme = (copies["customer_export"] / "README.md").read_text(encoding="utf-8")
    assert "`evenwhen export` printed" in (copies["lab_export"] / "README.md").read_text(
        encoding="utf-8")
    for text in (customer.stdout, readme):
        assert not COMMAND_LINE.search(text), COMMAND_LINE.search(text).group(0)


def test_a_customers_export_holds_no_model_cost_by_name(copies):
    named = [found for path in _files(copies["customer_export"])
             if path.suffix in (".json", ".jsonl") and path.name != "manifest.json"
             for found in _costs_named(path)]
    assert not named, named


def test_a_customers_export_and_report_hold_none_of_the_runs_cost_figures(copies):
    figures = _figures(copies["run"])
    lab = "\n".join(path.read_text(encoding="utf-8") for path in
                    (copies["run"] / "report.json", copies["run"] / "report.md"))
    assert any(figure in lab for figure in figures)
    for folder in (copies["customer_export"], copies["customer_report"]):
        for path in _files(folder):
            if path.suffix in (".json", ".jsonl", ".md", ".html"):
                text = path.read_text(encoding="utf-8")
                found = sorted(figure for figure in figures if figure in text)
                assert not found, f"{path} holds {found}"


def test_a_customers_report_is_the_report_without_its_model_cost_or_a_command(copies):
    """The customer's report is the lab's but for its model cost, the package named by its name
    where the caller gives the package none, and the reason no model is known worded without an
    option of a command; its rendering says all the lab's does that names no command or model
    cost, in the same order, the lab's commands to reproduce the run aside."""
    report = json.loads((copies["customer_report"] / "report.json").read_text(encoding="utf-8"))
    assert not _costs_named(copies["customer_report"] / "report.json")
    lab = json.loads((copies["run"] / "report.json").read_text(encoding="utf-8"))
    assert lab["system_under_test"]["why"] == NO_SPANS_EXPORTED
    assert report["system_under_test"]["why"] == NO_SPANS_EXPORTED_TO_A_CUSTOMER
    assert report["package"]["path"] == lab["package_name"]
    left_as_is = ("cost", "system_under_test", "package")
    assert {key: value for key, value in report.items() if key not in left_as_is} == {
        key: value for key, value in lab.items() if key not in left_as_is}
    assert report["charges"] == lab["charges"]
    assert report["cost"]["calls"] == lab["cost"]["calls"]
    rendered = (copies["customer_report"] / "report.md").read_text(encoding="utf-8").splitlines()
    lab = (copies["run"] / "report.md").read_text(encoding="utf-8")
    kept = [line for line in re.sub(r"```bash\n.*?```\n", "", lab, flags=re.S).splitlines()
            if not line.startswith(("| Model cost |", "| Package |"))
            and not COMMAND_LINE.search(line) and not OPTION.search(line)]
    shown = iter(rendered)
    assert [line for line in kept if line not in shown] == []
    assert "report.json" not in {path.name for path in _files(copies["lab_report"])}


#: The names a caller gives the runs, the folder they are found under and the package.
NAMES = {"run": "the judged run", "second": "the second run", "runs": "the runs",
         "package": "the order desk", "out": "the output"}
#: A form of a command, as a text that tells its reader to run one names it.
COMMAND = re.compile(r"`evenwhen |evenwhen [a-z]+ --|`--[a-z]")
#: A command line, as a page or a report shows one.
COMMAND_LINE = re.compile(r"\bevenwhen [a-z]")
#: A command shown for its reader to copy: a line that starts with one.
SHOWN = re.compile(r"^evenwhen [a-z]", re.M)
#: An option of a command: two hyphens and a word, not a variable of the page's style.
OPTION = re.compile(r"(?<![\w(-])--[a-z]")
#: The folder the results page and the report beside it are written to.
PAGE = "page"


@pytest.fixture(scope="module")
def given(copies, tmp_path_factory) -> dict[str, Any]:
    """Every job's customer's copy of the run: what each returned, and the folder each wrote
    into, beside the lab's own calibration; and the folder the jobs worked in."""
    tmp_path = tmp_path_factory.mktemp("given")
    run, package = copies["run"], copies["package"]
    second = run.parent / "second"
    with mock.patch.dict(os.environ, {"EVENWHEN_MODEL_RATES": RATES}):
        desk.run(tmp_path, second, package_dir=package, the_judge=Charged(*desk.judge().script))
    out = tmp_path / "out"
    paths = {"run": run, "second": second, "runs": run.parent, "package": package, "out": out}
    customer = CustomerCopy({str(paths[key]): name for key, name in NAMES.items()})
    returned: list[Any] = []
    for form in ({}, {"paired": True}, {"new": True}):
        compared = compare(CompareRequest(left=str(run), right=str(second), observer=Collected(),
                                          out_dir=str(out / f"compared{len(returned)}"),
                                          customer=customer, **form))
        returned += [compared.comparison, compared.rendered, list(compared.regressions)]
    compared = compare(CompareRequest(left=str(run), right=None, reliability=True,
                                      observer=Collected(), customer=customer))
    returned += [compared.comparison, compared.rendered]
    calibrated = {}
    for name, copy in (("lab", None), ("customer", customer)):
        calibrated[name] = calibrate(CalibrateRequest(judging_cost=in_process.judging_took,
            runs=[str(run), str(second)], package=str(package), tables=[],
            records=PackageRecords.beside(package), observer=Collected(),
            causes_page=str(out / f"{name}-causes.html") if copy else None, customer=copy))
    held = calibrated["customer"]
    returned += [held.measured, held.figures, held.validated, held.untested, held.rendered,
                 held.validation]
    returned.append(write_report(ReportRequest(run=str(run), out=str(out / PAGE),
                                               observer=Collected(), customer=customer)))
    returned.append(choose_pairs(ChooseRequest(reading_pages=reading_pages.written,
        package=str(package), runs=[str(run)], table=out / "labels.jsonl",
        observer=Collected(), choice=PairChoice(every=True), out=str(out / "labelling"),
        customer=customer)))
    sha256 = load(package, with_dry_run=False).sha256()
    approved = approve(ApproveRequest(package=str(package), fingerprint=sha256, by="Dana",
                                      observer=Collected(), root=str(run.parent),
                                      customer=customer))
    returned += [approved.approval, str(approved.kept), approved.behind]
    shown = show(ShowRequest(run=str(run), observer=Collected(), customer=customer))
    returned += [shown.data, shown.text]
    returned.append(recheck(RecheckRequest(run=str(run), package=str(package),
                                           observer=Collected(), customer=customer)))
    return {"returned": returned, "out": out, "lab": calibrated["lab"],
            "folders": {str(copies["run"].parents[3]), str(copies["run"].parents[3].resolve()),
                        str(tmp_path), str(tmp_path.resolve())}}


def _texts(given: dict[str, Any]) -> list[tuple[str, str]]:
    """Each text a customer's copy holds, by where it came from, a page as its reader reads it
    (:func:`_read`)."""
    texts = [(f"returned {at}", one if isinstance(one, str) else json.dumps(one))
             for at, one in enumerate(given["returned"])]
    return texts + [(str(path), _read(path)) for path in _files(given["out"])
                    if path.suffix in (".json", ".jsonl", ".md", ".html")]


def _read(path: Path) -> str:
    """The file at ``path`` as its reader reads it: of a page, its words and attributes, with no
    style or script, no ``<wbr>`` and its HTML entities decoded."""
    text = path.read_text(encoding="utf-8")
    if path.suffix != ".html":
        return text
    return html.unescape(re.sub(r"<(style|script)>.*?</\1>", "", text, flags=re.S)
                         .replace("<wbr>", ""))


def test_the_lab_keeps_what_the_customers_copy_leaves_out(given):
    assert "## Cost" in given["lab"].rendered
    assert any(entry.get("cost") for entry in given["lab"].measured["setups"])
    assert "`evenwhen approve --package" in given["lab"].validation


def test_no_customers_copy_states_a_model_cost(copies, given):
    figures = _figures(copies["run"])
    for where, text in _texts(given):
        found = sorted(figure for figure in figures if figure in text)
        assert not found, f"{where} holds {found}"
        assert "usd_per_100_conversations" not in text and "## Cost" not in text, where
    for one in given["returned"]:
        if isinstance(one, dict):
            assert not [entry for entry in one.get("setups") or () if "cost" in entry]


def test_no_customers_copy_names_a_path_of_the_machine(given):
    for where, text in _texts(given):
        found = sorted(folder for folder in given["folders"] if folder in text)
        assert not found, f"{where} names {found}"
    assert any(NAMES["run"] in text for _, text in _texts(given))
    assert NAMES["package"] in _read(given["out"] / PAGE / "report.html")


def test_no_customers_copy_names_a_form_of_a_command(given):
    for where, text in _texts(given):
        assert not COMMAND.search(text), f"{where}: {COMMAND.search(text).group(0)!r}"
        assert not SHOWN.search(text), f"{where}: {SHOWN.search(text).group(0)!r}"
    assert SHOWN.search(given["lab"].rendered)


def test_a_customers_export_names_the_package_by_its_own_name(copies):
    exported = json.loads((copies["customer_export"] / "run" / "report.json").read_text(
        encoding="utf-8"))
    lab = json.loads((copies["run"] / "report.json").read_text(encoding="utf-8"))
    assert exported["package"]["path"] == lab["package_name"] != lab["package"]["path"]


#: The scripted models' rates, the second pass's among them, so every call of the runs below is
#: priced.
RATES_READ_AGAIN = f"{RATES};{STRONGER}=100,10,200"


@pytest.fixture(scope="module")
def compared(tmp_path_factory) -> dict[str, Any]:
    """Two runs of the scripted order desk, each judged and its flags re-read by a second pass;
    and the later one's results page, compared with the earlier one, as the lab keeps it and as a
    customer reads it, beside the report a customer reads; and the folder the runs are in."""
    tmp_path = tmp_path_factory.mktemp("compared")
    with mock.patch.dict(os.environ, {"EVENWHEN_MODEL_RATES": RATES_READ_AGAIN}):
        package = desk.package(tmp_path)
        earlier, now = (_played(tmp_path, name, *SECOND_PASS, package=package)
                        for name in ("earlier", "now"))
    assert earlier["code"] == now["code"] == 0, earlier["stderr"] + now["stderr"]
    customer = CustomerCopy({str(now["out"]): "this version's run",
                             str(earlier["out"]): "the earlier version's run",
                             str(package): "the order desk"})
    for name, copy in (("lab", None), ("customer", customer)):
        write_report(ReportRequest(run=str(now["out"]), out=str(tmp_path / name),
                                   baseline=str(earlier["out"]), observer=Collected(),
                                   customer=copy))
    return {"now": now["out"], "earlier": earlier["out"], "lab": tmp_path / "lab",
            "customer": tmp_path / "customer",
            "folders": {str(tmp_path), str(tmp_path.resolve())}}


def test_the_lab_page_of_a_compared_run_shows_its_commands_and_model_cost(compared):
    """The lab's page states what the checks below look for, so they have something to find."""
    page = _read(compared["lab"] / "report.html")
    assert "Model cost" in page and re.search(r"\$\d", page)
    assert COMMAND_LINE.search(page) and OPTION.search(page)
    assert str(compared["now"]) in page


def test_a_customers_page_and_report_hold_no_cost_path_or_command(compared):
    """The customer's page and the report beside it hold no model cost, no path of the folder the
    runs are in, as text or broken across lines, no command line and no option of a command."""
    for path in _files(compared["customer"]):
        text = _read(path)
        assert "Model cost" not in text and not re.search(r"\$\d", text), path
        found = sorted(folder for folder in compared["folders"] if folder in text)
        assert not found, f"{path} names {found}"
        for pattern in (COMMAND_LINE, OPTION):
            assert not pattern.search(text), f"{path}: {pattern.search(text).group(0)!r}"


def test_a_customers_page_and_report_say_which_runs_and_settings_the_figures_rest_on(compared):
    """Without its commands, the customer's page still names both runs, and it and the run's
    report beside it say how this run was played and who judged it, and name the package by the
    name the caller gives it."""
    run_ids = [desk.report(compared[name])["run"]["run_id"] for name in ("now", "earlier")]
    settings = [("Agent version", "desk-v1"), ("Simulated user", "scripted-customer"),
                ("Conversations per scenario", "4"), ("Judge", "scripted-judge"),
                ("Second pass", STRONGER), ("Second pass reasoning effort", "high"),
                ("Package", "the order desk")]
    page = _read(compared["customer"] / "report.html")
    markdown = (compared["customer"] / "report.md").read_text(encoding="utf-8")
    assert all(run_id in page for run_id in run_ids) and run_ids[0] in markdown
    for label, value in settings:
        assert f"<tr><td>{label}</td><td><code>{value}</code></td></tr>" in page, label
        assert f"| {label} | `{value}` |" in markdown, label
    assert "Turn limit" in page and "Turn limit" in markdown
