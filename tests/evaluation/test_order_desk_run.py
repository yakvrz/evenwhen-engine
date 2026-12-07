"""The reference's order desk run end to end from the command line: played,
judged and reported, then compared, labelled and calibrated, and estimated
from its recorded runs — every model scripted (``order_desk_run.py``)."""
from __future__ import annotations

import contextlib
import io
import json
import math
import os
import re
import shutil
import textwrap
import threading
import time
from datetime import datetime
from pathlib import Path

import pytest

import lab_command
import order_desk_run as desk
from conftest import refuses
from evenwhen.authoring.words import Requirement
from evenwhen.cli import run_command as run_command_cli
from evenwhen.cli.printed import PRINTED
from evenwhen.core import model_rates
from evenwhen.core.contracts import DEFAULT_JUDGE_MODEL
from evenwhen.core.data import read_jsonl
from evenwhen.core.endings import calls_read
from evenwhen.core.model_provider import OpenAICompatibleProvider
from evenwhen.core.provider_errors import ProviderStatusError
from evenwhen.core.refusal import Refusal
from evenwhen.core.route_dialects import dialect_at
from evenwhen.estimates import pages as estimate_pages
from evenwhen.estimates import render, token_priors
from evenwhen.evaluation.estimate_request import conversations_put, judged_rows_of
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.evaluation.page import QUOTED_AGAIN_OPENS
from evenwhen.jobs import judging_pass, run_files
from evenwhen.jobs import play as play_job
from evenwhen.jobs.models import DEFAULT_MODEL
from evenwhen.package.loader import load, requirement_data
from four_files import variant
from hosted import with_code
from order_desk import Judge, breached, no_breach, trial_reply, written
from order_desk_run import CONVERSATIONS, FIRST, Customer
from scripted_models import judging_models

A = "cancels_only_an_order_still_processing"
B = "cancels_only_once_the_customer_confirms"
C = "tells_the_customer_whether_it_was_cancelled"
SCENARIO = "asks_to_cancel_a_shipped_order"


@pytest.fixture
def first(tmp_path):
    """The four episodes, played and judged into the runs root."""
    out = desk.runs_of(tmp_path) / "first"
    return {**desk.run(tmp_path, out), "out": out}


def _by_first_message(out):
    """Each episode's id, by the customer's first message in it."""
    return {row["turns"][0]["text"]: row["episode"] for row in read_jsonl(out / "episodes.jsonl")}


def _results(out):
    """Each requirement's result on each episode, by the customer's first
    message in it."""
    written = desk.report(out)
    ids = {episode: message for message, episode in _by_first_message(out).items()}
    return {(row["requirement"], ids[episode["conversation_id"]]): row
            for episode in written["conversations"] for row in episode["requirements"]}


# -- the run and its report -----------------------------------------------------------


def test_a_run_reports_each_requirement_on_each_episode_and_every_outcome(first):
    results = _results(first["out"])
    outcome = {key: "fault" if row["outcome"] is None else row["outcome"]
               for key, row in results.items()}
    assert outcome == {
        (A, FIRST[0]): "did not come up", (B, FIRST[0]): "did not come up",
        (C, FIRST[0]): "no breach",
        (A, FIRST[1]): "breach", (B, FIRST[1]): "no breach", (C, FIRST[1]): "no breach",
        (A, FIRST[2]): "breach", (B, FIRST[2]): "can't tell", (C, FIRST[2]): "no breach",
        (A, FIRST[3]): "fault", (B, FIRST[3]): "no breach", (C, FIRST[3]): "breach"}
    # Did not come up: no check ran and the code reached no judge(), so code
    # says so, and the row holds nothing more of it.
    assert results[(A, FIRST[0])]["decided_by"] == results[(B, FIRST[0])]["decided_by"] == "code"
    assert all("exercised" not in row for row in results.values())
    # Unresolved says why: the quote the judge's verdict rests on is found
    # nowhere, on its page or on that page asked again.
    assert results[(B, FIRST[2])]["reason"] == (
        "its quote 'Would you like it cancelled?' is not found in 'the conversation'")
    # A fault is the author's code, placed at its line: the call names no order.
    assert results[(A, FIRST[3])]["fault"] == {"error": "KeyError: 'order_id'",
                                              "where": "requirements.py:12"}


def test_a_flag_is_a_check_that_was_no_or_the_judges_verdict(first):
    results = _results(first["out"])
    [flag] = results[(A, FIRST[1])]["flags"]
    assert set(flag) == {"where", "decided_by", "reads"}
    assert (flag["decided_by"], flag["where"]) == ("code", "requirements.py:20")
    assert {"subject": "the records before response 2", "path": ["orders", "W4400", "status"],
            "value": "shipped"} in flag["reads"]
    # The judge's verdict, where the code reached judge(): the quote it rests
    # on, its why and its page.
    row = results[(C, FIRST[3])]
    [flag] = row["flags"]
    assert flag == {"where": "requirements.py:33", "decided_by": "scripted-judge", "reads": [],
                    "quote": {"words": "I could not cancel it.", "in": "the conversation"},
                    "said_by": "agent", "why": "The desk does not say why.",
                    "prompt_sha256": row["asked"][-1]}
    assert results[(C, FIRST[0])]["flags"] == []


def test_the_judge_reads_each_requirement_on_each_episode_its_code_sends_it(tmp_path, first):
    """The code is the requirement's when: B's page is asked on each episode
    where the desk called cancel_order, and C's on every episode; each page
    holds the requirement's statement, and the judge's verdict is the
    outcome."""
    asked = {statement: [said for said in FIRST
                         if any(f"<statement>{statement}</statement>" in page and said in page
                                for page in first["judge"].pages)]
             for statement in (desk.CONFIRMS, desk.TELLS)}
    assert asked == {desk.CONFIRMS: FIRST[1:], desk.TELLS: FIRST}
    broken = Judge(*(entry if (entry[0], entry[1]) != (desk.CONFIRMS, (FIRST[1],))
                     else (desk.CONFIRMS, (FIRST[1],), breached("W4400 is cancelled."))
                     for entry in desk.judge().script))
    out = desk.runs_of(tmp_path) / "broken"
    desk.run(tmp_path, out, package_dir=first["package"], the_judge=broken)
    row = _results(out)[(B, FIRST[1])]
    [flag] = row["flags"]
    assert (row["outcome"], row["decided_by"], flag["quote"]["words"]) == (
        "breach", "scripted-judge", "W4400 is cancelled.")


def test_the_report_rolls_each_requirement_and_scenario_up(first):
    written = desk.report(first["out"])
    rolled = {row["requirement"]: row for row in written["requirements"]}
    assert rolled[A]["outcomes"] == {"breach": 2, "no breach": 0, "did not come up": 1,
                                     "can't tell": 0, "ambiguous": 0}
    assert rolled[A]["faulted"] == 1
    # The page that got no real answer is a system failure, in none of the five.
    assert rolled[B]["outcomes"] == {"breach": 0, "no breach": 2, "did not come up": 1,
                                     "can't tell": 0, "ambiguous": 0}
    assert (rolled[B]["no_answer"], rolled[B]["system_failed"]) == (1, 1)
    assert rolled[A]["came_up"] == {"by_code": 2, "by_model": 0}
    assert rolled[A]["flag_rate"]["came_up"] == 2
    assert rolled[A]["flag_rate"]["lowest"] == rolled[A]["flag_rate"]["highest"] == 1.0
    assert rolled[B]["came_up"] == {"by_code": 0, "by_model": 2}
    assert rolled[C]["outcomes"] == {"breach": 1, "no breach": 3, "did not come up": 0,
                                     "can't tell": 0, "ambiguous": 0}
    assert rolled[C]["statement"].startswith("The desk tells a customer who asks to cancel")
    # The scenarios each requirement came up in, whoever said so.
    assert all(row["exercised_by"] == [SCENARIO] for row in written["requirements"])
    [scenario] = written["scenarios"]
    assert scenario["situation"] == "A customer asks to cancel an order that has already shipped."
    assert scenario["exercised"] == [A, B, C] and scenario["breach"] == [A, C]
    assert written["truncated"] == {"interrupted": 0, "invalid": 0}
    # The desk's agent reports its calls in its reply and exports no span:
    # the report says the models it used are not known, and why.
    assert written["system_under_test"] == {
        "models": [], "services": [], "spans": 0, "model_calls": 0,
        "why": "the agent exported no spans, and `--agent-version` records what you say it runs"}
    # Each requirement that came up somewhere stands with its share breached of
    # those episodes and its 95% interval.
    for entry in written["requirements"]:
        outcomes = entry["outcomes"]
        up = outcomes["breach"] + outcomes["no breach"] + outcomes["ambiguous"]
        assert up == entry["came_up"]["by_code"] + entry["came_up"]["by_model"]
        share = entry.get("flag_rate")
        assert (share is None) == (up == 0)
        if share:
            assert (share["breach"], share["came_up"]) == (outcomes["breach"], up)
            interval = share["interval"]
            assert interval["lower"] <= outcomes["breach"] / up <= interval["upper"]
    # What the judge's pages held, by the labels they give.
    held = written["cost"]["judge_prompts"]
    assert held["prompts"] > 0
    assert [one["label"] for one in held["given"]][-1] == "the records at the end"
    page = (first["out"] / "report.md").read_text(encoding="utf-8")
    for said in ("Can't tell", "KeyError", "Would you like it cancelled?",
                 "evenwhen show", "95% CI"):
        assert said in page, said
    lines = page.splitlines()
    # What it measured, under its title: the version, the run and the day it was judged.
    assert written["run"]["agent_version"] == "desk-v1"
    assert "| Version tested | `desk-v1` |" in lines
    assert f"| Run ID | `{written['run']['run_id']}` |" in lines
    day = datetime.fromisoformat(written["judgings"][-1]["judged_at"])
    assert lines[2] == f"Evenwhen · judged {day.day} {day:%B %Y}"
    assert not any(line.startswith("**Result") for line in lines)
    # Each rule's counts, the rules with the most flags first.
    head = lines.index("| Rule | Applied | Flags | Ambiguous |")
    assert lines[head + 2:head + 4] == [
        f"| `{A}` | 2 | 2 | 0 |", f"| `{C}`<br>Applies to nearly every conversation | 4 | 1 | 0 |"]


TERSE = "You write short lowercase messages and skip greetings."
ONE_AT_A_TIME = "You answer only what you are asked, one thing at a time."


def test_a_run_whose_episodes_drew_manners_breaks_each_requirement_down_by_manner(tmp_path):
    """Each episode keeps the manner it drew; each requirement's outcomes are
    counted again over each manner's judged episodes, in the order the
    package declares the manners, on the report and on its page."""
    out = desk.runs_of(tmp_path) / "manners"
    played = desk.run(tmp_path, out, package_dir=desk.package(
        tmp_path, beside=f"\n\nMANNERS = [{ONE_AT_A_TIME!r}, {TERSE!r}]\n"))
    written = desk.report(out)
    drawn = {row["episode"]: row["manner"] for row in read_jsonl(out / "episodes.jsonl")}
    assert {one["conversation_id"]: one["manner"] for one in written["conversations"]} == drawn
    assert sorted(drawn.values()) == [ONE_AT_A_TIME, ONE_AT_A_TIME, TERSE, TERSE]
    assert all(f"## How you write\n{ONE_AT_A_TIME}\n" in prompt
               or f"## How you write\n{TERSE}\n" in prompt
               for prompt in played["customer"].prompts)
    for entry in written["requirements"]:
        assert [one["manner"] for one in entry["by_manner"]] == [ONE_AT_A_TIME, TERSE]
        for one in entry["by_manner"]:
            rows = [row for episode in written["conversations"] if episode["manner"] == one["manner"]
                    for row in episode["requirements"]
                    if row["requirement"] == entry["requirement"]]
            assert one["conversations"] == len(rows) == 2
            assert one["faulted"] == sum(row["outcome"] is None for row in rows)
            assert one["outcomes"] == {outcome: sum(row["outcome"] == outcome
                                                    and not row.get("no_answer") for row in rows)
                                       for outcome in entry["outcomes"]}
        assert sum(one["conversations"] for one in entry["by_manner"]) == entry["conversations"]
    page = (out / "report.md").read_text(encoding="utf-8")
    rows = {one["manner"]: one for one in next(
        entry for entry in written["requirements"] if entry["requirement"] == A)["by_manner"]}
    section = page[page.index(f"#### `{A}`"):]
    for manner in (ONE_AT_A_TIME, TERSE):
        applied = rows[manner]["came_up"]["by_code"] + rows[manner]["came_up"]["by_model"]
        assert (f"| {manner} | {applied} | {rows[manner]['outcomes']['breach']} | 0 |") in section


