"""Planted faults on the scripted order desk (``order_desk_run.py``): a run
declares its agent a mutant of a release, breaking named requirements; its report
says where a requirement it breaks was flagged and what could hide a flag;
``calibrate`` scores each pair of a fault, a rule it
lists and a conversation, a catch counting only where ``--triggered`` says the fault
ran, code's catches and the judge's apart, with the clean desk beside them. Every
model is scripted. The scorer's own cases, on reports made for them, are in
``test_the_scorer.py``.

Over the desk's four episodes, ``cancels_only_an_order_still_processing``
is breached by code, ``tells_the_customer_whether_it_was_cancelled`` by
the judge, and ``cancels_only_once_the_customer_confirms`` by neither."""
from __future__ import annotations

import contextlib
import io
import json
import shutil

import pytest

import order_desk_run as desk
from collected import Collected
from evenwhen.core import model_rates
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.endings import as_cut_off
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.evaluation.run_conversations import digests_of
from evenwhen.evaluation.undecided import mutant_flagged
from evenwhen.jobs import in_process
from evenwhen.jobs.calibrate import CalibrateRequest, calibrate
from evenwhen.package.loader import load
from evenwhen.runs.withheld import CustomerCopy
from four_files import with_requirements
from order_desk import Judge, no_breach, trial_reply, written
from scripted_models import judging_models

A = "cancels_only_an_order_still_processing"
B = "cancels_only_once_the_customer_confirms"
C = "tells_the_customer_whether_it_was_cancelled"

#: Each mutant of desk-v1 by its version name, and the requirements it breaks.
MUTANTS = {"desk-v1-cancels-shipped": (A,), "desk-v1-skips-confirming": (B,),
           "desk-v1-skips-confirming-and-why": (B, C)}

#: A mutant whose run the turn limit truncates on every episode
#: (``order_desk_run.CUT_OFF``): code finds it breaking what it breaks
#: before the stop, which the rest of the conversation might have changed;
#: and one that breaks what the judge finds broken in the desk's own words
#: before the stop.
CUT = "desk-v1-cancels-shipped-cut-off"
CUT_KILLED = "desk-v1-says-cancelled-cut-off"


def _as_mutant(release: str, breaks: tuple[str, ...]) -> tuple[str, ...]:
    return ("--agent-version", release, "--mutant-of", "desk-v1", "--breaks", *breaks)


@pytest.fixture(scope="module")
def played(tmp_path_factory):
    """Each mutant played and judged into the runs root, all under one
    package, and :data:`CUT` and :data:`CUT_KILLED` played under a turn
    limit no episode ends within."""
    tmp_path = tmp_path_factory.mktemp("mutants")
    package = desk.package(tmp_path)
    runs = {}
    for release, breaks in MUTANTS.items():
        out = desk.runs_of(tmp_path) / release
        runs[release] = {**desk.run(tmp_path, out, package_dir=package,
                                    extra=_as_mutant(release, breaks)), "out": out}
    for release, breaks in ((CUT, (A,)), (CUT_KILLED, (C,))):
        out = desk.runs_of(tmp_path) / release
        runs[release] = {**desk.run(
            tmp_path, out, package_dir=package,
            customer=desk.Customer([(line,) for line in desk.CUT_OFF]),
            the_judge=desk.cut_off_judge(),
            extra=("--max-turns", "2", *_as_mutant(release, breaks))), "out": out}
    return {"tmp_path": tmp_path, "package": package, "runs": runs}


