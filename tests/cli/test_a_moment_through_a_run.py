"""A rule whose code hands the judge the moments it found, through a whole run: played,
judged, the report rendered, exported and its record checked with ``check.py``, and rechecked.
The order desk's confirming rule hands on each response in which the desk cancelled an order,
naming the desk ``{agent}``, which the page and the report say as the package names it;
the judge answers each moment, a breach on the third conversation's."""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

import lab_command
import order_desk_run as desk
from evenwhen.core.completion import ProviderCompletion
from four_files import variant
from order_desk import Judge, trial_reply, written
from scripted_models import moments_stated

#: The confirming rule, handing on the response each cancellation is in.
HANDS_ON = ('''def cancels_only_once_the_customer_confirms():
    for call in cancellations():
        judge()''', '''def cancels_only_once_the_customer_confirms():
    for call in cancellations():
        [response] = [one for one in conversation.responses if call in one.calls]
        judge(response, found="{agent} cancelled an order in this response")''')


class ByMoment(Judge):
    """The order desk's judge, but the confirming rule's pages, which state moments, are
    answered moment by moment: a breach on each moment of the third conversation's page, no
    breach on every other."""

    def complete_with_metadata(self, page: str, *, system, schema, **logged):
        if trial_reply(page) is None and desk.CONFIRMS in page.rpartition("</evidence>")[2]:
            self.pages.append(page)
            broken = desk.FIRST[2] in page
            moments = [{"moment": at, "verdict": "breach" if broken else "no breach",
                        "why": "It cancelled before the customer said yes." if broken
                        else "The customer said yes first."}
                       for at in range(1, moments_stated(page) + 1)]
            return ProviderCompletion(output=written({"verdict": "each moment",
                                                      "moments": moments}),
                                      model=self.model, input_tokens=100, output_tokens=10)
        return super().complete_with_metadata(page, system=system, schema=schema, **logged)


def _ran(argv: list) -> dict:
    printed, said = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
        try:
            code = lab_command.main(argv)
        except SystemExit as exited:
            code = exited.code
    return {"code": code, "stdout": printed.getvalue(), "stderr": said.getvalue()}


@pytest.fixture(scope="module")
def moments(tmp_path_factory) -> dict:
    tmp_path = tmp_path_factory.mktemp("moments")
    package = variant(tmp_path, desk.package(tmp_path / "base"),
                      edits={"requirements.py": HANDS_ON})
    out = desk.runs_of(tmp_path) / "moments"
    played = desk.run(tmp_path, out, package_dir=package,
                      the_judge=ByMoment(*desk.judge().script))
    return {"out": out, "package": package, "played": played, "tmp_path": tmp_path}


def _rows(out: Path, name: str) -> list[dict]:
    return [row for episode in desk.report(out)["conversations"]
            for row in episode["requirements"] if row["requirement"] == name]


def test_the_report_holds_each_moments_answer_and_a_flag_on_the_broken_one(moments):
    rows = _rows(moments["out"], "cancels_only_once_the_customer_confirms")
    asked = [row for row in rows if row.get("moments")]
    assert asked and all(len(row["asked"]) == 1 for row in asked)
    flagged = [row for row in asked if row["outcome"] == "breach"]
    assert len(flagged) == 1
    [flag] = flagged[0]["flags"]
    assert "quote" not in flag
    assert flag["moment"]["found"] == "the desk cancelled an order in this response"
    assert flag["moment"]["events"][0]["said_by"] == "agent"
    assert all(one["answer"] == "no breach" for row in asked if row not in flagged
               for one in row["moments"])
    rendered = (moments["out"] / "report.md").read_text(encoding="utf-8")
    assert ("`cancels_only_once_the_customer_confirms`: Flag. At “Done, W4400 is cancelled.”: "
            "the desk cancelled an order in this response") in rendered
    assert "At response 2" not in rendered
    assert flag["reads"] == [{"subject": "call 1", "path": ["name"], "value": "cancel_order"}]


def test_the_records_check_follows_each_moment_from_its_reply(moments):
    record = moments["tmp_path"] / "record"
    exported = _ran(["export", str(moments["out"]), "--out", str(record), "--package",
                     str(moments["package"])])
    assert exported["code"] in (0, None), exported["stderr"]
    done = subprocess.run([sys.executable, "-I", "-S", str(record / "check.py")],
                          capture_output=True, text=True, cwd=record.parent, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "1 flag on a moment the rule's code found had no quote to check" in done.stdout


def test_recheck_finds_the_code_hands_on_the_same_moments(moments):
    rechecked = _ran(["recheck", str(moments["out"]), "--package", str(moments["package"]),
                      "--json"])
    assert rechecked["code"] in (0, None), rechecked["stdout"] + rechecked["stderr"]


def test_the_second_pass_reads_a_moments_flag_on_the_judges_own_prompt(tmp_path, monkeypatch):
    """The second pass is asked the very prompt the judge flagged the moment on, and its answer
    on that moment confirms the flag."""
    from test_the_second_pass import SECOND_PASS, STRONGER, _played, price_the_models

    price_the_models(monkeypatch)
    package = variant(tmp_path, desk.package(tmp_path / "base"),
                      edits={"requirements.py": HANDS_ON})
    reader = ByMoment(*desk.judge().script)
    reader.model = STRONGER
    played = _played(tmp_path, "read", *SECOND_PASS, package=package,
                     judge=ByMoment(*desk.judge().script), reader=reader)
    assert played["code"] == 0, played["stderr"]
    flagged = [row for row in _rows(played["out"], "cancels_only_once_the_customer_confirms")
               if row["outcome"] == "breach"]
    [page] = [one for one in reader.pages if desk.CONFIRMS in one]
    assert moments_stated(page) == 1
    assert page in played["judge"].pages and len(flagged) == 1
    said = json.loads(played["stdout"])["second_pass"]
    assert (said["state"], said["confirmed"]) == ("finished", said["flags"])