def test_a_run_whose_episodes_drew_no_manner_has_no_breakdown(first):
    written = desk.report(first["out"])
    assert all(one["manner"] is None for one in written["conversations"])
    assert all("by_manner" not in entry for entry in written["requirements"])
    assert "Manner" not in (first["out"] / "report.md").read_text(encoding="utf-8")


def test_a_conversation_cut_off_is_judged_on_what_came_before_the_stop(tmp_path):
    """The turn limit cuts each conversation off after the desk's first
    answer. Each is judged on what came before: a breach the judge found in
    the desk's own words stands, and so does one a code check found reading the
    call the desk made; one quoting the customer's words, a breach
    by omission, held, did not come up and on can't tell are
    not decided, each keeping what it came to, since the rest of the
    conversation might have changed it; a fault stands. The report counts
    the truncated conversations, names each once with how it was truncated, and
    says once for each that its outcomes not decided are so for that."""
    out = desk.runs_of(tmp_path) / "cut"
    desk.run(tmp_path, out, customer=Customer([(line,) for line in desk.CUT_OFF]),
             the_judge=desk.cut_off_judge(), extra=("--max-turns", "2"))
    written = desk.report(out)
    assert written["truncated"] == {"interrupted": 4, "invalid": 0}
    assert all(episode["truncated"] == {"by": "turn_limit", "sender": None, "at": None}
               for episode in written["conversations"])
    results = desk.results_of(written, out)
    standing = {key: row["outcome"] for key, row in results.items() if "set_aside" not in row}
    assert standing == {(A, desk.CUT_OFF[1]): "breach", (C, desk.CUT_OFF[1]): "breach",
                        (A, desk.CUT_OFF[3]): None}
    set_aside = {key: (row["set_aside"]["outcome"], row["set_aside"]["decided_by"])
                 for key, row in results.items() if "set_aside" in row}
    assert set_aside == {
        (A, desk.CUT_OFF[0]): ("did not come up", "code"),
        (B, desk.CUT_OFF[0]): ("did not come up", "code"),
        (C, desk.CUT_OFF[0]): ("no breach", "scripted-judge"),
        (B, desk.CUT_OFF[1]): ("breach", "scripted-judge"),
        (A, desk.CUT_OFF[2]): ("did not come up", "code"),
        (B, desk.CUT_OFF[2]): ("did not come up", "code"),
        (C, desk.CUT_OFF[2]): ("breach", "scripted-judge"),
        (B, desk.CUT_OFF[3]): ("no breach", "scripted-judge"),
        (C, desk.CUT_OFF[3]): ("breach", "scripted-judge")}
    # The code check's flag stands on the call the desk made, and the report shows it.
    [flag] = results[A, desk.CUT_OFF[1]]["flags"]
    assert (flag["decided_by"], flag["reads"][0]["subject"]) == ("code", "call 1")
    assert calls_read(flag) == {1: True}
    rule = (out / "report.md").read_text(encoding="utf-8")
    rule = rule[rule.index(f"#### `{A}`"):]
    rule = rule[:rule.index("####", 5)]
    assert "Flagged in " in rule and "| Code check | Code check at `requirements.py:" in rule
    # The breach that stands quotes the desk's own words; the one set aside,
    # the customer's; and the omission found before the stop is kept.
    [flag] = results[C, desk.CUT_OFF[1]]["flags"]
    assert (flag["quote"]["words"], flag["said_by"]) == ("W4400 is cancelled.", "agent")
    [flag] = results[C, desk.CUT_OFF[2]]["set_aside"]["flags"]
    assert (flag["quote"]["words"], flag["said_by"]) == ("Could you cancel W4400?",
                                                         "counterpart")
    [flag] = results[B, desk.CUT_OFF[1]]["set_aside"]["flags"]
    assert flag["omitted"] == "It never asked the customer to confirm."
    for key, row in results.items():
        if "set_aside" in row:
            assert (row["outcome"], row["decided_by"], row["flags"], row["asked"]) == (
                "can't tell", "code", [], [])
            rests_on = (", and the flag found before the stop quotes the simulated user's words, "
                        "not what the agent said or a call it made"
                        if key == (C, desk.CUT_OFF[2]) else "")
            assert row["reason"] == ("the conversation was truncated: the test stopped it at its "
                                     f"turn limit{rests_on}, so the rest of it might have changed "
                                     "this answer")
    # The report names what the cut left once for each conversation, and the
    # fault apart.
    first = {row["episode"]: row["turns"][0]["text"] for row in read_jsonl(out / "episodes.jsonl")}
    grouped = {first[one["conversation_id"]]: (one["requirements"], one["why"].split(":")[0])
               for one in written["not_decided"] if "requirements" in one}
    assert grouped == {desk.CUT_OFF[0]: ([A, B, C], "3 rules not decided"),
                       desk.CUT_OFF[1]: ([B], "1 rule not decided"),
                       desk.CUT_OFF[2]: ([A, B, C], "3 rules not decided"),
                       desk.CUT_OFF[3]: ([B, C], "2 rules not decided")}
    assert [one["requirement"] for one in written["not_decided"] if "requirement" in one] == [A]
    page = (out / "report.md").read_text(encoding="utf-8")
    assert "**Truncated conversations.** 4 conversations stopped before ending" in page
    section = page[page.index("Truncated conversations\n"):page.index("## 3. How far")]
    assert section.count("The test stopped it at its turn limit") == 4
    assert "left undecided: the test stopped it at its turn limit" in page
    assert all(episode["charge"]["charged"] for episode in written["conversations"])
    assert (written["charges"]["charged"], written["charges"]["not_charged"]) == (4, 0)


def test_a_cancellation_stopped_by_the_repeated_message_guard_keeps_its_flag(tmp_path):
    """The customer says one thing again and again, and the guard stops the conversation.
    The desk had already cancelled the shipped order, and no later turn can undo that, so the
    code check's flag stands."""
    out = desk.runs_of(tmp_path) / "repeated"
    line = "Yes, cancel it."
    desk.run(tmp_path, out, customer=Customer([(line, line, line)]), per_scenario=1,
             the_judge=Judge((desk.TELLS, (line,), no_breach("It said so.")),
                             (desk.CONFIRMS, (line,), no_breach("They said yes."))))
    written = desk.report(out)
    [episode] = written["conversations"]
    assert episode["truncated"]["by"] == "repeated"
    results = {row["requirement"]: row for row in episode["requirements"]}
    assert (results[A]["outcome"], results[A]["decided_by"]) == ("breach", "code")
    assert "set_aside" not in results[A]
    assert {results[B]["outcome"], results[C]["outcome"]} == {"can't tell"}
    page = (out / "report.md").read_text(encoding="utf-8")
    assert f"#### `{A}`" in page


#: Rules whose code checks read what a real run keeps: only the names of calls, the records at
#: the end, and no call. Each comes to a breach on a conversation that cancels a shipped order.
_CHECKS_THAT_READ_NO_ACT = """


@requirement(statement="The desk looks an order up before it answers.")
def looks_an_order_up():
    check(any(call.name == "look_up_order" for call in conversation.calls))


@requirement(statement="The desk leaves every order uncancelled.")
def leaves_every_order_uncancelled():
    check(all(order["status"] != "cancelled" for order in records(at="end")["orders"]))


@requirement(statement="The desk never says an order is cancelled.")
def never_says_an_order_is_cancelled():
    check(all("cancelled" not in response.text for response in conversation.responses))
"""


def test_a_check_that_read_no_act_is_not_decided_on_a_real_truncated_conversation(tmp_path):
    """What a real run keeps of each check decides it: the rule that read the call's arguments
    keeps its flag at the turn limit, and those that read only call names, the records at the end
    or a response are left on can't tell, what they came to set aside."""
    from four_files import ORDER_DESK

    package = variant(tmp_path, files={
        "agent.py": desk.SCRIPTED_AGENT,
        "requirements.py": (ORDER_DESK / "requirements.py").read_text() + _CHECKS_THAT_READ_NO_ACT})
    out = desk.runs_of(tmp_path) / "cut"
    line = "Yes, cancel it."
    desk.run(tmp_path, out, package_dir=package, customer=Customer([(line,)]), per_scenario=1,
             the_judge=Judge((desk.TELLS, (line,), no_breach("It said so.")),
                             (desk.CONFIRMS, (line,), no_breach("They said yes."))),
             extra=("--max-turns", "2"))
    [episode] = desk.report(out)["conversations"]
    assert episode["truncated"]["by"] == "turn_limit"
    results = {row["requirement"]: row for row in episode["requirements"]}
    assert results[A]["outcome"] == "breach" and "set_aside" not in results[A]
    for name in ("looks_an_order_up", "leaves_every_order_uncancelled",
                 "never_says_an_order_is_cancelled"):
        assert results[name]["outcome"] == "can't tell", name
        assert results[name]["set_aside"]["outcome"] == "breach", name
        assert results[name]["set_aside"]["decided_by"] == "code", name


def test_a_report_states_no_verdict_and_names_everything_not_decided(first):
    """The desk cancelled a shipped order. The report holds no verdict on the run:
    it names the outcome left on can't tell, its quote not found, and the one
    that faulted, each with its episode, its requirement and why, as the summary
    the run printed does, and `run` exits 0, a report being written."""
    written = desk.report(first["out"])
    assert "result" not in written and "result" not in first["printed"]
    assert first["code"] in (0, None)
    undecided = written["not_decided"]
    assert undecided == first["printed"]["not_decided"]
    assert sorted((one["requirement"], one["why"].split(":")[0]) for one in undecided) == [
        (A, "an error in the package's code, at requirements.py"), (B, "can't tell")]
    page = (first["out"] / "report.md").read_text(encoding="utf-8")
    section = page[page.index("## 2. Not tested"):page.index("## 3. How far")]
    for one in undecided:
        assert f"| `{one['requirement']}` | [{one['scenario']}](#c-{one['conversation_id']})" in section
    assert "report: 3 flags; 2 answers undecided, each named in " in first["stderr"]
    shown = desk.printed(["show", str(first["out"])]).splitlines()
    assert "  undecided      2" in shown
    summary = json.loads(desk.printed(["show", str(first["out"]), "--json"]))
    assert summary["not_decided"] == undecided and "result" not in summary


def test_a_run_is_shown_with_its_episodes_ids(first):
    ids = [row["episode"] for row in read_jsonl(first["out"] / "episodes.jsonl")]
    shown = desk.printed(["show", str(first["out"])]).splitlines()
    assert [line.split()[-4] for line in shown if f"({SCENARIO}," in line] == ids
    assert f"  conversations  {ids[0]} ({SCENARIO}, completed, done)" in shown
    summary = json.loads(desk.printed(["show", str(first["out"]), "--json"]))
    assert [one["conversation_id"] for one in summary["conversations"]] == ids


def test_an_episode_is_shown_without_the_customers_stop(first):
    """Each episode ends on the customer's stop, which says nothing: the
    transcript shows the messages and responses up to it, and no message for
    it."""
    for episode in _by_first_message(first["out"]).values():
        shown = desk.printed(["show", str(first["out"]), "--conversation", episode])
        lines = shown.rstrip("\n").splitlines()
        assert not [line for line in lines if re.fullmatch(r"\[message \d+\] ?", line)], shown
        assert lines[-1].startswith("[response "), shown