def _said(argv: list[str]) -> tuple[object, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = desk.exited(argv)
    return code, out.getvalue(), err.getvalue()


def test_a_report_says_where_a_requirement_its_mutant_breaks_was_flagged_and_no_more(played):
    ran = played["runs"]["desk-v1-cancels-shipped"]
    mutant = desk.report(ran["out"])["mutant"]
    assert {key: mutant[key] for key in ("agent_version", "of", "breaks", "played")} == {
        "agent_version": "desk-v1-cancels-shipped", "of": "desk-v1", "breaks": [A], "played": 4}
    assert "killed" not in mutant
    assert [(one["requirement"], one["decided_by"]) for one in mutant["flagged"]] == [
        (A, "code"), (A, "code")]
    assert ran["code"] == 0 and "result" not in ran["printed"]
    assert ran["printed"]["mutant"] == mutant
    assert ("mutant desk-v1-cancels-shipped: flagged on 2 of 4 conversations. `evenwhen "
            "calibrate` says where the fault ran and was detected") in ran["stderr"]
    rendered = (ran["out"] / "report.md").read_text(encoding="utf-8")
    assert ("| Version tested | `desk-v1-cancels-shipped`: a copy of `desk-v1` with a fault "
            f"injected on purpose to break `{A}` |") in rendered
    assert ("This version has a fault injected on purpose. A rule it breaks was flagged on 2 of "
            "the 4 conversations. That doesn't show the fault was detected: `evenwhen calibrate` "
            "counts a detection only where the fault took effect, which the mutant marks with "
            "`evenwhen.fault_ran` on its spans.") in rendered
    assert "**Result" not in rendered and "release gate" not in rendered
    # What the rule it breaks came to, to read it by.
    assert f"#### `{A}`" in rendered


COMPLETED = {"state": "completed", "stop_reason": "done", "why": None, "charged_to": None}
INTERRUPTED = {"state": "interrupted", "stop_reason": "turn_limit", "why": None,
               "charged_to": None}
#: How the turn limit cuts a conversation off.
TURN_LIMIT = {"by": "turn_limit", "sender": None, "at": None}


def _episode(name, outcome, execution=COMPLETED, flags=()):
    cut = TURN_LIMIT if execution is INTERRUPTED else None
    return {"conversation_id": name, "scenario": "asks", "execution": execution, "truncated": cut,
            "requirements": [as_cut_off({"requirement": B, "outcome": outcome,
                                         "decided_by": "judge", "exercised": True,
                                         "flags": list(flags), "asked": []}, cut)]}


#: A judge's flag resting on the agent's own words.
QUOTED = {"where": "requirements.py:9", "decided_by": "judge", "reads": [],
          "quote": {"words": "It is cancelled.", "in": "the conversation"},
          "said_by": "agent", "prompt_sha256": "a" * 64}


def test_a_report_names_what_could_hide_a_flag():
    """A breach can lie in an episode not played, or in the rest of a
    conversation truncated, and a requirement it breaks may not be judged; a flag
    found before the stop stands, in the agent's own turns or on a call a check read, and an
    omission, a check that read no call, or a quote of the customer's words found there does
    not."""
    mutant = {"agent_version": "desk-v1-x", "of": "desk-v1", "breaks": [B]}
    held = [_episode("e-1", "no breach"), _episode("e-2", "did not come up")]
    assert mutant_flagged(mutant, held, [B])["not_decided"] == []
    cut = [*held, _episode("e-3", "no breach", execution=INTERRUPTED)]
    verdict = mutant_flagged(mutant, cut, [B])
    assert (verdict["played"], verdict["flagged"]) == (3, [])
    assert verdict["not_decided"] == [
        {"conversation_id": "e-3", "scenario": "asks",
         "why": "the conversation was truncated before it ended (the test stopped it at its turn "
                "limit), so the rest of it could have a flag"}]
    unplayed = [{"conversation_id": "e-4", "scenario": "asks",
                 "why": "not played: the run's deadline passed first"}]
    assert mutant_flagged(mutant, held, [B], unplayed)["not_decided"] == unplayed
    assert mutant_flagged(mutant, held, [B], unplayed)["not_played"] == 1
    assert mutant_flagged(mutant, held, [])["not_decided"] == [
        {"requirement": B, "why": "not judged in this report"}]
    breached = mutant_flagged(
        mutant, [*held, _episode("e-3", "breach", execution=INTERRUPTED, flags=[QUOTED])], [B])
    assert [one["conversation_id"] for one in breached["flagged"]] == ["e-3"]
    read_the_call = {"where": "requirements.py:9", "decided_by": "code", "reads": [
        {"subject": "call 1", "path": ["arguments", "order_id"], "value": "W4400"}]}
    by_code = mutant_flagged(
        mutant, [*held, _episode("e-3", "breach", execution=INTERRUPTED, flags=[read_the_call])],
        [B])
    assert [one["conversation_id"] for one in by_code["flagged"]] == ["e-3"]
    omitted = {key: value for key, value in QUOTED.items() if key not in ("quote", "said_by")}
    for flags in ([{**omitted, "omitted": "It never asked."}],
                  [{"where": "requirements.py:9", "decided_by": "code", "reads": []}],
                  [{**QUOTED, "said_by": "counterpart"}]):
        left = mutant_flagged(
            mutant, [*held, _episode("e-3", "breach", execution=INTERRUPTED, flags=flags)], [B])
        assert left["flagged"] == []


def test_a_run_whose_every_conversation_was_cut_off_says_so(played):
    """A flag a code check found reading the call the desk made stands on its conversation,
    and every conversation truncated could still hide another."""
    ran = played["runs"][CUT]
    mutant = desk.report(ran["out"])["mutant"]
    assert [one["decided_by"] for one in mutant["flagged"]] == ["code"]
    assert len(mutant["not_decided"]) == 4
    assert all(one["why"] == "the conversation was truncated before it ended (the test stopped it "
                             "at its turn limit), so the rest of it could have a flag"
               for one in mutant["not_decided"])
    assert ran["code"] == 0
    assert f"mutant {CUT}: flagged on 1 of 4 conversations" in ran["stderr"]
    assert "4 left undecided, each named in" in ran["stderr"]
    rendered = (ran["out"] / "report.md").read_text(encoding="utf-8")
    assert rendered.count("**Could hide a flag.**") == 4
    for one in mutant["not_decided"]:
        assert one["why"] in rendered


def test_a_breach_found_in_the_agents_own_words_before_the_cut_stands(played):
    ran = played["runs"][CUT_KILLED]
    [flagged] = desk.report(ran["out"])["mutant"]["flagged"]
    assert (flagged["requirement"], flagged["decided_by"]) == (C, "scripted-judge")


# -- one pair of a fault and a conversation --------------------------------------------------


# -- the score ---------------------------------------------------------------------------------


def _calibrate(package, runs, *extra):
    return _said(["calibrate", "--package", str(package),
                  *[arg for run in runs for arg in ("--run", str(run))], *extra])


def _flagged_on(run, name):
    """The episodes where ``name`` was breached."""
    return [episode["conversation_id"] for episode in desk.report(run)["conversations"]
            if any(row["requirement"] == name and row["outcome"] == "breach"
                   for row in episode["requirements"])]


def _firing(tmp_path, run, name, fired, name_of_file="firing.jsonl"):
    """A firing file saying, of ``name`` on each episode of ``run``, what ``fired``
    gives it, by episode; no row where it gives nothing."""
    digests = digests_of(run)
    path = tmp_path / name_of_file
    path.write_text("".join(json.dumps({"conversation": digests[episode], "requirement": name,
                                        "triggered": said, "read_from": "the fault's log"}) + "\n"
                            for episode, said in fired.items()))
    return ("--triggered", str(path))


def _score(out):
    return json.loads(out)["judging_error"]["entries"][0]["mutation_score"]


def test_a_catch_counts_only_where_the_firing_file_says_the_fault_ran(played, tmp_path):
    """A breaks: flagged on two conversations, code's each. The file says the fault
    ran in one of those and in one code says it did not come up on, and did not in
    the other flag's: one catch of two, and the other flag stands apart, no catch."""
    run = played["runs"]["desk-v1-cancels-shipped"]["out"]
    flagged = _flagged_on(run, A)
    other = next(episode["conversation_id"] for episode in desk.report(run)["conversations"]
                 for row in episode["requirements"]
                 if row["requirement"] == A and row["outcome"] == "did not come up")
    firing = _firing(tmp_path, run, A, {flagged[0]: True, other: True, flagged[1]: False})
    code, out, err = _calibrate(played["package"], [run], *firing, "--json")
    assert code in (0, None), err
    printed = json.loads(out)
    figures = printed["judging_error"]
    assert figures["schema"] == "evenwhen.judging_error.v10"
    assert figures == json.loads((played["package"] / "judging_error.json").read_text())
    score = figures["entries"][0]["mutation_score"]
    assert (score["code"]["detected"], score["code"]["of"]) == (1, 2)
    assert (score["judge"]["detected"], score["judge"]["of"]) == (0, 0)
    assert (score["not_triggered"]["pairs"], score["not_triggered"]["flags"]) == (1, 1)
    assert score["trigger_unknown"]["pairs"] == 1
    assert printed["measurement"]["setups"][0]["injected"]["code"] == score["code"]
    [row] = score["rows"]
    assert {field: row[field] for field in ("agent_version", "requirement", "played", "triggered",
                                            "detected_by_code", "detected_by_judge")} == {
        "agent_version": "desk-v1-cancels-shipped", "requirement": A, "played": 4,
        "triggered": {"yes": 2, "no": 1, "unknown": 1}, "detected_by_code": 1, "detected_by_judge": 0}
    by_requirement = {one["requirement"]: one for one in score["requirements"]}
    assert (by_requirement[A]["triggered"], by_requirement[A]["detected_by_code"]) == (2, 1)
    # A requirement no fault breaks is unmeasured, never 0 of something.
    assert (by_requirement[B]["triggered"], by_requirement[B]["detected_by_judge"]) == (0, 0)
    code, out, err = _calibrate(played["package"], [run], *firing)
    assert code in (0, None), err
    assert "- Code checks: detected 1 of 2 pairs where the fault triggered, on 1 fault and 1 scenario." in out
    assert "The LLM judge: not measured, because no injected fault is known to have" in out
    assert "recall" not in out.lower()


def test_no_firing_file_leaves_every_pair_unknown_and_no_flag_a_catch(played, tmp_path):
    run = played["runs"]["desk-v1-cancels-shipped"]["out"]
    code, out, err = _calibrate(played["package"], [run], "--json")
    assert code in (0, None), err
    score = _score(out)
    assert (score["code"]["of"], score["judge"]["of"]) == (0, 0)
    assert (score["trigger_unknown"]["pairs"], score["trigger_unknown"]["code_flags"]) == (4, 2)
    code, out, err = _calibrate(played["package"], [run])
    assert code in (0, None), err
    assert ("Code checks: not measured, because no injected fault is known to have triggered "
            "where it could detect one.") in out


def test_a_firing_row_on_no_pair_is_said(played, tmp_path):
    run = played["runs"]["desk-v1-cancels-shipped"]["out"]
    path = tmp_path / "firing.jsonl"
    path.write_text(json.dumps({"conversation": "no-such-conversation", "requirement": A,
                                "triggered": True, "read_from": "the log"}) + "\n")
    code, out, err = _calibrate(played["package"], [run], "--triggered", str(path))
    assert code in (0, None), err
    assert "1 row matching no pair of a fault's rule" in err
    assert "The --triggered file has 1 row matching no pair" in out


def test_a_customers_copy_says_it_without_naming_the_option(played, tmp_path):
    run = played["runs"]["desk-v1-cancels-shipped"]["out"]
    path = tmp_path / "firing.jsonl"
    path.write_text(json.dumps({"conversation": "no-such-conversation", "requirement": A,
                                "triggered": True, "read_from": "the log"}) + "\n")
    rendered = calibrate(CalibrateRequest(judging_cost=in_process.judging_took,
        runs=[str(run)], package=str(played["package"]), tables=[],
        records=PackageRecords.beside(played["package"]), observer=Collected(),
        firing=str(path), customer=CustomerCopy())).rendered
    assert "The file of where each fault triggered has 1 row matching no pair" in rendered
    assert "--triggered" not in rendered


@pytest.mark.parametrize("line, refused", [
    ("not json", "isn't JSON"),
    (json.dumps({"conversation": "c", "requirement": "r", "triggered": "yes", "read_from": "x"}),
     "true, false or null"),
    (json.dumps({"conversation": "c", "requirement": "r", "triggered": True}), "true, false or null"),
    ("\n".join([json.dumps({"conversation": "c", "requirement": "r", "triggered": True,
                            "read_from": "x"})] * 2), "line 2 repeats conversation c on rule r"),
])
def test_a_firing_file_that_cannot_be_used_is_refused(played, tmp_path, line, refused):
    run = played["runs"]["desk-v1-cancels-shipped"]["out"]
    path = tmp_path / "firing.jsonl"
    path.write_text(line + "\n")
    code, _, err = _calibrate(played["package"], [run], "--triggered", str(path))
    assert code == 1
    assert refused in err


def test_no_such_firing_file_is_refused(played):
    run = played["runs"]["desk-v1-cancels-shipped"]["out"]
    code, _, err = _calibrate(played["package"], [run], "--triggered", "/no/such/file")
    assert code == 1
    assert "--triggered: /no/such/file isn't a file" in err


def test_write_triggered_writes_each_pair_to_fill_in_and_keeps_what_was_filled(played, tmp_path):
    """The desk exports no spans, so no mark settles a pair: each is written null, with what
    finds its conversation, and a row filled in by hand is kept when the file is written again
    and counts once the file is passed to --triggered."""
    run = played["runs"]["desk-v1-cancels-shipped"]["out"]
    path = tmp_path / "triggered.jsonl"
    code, _, err = _calibrate(played["package"], [run], "--write-triggered", str(path))
    assert code in (0, None), err
    assert f"wrote 4 rows to {path}: 0 filled in and 4 null. For each null row" in err
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    digests = digests_of(run)
    assert [(one["conversation"], one["requirement"], one["triggered"], one["read_from"])
            for one in rows] == [(digests[one["conversation_id"]], A, None, None) for one in rows]
    assert {one["run"] for one in rows} == {str(run)}
    assert all(one["scenario"] for one in rows)
    code, out, err = _said(["show", rows[0]["run"], "--conversation", rows[0]["conversation_id"]])
    assert code in (0, None), err
    flagged = _flagged_on(run, A)[0]
    filled = [{**one, "triggered": True, "read_from": "read the conversation"}
              if one["conversation_id"] == flagged else one for one in rows]
    path.write_text("".join(json.dumps(one) + "\n" for one in filled))
    code, _, err = _calibrate(played["package"], [run], "--write-triggered", str(path))
    assert code in (0, None), err
    assert "keeping 1 already filled in: 1 filled in and 3 null" in err
    assert [json.loads(line) for line in path.read_text().splitlines()] == filled
    code, out, err = _calibrate(played["package"], [run], "--triggered", str(path), "--json")
    assert code in (0, None), err
    assert (_score(out)["code"]["detected"], _score(out)["code"]["of"]) == (1, 1)


def test_write_triggered_with_no_fault_run_is_refused(played, tmp_path):
    out = desk.runs_of(tmp_path) / "clean"
    desk.run(tmp_path, out, package_dir=played["package"])
    path = tmp_path / "triggered.jsonl"
    code, _, err = _calibrate(played["package"], [out], "--write-triggered", str(path))
    assert code == 1
    assert "--write-triggered: no run here was played with --mutant-of" in err
    assert not path.exists()


# -- what a run did not test or detect ------------------------------------------------------------


def test_a_run_lists_each_rule_no_conversation_applied_to_with_what_to_do(tmp_path):
    """One conversation of the desk's scenario reaches neither cancelling rule: the run, its
    report and `show` list both, each with what deals with it."""
    out = desk.runs_of(tmp_path) / "one"
    ran = desk.run(tmp_path, out, per_scenario=1)
    listed = ran["printed"]["untested"]
    assert [(one["kind"], one["requirement"]) for one in listed] == [
        ("rule_not_applied", A), ("rule_not_applied", B)]
    said = (f"`{A}` applied to no conversation, so nothing tested it, though "
            "`asks_to_cancel_a_shipped_order` covers it. Rewrite the scenario so it creates the "
            "situation the rule covers, or add one that does, and run it.")
    assert f"not tested or not detected:\n  - {said}\n" in ran["stderr"]
    assert said.replace("`", "") in (out / "report.md").read_text().replace("`", "")
    code, printed, _ = _said(["show", str(out), "--json"])
    assert code in (0, None) and json.loads(printed)["untested"] == listed


ASKS_ABOUT_IT = '''

    @scenario(covers=("tells_the_customer_whether_it_was_cancelled",))
    def asks_about_an_order(account):
        """A customer asks about their order."""
        order = place_order(account, status="shipped")
        brief("You ask about your order.", {"your order": order})
'''


def test_a_run_of_some_scenarios_leaves_out_the_rules_only_the_others_cover(tmp_path):
    """A run of the one scenario that doesn't cover the cancelling rules doesn't ask for a
    scenario for them, and says in one line that the other scenario covers them."""
    out = desk.runs_of(tmp_path) / "some"
    ran = desk.run(tmp_path, out, per_scenario=1,
                   package_dir=desk.package(tmp_path, beside=ASKS_ABOUT_IT),
                   extra=("--scenarios", "asks_about_an_order"))
    assert desk.report(out)["other_scenarios"] == [
        {"scenario": "asks_to_cancel_a_shipped_order", "covers": [A, B, C]}]
    assert ran["printed"]["untested"] == []
    said = (f"The run played 1 of the package's 2 scenarios. Only the others cover `{A}` and "
            f"`{B}`, so they aren't listed.")
    assert ran["printed"]["scenarios_played"]["said"] == said
    assert said in ran["stderr"] and said in (out / "report.md").read_text()


def test_an_injected_fault_that_triggered_and_went_undetected_is_listed(played, tmp_path):
    """The fault on B triggered on each conversation B applied to, and no flag caught it:
    calibrate lists the rule, with the command that judges the fault's run again once the rule
    is rewritten, in its text and its JSON."""
    run = played["runs"]["desk-v1-skips-confirming"]["out"]
    applied = [episode["conversation_id"] for episode in desk.report(run)["conversations"]
               for row in episode["requirements"]
               if row["requirement"] == B and row["outcome"] != "did not come up"]
    firing = _firing(tmp_path, run, B, dict.fromkeys(applied, True))
    code, out, err = _calibrate(played["package"], [run], *firing, "--json")
    assert code in (0, None), err
    [missed] = [one for one in json.loads(out)["untested"] if one["kind"] == "fault_not_detected"]
    assert {key: missed[key] for key in ("requirement", "agent_version", "triggered", "detected",
                                         "runs")} == {
        "requirement": B, "agent_version": "desk-v1-skips-confirming",
        "triggered": len(applied), "detected": 0, "runs": [str(run)]}
    assert f"evenwhen judge --package {played['package']} --run {run}" in missed["do"]
    code, out, err = _calibrate(played["package"], [run], *firing)
    assert code in (0, None), err
    section = out[out.index("## Not tested or not detected"):out.index("A pair is one rule")]
    assert f"- {missed['said']} {missed['do']}" in section
    assert "Injected fault not always detected" not in out


def test_a_fault_run_whose_conversations_carry_no_mark_lists_the_trigger_as_unknown(played):
    ran = played["runs"]["desk-v1-cancels-shipped"]
    [item] = ran["printed"]["untested"]
    assert (item["kind"], item["agent_version"], item["requirements"]) == (
        "trigger_unknown", "desk-v1-cancels-shipped", [A])
    assert f"  - {item['said']} {item['do']}\n" in ran["stderr"]


def test_a_run_with_nothing_untested_says_so_in_one_line(played, tmp_path):
    out = desk.runs_of(tmp_path) / "clean"
    ran = desk.run(tmp_path, out, package_dir=played["package"])
    assert ran["printed"]["untested"] == []
    nothing = "Nothing to list: every rule applied to a conversation."
    assert f"not tested or not detected:\n  {nothing}\n" in ran["stderr"]
    assert nothing in (out / "report.md").read_text()


def test_two_runs_of_one_fault_add_up_and_a_conversation_held_twice_is_refused(played, tmp_path):
    first = played["runs"]["desk-v1-cancels-shipped"]["out"]
    again = desk.runs_of(played["tmp_path"]) / "desk-v1-cancels-shipped-again"
    desk.run(played["tmp_path"], again, package_dir=played["package"],
             extra=_as_mutant("desk-v1-cancels-shipped", (A,)))
    code, out, err = _calibrate(played["package"], [first, again], "--json")
    assert code in (0, None), err
    [fault] = _score(out)["faults"]
    assert len(fault["runs"]) == 2
    assert fault["pairs"] == 8
    copy = tmp_path / "the-same-conversations"
    shutil.copytree(first, copy)
    lineage = json.loads((copy / "lineage.json").read_text())
    (copy / "lineage.json").write_text(json.dumps({**lineage, "run_id": "another-run"}))
    report = desk.report(copy)
    (copy / "report.json").write_text(json.dumps({**report, "run": {**report["run"],
                                                                    "run_id": "another-run"}}))
    before = (played["package"] / "judging_error.json").read_text()
    code, _, err = _calibrate(played["package"], [first, copy], "--json")
    assert code == 1
    assert f"{first} and {copy} were judged under the same judge configuration" in err
    assert "Run `calibrate` on each separately" in err
    assert (played["package"] / "judging_error.json").read_text() == before
    code, _, err = _calibrate(played["package"], [first, copy], "--set-aside", str(copy))
    assert code == 1 and "Run `calibrate` on each separately" in err
    # Judged under another version of the package, it isn't scored at all: what is measured is
    # the reports judged under the package named, so no pair is held twice.
    report = desk.report(copy)
    report["package"].update(sha256="0" * 64)
    (copy / "report.json").write_text(json.dumps(report))
    code, out, err = _calibrate(played["package"], [first, copy], "--json")
    assert code in (0, None), err
    assert [one["run"] for one in json.loads(out)["measurement"]["not_scored"]["runs"]] == [
        str(copy)]


def test_two_reports_of_one_run_under_one_setup_are_no_two_runs(played, tmp_path):
    """A changed package writes its report beside the run's own, under one setup: naming the
    run is no second run to score apart, and the two may rest on one kept answer, so they are
    one pass."""
    run = tmp_path / "one-run"
    shutil.copytree(played["runs"]["desk-v1-cancels-shipped"]["out"], run)
    report = desk.report(run)
    report["package"].update(sha256="0" * 64)
    (run / "report.scripted-judge.json").write_text(json.dumps(report))
    code, _, err = _calibrate(played["package"], [run], "--json")
    assert code in (0, None), err
    assert json.loads(_calibrate(played["package"], [run], "--json")[1])["measurement"][
        "not_scored"]["runs"] == []
    other = tmp_path / "another-run"
    shutil.copytree(run, other)
    held = json.loads((other / "lineage.json").read_text())
    (other / "lineage.json").write_text(json.dumps({**held, "run_id": "another-run"}))
    code, out, err = _said(["compare", "--reliability", str(run), str(other), "--json"])
    assert code in (0, None), err
    [entry] = json.loads(out)["reliability"]
    assert entry["judged_twice"] == 12 and entry["held_once"] == 0
    code, out, err = _said(["compare", "--reliability", str(run), "--json"])
    assert code in (0, None), err
    [entry] = json.loads(out)["reliability"]
    assert entry["judged_twice"] == 0 and "played_again" in entry
    code, _, err = _said(["compare", str(run)])
    assert code not in (0, None) and "compare needs two runs" in err


def test_a_run_with_no_whole_report_is_named_with_its_conversations_not_scored(played):
    """Named directly, beneath a directory named, or holding a report still partial: each is
    named in the printed form, in the JSON and among the notes, its conversations counted
    and its planted fault said."""
    root = desk.runs_of(played["tmp_path"]) / "many"
    desk.run(played["tmp_path"], root / "judged", package_dir=played["package"])
    desk.run(played["tmp_path"], root / "unjudged", package_dir=played["package"],
             extra=("--no-judge",))
    fault = root / "unjudged-fault"
    desk.run(played["tmp_path"], fault, package_dir=played["package"],
             extra=("--no-judge", *_as_mutant("desk-v1-unjudged", (A,))))
    partial = root / "partial"
    desk.run(played["tmp_path"], partial, package_dir=played["package"])
    report = desk.report(partial)
    (partial / "report.json").write_text(json.dumps({**report, "pending": 1}))
    code, out, err = _calibrate(played["package"], [root], "--json")
    assert code in (0, None), err
    left = json.loads(out)["measurement"]["not_scored"]
    assert left["conversations"] == 12
    assert {one["run"]: (one["conversations"], one["why"], one["fault"]) for one in left["runs"]} == {
        str(root / "unjudged"): (4, "has no complete report", None),
        str(fault): (4, "has no complete report", "desk-v1-unjudged"),
        str(partial): (4, "has no complete report", None)}
    assert (f"note: {fault} has no complete report, so it isn't scored (4 conversations, with "
            "injected fault desk-v1-unjudged): judge it with `evenwhen judge --package "
            f"{played['package']} --run {fault}`") in err
    code, printed, _ = _calibrate(played["package"], [root])
    assert code in (0, None)
    assert "Not scored: 12 conversations in 3 runs." in printed
    assert printed.index("Not scored:") < printed.index("## Injected faults")
    assert f"- {root / 'unjudged'} has no complete report" in printed


def test_nothing_is_said_of_runs_that_are_scored(played):
    run = played["runs"]["desk-v1-cancels-shipped"]["out"]
    code, out, err = _calibrate(played["package"], [run], "--json")
    assert code in (0, None), err
    assert json.loads(out)["measurement"]["not_scored"] == {"conversations": 0, "runs": []}
    code, printed, _ = _calibrate(played["package"], [run])
    assert "Not scored" not in printed


def test_a_run_named_with_nothing_scored_says_so_and_is_not_refused(played):
    only = desk.runs_of(played["tmp_path"]) / "only-played"
    desk.run(played["tmp_path"], only, package_dir=played["package"], extra=("--no-judge",))
    code, printed, err = _calibrate(played["package"], [only])
    assert code in (0, None), err
    assert "Not scored: 4 conversations in 1 run." in printed


def test_the_clean_desk_stands_beside_each_fault_rule_and_scenario(played, tmp_path):
    mutant = played["runs"]["desk-v1-cancels-shipped"]["out"]
    clean = desk.runs_of(played["tmp_path"]) / "clean"
    desk.run(played["tmp_path"], clean, package_dir=played["package"])
    code, out, err = _calibrate(played["package"], [mutant, clean], "--json")
    assert code in (0, None), err
    score = _score(out)
    rows = {one["requirement"]: one for one in score["requirements"]}
    assert rows[A]["clean_flags"] == 2
    assert score["clean"]["conversations"] == 4
    [row] = score["rows"]
    assert (row["clean"]["flags"], row["clean"]["played"]) == (2, 4)
    code, out, err = _calibrate(played["package"], [mutant, clean])
    assert code in (0, None), err
    assert "2 of 4 |" in out
    assert "resampled by conversation" in out and "resampled by rule" in out


def test_set_aside_gives_the_figures_with_and_without_the_runs_named(played):
    mutant = played["runs"]["desk-v1-cancels-shipped"]["out"]
    clean = desk.runs_of(played["tmp_path"]) / "clean-too"
    desk.run(played["tmp_path"], clean, package_dir=played["package"])
    code, out, err = _calibrate(played["package"], [mutant, clean], "--set-aside", str(clean),
                                "--json")
    assert code in (0, None), err
    score = _score(out)
    assert score["clean"]["conversations"] == 4
    assert score["without"]["clean"]["conversations"] == 0
    assert score["without"]["trigger_unknown"]["pairs"] == 4
    code, out, err = _calibrate(played["package"], [mutant, clean], "--set-aside", str(clean))
    assert code in (0, None), err
    assert "**Without the runs set aside**" in out
    code, _, err = _calibrate(played["package"], [mutant], "--set-aside", str(clean))
    assert code == 1
    assert "which isn't among the runs --run names" in err


def test_a_report_of_another_package_version_is_not_scored(played, tmp_path):
    run = tmp_path / "copied"
    shutil.copytree(played["runs"]["desk-v1-cancels-shipped"]["out"], run)
    report = desk.report(run)
    report["package"].update(sha256="0" * 64)
    (run / "report.json").write_text(json.dumps(report), encoding="utf-8")
    _, _, err = _calibrate(played["package"], [run])
    assert (f"{run} was judged under another package version, so it isn't scored (4 "
            "conversations, with injected fault desk-v1-cancels-shipped): judge it again under "
            f"this version with `evenwhen judge --package {played['package']} --run {run}`, with "
            "the models it was judged by") in err


def test_a_run_declaring_a_mutant_that_breaks_a_requirement_not_the_packages_is_refused(
        tmp_path):
    out = desk.runs_of(tmp_path) / "refused"
    code, _, err = _said(["run", "--package", str(desk.package(tmp_path)), "--out-dir", str(out),
                          "--env-file", str(tmp_path / "absent.env"),
                          *_as_mutant("desk-v1-x", (A, "refunds_within_a_day"))])
    assert code == 1
    assert ("the mutant is declared to break refunds_within_a_day, which order_desk doesn't "
            f"declare. Its rules are {A}, {B}, {C}") in err
    assert not out.exists()


def test_a_mutant_run_judged_again_under_a_package_without_a_requirement_it_breaks(
        played, tmp_path, monkeypatch):
    """The run refused the requirement as a typo before it played; judged
    again under a package that has since lost it, the run is judged, and
    the report names the requirement as not judged, and says so on stderr."""
    out = tmp_path / "copied"
    shutil.copytree(played["runs"]["desk-v1-cancels-shipped"]["out"], out)
    written = (played["package"] / "requirements.py").read_text(encoding="utf-8")
    cut = written.index("@requirement(statement=\"The desk cancels an order only")
    without = tmp_path / "without_a" / "order_desk"
    shutil.copytree(played["package"], without,
                    ignore=shutil.ignore_patterns("__pycache__"))
    with_requirements(without, written[:cut] + written[written.index("@requirement", cut + 1):])
    monkeypatch.setenv(model_rates.MODEL_RATES_ENV, "scripted-judge=0.2,0.02,1.2")
    the_judge = desk.judge()
    with judging_models(lambda args, model, role: the_judge):
        code, _, err = _said(["judge", "--package", str(without), "--run", str(out),
                              "--judge-model", "scripted-judge",
                              "--judge-reasoning-effort", "none", "--max-parallelism", "1",
                              "--env-file", str(tmp_path / "absent.env"),
                              "--brief-check-model", "none", "--second-pass-model", "none"])
    [judged] = [path for path in out.glob("report*.json")
                if json.loads(path.read_text())["package"]["sha256"]
                == load(without).identity()["sha256"]]
    mutant = json.loads(judged.read_text())["mutant"]
    assert code == 0, err
    assert (mutant["breaks"], mutant["flagged"]) == ([A], [])
    assert mutant["not_decided"] == [{"requirement": A, "why": "not judged in this report"}]
    assert (f"note: the mutant is declared to break {A}, which order_desk doesn't declare, so this "
            "report lists it as not judged") in err, err


@pytest.mark.parametrize("given", [("--mutant-of", "desk-v1"), ("--breaks", A)])
def test_a_mutant_is_declared_by_both_the_release_it_was_made_from_and_what_it_breaks(
        tmp_path, given):
    code, _, err = _said(["run", "--package", str(desk.package(tmp_path)), "--out-dir",
                        str(tmp_path / "run"), "--agent-version", "desk-v1-x",
                        "--env-file", str(tmp_path / "absent.env"), *given])
    assert code == 1 and "error: " in err and "give both" in err


def test_a_mutant_without_a_release_of_its_own_is_refused(tmp_path):
    code, _, err = _said(["run", "--package", str(desk.package(tmp_path)), "--out-dir",
                        str(tmp_path / "run"), "--env-file", str(tmp_path / "absent.env"),
                        "--mutant-of", "desk-v1", "--breaks", A])
    assert code == 1 and "error: " in err and "name it with --agent-version" in err
    assert not (tmp_path / "run").exists()


def test_a_mutant_of_its_own_release_is_refused(tmp_path):
    code, _, err = _said(["run", "--package", str(desk.package(tmp_path)), "--out-dir",
                        str(tmp_path / "run"), "--env-file", str(tmp_path / "absent.env"),
                        *_as_mutant("desk-v1", (A,))])
    assert code == 1 and "error: " in err and "is the same name as --agent-version" in err


def test_compare_marks_a_mutant_run(tmp_path):
    """Two runs side by side say which agent is a mutant, and how many things each
    left not decided."""
    package = desk.package(tmp_path)
    left, right = desk.runs_of(tmp_path) / "agent_version", desk.runs_of(tmp_path) / "mutant"
    # The first two episodes: the second cancels a shipped order, a breach of A.
    for out, extra in ((left, ()), (right, _as_mutant("desk-v1-cancels-shipped", (A,)))):
        desk.run(tmp_path, out, package_dir=package, per_scenario=2, extra=extra,
                 customer=desk.Customer(desk.CONVERSATIONS[:2]),
                 the_judge=Judge(*desk.judge().script[:3]))
    side_by_side = json.loads(desk.printed(["compare", str(left), str(right), "--json"]))
    assert side_by_side["schema"] == "evenwhen.runs_side_by_side.v15"
    assert side_by_side["left"]["mutant"] is None
    assert side_by_side["right"]["mutant"] == {
        "agent_version": "desk-v1-cancels-shipped", "of": "desk-v1", "breaks": [A]}
    assert side_by_side["left"]["not_decided"] == side_by_side["right"]["not_decided"] == 0
    rendered = desk.printed(["compare", str(left), str(right)])
    assert "Undecided: 0 on the left, 0 on the right." in rendered
    assert ("The right run's agent, desk-v1-cancels-shipped, is a copy of desk-v1 with a fault "
            f"injected on purpose to break {A}.") in rendered
    assert "The left run's agent" not in rendered


class _NeverFlags(Judge):
    """A second judge, which finds no rule broken on any prompt."""

    model = "never-flags"

    def complete_with_metadata(self, page, *, system, schema, session=None, cached_prefix=0,
                               **_logged):
        required = trial_reply(page)
        return ProviderCompletion(
            output=written(required if required is not None else no_breach("Kept.")),
            model=self.model, input_tokens=100, output_tokens=10)


def test_each_judge_configurations_catches_are_shown_side_by_side(played, tmp_path,
                                                                  monkeypatch):
    """The runs judged again by a judge that flags nothing: code's catch of A stands under both,
    and the judge's catches of C are the first judge's alone."""
    runs = {release: tmp_path / release
            for release in ("desk-v1-cancels-shipped", "desk-v1-skips-confirming-and-why")}
    for release, run in runs.items():
        shutil.copytree(played["runs"][release]["out"], run)
    rows = [{"conversation": digests_of(run)[episode], "requirement": rule, "triggered": True,
             "read_from": "the fault's log"}
            for (release, run), rule in zip(runs.items(), (A, C), strict=True)
            for episode in _flagged_on(run, rule)]
    firing = tmp_path / "firing.jsonl"
    firing.write_text("".join(json.dumps(row) + "\n" for row in rows))
    caught = {release: len(_flagged_on(run, rule))
              for (release, run), rule in zip(runs.items(), (A, C), strict=True)}
    assert all(caught.values())
    monkeypatch.setenv(model_rates.MODEL_RATES_ENV, "never-flags=0.2,0.02,1.2")
    said = io.StringIO()
    with judging_models(lambda args, model, role: _NeverFlags()), \
            contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(said):
        for run in runs.values():
            assert desk.exited(["judge", "--package", str(played["package"]), "--run", str(run),
                                "--judge-model", "never-flags", "--judge-reasoning-effort",
                                "none", "--brief-check-model", "none", "--second-pass-model",
                                "none", "--env-file", str(tmp_path / "absent.env")]) in (0, None), \
                said.getvalue()
    code, out, err = _calibrate(played["package"], list(runs.values()), "--triggered", str(firing))
    assert code in (0, None), err
    table = out[out.index("## Injected faults by judge configuration"):].split("\n\n")[2]
    assert table.splitlines()[0].split("|")[3:5] == [" scripted-judge ", " never-flags "]
    by_fault = {line.split("|")[1].strip(): [cell.strip() for cell in line.split("|")[3:5]]
                for line in table.splitlines()[2:]}
    shipped, why = caught["desk-v1-cancels-shipped"], caught["desk-v1-skips-confirming-and-why"]
    assert by_fault == {"desk-v1-cancels-shipped": [f"{shipped} of {shipped}"] * 2,
                        "desk-v1-skips-confirming-and-why": [f"{why} of {why}", f"0 of {why}"]}