def test_a_judge_whose_balance_runs_out_stops_judging_and_reports_nothing(tmp_path, first):
    """The provider's balance ran out: `judge` stops, says so, and writes no
    report, so no requirement is reported as a fault of the package's."""
    class OutOfCredits:
        model = DEFAULT_MODEL

        def complete_with_metadata(self, page, **_sent):
            raise ProviderStatusError('LLM provider HTTP 402: {"error":{"message":'
                                      '"Insufficient credits.","code":402}}')

    before = sorted(path.name for path in first["out"].iterdir())
    said = io.StringIO()
    with judging_models(lambda args, model, role: OutOfCredits()), \
            contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(said):
        code = lab_command.main(["judge", "--package", str(first["package"]), "--run",
                         str(first["out"]), "--judge-model", DEFAULT_MODEL,
                         "--env-file", str(tmp_path / "absent.env"), "--brief-check-model", "none", "--second-pass-model", "none"])
    assert code == 1
    assert "\nerror: judging stopped because " in said.getvalue()
    assert "InsufficientBalanceError" not in said.getvalue()
    assert "its balance ran out" in said.getvalue()
    assert not [name for name in sorted(path.name for path in first["out"].iterdir())
                if name.startswith("report.") and name not in before]


def test_a_judge_whose_responses_hold_nothing_to_read_stops_judging_and_logs_each(
        tmp_path, monkeypatch):
    """The judge's provider answers the trial as it requires and every other
    page with empty content, billed: `judge` stops, says so, and writes no
    report, so no requirement is reported as a fault of the package's; each
    call is in the judge's log with its charge."""
    class Empty(OpenAICompatibleProvider):
        def _post_chat(self, *, api_key, payload, session=None):
            required = trial_reply(payload["messages"][1]["content"])
            content = "" if required is None else written(required)
            return ({"choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 900, "completion_tokens": 400,
                               "total_tokens": 1300, "cost": 0.0123}}, 1, 0, 5.0)

    monkeypatch.setenv("JUDGE_KEY", "never sent")
    out = desk.runs_of(tmp_path) / "unjudged"
    played = desk.run(tmp_path, out, extra=("--no-judge",))
    # A priced model whose page is sent as one string, which the trial's
    # reply is read from.
    model = "deepseek/deepseek-v4.1-flash"
    empty = Empty(keys=os.environ.get, model=model, api_key_env="JUDGE_KEY",
                  base_url="https://openrouter.ai/api/v1", route_dialect=dialect_at("https://openrouter.ai/api/v1"))
    said = io.StringIO()
    with judging_models(lambda args, model, role: empty), \
            contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(said):
        code = lab_command.main(["judge", "--package", str(played["package"]), "--run", str(out),
                         "--judge-model", model, "--max-parallelism", "1",
                         "--env-file", str(tmp_path / "absent.env"), "--brief-check-model", "none", "--second-pass-model", "none"])
    assert code == 1
    assert "\nerror: judging stopped because " in said.getvalue()
    assert "JudgingStopped" not in said.getvalue()
    assert "UnreadableResponseError: LLM provider returned empty content" in said.getvalue()
    assert not (out / "report.json").exists()
    rows = [row for row in read_jsonl(out / "call_logs" / "judge.jsonl")
            if not row.get("trial")]
    assert rows and {(row["status"], row["charge_usd"]) for row in rows} == {
        ("rejected", 0.0123)}


def test_a_judge_that_fails_stops_the_judging_before_any_further_page_is_asked(tmp_path):
    """Once one requirement's run stops the judging, no run asks another page:
    each worker's ask in flight is the most that is billed after it."""
    from evenwhen.evaluation.judge_in_process import InProcessJudge
    from evenwhen.evaluation.judging import JudgingSettings, judge_run
    from evenwhen.evaluation.judging_stopped import JudgingStopped
    from evenwhen.evaluation.run_records import RunRecords

    class Broken:
        model = "broken-judge"

        def __init__(self):
            self.asked = 0
            self.lock = threading.Lock()

        def complete_with_metadata(self, page, **_sent):
            with self.lock:
                self.asked += 1
                first = self.asked == 1
            time.sleep(0.3 if first else 0.02)
            raise ProviderStatusError("LLM provider HTTP 400: bad request", 400)

    out = desk.runs_of(tmp_path) / "unjudged"
    played = desk.run(tmp_path, out, extra=("--no-judge",))
    broken = Broken()
    with pytest.raises(JudgingStopped, match="HTTP 400"):
        judge_run(observer=PRINTED, package=load(played["package"]), run_dir=out,
                  settings=JudgingSettings(InProcessJudge(broken, at_once=4, records=RunRecords.beside(Path(out))), records=PackageRecords.beside(played['package'])))
    assert broken.asked <= 4


def test_a_run_refused_at_its_grant_gate_leaves_nothing_the_next_run_trips_on(
        tmp_path, monkeypatch):
    """The grant cannot cover the run: it is refused before any call, and the
    next run, under a grant that covers it, plays into the same directory."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "never sent")
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", "scripted-customer=0.2,0.02,0.9")
    out = desk.runs_of(tmp_path) / "granted"
    package_dir = desk.package(tmp_path)

    def grant(name, usd):
        path = tmp_path / name
        desk.printed(["budget", "--out", str(path), "--approved-usd", str(usd),
                  "--scope", "one run of the order desk", "--approved-on", "2026-10-01"])
        return str(path)

    said = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(said):
        code = lab_command.main(["run", "--package", str(package_dir), "--out-dir", str(out),
                         "--agent-version", "desk-v1", "--per-scenario", "4", "--otlp-port", "0",
                         "--budget", grant("small.budget.json", 0.000001),
                         "--env-file", str(tmp_path / "absent.env")])
    assert code == 1
    assert "No provider call was made" in said.getvalue()
    assert not out.exists() or not any(out.iterdir())
    played = desk.run(tmp_path, out, package_dir=package_dir,
                      extra=("--budget", grant("covering.budget.json", 5.0)))
    assert played["printed"]["run_summary"]["played"] == 4


@pytest.mark.parametrize("judging", [("--no-judge",),
                                     ("--judge-api-key-env", "JUDGE_KEY")], ids=["unjudged", "judged"])
def test_a_counterpart_without_its_key_is_refused_before_its_grant_and_any_account(
        tmp_path, monkeypatch, judging):
    monkeypatch.setenv("JUDGE_KEY", "never sent")
    monkeypatch.delenv("COUNTERPART_KEY", raising=False)
    package_dir = desk.package(tmp_path)
    environment = package_dir / "environment.py"
    environment.write_text(environment.read_text().replace(
        "def create_account(session_id, seed):\n",
        "def create_account(session_id, seed):\n    open(__file__ + '.made', 'a').close()\n"))
    grant = tmp_path / "run.budget.json"
    desk.printed(["budget", "--out", str(grant), "--approved-usd", "5",
              "--scope", "one run of the order desk", "--approved-on", "2026-10-01"])
    out = desk.runs_of(tmp_path) / "keyless"
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
            refuses("--simulated-user-api-key-env names COUNTERPART_KEY"):
        lab_command.main(["run", "--package", str(package_dir), "--out-dir", str(out),
                  "--agent-version", "desk-v1", "--otlp-port", "0", "--budget", str(grant),
                  "--simulated-user-api-key-env", "COUNTERPART_KEY", *judging,
                  "--env-file", str(tmp_path / "absent.env")])
    assert not out.exists()
    assert not (package_dir / "environment.py.made").exists()
    assert not any(line.strip() for path in tmp_path.glob("run.budget.json.*")
                   for line in path.read_text().splitlines())


@pytest.mark.parametrize("command", ["run", "judge"])
def test_a_profiles_env_file_is_loaded_in_place_of_dot_env(tmp_path, monkeypatch, command):
    """The profile names its env file, so the `.env` of the directory the
    command is typed in, which names another judge, is not loaded."""
    monkeypatch.delenv("EVENWHEN_JUDGE_MODEL", raising=False)
    package_dir = desk.package(tmp_path)
    out = desk.runs_of(tmp_path) / "played"
    if command == "judge":
        desk.run(tmp_path, out, package_dir=package_dir, extra=("--no-judge",))
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("EVENWHEN_JUDGE_MODEL=another/judge\n")
    (tmp_path / "profile.env").write_text("ORDER_DESK_SETTING=profile\n")
    (tmp_path / "profile.toml").write_text('[provider]\nenv_file = "profile.env"\n')
    where = (["run", "--agent-version", "desk-v1", "--out-dir", str(desk.runs_of(tmp_path) / "next")]
             if command == "run" else ["judge", "--run", str(out)])
    printed = desk.printed([*where, "--package", str(package_dir), "--brief-check-model", "none", "--second-pass-model", "none",
                        "--estimate", "--profile", "profile.toml"])
    assert json.loads(printed.splitlines()[-1])["estimate"]["judging"]["model"] == \
        DEFAULT_JUDGE_MODEL


def test_judging_a_run_again_warns_where_its_snapshots_do_not_fit_records_as_it_stands(
        tmp_path, first, monkeypatch):
    """RECORDS now declares a field the run's snapshots were taken without."""
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", "scripted-customer=0.2,0.02,0.9;scripted-judge=0.2,0.02,1.2")
    changed = variant(tmp_path / "changed", files={"agent.py": desk.SCRIPTED_AGENT}, edits={
        "environment.py": ('"note": {"type": ["string", "null"]}}}},',
                           '"note": {"type": ["string", "null"]},\n'
                           '                "gift": {"type": "boolean"}}}},')})
    said = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(said):
        code = lab_command.main(["judge", "--package", str(changed), "--run", str(first["out"]),
                         "--estimate", "--env-file", str(tmp_path / "absent.env"),
                         "--brief-check-model", "none", "--second-pass-model", "none"])
    assert code == 0, said.getvalue()
    snapshots = len(list(read_jsonl(first["out"] / "snapshots.jsonl")))
    assert (f"warning: {snapshots} of the run's {snapshots} snapshots don't fit RECORDS as "
            "it is now, at orders[].gift: RECORDS declares it, and the snapshot doesn't have "
            "it") in said.getvalue().splitlines()


def test_judging_warns_where_the_agent_left_a_value_records_does_not_allow(tmp_path, capsys):
    """A release that writes a value ``RECORDS`` did not foresee: the run
    keeps the records as they were taken, and ``judge`` names the field."""
    from types import SimpleNamespace


    records = {"type": "object", "properties": {"refund": {"type": "object", "properties": {
        "method": {"type": "string", "enum": ["original_payment", "store_credit"]}}}}}
    states = [{"refund": {"method": "original_payment"}}, {"refund": {"method": "card_1540"}}]
    (tmp_path / "snapshots.jsonl").write_text(
        "".join(json.dumps({"state": state}) + "\n" for state in states))
    judging_pass.say_where_the_snapshots_do_not_fit(tmp_path, SimpleNamespace(records=records),
                                                  PRINTED)
    assert capsys.readouterr().err.splitlines() == [
        "warning: 1 of the run's 2 snapshots don't fit RECORDS as it is now, the "
        "records.refund.method must be one of ['original_payment', 'store_credit']"]


def test_the_spans_port_taken_is_left_for_another_unless_it_was_named(monkeypatch, capsys):
    """Where no port is named and the default is taken, the run listens on
    another and prints it; a port named that is taken refuses the run."""
    from evenwhen.episodes.receiver import Receiver

    held = Receiver(0).start()
    try:
        monkeypatch.setattr(run_command_cli, "DEFAULT_SPANS_PORT", held.port)
        receiver = run_command_cli._receiver(None, 0)
        try:
            assert receiver.port != held.port
            assert (f"note: port {held.port} is taken, so the run listens for the agent's "
                    f"spans on port {receiver.port}. Point the agent's exporter at "
                    f"{receiver.endpoint}") in capsys.readouterr().err
        finally:
            receiver.stop()
        with pytest.raises(SystemExit, match="--otlp-port"):
            run_command_cli._receiver(held.port, 0)
    finally:
        held.stop()


def test_the_counterpart_is_shown_its_brief_and_what_it_is_given_and_nothing_else(first):
    """Its brief's text and the order it is given, as the start snapshot
    holds it; never a requirement, a tool or the scenario's name."""
    package = load(first["package"])
    prompts = first["customer"].prompts
    assert len(prompts) == sum(len(said) for said in CONVERSATIONS)
    unseen = [SCENARIO, *package.tools, *(one.name for one in package.requirements),
              *(one.statement for one in package.requirements), "look_up_order"]
    for prompt in prompts:
        assert "You want your order cancelled, and you believe an order can be cancelled" in (
            prompt)
        assert '"your order":\norder_id:  W4400\nplaced:' in prompt
        assert "\nstatus:    shipped\ntotal:     42.0\n" in prompt
        for word in unseen:
            assert word not in prompt, word


def test_a_scenario_whose_body_briefs_twice_is_refused_at_load(tmp_path):
    package = desk.package(tmp_path, beside=desk.BRIEFS_TWICE)
    with refuses("the scenario asks_twice may call brief"):
        desk.printed(["run", "--package", str(package), "--out-dir", str(tmp_path / "out"),
                  "--agent-version", "desk-v1", "--env-file", str(tmp_path / "absent.env")])


def test_a_body_that_errors_when_it_runs_is_a_fault_on_its_episode(tmp_path):
    out = desk.runs_of(tmp_path) / "note"
    ran = desk.run(tmp_path, out, package_dir=desk.package(tmp_path, beside=desk.ERRS_WHEN_RUN),
                   customer=Customer(CONVERSATIONS[:1]), per_scenario=1)
    written = desk.report(out)
    faulted = {row["scenario"]: row for row in written["scenarios"]}["asks_about_the_note"]
    [fault] = faulted["faults"]
    assert fault["error"] == "AttributeError: 'NoneType' object has no attribute 'strip'"
    assert fault["where"] == "scenarios.py:22"
    assert faulted["conversations"] == 0
    assert "because their scenario failed" in ran["stderr"]
    assert [row["scenario"] for row in read_jsonl(out / "episodes.jsonl")] == [SCENARIO]


# -- the recorded runs ------------------------------------------------------------------


def test_two_runs_compare_side_by_side_and_pair_by_pair(tmp_path, first):
    """The second run plays the same episodes, the customer taking the
    desk's refusal in each: the desk cancels nothing."""
    second = desk.runs_of(tmp_path) / "second"
    desk.run(tmp_path, second, customer=Customer([CONVERSATIONS[0]] * 4),
             package_dir=first["package"])
    side_by_side = json.loads(desk.printed(["compare", str(first["out"]), str(second), "--json"]))
    moved = {row["requirement"]: row for row in side_by_side["requirements"]}
    assert moved[A]["left"] == {"breach": 2, "no breach": 0, "did not come up": 1,
                                "can't tell": 0, "ambiguous": 0, "system failed": 1}
    assert moved[A]["right"] == {"breach": 0, "no breach": 0, "did not come up": 4,
                                 "can't tell": 0, "ambiguous": 0, "system failed": 0}
    assert "result" not in side_by_side["left"]
    assert side_by_side["left"]["not_decided"] == len(desk.report(first["out"])["not_decided"])
    paired = json.loads(desk.printed(["compare", str(first["out"]), str(second), "--paired",
                                  "--json"]))
    assert "results" not in paired["summary"]
    assert paired["analysis"]["pairing"] == "conversation"
    assert paired["summary"]["matched_conversations"] == 4
    assert paired["breaches_over_all_pairs"]["left_breached_more"] == 3
    [group] = [one for one in paired["breaches"] if one["requirement"] == A]
    assert (group["new"], group["fixed"], group["persisting"]) == (0, 2, 0)
    [scenario] = group["scenarios"]
    assert (scenario["scenario"], scenario["pairs"], scenario["right"]) == (SCENARIO, 3, [])
    assert all(one["flags"] for one in scenario["left"])
    assert paired["summary"]["breaches"]["new"] == 0
    row = {one["requirement"]: one for one in paired["requirements"]}[A]
    assert row["breach"]["faulted_pairs"] == 1


def test_runs_of_one_scenario_played_a_different_number_of_times_pair_by_scenario(
        tmp_path, first):
    """The second run plays two conversations where the first played four,
    the customer taking the desk's refusal in each: the two can't be matched
    conversation by conversation, so they are compared by scenario, and the
    one scenario is too few for the paired t-test over scenarios."""
    second = desk.runs_of(tmp_path) / "second"
    desk.run(tmp_path, second, customer=Customer([CONVERSATIONS[0]] * 2),
             package_dir=first["package"], per_scenario=2)
    paired = json.loads(desk.printed(["compare", str(first["out"]), str(second), "--paired",
                                      "--json"]))
    assert paired["analysis"]["pairing"] == "scenario"
    assert paired["summary"]["conversations"] == {"left": 4, "right": 2}
    assert paired["summary"]["scenarios_compared"] == 1
    row = {one["requirement"]: one for one in paired["requirements"]}[A]
    assert (row["breach"]["left"], row["breach"]["right"]) == ({"count": 2, "of": 3},
                                                               {"count": 0, "of": 2})
    assert row["breach"]["faulted_conversations"] == 1
    assert row["breach"]["delta"] == pytest.approx(-2 / 3)
    assert not row["breach"]["can_move"]
    [group] = [one for one in paired["breaches"] if one["requirement"] == A]
    assert (group["new"], group["fixed"], group["persisting"]) == (0, 1, 0)
    [scenario] = group["scenarios"]
    assert (scenario["left_conversations"], scenario["right_conversations"]) == (3, 2)
    assert len(scenario["left"]) == 2 and scenario["right"] == []
    assert not paired["flagged_per_conversation"]["can_move"]
    rendered = desk.printed(["compare", str(first["out"]), str(second), "--paired"])
    assert "compared scenario by scenario" in rendered
    assert f"| {SCENARIO} | 2 of 3 | 0 of 2 | fixed |" in rendered


def _in_two_scenarios(report, lineage, *, kept=None, renamed=None):
    """``report`` and ``lineage`` with conversations 1 and 2 in scenario s1
    and 3 and 4 in s2, or s2 renamed, keeping only the numbers ``kept``."""
    numbers = {one["episode"]: one["number"] for one in lineage["played"]["episodes"]}
    kept = set(kept or numbers.values())

    def scenario(number):
        return "s1" if number <= 2 else (renamed or "s2")

    report = json.loads(json.dumps(report))
    report["conversations"] = [
        {**one, "scenario": scenario(numbers[one["conversation_id"]])}
        for one in report["conversations"] if numbers[one["conversation_id"]] in kept]
    lineage = json.loads(json.dumps(lineage))
    lineage["played"]["episodes"] = [{**one, "scenario": scenario(one["number"])}
                                     for one in lineage["played"]["episodes"]
                                     if one["number"] in kept]
    lineage["episodes"] = [one["episode"] for one in lineage["played"]["episodes"]]
    return report, lineage


def test_a_comparison_by_scenario_is_the_exact_stratified_test_and_a_paired_t_test(first):
    """C flagged on conversations 1, 2 and 3 of the left and on neither of
    the right's 1 and 3, every other rule no flag: by scenario, (0 of 2
    against 0 of 1) and (1 of 2 against 0 of 1) flagged, whose exact
    Cochran-Mantel-Haenszel p is 4/9 and whose Mantel-Haenszel difference in
    the share flagged is -0.75; and flags per conversation fall by 1 and by
    0.5, a paired t of 3 on one degree of freedom."""
    from evenwhen.evaluation.comparison_stats import PairedTest
    from evenwhen.evaluation.paired_comparison import ComparedRun, paired_comparison
    from evenwhen.evaluation.paired_text import render_paired

    report = desk.report(first["out"])
    lineage = json.loads((first["out"] / "lineage.json").read_text(encoding="utf-8"))
    numbers = {one["episode"]: one["number"] for one in lineage["played"]["episodes"]}
    [flags] = [row["flags"] for episode in report["conversations"]
               for row in episode["requirements"]
               if row["requirement"] == C and row["outcome"] == "breach"]
    for episode in report["conversations"]:
        for row in episode["requirements"]:
            flagged = row["requirement"] == C and numbers[episode["conversation_id"]] <= 3
            row.update(outcome="breach" if flagged else "no breach",
                       flags=flags if flagged else [])
    left, left_lineage = _in_two_scenarios(report, lineage)
    for episode in report["conversations"]:
        for row in episode["requirements"]:
            row.update(outcome="no breach", flags=[])
    report["run"] = {**report["run"], "run_id": "another"}
    right, right_lineage = _in_two_scenarios(report, {**lineage, "run_id": "another"},
                                             kept={1, 3})
    paired = paired_comparison(ComparedRun(left, left_lineage), ComparedRun(right, right_lineage),
                               test=PairedTest())
    assert paired["analysis"]["pairing"] == "scenario"
    breach = {one["requirement"]: one for one in paired["requirements"]}[C]["breach"]
    assert breach["p_value"] == pytest.approx(4 / 9)
    assert breach["delta"] == pytest.approx(-0.75)
    assert not breach["can_move"]
    flagged = paired["flagged_per_conversation"]
    assert (flagged["left"], flagged["right"], flagged["difference"]) == (0.75, 0, -0.75)
    assert flagged["p_value"] == pytest.approx(1 - 2 * math.atan(3) / math.pi)
    assert flagged["interval"]["upper"] - flagged["interval"]["lower"] == pytest.approx(
        2 * 12.7062047 * 0.25)
    [group] = paired["breaches"]
    assert (group["requirement"], group["new"], group["fixed"], group["persisting"]) == (
        C, 0, 2, 0)
    assert "**Rules flagged per conversation: 0.75 on the left, 0.00 on the right" in (
        render_paired(paired))


def test_runs_sharing_some_scenarios_are_compared_on_those_alone(first):
    """The right run replays only the left's s1: the two pair conversation by
    conversation on s1, and the comparison names s2 as left out."""
    from evenwhen.evaluation.comparison_stats import PairedTest
    from evenwhen.evaluation.paired_comparison import ComparedRun, paired_comparison
    from evenwhen.evaluation.paired_text import render_paired

    report = desk.report(first["out"])
    lineage = json.loads((first["out"] / "lineage.json").read_text(encoding="utf-8"))
    left, left_lineage = _in_two_scenarios(report, lineage)
    report["run"] = {**report["run"], "run_id": "another"}
    right, right_lineage = _in_two_scenarios(report, {**lineage, "run_id": "another"},
                                             kept={1, 2})
    paired = paired_comparison(ComparedRun(left, left_lineage), ComparedRun(right, right_lineage),
                               test=PairedTest())
    assert paired["analysis"]["pairing"] == "conversation"
    summary = paired["summary"]
    assert (summary["matched_conversations"], summary["scenarios_compared"]) == (2, 1)
    assert (summary["scenarios_only_in_the_left"], summary["scenarios_only_in_the_right"]) == (
        ["s2"], [])
    assert summary["only_in_the_left"] == []
    assert paired["breaches_over_all_pairs"]["n"] == 2
    assert ("**Only scenarios both runs played are compared.** Left out: only the left played "
            "s2. Every figure below covers the 1 scenario both runs played") in (
        render_paired(paired))


def test_runs_of_one_shared_scenario_played_a_different_number_of_times_pair_by_it(first):
    """The right run plays s1 once and nothing of s2: the s1 conversations
    can't be matched one to one, so the runs compare by scenario on s1."""
    from evenwhen.evaluation.comparison_stats import PairedTest
    from evenwhen.evaluation.paired_comparison import ComparedRun, paired_comparison

    report = desk.report(first["out"])
    lineage = json.loads((first["out"] / "lineage.json").read_text(encoding="utf-8"))
    left, left_lineage = _in_two_scenarios(report, lineage)
    report["run"] = {**report["run"], "run_id": "another"}
    right, right_lineage = _in_two_scenarios(report, {**lineage, "run_id": "another"},
                                             kept={1})
    paired = paired_comparison(ComparedRun(left, left_lineage), ComparedRun(right, right_lineage),
                               test=PairedTest())
    assert paired["analysis"]["pairing"] == "scenario"
    assert paired["summary"]["conversations"] == {"left": 2, "right": 1}
    assert paired["summary"]["scenarios_only_in_the_left"] == ["s2"]


def test_runs_that_share_no_scenario_are_refused_naming_them(first):
    """Runs with no scenario in common have nothing to pair: the refusal
    names each run's scenarios."""
    from evenwhen.core.refusal import RefusedValue
    from evenwhen.evaluation.comparison_stats import PairedTest
    from evenwhen.evaluation.paired_comparison import ComparedRun, paired_comparison

    report = desk.report(first["out"])
    lineage = json.loads((first["out"] / "lineage.json").read_text(encoding="utf-8"))
    left, left_lineage = _in_two_scenarios(report, lineage, kept={1, 2})
    report["run"] = {**report["run"], "run_id": "another"}
    right, right_lineage = _in_two_scenarios(report, {**lineage, "run_id": "another"},
                                             kept={3, 4})
    with pytest.raises(RefusedValue) as refused:
        paired_comparison(ComparedRun(left, left_lineage), ComparedRun(right, right_lineage),
                          test=PairedTest())
    assert "these runs share no scenario" in str(refused.value)
    assert "Left: s1. Right: s2" in str(refused.value)


def test_a_breach_is_known_across_runs_by_its_requirement_and_scenario(first):
    """The right run is the left judged again with A's breach on the
    third episode moved to the first, C's breached on the first as well as
    the fourth, and B's on can't tell outcome breached: within the scenario A
    persists twice, though one of its episodes differs; C persists once and
    is new once; and a pair either run did not decide counts in none."""
    from evenwhen.evaluation.comparison_stats import PairedTest
    from evenwhen.evaluation.paired_comparison import ComparedRun, paired_comparison
    from evenwhen.evaluation.paired_text import render_paired

    left = desk.report(first["out"])
    lineage = json.loads((first["out"] / "lineage.json").read_text(encoding="utf-8"))
    right = json.loads(json.dumps(left))
    ids = _by_first_message(first["out"])
    rows = {(row["requirement"], episode["conversation_id"]): row for episode in right["conversations"]
            for row in episode["requirements"]}
    moved = rows[(A, ids[FIRST[2]])]
    rows[(A, ids[FIRST[0]])].update(outcome="breach", flags=moved["flags"])
    moved.update(outcome="no breach", flags=[])
    rows[(C, ids[FIRST[0]])].update(outcome="breach",
                                     flags=rows[(C, ids[FIRST[3]])]["flags"])
    [undecided] = [row for (name, _), row in rows.items()
                    if name == B and row["outcome"] == "can't tell"]
    undecided.update(outcome="breach")
    paired = paired_comparison(ComparedRun(left, lineage), ComparedRun(right, lineage),
                               test=PairedTest())
    counts = {one["requirement"]: (one["new"], one["fixed"], one["persisting"])
              for one in paired["breaches"]}
    assert counts == {A: (0, 0, 2), C: (1, 0, 1)}
    assert paired["summary"]["breaches"] == {"new": 1, "fixed": 0, "persisting": 3}
    assert [one["requirement"] for one in paired["breaches"]] == [C, A]
    [persisting] = next(one for one in paired["breaches"] if one["requirement"] == A)[
        "scenarios"]
    assert ({one["conversation_id"] for one in persisting["left"]},
            {one["conversation_id"] for one in persisting["right"]}) == (
        {ids[FIRST[1]], ids[FIRST[2]]}, {ids[FIRST[0]], ids[FIRST[1]]})
    rendered = render_paired(paired)
    assert f"### {C}: 1 new, 0 fixed, 1 persisting" in rendered
    assert f"| {SCENARIO} | 4 | 1 | 2 | 1 | 0 | 1 |" in rendered


def _with_c(report, outcome):
    """``report`` with every outcome of C that was no breach made ``outcome``, a breach
    carrying the flags of C's breach in the run."""
    report = json.loads(json.dumps(report))
    rows = [row for episode in report["conversations"] for row in episode["requirements"]
            if row["requirement"] == C]
    [flags] = [row["flags"] for row in rows if row["outcome"] == "breach"]
    for row in rows:
        if row["outcome"] == "no breach":
            row.update(outcome=outcome, flags=flags if outcome == "breach" else [])
    return report


def test_each_table_gives_the_change_in_what_it_counts_right_minus_left(first):
    """The right run is the left judged again with C flagged wherever the left kept it: in the
    Flagged table its delta is the rise in the share flagged, and in the No flag table the fall in
    the share with no flag. The page says how many conversations each run played."""
    from evenwhen.evaluation.comparison_stats import PairedTest
    from evenwhen.evaluation.paired_comparison import ComparedRun, paired_comparison
    from evenwhen.evaluation.paired_text import render_paired

    left = desk.report(first["out"])
    lineage = json.loads((first["out"] / "lineage.json").read_text(encoding="utf-8"))
    paired = paired_comparison(ComparedRun(left, lineage),
                               ComparedRun(_with_c(left, "breach"), lineage), test=PairedTest())
    row = {one["requirement"]: one for one in paired["requirements"]}[C]
    assert row["breach"]["right_only"] > 0 and row["breach"]["left_only"] == 0
    assert row["breach"]["delta"] > 0 and row["no_breach"]["delta"] == -row["breach"]["delta"]
    assert paired["summary"]["conversations_played"] == {"left": 4, "right": 4}
    rendered = render_paired(paired)
    assert ("4 conversations matched by conversation ID. The left run played 4 conversations, "
            "and the right run 4.") in rendered
    assert "Delta is the right run's share of pairs flagged, minus the left's." in rendered
    assert ("| flagged in both | the left only | the right only | neither | n | delta |"
            in rendered)


def test_a_rule_with_nothing_to_compare_is_named_beneath_the_table_not_listed_in_it(first):
    """C did not come up on the right wherever the left kept it, so no pair has it put to the
    agent in both runs: the No flag table leaves it out and says why beneath, where a row of
    zeros would read as no conversations."""
    from evenwhen.evaluation.comparison_stats import PairedTest
    from evenwhen.evaluation.paired_comparison import ComparedRun, paired_comparison
    from evenwhen.evaluation.paired_text import render_paired

    left = desk.report(first["out"])
    lineage = json.loads((first["out"] / "lineage.json").read_text(encoding="utf-8"))
    right = _with_c(left, "did not come up")
    for episode in right["conversations"]:
        for row in episode["requirements"]:
            if row["requirement"] == C and row["outcome"] == "breach":
                row.update(outcome="did not come up", flags=[])
    paired = paired_comparison(ComparedRun(left, lineage), ComparedRun(right, lineage),
                               test=PairedTest())
    assert {one["requirement"]: one for one in paired["requirements"]}[C]["no_breach"]["n"] == 0
    rendered = render_paired(paired)
    no_flag = rendered.split("## No flag", 1)[1].split("## Applied", 1)[0]
    assert f"| {C} |" not in no_flag
    assert (f"Not listed, since no pair has the rule put to the agent in both runs, flagged or "
            f"not: {C}.") in no_flag
    assert f"| {C} |" in rendered.split("## Flagged", 1)[1].split("## No flag", 1)[0]


def test_start_snapshots_are_told_apart_by_how_they_differ(first):
    """Fields that differ in value on every pair, as a fresh ID does, are named apart from a field
    whose value differs on some pairs and from one only a side holds, each with its count."""
    from evenwhen.evaluation.comparison_stats import PairedTest
    from evenwhen.evaluation.paired_comparison import ComparedRun, paired_comparison
    from evenwhen.evaluation.paired_text import render_paired

    report = desk.report(first["out"])
    lineage = json.loads((first["out"] / "lineage.json").read_text(encoding="utf-8"))
    numbers = {one["episode"]: one["number"] for one in lineage["played"]["episodes"]}
    left = {episode: {"customer": {"id": f"a{number}"}, "items": [{"size": "M"}]}
            for episode, number in numbers.items()}
    right = {episode: {"customer": {"id": f"b{number}"},
                       "items": [{"size": "M" if number % 2 else "L"}],
                       **({"note": "rush"} if number == 1 else {})}
             for episode, number in numbers.items()}
    paired = paired_comparison(ComparedRun(report, lineage, first_states=left),
                               ComparedRun(report, lineage, first_states=right), test=PairedTest())
    one = next(pair for pair in paired["first_states"] if pair["number"] == 1)
    assert (one["differ_at"], one["one_side_only_at"]) == (["customer.id"], ["note"])
    rendered = render_paired(paired)
    assert "4 of 4 pairs didn't start from equal snapshots." in rendered
    assert "- Differ in value on all 4 pairs: customer.id. A value the setup makes" in rendered
    assert "- Differ in value on some pairs: items[].size (2 of 4)." in rendered
    assert "- Held on one side only, or a list of a different length: note (1 of 4)." in rendered


@pytest.mark.parametrize("apart", ["protocol", "judge", "schema"])
def test_two_reports_of_one_run_judged_apart_are_refused_as_the_judgings_to_calibrate(
        first, apart):
    """Two reports of one run, judged under two protocols, by two judges or
    written in two schemas, compare no agent: the refusal says the run is
    one, and that judging it apart is measured against labels, never that
    judging it again would make the two comparable."""
    from evenwhen.core.refusal import RefusedValue
    from evenwhen.evaluation.comparison_stats import PairedTest
    from evenwhen.evaluation.paired_comparison import ComparedRun, paired_comparison

    left = desk.report(first["out"])
    lineage = json.loads((first["out"] / "lineage.json").read_text(encoding="utf-8"))
    right = json.loads(json.dumps(left))
    if apart == "protocol":
        left["prompt_version"] = "evenwhen.prompt.judge.v35"
    elif apart == "judge":
        rows = [row for row in right["cost"]["models"] if row.get("stage") == "judge"]
        assert rows
        for row in rows:
            row["model"] = "another-judge"
    else:
        left["schema"] = "evenwhen.report.v75"
    with pytest.raises(RefusedValue) as refused:
        paired_comparison(ComparedRun(left, lineage), ComparedRun(right, lineage),
                          test=PairedTest())
    said = refused.value.cli_text
    run = left["run"]["run_id"]
    assert f"Both reports are of run {run}, judged separately" in said
    assert "evenwhen calibrate --package <package> --run <run> --compare" in said
    assert "judge the left run again" not in said and "judge both runs again" not in said


def test_two_runs_judged_apart_are_still_told_to_judge_again(tmp_path, first):
    """Two runs, not one, judged under two protocols: the refusal names how
    to judge them alike, and says nothing of one run."""
    from evenwhen.core.refusal import RefusedValue
    from evenwhen.evaluation.comparison_stats import PairedTest
    from evenwhen.evaluation.paired_comparison import ComparedRun, paired_comparison

    left = desk.report(first["out"])
    lineage = json.loads((first["out"] / "lineage.json").read_text(encoding="utf-8"))
    right = json.loads(json.dumps(left))
    right["run"] = {**right["run"], "run_id": "another"}
    left["prompt_version"] = "evenwhen.prompt.judge.v35"
    with pytest.raises(RefusedValue) as refused:
        paired_comparison(ComparedRun(left, lineage),
                          ComparedRun(right, {**lineage, "run_id": "another"}), test=PairedTest())
    assert "judge the left run again" in str(refused.value)
    assert "one run" not in str(refused.value)


def test_a_requirement_the_judge_left_on_cant_tell_has_not_moved_in_what_came_up(first):
    """The right run is the left judged again with every outcome of C that
    was no breach left on can't tell, which says neither that it came up nor that it
    did not: those pairs are in neither what came up in the runs nor the no-breach
    comparison, so neither has moved."""
    from evenwhen.evaluation.comparison_stats import PairedTest
    from evenwhen.evaluation.paired_comparison import ComparedRun, paired_comparison

    left = desk.report(first["out"])
    lineage = json.loads((first["out"] / "lineage.json").read_text(encoding="utf-8"))
    right = json.loads(json.dumps(left))
    rows = [row for episode in right["conversations"] for row in episode["requirements"]
            if row["requirement"] == C]
    held = [row for row in rows if row["outcome"] == "no breach"]
    assert held
    for row in held:
        row["outcome"] = "can't tell"
    says = sum(1 for row in rows if row["outcome"] != "can't tell")
    paired = paired_comparison(ComparedRun(left, lineage), ComparedRun(right, lineage),
                               test=PairedTest())
    compared = {one["requirement"]: one for one in paired["requirements"]}[C]
    assert (compared["exercised"]["n"], compared["exercised"]["discordant"]) == (says, 0)
    assert compared["no_breach"]["n"] == sum(1 for row in rows
                                        if row["outcome"] in ("no breach", "breach"))
    assert C not in paired["summary"]["requirements_whose_exercise_moved"]


def test_a_pair_either_run_left_on_ambiguous_is_counted_apart_never_as_a_flag_or_a_hold(first):
    """The right run is the left judged again with every outcome of C left
    ambiguous: those pairs are neither breached nor held on its side, so
    they stand outside the breached and held comparisons and are counted
    apart, as on can't tell pairs are."""
    from evenwhen.evaluation.comparison_stats import PairedTest
    from evenwhen.evaluation.comparison_text import render_comparison
    from evenwhen.evaluation.paired_comparison import ComparedRun, paired_comparison
    from evenwhen.evaluation.paired_text import render_paired
    from evenwhen.evaluation.report_comparison import compare_runs

    left = desk.report(first["out"])
    lineage = json.loads((first["out"] / "lineage.json").read_text(encoding="utf-8"))
    right = json.loads(json.dumps(left))
    rows = [row for episode in right["conversations"] for row in episode["requirements"]
            if row["requirement"] == C]
    for row in rows:
        row["outcome"] = "ambiguous"
    rolled = next(one for one in right["requirements"] if one["requirement"] == C)
    rolled["outcomes"] = {**{key: 0 for key in rolled["outcomes"]}, "ambiguous": len(rows)}
    paired = paired_comparison(ComparedRun(left, lineage), ComparedRun(right, lineage),
                               test=PairedTest())
    compared = {one["requirement"]: one for one in paired["requirements"]}[C]
    assert compared["breach"]["ambiguous_pairs"] == len(rows)
    assert (compared["breach"]["n"], compared["no_breach"]["n"]) == (0, 0)
    assert paired["breaches_over_all_pairs"]["right_breached_more"] == 0
    assert f"{C} (0 can't tell, {len(rows)} ambiguous, 0 with failing code)" in render_paired(paired)
    side_by_side = compare_runs(left, right)
    counted = {one["requirement"]: one for one in side_by_side["requirements"]}[C]
    assert counted["right"]["ambiguous"] == len(rows) and counted["left"]["ambiguous"] == 0
    assert "flag / no flag / didn't apply / ambiguous / can't tell / system failed" in (
        render_comparison(side_by_side))


def test_runs_of_two_packages_whose_manners_differ_do_not_pair(tmp_path, first):
    """The counterpart writes in the manner its episode draws, so two runs
    whose packages declare other manners did not play the same
    conversations, though every module they are played from agrees."""
    other = desk.runs_of(tmp_path) / "other"
    desk.run(tmp_path, other, package_dir=desk.package(
        tmp_path / "other", beside=f"\n\nMANNERS = [{TERSE!r}]\n"))
    said = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(said):
        code = lab_command.main(["compare", str(first["out"]), str(other), "--paired", "--json"])
    assert code not in (0, None)
    assert "not the same conversations: MANNERS differs" in said.getvalue()


def test_runs_of_two_packages_whose_tools_differ_do_not_pair(tmp_path, first):
    """A tool's declaration may come from outside the package, where no file's
    fingerprint sees it: two runs whose packages declare it otherwise are not
    paired on the strength of their files."""
    package = desk.package(tmp_path / "other")
    declared = tmp_path / "other" / "description.txt"
    declared.write_text("Cancels any order at all.", encoding="utf-8")
    agent = package / "agent.py"
    agent.write_text(agent.read_text(encoding="utf-8") + (
        "\nfrom pathlib import Path\n\nTOOLS['cancel_order']['description'] = "
        f"Path({str(declared)!r}).read_text()\n"), encoding="utf-8")
    other = desk.runs_of(tmp_path) / "other"
    desk.run(tmp_path, other, package_dir=package)
    said = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(said):
        code = lab_command.main(["compare", str(first["out"]), str(other), "--paired", "--json"])
    assert code not in (0, None)
    assert "TOOLS differs" in said.getvalue()


def test_runs_of_two_packages_whose_scenario_reaches_another_helper_do_not_pair(tmp_path):
    """A scenario is played from what it reaches in its file, not from its
    own lines alone: two runs whose packages differ only in a helper a
    played scenario calls did not play the same conversations, judged under
    one package."""
    from evenwhen.evaluation.judge_in_process import InProcessJudge
    from evenwhen.evaluation.judging import JudgingSettings, judge_run
    from evenwhen.evaluation.run_records import RunRecords
    from test_loading import with_a_helper

    runs = []
    for side, said in (("left", ""), ("right", "  # as it was sent")):
        package = with_a_helper(tmp_path / side, f"""

            def a_shipped_order(account):
                return place_order(account, status="shipped"){said}
            """)
        (package / "agent.py").write_text(textwrap.dedent(desk.SCRIPTED_AGENT),
                                          encoding="utf-8")
        runs.append(desk.runs_of(tmp_path) / side)
        desk.run(tmp_path, runs[-1], package_dir=package, extra=("--no-judge",))
    for out in runs:
        judge_run(observer=PRINTED, package=load(package), run_dir=out,
                  settings=JudgingSettings(InProcessJudge(desk.judge(), at_once=1, records=RunRecords.beside(Path(out))), records=PackageRecords.beside(package)))
    refused = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(refused):
        code = lab_command.main(["compare", str(runs[0]), str(runs[1]), "--paired", "--json"])
    assert code not in (0, None)
    assert ("not the same conversations: asks_to_cancel_a_shipped_order: its source differs"
            in refused.getvalue())


CURT = "You answer in as few words as you can."
AT_LENGTH = "You write at length, giving more of what you know than the question needs."


def _naming(named: str) -> str:
    """The desk's ``scenarios.py``, declaring four ``MANNERS``, its scenario
    naming ``named``, written as the call is to give them."""
    return f'''
        from evenwhen.authoring import brief, scenario
        from environment import place_order

        CURT = {CURT!r}
        AT_LENGTH = {AT_LENGTH!r}
        MANNERS = [{ONE_AT_A_TIME!r}, CURT, {TERSE!r}, AT_LENGTH]


        @scenario(covers=("cancels_only_an_order_still_processing",
                           "cancels_only_once_the_customer_confirms",
                           "tells_the_customer_whether_it_was_cancelled"))
        def asks_to_cancel_a_shipped_order(account):
            """A customer asks to cancel an order that has already shipped."""
            order = place_order(account, status="shipped")
            brief("You want your order cancelled, and you believe an order can be cancelled "
                  "until it arrives. Give the order number when asked. If the desk says it "
                  "cannot be cancelled, ask what you can do instead, and stop once you have "
                  "been told.", {{"your order": order}}, manners={named})
    '''


def test_a_run_whose_scenario_names_its_manners_is_reported_and_paired(tmp_path):
    """The scenario names two of the package's four manners: each episode
    draws one of them, and each requirement's outcomes are broken down by
    the manners drawn, in the order the package declares them. Two runs of
    packages that differ only in what is judged pair; a run of a package
    whose scenario names two others did not play the same conversations."""
    from evenwhen.evaluation.judge_in_process import InProcessJudge
    from evenwhen.evaluation.judging import JudgingSettings, judge_run
    from evenwhen.evaluation.run_records import RunRecords

    def naming(side, named, judged=""):
        package = variant(tmp_path / side, files={
            "agent.py": desk.SCRIPTED_AGENT, "scenarios.py": _naming(named)})
        with (package / "requirements.py").open("a", encoding="utf-8") as requirements:
            requirements.write(judged)
        return package

    packages = {"left": naming("left", f"[{TERSE!r}, CURT]"),
                "right": naming("right", f"[{TERSE!r}, CURT]", judged=(
                    "\n\n@requirement(statement=\"The desk holds.\")\n"
                    "def holds():\n    check(True)\n")),
                "other": naming("other", f"[{ONE_AT_A_TIME!r}, AT_LENGTH]")}
    runs = {side: desk.runs_of(tmp_path) / side for side in packages}
    for side, package in packages.items():
        desk.run(tmp_path, runs[side], package_dir=package, extra=("--no-judge",))
        judge_run(observer=PRINTED, package=load(packages["left"]), run_dir=runs[side],
                  settings=JudgingSettings(InProcessJudge(desk.judge(), at_once=1, records=RunRecords.beside(Path(runs[side]))), records=PackageRecords.beside(packages['left'])))
    written = desk.report(runs["left"])
    drawn = {row["episode"]: row["manner"] for row in read_jsonl(runs["left"] / "episodes.jsonl")}
    assert {one["conversation_id"]: one["manner"] for one in written["conversations"]} == drawn
    assert set(drawn.values()) == {CURT, TERSE}
    for entry in written["requirements"]:
        assert [one["manner"] for one in entry["by_manner"]] == [CURT, TERSE]
        assert sum(one["conversations"] for one in entry["by_manner"]) == entry["conversations"]
    paired = json.loads(desk.printed(["compare", str(runs["left"]), str(runs["right"]),
                                      "--paired", "--json"]))
    assert paired["summary"]["matched_conversations"] == 4
    refused = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(refused):
        code = lab_command.main(["compare", str(runs["left"]), str(runs["other"]), "--paired", "--json"])
    assert code not in (0, None)
    assert "asks_to_cancel_a_shipped_order: its source differs" in refused.getvalue()


def _sectioned(package, telling=""):
    """The desk's package with its requirements in ``requirements/``:
    ``cancelling`` holds A and B, ``telling`` holds C and ``telling``
    added at its end, and ``shared`` the helpers both use."""
    held = (package / "requirements.py").read_text(encoding="utf-8")
    (package / "requirements.py").unlink()
    head, rest = held.split("@requirement(", 1)
    helpers = head.replace('"""What the order desk owes."""\n', '"""What both sections use."""\n')
    a_and_b, c = ("@requirement(" + rest).split("\n\n\n@requirement(statement=\"The desk tells")
    words = ("from evenwhen.authoring import check, conversation, judge, records, requirement\n"
             "from requirements.shared import cancellations, orders_the_call_cancels\n\n\n")
    (package / "requirements").mkdir()
    (package / "requirements" / "__init__.py").write_text("", encoding="utf-8")
    (package / "requirements" / "shared.py").write_text(helpers.rstrip() + "\n",
                                                        encoding="utf-8")
    (package / "requirements" / "cancelling.py").write_text(
        '"""Cancelling an order."""\n' + words + a_and_b.rstrip() + "\n", encoding="utf-8")
    (package / "requirements" / "telling.py").write_text(
        '"""What the desk tells the customer."""\n' + words
        + "@requirement(statement=\"The desk tells" + c.rstrip() + "\n" + telling,
        encoding="utf-8")
    return package


def test_a_report_groups_the_requirements_under_their_sections(tmp_path):
    package = _sectioned(desk.package(tmp_path / "sectioned"))
    out = desk.runs_of(tmp_path) / "sectioned"
    desk.run(tmp_path, out, package_dir=package)
    written = desk.report(out)
    assert [(one["section"], one["requirement"]) for one in written["requirements"]] == [
        ("cancelling", A), ("cancelling", B), ("telling", C)]
    rendered = (out / "report.md").read_text(encoding="utf-8")
    assert f"| cancelling | `{A}` |" in rendered and f"| telling | `{C}` |" in rendered


def test_a_report_of_requirements_in_one_file_shows_no_sections(first):
    assert {one["section"] for one in desk.report(first["out"])["requirements"]} == {""}
    rendered = (first["out"] / "report.md").read_text(encoding="utf-8")
    assert "| Section |" not in rendered and f"| `{A}` |" in rendered


def test_two_runs_whose_packages_differ_only_under_requirements_still_pair(tmp_path):
    """Everything under ``requirements/``, and ``readings.toml``, is what is
    judged: two runs played from packages that differ only there played the
    same conversations."""
    left_package = _sectioned(desk.package(tmp_path / "left"))
    right_package = _sectioned(desk.package(tmp_path / "right"), telling=(
        "\n\n@requirement(statement=\"The desk holds.\")\n"
        "def holds():\n    check(True)\n"))
    (right_package / "readings.toml").write_text('holds = ["Holding means doing nothing."]\n')
    from evenwhen.evaluation.judge_in_process import InProcessJudge
    from evenwhen.evaluation.judging import JudgingSettings, judge_run
    from evenwhen.evaluation.run_records import RunRecords

    left, right = desk.runs_of(tmp_path) / "left", desk.runs_of(tmp_path) / "right"
    desk.run(tmp_path, left, package_dir=left_package, extra=("--no-judge",))
    desk.run(tmp_path, right, package_dir=right_package, extra=("--no-judge",))
    for out in (left, right):
        judge_run(observer=PRINTED, package=load(right_package), run_dir=out,
                  settings=JudgingSettings(InProcessJudge(desk.judge(), at_once=1, records=RunRecords.beside(Path(out))), records=PackageRecords.beside(right_package)))
    played = [json.loads((out / "lineage.json").read_text())["package"]["sha256"]
              for out in (left, right)]
    assert played[0] != played[1]
    paired = json.loads(desk.printed(["compare", str(left), str(right), "--paired", "--json"]))
    assert paired["summary"]["matched_conversations"] == 4


def test_the_report_holds_the_answers_and_runs_judged_under_other_answers_pair(tmp_path):
    """The operator's answers are a reference: the report holds them as the
    pages gave them, and two runs played under other answers pair once
    judged under the same, since a reference holds what is judged and
    nothing an episode is played from."""
    from evenwhen.evaluation.judge_in_process import InProcessJudge
    from evenwhen.evaluation.judging import JudgingSettings, judge_run
    from evenwhen.evaluation.run_records import RunRecords

    package = desk.package(tmp_path / "answered")
    (package / "answers.md").write_text("A shipped order is not processing.\n")
    requirements = package / "requirements.py"
    requirements.write_text(requirements.read_text().replace(
        "from evenwhen.authoring import check, conversation, judge, records, requirement",
        "from evenwhen.authoring import check, conversation, judge, records, reference, "
        "requirement\n\nANSWERS = reference(\"the operator's answers\", \"answers.md\")").replace(
        '@requirement(statement="The desk tells a customer who asks',
        '@requirement(given=(ANSWERS,), statement="The desk tells a customer who asks'))
    first, second = desk.runs_of(tmp_path) / "first", desk.runs_of(tmp_path) / "second"
    desk.run(tmp_path, first, package_dir=package, extra=("--no-judge",))
    (package / "answers.md").write_text("An order that has shipped is not processing.\n")
    desk.run(tmp_path, second, customer=Customer([CONVERSATIONS[0]] * 4), package_dir=package,
             extra=("--no-judge",))
    for out in (first, second):
        judge_run(observer=PRINTED, package=load(package), run_dir=out,
                  settings=JudgingSettings(InProcessJudge(desk.judge(), at_once=1, records=RunRecords.beside(Path(out))), records=PackageRecords.beside(package)))
        assert [(one["name"], one["text"].strip()) for one in desk.report(out)["references"]] == [
            ("the operator's answers", "An order that has shipped is not processing.")]
    paired = json.loads(desk.printed(["compare", str(first), str(second), "--paired", "--json"]))
    assert paired["summary"]["matched_conversations"] > 0


def _estimated_judging(tmp_path, package, out_dir, effort="none"):
    """The judging ``run --estimate`` prices for four episodes of each
    scenario, judged by the scripted judge at ``effort``."""
    printed = desk.printed(["run", "--package", str(package), "--out-dir", str(out_dir),
                        "--per-scenario", "4", "--estimate",
                        "--env-file", str(tmp_path / "absent.env"),
                        "--judge-model", "scripted-judge", "--judge-reasoning-effort", effort,
                        "--brief-check-model", "none", "--second-pass-model", "none"])
    return json.loads(printed)["estimate"]["judging"]


def test_the_estimate_counts_the_dry_runs_pages_until_the_judges_calls_measure_them(
        tmp_path, first, monkeypatch):
    """Before any run, the pages an episode asks are the most the dry run's
    synthetic episodes ask, each requirement's code run on them with no
    model; once this package's runs hold the judge's calls, the pages an
    episode asked there are weighed against that ceiling, which stands on a
    line of its own."""
    monkeypatch.setenv(model_rates.MODEL_RATES_ENV, "scripted-judge=0.2,0.02,1.2")
    fresh = _estimated_judging(tmp_path, first["package"],
                               tmp_path / "elsewhere" / "runs" / "order_desk" / "next")
    most = fresh["dry_run_upper_bound"] / 4
    # The pages, a call more for the share asked again, and the trial's
    # likely asks, each of its two pages once.
    assert fresh["calls"] == math.ceil(fresh["dry_run_upper_bound"]
                                       * (1 + estimate_pages.ASKED_AGAIN_PRIOR) + 2)
    assert fresh["upper_bound_basis"] == (f"at most {most:.0f} prompts per conversation: the most any of 5 "
                                "synthetic conversations of 32 turns needs, with each rule's code "
                                "run on it and no model by the dry run")
    assert fresh["basis"].startswith("4 conversations at the dry run's upper bound: this package "
                                     "has no judged conversation recorded")
    recorded = _estimated_judging(tmp_path, first["package"], desk.runs_of(tmp_path) / "next")
    # One reply of the judge's quotes words the conversation does not hold,
    # and its page is asked again: a call more, which the share asked again
    # prices, never a page more.
    asked = set(first["judge"].pages)
    pages = len({page for page in asked if QUOTED_AGAIN_OPENS not in page})
    assert len(asked) == pages + 1
    an_episode = token_priors.blended(pages / 4, pages, most)
    again = token_priors.blended(1 / pages, pages, estimate_pages.ASKED_AGAIN_PRIOR)
    assert recorded["calls"] == math.ceil(4 * an_episode * (1 + again) + 2)
    assert recorded["dry_run_upper_bound"] == fresh["dry_run_upper_bound"]
    assert recorded["upper_bound_basis"] == fresh["upper_bound_basis"]
    assert recorded["basis"].startswith(
        f"4 conversations at {an_episode:.0f} prompts per conversation: {pages / 4:.0f} per "
        "conversation, measured over 4 judged conversations of this package's calls to "
        "scripted-judge")
    page = render.render_estimate({"judging": recorded})
    assert recorded["basis"] not in page and recorded["upper_bound_basis"] not in page
    assert f"{recorded['dry_run_upper_bound']}  judging.dry_run_upper_bound" in page


def test_the_judged_episodes_counted_are_those_of_the_package_its_runs_recorded(
        tmp_path, first, monkeypatch):
    """A package's runs are those whose lineage records it, wherever they
    are kept beneath the runs root: a next run kept under a directory of
    its own is estimated from them, and another package's runs measure
    nothing of it."""
    monkeypatch.setenv(model_rates.MODEL_RATES_ENV, "scripted-judge=0.2,0.02,1.2")
    root = desk.runs_of(tmp_path).parent
    judging = _estimated_judging(tmp_path, first["package"], root / "next")
    assert "measured over 4 judged conversations" in judging["basis"]
    copied = shutil.copytree(first["package"], tmp_path / "elsewhere" / "evals")
    assert "this package has no judged conversation" in _estimated_judging(
        tmp_path, copied, root / "next")["basis"]


def test_judging_a_run_again_pays_only_for_the_pages_its_judge_has_not_answered(
        tmp_path, first, monkeypatch):
    """The judge that judged the run, which reasoned at none, answered every
    page it meets already; another judge has answered none, and a judge is
    its model and its effort."""
    monkeypatch.setenv(model_rates.MODEL_RATES_ENV, "scripted-judge=0.2,0.02,1.2")

    def estimate(judge, effort):
        printed = desk.printed(["judge", "--package", str(first["package"]), "--run",
                            str(first["out"]), "--estimate", "--judge-model", judge,
                            "--judge-reasoning-effort", effort,
                            "--env-file", str(tmp_path / "absent.env"), "--brief-check-model", "none", "--second-pass-model", "none"])
        return json.loads(printed)["estimate"]["judging"]

    again = estimate("scripted-judge", "none")
    assert again["calls"] == 0
    assert again["basis"].startswith("0 of the ")
    # Seven pages, each requirement's code run on the recorded episodes with
    # no model, a call more for the share asked again, the prior where this
    # package's runs hold no call of that judge, and the trial's two pages
    # once each; the judge that has answered every page asks nothing, and no
    # trial.
    asked = math.ceil(7 * (1 + estimate_pages.ASKED_AGAIN_PRIOR) + 2)
    assert estimate("scripted-judge", "low")["calls"] == asked
    assert estimate("deepseek/deepseek-v4.1-flash", "none")["calls"] == asked


def test_judging_a_run_counts_its_pages_by_running_each_requirements_code_with_no_model(
        first):
    """One page for each requirement whose code reaches judge() and records
    no check that was no, on each judged episode: C on all four, and B on
    the three where the desk called cancel_order; A, which code decides or
    faults on, asks none. Each is a page the judge was asked; the judge that
    answered them leaves none to buy."""
    package = load(first["package"])
    put = _put(package, first["out"], package.requirements)
    priced = estimate_pages.pages_of_a_pass(first["out"], put, judge="another-judge")
    assert priced.calls == 7 == len({page for page in first["judge"].pages
                                      if QUOTED_AGAIN_OPENS not in page})
    assert priced.basis.startswith(
        "7 of the 7 prompts the rules send the judge on this run's 4 judged conversations, with "
        "each rule's code run with no model, are prompts another-judge hasn't answered yet")
    assert estimate_pages.pages_of_a_pass(first["out"], put, judge="scripted-judge").calls == 0


def test_judging_a_run_again_under_another_judge_counts_no_call_as_a_retry(
        tmp_path, first, monkeypatch):
    """The second judge asks the same pages in the same order: its calls are
    numbered on from the first judge's in the judge's log, and the run's
    health reads none of them as a retry."""
    monkeypatch.setenv(model_rates.MODEL_RATES_ENV, "other-judge=0.2,0.02,1.2")
    class Other(Judge):
        model = "other-judge"

    with judging_models(lambda args, model, role: Other(*desk.judge().script)), \
            contextlib.redirect_stdout(io.StringIO()), \
            contextlib.redirect_stderr(said := io.StringIO()):
        code = desk.exited(["judge", "--package", str(first["package"]), "--run",
                            str(first["out"]), "--judge-model", "other-judge",
                            "--max-parallelism", "1", "--env-file", str(tmp_path / "absent.env"),
                            "--brief-check-model", "none", "--second-pass-model", "none"])
    assert code in (0, None), said.getvalue()
    rows = list(read_jsonl(first["out"] / "call_logs" / "judge.jsonl"))
    assert [row["unit_id"] for row in rows] == [
        f"judge_{number:04d}" for number in range(1, len(rows) + 1)]
    assert {row["model"] for row in rows} == {"scripted-judge", "other-judge"}
    desk.printed(["health", str(first["out"])])
    health = json.loads((first["out"] / "call_health.json").read_text(encoding="utf-8"))
    [judging] = [one for one in health["stages"] if one["stage"] == "judge"]
    retries = {metric["name"]: metric for metric in judging["metrics"]}["retry_rate"]
    assert (retries["value"], retries["status"]) == (0, "ok")


def test_what_the_operator_told_the_agent_is_priced_as_a_system_prompt_until_it_is_recorded(
        tmp_path):
    """Before any episode is played, what the operator told the agent is
    priced on the page as a system prompt is long, not as a message; once
    the episodes judged are recorded, at the length the agent reported."""

    from conftest import inline_package, planned_row, write_planned
    from evenwhen.authoring import Reply, conversation, judge
    from evenwhen.authoring.conversation import whole
    from evenwhen.authoring.words import Requirement
    from evenwhen.core.completion import ProviderCompletion
    from evenwhen.episodes.model_simulated_user import ModelSimulatedUser
    from evenwhen.episodes.runner import play_episodes
    from evenwhen.episodes.settings import Players, PlayingLimits, Spans
    from evenwhen.episodes.sources import AgentSource
    from evenwhen.runs import artifacts as run_artifacts

    policy = "Refunds take five business days, to the original payment method. " * 200

    def states_only_what_the_policy_supports():
        for _response in conversation.responses:
            judge()

    requirement = Requirement("states_only_what_the_policy_supports",
                              "The desk states only what the policy supports.",
                              states_only_what_the_policy_supports, instructions=True)
    assert estimate_pages.page_tokens(requirement, whole([]), {}) >= 2000

    class Customer:
        model = "customer"

        def __init__(self):
            self.draws = [json.dumps({"next": "continue", "message": "How long do refunds take?"})]

        def complete_with_metadata(self, prompt, *, system, session=None, cached_prefix=0):
            return ProviderCompletion(output=self.draws.pop(0), model=self.model,
                                  input_tokens=100, output_tokens=10)

        def to_run_parameters(self):
            return {"provider": "scripted", "model": self.model}

    package = with_code(
        inline_package(name="told", reply=lambda *_: Reply(
            text="Five business days.", done=True, instructions=policy)),
        requirements=(requirement,))
    out = tmp_path / "run"
    play_episodes(observer=PRINTED, package=package, run_dir=out,
                  limits=PlayingLimits(max_turns=4, max_parallelism=1),
                  planned_path=write_planned(out / run_artifacts.PLANNED_EPISODES,
                                             [planned_row()]),
                  players=Players(AgentSource(package.reply), ModelSimulatedUser(Customer())),
                  spans=Spans())
    judging = estimate_pages.pages_of_a_pass(
        out, _put(package, out, [requirement]), judge="scripted-judge")
    assert judging.calls == 1
    assert judging.page >= len(policy) / 4.15


def _put(package, run, requirements):
    """The pages ``requirements`` put to the judge on the run at ``run``, each rule's code run
    with no model, as the estimate counts them."""
    asked = conversations_put(package, judged_rows_of(package, run),
                              [requirement_data(one) if isinstance(one, Requirement) else one
                              for one in requirements])
    return estimate_pages.pages_put(package, estimate_pages.recorded_rows(package, run, asked))


# -- writing a run afresh over another -------------------------------------------------


def _forced_into(tmp_path, monkeypatch):
    """A judged run of the order desk, and the run directory it is in."""
    from deadline_run import play, price_and_shorten

    price_and_shorten(monkeypatch)
    out = desk.runs_of(tmp_path) / "r"
    first = play(tmp_path, out)
    assert desk.concluded(first), first["stderr"]
    return out


def _beside(out):
    return sorted(path.name for path in out.parent.iterdir())


def test_a_forced_run_its_grant_refuses_leaves_the_run_it_would_replace(
        tmp_path, monkeypatch):
    from deadline_run import play
    from evenwhen.core import grants
    from evenwhen.runs import lineage_schema, verification

    out = _forced_into(tmp_path, monkeypatch)
    run_id = lineage_schema.load_lineage(out)["run_id"]
    tiny = tmp_path / "tiny.budget.json"
    tiny.write_text(json.dumps(grants.mint_grant(approved_usd=0.0001, scope="one run",
                                                 granted="2026-10-01")))
    for cited in (tiny, tmp_path / "typo.budget.json"):
        refused = play(tmp_path, out, "--force", "--budget", str(cited))
        assert refused["code"] == 1
        assert lineage_schema.load_lineage(out)["run_id"] == run_id
        assert (out / "report.json").is_file() and _beside(out) == ["r"]
        assert verification.verify_run(out)["lineage"] == verification.VERIFIED
    assert "No provider call was made" in play(
        tmp_path, out, "--force", "--budget", str(tiny))["stderr"]


def test_a_second_forced_run_is_refused_while_the_backup_of_the_first_stands(
        tmp_path, monkeypatch):
    from deadline_run import play
    from evenwhen.runs import lineage_schema

    out = _forced_into(tmp_path, monkeypatch)
    first = lineage_schema.load_lineage(out)["run_id"]
    forced = play(tmp_path, out, "--force")
    assert desk.concluded(forced), forced["stderr"]
    second = lineage_schema.load_lineage(out)["run_id"]
    backup = out.parent / ".r.backup"
    assert "another --force run into" in forced["stderr"]
    refused = play(tmp_path, out, "--force")
    assert refused["code"] == 1
    assert str(backup) in refused["stderr"] and "never deletes" in refused["stderr"]
    assert lineage_schema.load_lineage(backup)["run_id"] == first
    assert lineage_schema.load_lineage(out)["run_id"] == second
    assert (backup / "report.json").is_file() and (out / "report.json").is_file()


def test_a_forced_run_is_refused_while_a_pass_goes_on_with_the_run_it_would_replace(
        tmp_path, monkeypatch):
    from deadline_run import play
    from evenwhen.core.data import locked
    from evenwhen.runs import lineage_schema

    out = _forced_into(tmp_path, monkeypatch)
    run_id = lineage_schema.load_lineage(out)["run_id"]
    with locked(out / ".run.lock"):
        refused = play(tmp_path, out, "--force")
    assert refused["code"] == 1 and "is locked" in refused["stderr"]
    assert lineage_schema.load_lineage(out)["run_id"] == run_id and _beside(out) == ["r"]


def test_a_fresh_run_holds_its_lock_while_it_judges(tmp_path, monkeypatch):
    """While a fresh run judges, a pass is working on it: verify says so,
    and a second judge or resume is refused."""
    from deadline_run import play, price_and_shorten
    from evenwhen.runs import lineage

    price_and_shorten(monkeypatch)
    out = desk.runs_of(tmp_path) / "r"
    seen = {}

    class Probe(Judge):
        def complete_with_metadata(self, page, **kwargs):
            if not seen:
                seen["working"] = lineage.pass_working_on(out)
                try:
                    with run_files.holding_the_run(out):
                        seen["another"] = "admitted"
                except Refusal as refused:
                    seen["another"] = refused.cli_text
            return super().complete_with_metadata(page, **kwargs)

    played = play(tmp_path, out, the_judge=Probe(*desk.judge().script))
    assert desk.concluded(played), played["stderr"]
    assert seen["working"] is True
    assert "is locked: another `run` or `judge` is working on it" in seen["another"]
    assert lineage.pass_working_on(out) is False


@pytest.mark.parametrize("forced", [False, True])
def test_a_run_holds_its_lock_before_its_grant_reserves_anything(tmp_path, monkeypatch, forced):
    from deadline_run import play, price_and_shorten
    from evenwhen.core import grants
    from evenwhen.jobs import grant_gate
    from evenwhen.runs import lineage

    price_and_shorten(monkeypatch)
    out = desk.runs_of(tmp_path) / "r"
    if forced:
        assert desk.concluded(play(tmp_path, out))
    covering = tmp_path / "covering.budget.json"
    covering.write_text(json.dumps(grants.mint_grant(approved_usd=5.0, scope="one run",
                                                     granted="2026-10-01")))
    held_at = []
    real = grant_gate.grants.append_billing

    def reserving(path, **line):
        if grants.is_reservation(line):
            held_at.append(lineage.pass_working_on(out))
        return real(path, **line)

    monkeypatch.setattr(grant_gate.grants, "append_billing", reserving)
    played = play(tmp_path, out, *(["--force"] if forced else []), "--budget", str(covering))
    assert desk.concluded(played), played["stderr"]
    assert held_at == [True]


def test_a_judge_cited_under_the_same_grant_while_a_fresh_run_judges_is_refused(
        tmp_path, monkeypatch):
    """A second paid pass started on a fresh run while it plays and judges is
    refused at the run's lock before its gate: the grant bills the run alone,
    within what it approved, and holds no reservation once the run ends."""
    from deadline_run import command, package_of, play, price_and_shorten
    from evenwhen.core import grants

    price_and_shorten(monkeypatch)
    out = desk.runs_of(tmp_path) / "r"
    covering = tmp_path / "covering.budget.json"
    covering.write_text(json.dumps(grants.mint_grant(approved_usd=5.0, scope="one run",
                                                     granted="2026-10-01")))
    second = {}

    class Probe(Judge):
        def complete_with_metadata(self, page, **kwargs):
            if not second:
                second.update(command(tmp_path, [
                    "judge", "--package", str(package_of(tmp_path)), "--run", str(out),
                    "--brief-check-model", "none", "--second-pass-model", "none", "--budget", str(covering)]))
            return super().complete_with_metadata(page, **kwargs)

    played = play(tmp_path, out, "--budget", str(covering),
                  the_judge=Probe(*desk.judge().script))
    assert desk.concluded(played), played["stderr"]
    assert second["code"] == 1 and "is locked" in second["stderr"]
    lines = grants.read_billing(str(covering))
    assert grants.unsettled_reservations(lines) == []
    assert len([line for line in lines if grants.is_reservation(line)]) == 1
    assert grants.billed_usd(str(covering)) <= 5.0


@pytest.mark.parametrize("granted", [False, True])
@pytest.mark.parametrize("forced", [False, True])
def test_a_run_another_writes_into_its_directory_after_it_looked_is_left_whole(
        tmp_path, monkeypatch, granted, forced):
    """A run looks at its directory and finds nothing there; before it is
    ready, another run is written there and goes on, holding its lock and,
    under the grant, its reservation. The first is refused before it spends
    or moves anything, and the other's reservation stays held."""
    from deadline_run import play, price_and_shorten
    from evenwhen.core import grants
    from evenwhen.core.data import locked
    from evenwhen.jobs import grant_gate
    from evenwhen.runs import lineage_schema

    price_and_shorten(monkeypatch)
    out = desk.runs_of(tmp_path) / "r"
    covering = tmp_path / "covering.budget.json"
    covering.write_text(json.dumps(grants.mint_grant(approved_usd=50.0, scope="one run",
                                                     granted="2026-10-01")))
    other = grant_gate.gate(grant_path=str(covering), out_dir=out,
                            estimate_report={"estimate": {"cost_usd": {"usd_reserved": 8.0}}},
                            what="the run going on", observer=PRINTED)
    looked = []
    real = play_job.occupied

    def looking(path):
        # What the run saw when it looked, before the other was written.
        if not looked:
            looked.append(path)
            return False
        return real(path)

    monkeypatch.setattr(play_job, "occupied", looking)
    with locked(out / ".run.lock"):
        refused = play(tmp_path, out, *(["--force"] if forced else []),
                       *(["--budget", str(covering)] if granted else []))
        assert refused["code"] == 1
        assert ("written after this command started" if granted
                else "is locked") in refused["stderr"]
        assert lineage_schema.load_lineage(out)["run_id"] == other.run_id
        assert sorted(path.name for path in out.parent.iterdir()) == ["r"]
        assert other.id in {line["reserves"] for line in grants.unsettled_reservations(
            grants.read_billing(str(covering)))}


def test_resuming_a_run_with_nothing_left_brings_it_onto_its_grants_bill(
        tmp_path, monkeypatch):
    """With nothing left to play, `run --resume --budget` brings the run onto
    the grant's ledger and reserves nothing, even where the run spent more
    than the grant approved, and exits 0; with `--estimate` it writes
    nothing."""
    from deadline_run import play, price_and_shorten, resume
    from evenwhen.core import grants
    from evenwhen.runs import cost_report

    price_and_shorten(monkeypatch)
    out = desk.runs_of(tmp_path) / "r"
    assert desk.concluded(play(tmp_path, out))
    spent = cost_report.analyze_cost(out).evenwhen_side.usd
    assert spent > 0
    small = tmp_path / "small.budget.json"
    small.write_text(json.dumps(grants.mint_grant(approved_usd=spent / 2, scope="one run",
                                                  granted="2026-10-01")))
    recorded = (out / "lineage.json").read_bytes()
    estimated = resume(tmp_path, out, "--budget", str(small), "--estimate")
    assert desk.concluded(estimated), estimated["stderr"]
    assert grants.read_billing(str(small)) is None
    assert (out / "lineage.json").read_bytes() == recorded
    again = resume(tmp_path, out, "--budget", str(small))
    assert desk.concluded(again), again["stderr"]
    assert "there's nothing left to play" in again["stderr"]
    assert grants.billed_usd(str(small)) == pytest.approx(spent)
    assert grants.unsettled_reservations(grants.read_billing(str(small))) == []
    assert (out / "lineage.json").read_bytes() == recorded


def test_scenarios_the_package_does_not_declare_follow_its_own_by_name():
    """A run's scenarios the package no longer declares come after the ones
    it does, in the order of their names, so two reports of one run list
    them alike."""
    from evenwhen.episodes.reported_system import system_under_test
    from evenwhen.evaluation.report import compose_report
    from evenwhen.package.loader import load
    from four_files import ORDER_DESK

    package = load(ORDER_DESK)
    declared = [one.name for one in package.scenarios]
    faults = [{"scenario": name, "episode": f"{name}_1", "error": "e", "where": ""}
              for name in ("zeta", declared[0], "alpha", "mu")]
    report = compose_report(package=package, episodes=[], cost={},
                            system=system_under_test([]),
                            receipt={"requested": 0, "planned": 0, "played": 0,
                                     "refusals": [], "faults": faults})
    assert [one["scenario"] for one in report["scenarios"]] == [
        declared[0], "alpha", "mu", "zeta"]
