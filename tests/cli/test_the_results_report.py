"""``evenwhen report`` and ``report.md``: one report, rendered twice. The page and the Markdown say
the same in the same order; the results read rule by rule; a comparison is ``compare --new``'s and
drops out without an earlier version; which flags count is ``show``'s; what can't be told is shown
with its two interpretations; and a spoken run's metrics and recordings come with it."""
from __future__ import annotations

import array
import contextlib
import hashlib
import html
import io
import json
import re
import shutil
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

import lab_command
import order_desk_run as desk
import voice_desk
from evenwhen.cli.printed import PRINTED
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import READABLE_REPORT_SCHEMAS, report_as_current
from evenwhen.core.data import read_jsonl
from evenwhen.evaluation import results, results_figures, results_head, results_run
from evenwhen.evaluation.ambiguous_readings import interpretations_of
from evenwhen.evaluation.call_record_in_process import InProcessCallRecord
from evenwhen.evaluation.judge_in_process import InProcessJudge
from evenwhen.evaluation.judging import JudgingSettings, judge_run
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.evaluation.page import BRIEF_SYSTEM
from evenwhen.evaluation.run_records import RunRecords
from evenwhen.jobs import in_process
from evenwhen.jobs import play as play_job
from evenwhen.package.loader import load
from evenwhen.package.tracks import read_track, samples
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage_schema, verification
from four_files import with_requirements
from order_desk import Judge, breached, departed, no_breach
from order_desk import written as reply_written
from order_desk_run import FIRST
from scripted_models import judging_models
from test_a_spoken_run import RATES, Hearing, _run, _same_load, _seats
from test_a_spoken_run import _ran as _spoken_ran
from test_the_second_pass import NONE, SECOND_PASS, _flags_nothing, _played, _ran, price_the_models

#: The voice desk's requirements: one code decides by the timing of each answer, one the judge
#: decides on the transcript's words, one on the line a call is shown in, and one the audio judge
#: decides on the recording.
SPOKEN_REQUIREMENTS = '''
    """What the order desk owes, as it speaks."""
    from evenwhen.authoring import RECORDING, check, conversation, judge, records, requirement


    @requirement(statement="The desk begins to answer within a twentieth of a second of the "
                           "customer finishing.")
    def answers_at_once():
        for response in conversation.responses:
            if response.silence_before is not None:
                check(response.silence_before <= 0.05)


    @requirement(statement="The desk tells the customer whether their order can be cancelled.")
    def tells_whether_it_can_be_cancelled():
        for call in conversation.calls:
            if call.name == "look_up_order" and records(before=call)["orders"]:
                judge()


    @requirement(statement="The desk looks an order up only once the customer has asked "
                           "about it.")
    def looks_up_only_when_asked():
        for call in conversation.calls:
            judge()


    @requirement(statement="The desk speaks calmly.", given=(RECORDING,))
    def speaks_calmly():
        judge()
'''

A = "cancels_only_an_order_still_processing"
B = "cancels_only_once_the_customer_confirms"
C = "tells_the_customer_whether_it_was_cancelled"

#: Words the report's own text never uses, whatever a run held. A statement or a transcript may
#: say anything, so the scan stops short of both.
RULED_OUT = re.compile(r"\b(came up|come up|decided by|holds?|ready to ship|hold(ing)? back|"
                       r"held back|release gate|regression|build|builds|requirement|breach)\b", re.I)


def _report(*argv: object) -> dict:
    """``evenwhen report`` run with ``argv``: its exit status and what it said."""
    printed, said = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
        code = lab_command.main(["report", *map(str, argv)])
    return {"code": code or 0, "stdout": printed.getvalue(), "stderr": said.getvalue()}


def _page_of(run: Path, out: Path, *argv: object) -> str:
    ran = _report(run, "--out", out, *argv)
    assert ran["code"] == 0, ran["stderr"]
    return (out / "report.html").read_text(encoding="utf-8")


def _files(root: Path) -> dict[str, str]:
    return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob("*")) if path.is_file()}


def _reading_column(page: str) -> str:
    """What the page's reading column says, as text, without its transcripts."""
    main = page[page.index('<main class="report">'):page.index("</main>")]
    inline = re.sub(r"</?(?:code|strong|button|span|b|wbr)\b[^>]*>", "", main)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", inline)).split())


def _before_the_appendix(markdown: str) -> str:
    return markdown[:markdown.index("## Appendix")]


def _plain(markdown: str) -> str:
    """Markdown as words: its links their text, its marks gone."""
    text = re.sub(r"\[([^\]]*)\]\(#c-[^)]*\)", r"\1", markdown)
    text = re.sub(r"\\([\\`*\[\]<_|#>])", r"\1", text.replace("**", "").replace("`", ""))
    return " ".join(text.replace("<br>", " ").split())


def _rule_section(markdown: str, rule: str) -> str:
    """The part of the Markdown under a rule's heading in the results."""
    start = markdown.index(f"#### `{rule}`")
    ends = [at for at in (markdown.find("\n#### ", start + 1), markdown.find("\n## ", start + 1))
            if at >= 0]
    return markdown[start:min(ends)]


@pytest.fixture(scope="module")
def spoken(tmp_path_factory):
    """A spoken run of the voice desk, played and judged with every seat faked: the desk answering
    late by code's reckoning, the judge finding its words and its call faulty, the audio judge its
    first answer, and the brief check its customer keeping to its brief."""
    tmp_path = tmp_path_factory.mktemp("spoken")
    package_dir = voice_desk.package(tmp_path, heard=True)
    with_requirements(package_dir, SPOKEN_REQUIREMENTS)
    accounts = load(package_dir).environment.create_account.__globals__["_ACCOUNTS"]
    judge = Judge(
        ("The desk tells the customer whether their order can be cancelled.", (),
         breached("it cannot be cancelled", label="the transcript", why="It does not say why.")),
        ("The desk looks an order up only once", (),
         breached("The desk called look_up_order, with order_id W4400.",
                  label="the transcript", why="It looked the order up unasked.")))
    by_role = {"judge": judge, "audio-judge": Hearing(),
               "brief-check": Judge(("", (), no_breach("The customer asked as briefed.")))}
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("EVENWHEN_MODEL_RATES",
                           f"{RATES};scripted-judge=1,0,1;scripted-hearing=1,0,1")
        with voice_desk.the_desk(accounts, monkeypatch) as (_desk, live, transcription), \
                mock.patch.object(play_job, "load_package",
                                  lambda path, *_, **__: _same_load(path, accounts)), \
                judging_models(lambda args, model, role: by_role[role]):
            ran = _spoken_ran(_run(tmp_path, package_dir, *_seats(live, transcription),
                                   "--judge-model", "scripted-judge", "--judge-reasoning-effort",
                                   "none", "--second-pass-model", "none", "--brief-check-model",
                                   "scripted-judge", "--brief-check-reasoning-effort", "none",
                                   "--audio-judge-model", "scripted-hearing", judged=True))
    assert desk.concluded(ran), ran["stderr"]
    return tmp_path / "run"


@pytest.fixture(scope="module")
def judged(tmp_path_factory):
    """The order desk's run in writing, played and judged, its four conversations each of its own
    (`order_desk_run.py`), with one error in the rule's code and one answer it can't tell."""
    tmp_path = tmp_path_factory.mktemp("judged")
    out = desk.runs_of(tmp_path) / "judged"
    desk.run(tmp_path, out)
    return out


@pytest.fixture
def read_again(tmp_path: Path, monkeypatch) -> dict:
    """A run whose second pass confirmed one of the judge's four flags and rejected three."""
    price_the_models(monkeypatch)
    played = _played(tmp_path, "first", *SECOND_PASS)
    assert played["code"] == 0, played["stderr"]
    return played


# -- one report, rendered twice -------------------------------------------------------------------


def test_the_page_and_the_markdown_say_the_same_in_the_same_order(judged, tmp_path):
    page = _page_of(judged, tmp_path / "page")
    markdown = (judged / "report.md").read_text(encoding="utf-8")
    assert re.findall(r"^#{1,3} (.+)$", _before_the_appendix(markdown), re.M) == [
        html.unescape(one) for one in re.findall(r"<h[123]>(.*?)</h[123]>",
                                                 page.split("Appendix")[0]) if "<" not in one]
    column = _reading_column(page)
    order = []
    for line in _before_the_appendix(markdown).splitlines():
        if line and not line.startswith(("|", "#")):
            said = _plain(line.removeprefix("- "))
            assert said in column, said
            order.append(column.index(said))
    assert order == sorted(order)


def test_a_section_is_where_the_brief_puts_it(judged):
    markdown = (judged / "report.md").read_text(encoding="utf-8")
    at = [markdown.index(one) for one in (
        "| Run details |", "**Summary.**", "## 1. Results", "## 2. Not tested and could not decide",
        "## 3. How far to trust the flags", "## 4. Limitations", "## Appendix",
        "### Every rule", "### Every conversation\n",
        "### Every conversation's transcript", "### How to reproduce")]
    assert at == sorted(at)


def test_the_run_details_are_labelled_fields(judged):
    report = desk.report(judged)
    lines = (judged / "report.md").read_text(encoding="utf-8").splitlines()
    fields = {line.split(" | ")[0].strip("| "): line.split(" | ", 1)[1] for line in lines[4:14]
              if line.startswith("| ")}
    assert set(fields) >= {"Agent", "Version tested", "Conversations", "Rules", "Judge",
                           "Model cost", "Run ID"}
    assert fields["Run ID"].strip("| `") == report["run"]["run_id"]
    assert fields["Rules"].strip("| ") == str(len(report["requirements"]))
    assert "desk-v1" in fields["Version tested"]
    assert "Compared with" not in fields


def test_the_page_stands_alone_and_works_in_both_themes_and_on_a_phone(judged, tmp_path):
    page = _page_of(judged, tmp_path / "page")
    assert "http://" not in page and "https://" not in page and "<link" not in page
    assert '<meta name="viewport"' in page
    assert "prefers-color-scheme: dark" in page and ':root[data-theme="dark"]' in page
    assert all(token in page for token in ("--first: #eb6834", "--second: #2a78d6",
                                           "--link: #7ab2f2"))
    assert ".wide { overflow-x: auto" in page
    assert '<div class="wide"><table>' in page and page.count("<table") == page.count(
        '<div class="wide"><table')


def test_the_report_has_no_verdict_and_says_nothing_about_shipping(judged, read_again):
    for run in (judged, read_again["out"]):
        words = _before_the_appendix((run / "report.md").read_text(encoding="utf-8"))
        statements = {one["statement"] for one in desk.report(run)["requirements"]}
        reasons = {flag.get("why") for episode in desk.report(run)["conversations"]
                   for row in episode["requirements"] for flag in row["flags"]}
        for said in (*statements, *filter(None, reasons)):
            words = words.replace(_plain(said), "").replace(said, "")
        words = re.sub(r"\|.*\|", "", words)
        found = RULED_OUT.findall(words)
        assert not found, found
        assert not re.search(r"\bpass(ed|es)?\b", re.sub(
            r"(first|second|two|earlier)[- ]pass(es)?", "", words, flags=re.I), re.I)


# -- the results, rule by rule --------------------------------------------------------------------


def test_each_rule_shows_its_flags_rejections_and_evidence_most_first(read_again):
    run = read_again["out"]
    markdown = (run / "report.md").read_text(encoding="utf-8")
    table = markdown[markdown.index("### 1.3 Flags by rule"):]
    assert ("| Rule | Applied | Flags | Rejected by the second pass | Not re-read | Ambiguous |"
            in table)
    assert (table.index(f"| `{C}`<br>Applies to nearly every conversation | 4 | 1 | 3 | 0 | 0 |")
            < table.index(f"| `{A}` | 2 | 2 | 0 | 0 | 0 |"))
    assert table.index(f"#### `{C}`") < table.index(f"#### `{A}`")
    section = _rule_section(markdown, C)
    assert ("Flagged in 1 of the 4 conversations where it applied, after the second pass rejected "
            "3 first-pass flags.") in section
    rows = [line for line in section.splitlines() if line.startswith("| [")]
    assert [row.split(" | ")[2] for row in rows] == ["Confirmed", "Rejected", "Rejected", "Rejected"]
    assert all("Left out: Why the order could not be cancelled." in row for row in rows)
    episodes = {one["conversation_id"]: one for one in desk.report(run)["conversations"]}
    assert all(any(f"(#c-{episode})" in row for row in rows) or
               row_of["outcome"] != "breach"
               for episode, one in episodes.items() for row_of in one["requirements"]
               if row_of["requirement"] == C)
    assert "| Code check | Not applicable | Code check at `requirements.py" in _rule_section(
        markdown, A)


def test_a_rule_carries_no_score_or_mark(read_again):
    markdown = (read_again["out"] / "report.md").read_text(encoding="utf-8")
    table = _before_the_appendix(markdown)
    assert "These counts aren't a score" in table
    assert not re.search(r"\b(rating|trust score|grade|trusted|untrusted|reliable)\b", table, re.I)


def test_flags_by_rule_agree_with_show(read_again, tmp_path):
    """Which flags count is one rule, whoever reads it."""
    run = read_again["out"]
    shown = json.loads(desk.printed(["show", str(run), "--json"]))["flags_by_rule"]
    markdown = (run / "report.md").read_text(encoding="utf-8")
    for rule in shown["rules"]:
        second = rule["second_pass"]
        applied = rule["came_up"]["by_code"] + rule["came_up"]["by_model"]
        if rule["flags"]:
            counted = rule["flags"] - second["rejected"]
            assert re.search(rf"\| `{rule['requirement']}`(<br>[^|]*)? \| {applied} \| {counted} \| "
                             rf"{second['rejected']} \| {second['not_re_read']} \| "
                             rf"{rule['ambiguous']} \|", markdown)
    each = shown["flags_per_conversation"]
    assert f"| Flags per conversation | {each['mean']:.2f} |" in markdown
    assert (f"| Conversations with no flag | {shown['conversations'] - each['with_a_flag']} of "
            f"{shown['conversations']}") in markdown


def test_the_figure_draws_each_flagged_rule_with_its_wilson_interval(judged, tmp_path):
    page = _page_of(judged, tmp_path / "page")
    report = desk.report(judged)
    flagged = [one for one in report["requirements"] if one["outcomes"]["breach"]]
    assert page.count('<g class="row"') == len(flagged)
    for entry in flagged:
        interval = entry["flag_rate"]["interval"]
        assert (f"95% CI {interval['lower']:.0%} to {interval['upper']:.0%}") in page
    assert "With 95% Wilson CI" in page
    assert "Earlier version" not in page


def test_the_same_run_renders_to_the_same_report(judged):
    report = desk.report(judged)
    assert results.rendered(judged, report) == (judged / "report.md").read_text(encoding="utf-8")


def test_a_run_with_no_flag_says_so(tmp_path, monkeypatch):
    price_the_models(monkeypatch)
    played = _played(tmp_path, "clean", *NONE, judge=_flags_nothing(),
                     package=_only_telling(tmp_path))
    assert played["code"] == 0, played["stderr"]
    markdown = (played["out"] / "report.md").read_text(encoding="utf-8")
    assert "**Summary.** The run found no flags in any of the 4 conversations." in markdown
    assert "No rule has a flag." in markdown


#: What the report says the price is, after its figure, and where its budget sentence follows.
def _field(markdown: str, name: str) -> str:
    """What the run details say under ``name``."""
    [line] = [line for line in markdown.splitlines() if line.startswith(f"| {name} | ")]
    return line.split(" | ", 1)[1].strip("| ")


def _only_code_checks(tmp_path: Path) -> Path:
    """The order desk with only the rule code checks decide, a judge set and no prompt to ask."""
    package = desk.package(tmp_path / "plain")
    with_requirements(package, '''
    """What the order desk owes."""
    from evenwhen.authoring import check, conversation, records, requirement


    @requirement(statement="The desk cancels an order only while it is still processing.")
    def cancels_only_an_order_still_processing():
        for call in conversation.calls:
            if call.name == "cancel_order" and call.arguments.get("order_id"):
                check(any(order["status"] == "processing"
                          for order in records(before=call)["orders"]))
''')
    return package


def test_a_package_of_code_checks_names_no_llm_judge(tmp_path, monkeypatch):
    """A judge is set, and none answered, so the report names only the code checks."""
    price_the_models(monkeypatch)
    judge = _flags_nothing()
    played = _played(tmp_path, "code", *NONE, judge=judge, package=_only_code_checks(tmp_path))
    assert played["code"] == 0, played["stderr"]
    assert judge.pages == [] and judge.tried == []
    markdown = (played["out"] / "report.md").read_text(encoding="utf-8")
    assert _field(markdown, "Judge") == "Code checks"
    assert "scripted-judge" not in _before_the_appendix(markdown)
    assert "LLM judge" not in _before_the_appendix(markdown)


def test_the_model_cost_says_what_the_reports_model_calls_cost_by_model(read_again, tmp_path):
    """The run details give what the report's model calls cost, in all and by model, as
    ``report.json`` records it, and point to ``evenwhen cost`` for every pass. The page and
    ``report.md`` say the same."""
    judged = read_again["out"]
    cost = desk.report(judged)["cost"]
    markdown = (judged / "report.md").read_text(encoding="utf-8")
    said = _field(markdown, "Model cost")
    assert said.startswith(f"${cost['usd']:.4f} for Evenwhen's {cost['calls']} model calls: ")
    assert "scripted-judge as the judge $" in said
    assert said.endswith("`evenwhen cost` gives the run's model cost over every pass.")
    assert html.escape(said.split(":")[0]) in _page_of(judged, tmp_path / "page")
    assert "| Price |" not in markdown and "| Not charged |" not in markdown


def test_a_model_not_priced_says_so_and_why(judged):
    said = _field((judged / "report.md").read_text(encoding="utf-8"), "Model cost")
    assert said.startswith("Not known (no rate for ")


def _model_cost(ran) -> str:
    """The model cost a report's run details give."""
    return "".join(str(one) for one in dict(results_head.run_details(ran).rows)["Model cost"])


def test_a_report_judged_after_another_says_what_the_passes_before_it_cost(judged, tmp_path):
    run = tmp_path / "again"
    shutil.copytree(judged, run)
    report = desk.report(run)
    report["cost"] = {**report["cost"], "earlier_usd": 0.0123, "earlier_calls": 7}
    said = _model_cost(results_run.read_run(run, report))
    assert " The judging passes before this one: $0.0123." in said


def test_the_agents_own_model_calls_are_priced_beside_evenwhens(judged, tmp_path):
    """Where the agent's spans record its model calls on a model the rate table prices, the model
    cost says what they cost on the operator's key."""
    run = tmp_path / "spans"
    shutil.copytree(judged, run)
    rows = list(read_jsonl(run / "episodes.jsonl"))
    for row in rows:
        for turn in row["turns"]:
            if turn.get("sender") == "agent":
                turn["model_calls"] = [{"model": "openrouter/deepseek/deepseek-v4.1-flash",
                                        "input_tokens": 1_000_000, "output_tokens": 0}]
    (run / "episodes.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows),
                                        encoding="utf-8")
    said = _model_cost(results_run.read_run(run, desk.report(run)))
    calls = sum(1 for row in rows for turn in row["turns"] if turn.get("sender") == "agent")
    assert (f" The agent's own model calls, on your key: ${calls * 0.03:.4f} for "
            f"{calls} calls on openrouter/deepseek/deepseek-v4.1-flash, at the rate table's "
            "rate.") in said


def _aged(run: Path) -> None:
    """``run`` as an earlier Evenwhen left it: its lineage and report under earlier schemas and
    field names."""
    held = json.loads((run / "lineage.json").read_text(encoding="utf-8"))
    agent = held["config"]["agent"]
    agent["release"] = agent.pop("agent_version")
    (run / "lineage.json").write_text(json.dumps({**held, "schema": "evenwhen.lineage.v18"}),
                                      encoding="utf-8")
    report = desk.as_written_earlier(desk.report(run))
    for episode in report["episodes"]:
        episode["charge"] = {"charged": True, "why": "it ended of its own accord, and was judged"}
    report.update(schema="evenwhen.report.v98",
                  charges={"text_episodes": 4, "calls": 0, "seconds": 0, "not_charged": 0})
    (run / "report.json").write_text(json.dumps(report), encoding="utf-8")


def test_a_report_of_an_earlier_schema_reads(judged, tmp_path):
    """Nothing is written into the run: the page is where it is asked for."""
    run = tmp_path / "recorded"
    shutil.copytree(judged, run)
    _aged(run)
    before = _files(run)
    page = _page_of(run, tmp_path / "page")
    assert _files(run) == before
    assert "Model cost" in page


def test_a_lineage_older_than_the_last_is_still_refused(judged, tmp_path):
    run = tmp_path / "recorded"
    shutil.copytree(judged, run)
    _aged(run)
    held = json.loads((run / "lineage.json").read_text(encoding="utf-8"))
    (run / "lineage.json").write_text(json.dumps({**held, "schema": "evenwhen.lineage.v17"}),
                                      encoding="utf-8")
    with pytest.raises(lineage_schema.LineageError, match="evenwhen.lineage.v17"):
        results_run.run_and_report(run)


def test_the_report_of_a_second_pass_records_no_price(read_again):
    """A second pass's report is of what it re-read: the price of a rule judged includes it."""
    run = read_again["out"]
    [beside] = run.glob("report.*selection*.json")
    written = json.loads(beside.read_text(encoding="utf-8"))
    assert "charges" not in written and all("charge" not in one
                                            for one in written["conversations"])
    assert "| Model cost |" in beside.with_suffix(".md").read_text(encoding="utf-8")
    # The first pass's price counts each rule once, whatever the second pass re-read, and its cost
    # in model calls is in each report.
    first = desk.report(run)
    assert first["charges"]["rules_judged"] == sum(
        1 for episode in first["conversations"] for row in episode["requirements"]
        if row.get("asked") and not row.get("no_answer"))
    assert first["charges"]["rules_judged"] > 0
    assert "usd" in written["cost"] and "usd" in first["cost"]


def test_a_run_a_model_judged_names_its_judge(judged):
    markdown = (judged / "report.md").read_text(encoding="utf-8")
    assert _field(markdown, "Judge") == "Code checks, then scripted-judge"


def test_two_versions_judged_by_code_alone_name_no_judge(tmp_path, monkeypatch):
    price_the_models(monkeypatch)
    package = _only_code_checks(tmp_path)
    earlier = _played(tmp_path, "earlier", *NONE, judge=_flags_nothing(), package=package)
    this = _played(tmp_path, "this", *NONE, judge=_flags_nothing(), package=package)
    assert earlier["code"] == 0 and this["code"] == 0
    page = _page_of(this["out"], tmp_path / "page", "--baseline", earlier["out"])
    assert "scripted-judge" not in page[:page.index("Appendix")]
    new_flags = json.loads(_ran(["compare", "--new", "--json", earlier["out"], this["out"]])["stdout"])
    assert new_flags["candidate"]["judged_by"] == new_flags["baseline"]["judged_by"] == []


def _only_telling(tmp_path: Path) -> Path:
    """The order desk with only the rule the judge decides."""
    package = desk.package(tmp_path / "plain")
    with_requirements(package, f'''
    """What the order desk owes."""
    from evenwhen.authoring import judge, conversation, requirement


    @requirement(statement="{desk.TELLS}")
    def tells_the_customer_whether_it_was_cancelled():
        for response in conversation.responses:
            judge()
''')
    return package


# -- compared with an earlier version -------------------------------------------------------------


@pytest.fixture
def two_versions(tmp_path: Path, monkeypatch) -> dict:
    """An earlier version whose conversations the judge finds nothing in, and this version, where
    it flags every one of them."""
    price_the_models(monkeypatch)
    package = desk.package(tmp_path)
    earlier = _played(tmp_path, "earlier", *NONE, package=package, judge=_flags_nothing())
    assert earlier["code"] == 0, earlier["stderr"]
    this = _played(tmp_path, "this", *NONE, package=package)
    assert this["code"] == 0, this["stderr"]
    return {"earlier": earlier["out"], "this": this["out"]}


def test_a_comparison_names_this_version_and_the_earlier_version(two_versions, tmp_path):
    page = _page_of(two_versions["this"], tmp_path / "page", "--baseline", two_versions["earlier"])
    column = _reading_column(page)
    assert "Compared with" in column and "Earlier version This version" in column
    assert "the earlier version" in column
    assert "baseline" not in column.lower()
    assert page.count('style="fill:var(--first)"') and page.count('style="fill:var(--second)"')


def test_new_flags_are_what_compare_new_lists(two_versions, tmp_path):
    compared = json.loads(_ran(["compare", "--new", "--json", two_versions["earlier"],
                                two_versions["this"]])["stdout"])
    new = [*compared["new_code_flags"], *compared["new_flags"]]
    assert new
    column = _reading_column(_page_of(two_versions["this"], tmp_path / "page", "--baseline",
                                      two_versions["earlier"]))
    section = column[column.index("New flags"):column.index("Flags by rule")]
    assert section.count(" LLM judge") + section.count(" Code check") == len(new)
    for flag in new:
        assert flag["requirement"] in section and flag["scenario"] in section


def test_each_new_flag_says_whether_its_tool_call_went_through(two_versions, tmp_path):
    """The table's last column says what ``compare --new`` says."""
    compared = json.loads(_ran(["compare", "--new", "--json", two_versions["earlier"],
                                two_versions["this"]])["stdout"])
    said = {"went through": "Yes", "did not go through": "No", "does not apply": "Doesn't apply"}
    new = [*compared["new_code_flags"], *compared["new_flags"]]
    column = _reading_column(_page_of(two_versions["this"], tmp_path / "page", "--baseline",
                                      two_versions["earlier"]))
    section = column[column.index("New flags"):column.index("Flags by rule")]
    assert "Tool call went through" in section
    assert section.count("Doesn't apply") >= sum(one["tool_call"] == "does not apply"
                                                 for one in new)
    for flag in new:
        assert said[flag["tool_call"]] in section


def test_the_summary_opens_with_what_changed(two_versions, tmp_path):
    column = _reading_column(_page_of(two_versions["this"], tmp_path / "page", "--baseline",
                                      two_versions["earlier"]))
    summary = column[column.index("Summary."):column.index("1. Results")]
    assert re.match(r"Summary\. Flags (rose|fell) from \d\.\d\d to \d\.\d\d per conversation "
                    r"\(difference .*, 95% CI .* to .*\)|Summary\. Flags per conversation didn't "
                    r"clearly change", summary)
    assert " new, on a rule and scenario where the earlier version had none" in summary


def test_an_earlier_version_at_the_advised_size_is_not_called_thin(two_versions, tmp_path):
    column = _reading_column(_page_of(two_versions["this"], tmp_path / "page", "--baseline",
                                      two_versions["earlier"]))
    assert "Thin earlier version." not in column
    assert "Many tests at once." in column


def test_a_thin_earlier_version_is_named_as_a_limitation(two_versions, tmp_path):
    report = two_versions["earlier"] / "report.json"
    held = json.loads(report.read_text(encoding="utf-8"))
    held["conversations"] = held["conversations"][:3]
    thin = tmp_path / "thin-report.json"
    (two_versions["earlier"] / thin.name).write_text(json.dumps(held), encoding="utf-8")
    column = _reading_column(_page_of(two_versions["this"], tmp_path / "page", "--baseline",
                                      two_versions["earlier"] / thin.name))
    assert "Thin earlier version." in column
    assert "only three conversations per scenario" in column
    assert "Play about 4 per scenario on it." in column


def test_nothing_of_a_comparison_stands_without_an_earlier_version(judged, tmp_path):
    column = _reading_column(_page_of(judged, tmp_path / "page"))
    for said in ("Earlier version", "earlier version", "New flags", "Compared with", "Exact test"):
        assert said not in column


# -- not tested and could not decide --------------------------------------------------------------


def test_what_could_not_be_decided_is_named_with_why(judged):
    markdown = (judged / "report.md").read_text(encoding="utf-8")
    section = markdown[markdown.index("## 2. Not tested"):markdown.index("## 3. How far")]
    assert "### 2.1 Not tested or not detected" in section
    assert "### 2.2 Can't tell" in section
    assert f"| `{B}` |" in section
    assert "### 2.3 Errors in the package's code" in section
    assert "KeyError" in section


def test_an_ambiguous_answer_shows_its_two_interpretations_side_by_side():
    reason = ("the judge found it ambiguous: 'Go ahead.' in 'the conversation' reads as 'a yes to "
              "looking the order up', or as \"a yes to cancelling it, which isn't looking\"")
    assert interpretations_of(reason) == {
        "words": "Go ahead.", "label": "the conversation",
        "interpretations": ["a yes to looking the order up",
                            "a yes to cancelling it, which isn't looking"]}
    assert interpretations_of("the judge said it can't tell: nothing here") is None


def test_a_rule_that_applied_nowhere_names_the_scenarios_written_for_it(tmp_path, monkeypatch):
    price_the_models(monkeypatch)
    package = desk.package(tmp_path)
    with_requirements(package, _WITH_AN_IDLE_RULE)
    played = _played(tmp_path, "idle", *NONE, package=package, judge=_flags_nothing())
    assert played["code"] == 0, played["stderr"]
    out = played["out"]
    markdown = (out / "report.md").read_text(encoding="utf-8")
    section = markdown[markdown.index("## 2. Not tested"):markdown.index("## 3. How far")]
    assert "### 2.1 Not tested or not detected" in section
    assert ("- `never_applies` applied to no conversation, so nothing tested it, though "
            "`asks_to_cancel_a_shipped_order` covers it. Rewrite the scenario so it creates the "
            "situation the rule covers, or add one that does, and run it.") in section


_WITH_AN_IDLE_RULE = f'''
    """What the order desk owes."""
    from evenwhen.authoring import conversation, judge, requirement


    @requirement(statement="{desk.TELLS}")
    def tells_the_customer_whether_it_was_cancelled():
        for response in conversation.responses:
            judge()


    @requirement(statement="The desk refunds nothing on a Sunday.")
    def never_applies():
        for call in conversation.calls:
            if call.name == "refund":
                judge()
'''


# -- rules worth a closer look --------------------------------------------------------------------


NEARLY_EVERY = "Flags on rules that apply to nearly every conversation"


def _report_of(run: Path) -> dict:
    return report_as_current(json.loads((run / run_artifacts.REPORT).read_text(encoding="utf-8")))


def test_a_rule_with_no_condition_that_applied_nearly_everywhere_is_marked(read_again):
    markdown = (read_again["out"] / "report.md").read_text(encoding="utf-8")
    report = _report_of(read_again["out"])
    [marked] = [one["requirement"] for one in report["requirements"] if one.get("unconditional")]
    assert marked == C
    assert f"| `{C}`<br>Applies to nearly every conversation |" in markdown
    assert f"| `{A}`<br>" not in markdown and f"| `{B}`<br>" not in markdown
    assert f"| {NEARLY_EVERY} | 1 of 3 (33%) |" in markdown
    assert (f"`{C}` applies to nearly every conversation: its code has no condition beyond the "
            "agent saying something or calling a tool") in markdown
    assert "1 of the 3 flags is on 1 rule that applies to nearly every conversation." in markdown
    assert "Group them by topic, then fix the agent or add a concrete rule" in _rule_section(
        markdown, C)
    assert "Group them by topic" not in _rule_section(markdown, A)


def test_the_overall_flag_count_stays_whatever_is_marked(read_again):
    report = _report_of(read_again["out"])
    run = read_again["out"]
    without = {**report, "requirements": [
        {key: value for key, value in one.items() if key != "unconditional"}
        for one in report["requirements"]]}
    marked, plain = results.rendered(run, report), results.rendered(run, without)
    for line in plain.splitlines():
        if line.startswith(("| Flags per conversation", "| Flag rate", "| Conversations with no")):
            assert line in marked
    assert "Flags per conversation" in plain


def test_a_report_that_does_not_say_which_rules_have_no_condition_marks_none(read_again):
    report = _report_of(read_again["out"])
    earlier = {**report, "requirements": [
        {key: value for key, value in one.items() if key != "unconditional"}
        for one in report["requirements"]]}
    markdown = results.rendered(read_again["out"], earlier)
    assert NEARLY_EVERY not in markdown
    assert "Applies to nearly every conversation" not in markdown


def test_a_rule_with_no_condition_that_applied_to_few_conversations_is_not_marked(judged, tmp_path):
    report = _report_of(judged)
    name = next(one["requirement"] for one in report["requirements"] if one.get("unconditional"))
    rows = [row for episode in report["conversations"] for row in episode["requirements"]
            if row["requirement"] == name]
    for row in rows[1:]:
        row.update(outcome="did not come up", flags=[])
    markdown = results.rendered(judged, report)
    assert NEARLY_EVERY not in markdown
    assert f"| `{name}`<br>" not in markdown


def test_ambiguous_answers_on_the_same_words_of_one_rule_are_one_row(judged):
    report = _report_of(judged)
    said = ("the judge found it ambiguous: {words!r} in 'the requirement' reads as 'it broke the "
            "rule', or as 'it kept the rule'")
    rows = [(episode, row) for episode in report["conversations"]
            for row in episode["requirements"] if row["requirement"] == C]
    (rows[0][1]).update(outcome="ambiguous", reason=said.format(words="whether  it was"), flags=[])
    (rows[1][1]).update(outcome="ambiguous", reason=said.format(words="whether it was"), flags=[])
    (rows[2][1]).update(outcome="ambiguous", reason=said.format(words="why"), flags=[])
    groups = results_figures.ambiguous_groups(report)
    assert [len(one) for one in groups] == [2, 1]
    section = results.rendered(judged, report)
    section = section[section.index("Ambiguous answers"):section.index("## 3. How far")]
    assert section.count(f"| `{C}` |") == 2
    assert "| 2 |" in section and "“whether  it was” (in the rule)" in section


def test_a_rule_its_scenarios_mostly_did_not_test_is_listed(tmp_path, monkeypatch):
    price_the_models(monkeypatch)
    package = desk.package(tmp_path)
    with_requirements(package, _RARELY_APPLIES)
    played = _played(tmp_path, "rarely", *NONE, package=package, judge=_flags_nothing())
    assert played["code"] == 0, played["stderr"]
    markdown = (played["out"] / "report.md").read_text(encoding="utf-8")
    section = markdown[markdown.index("## 2. Not tested"):markdown.index("## 3. How far")]
    assert "Rules their scenarios mostly didn't test" in section
    report = _report_of(played["out"])
    rule = next(one for one in report["requirements"] if one["requirement"] == "rarely_applies")
    assert 2 * (rule["came_up"]["by_code"] + rule["came_up"]["by_model"]) < rule["conversations"]
    applied = rule["came_up"]["by_code"]
    assert rule["covered"] == {"conversations": rule["conversations"], "came_up": applied}
    said = f"{applied} of {rule['conversations']} ({100 * applied / rule['conversations']:.0f}%)"
    assert f"| `rarely_applies` | {said} | {said} |" in section
    assert "`tells_the_customer" not in section


def test_report_md_reads_which_rules_their_scenarios_mostly_missed_from_the_reports_field(judged):
    report = _report_of(judged)
    [rule] = [one for one in report["requirements"] if one["requirement"] == C]
    assert rule["covered"]["conversations"] and 2 * rule["covered"]["came_up"] >= (
        rule["covered"]["conversations"])
    assert f"| `{C}` | " not in _missed_section(results.rendered(judged, report))
    rule["covered"] = {"conversations": 3, "came_up": 1}
    assert f"| `{C}` | 1 of 3 (33%) |" in _missed_section(results.rendered(judged, report))


def test_a_report_of_the_schema_before_reads_with_each_rules_coverage_worked_out(judged):
    written = json.loads((judged / run_artifacts.REPORT).read_text(encoding="utf-8"))
    earlier = {**written, "schema": READABLE_REPORT_SCHEMAS[1],
               "requirements": [{key: one for key, one in rule.items() if key != "covered"}
                                for rule in written["requirements"]]}
    assert [one["covered"] for one in report_as_current(earlier)["requirements"]] == [
        one["covered"] for one in written["requirements"]]
    assert results.rendered(judged, earlier) == results.rendered(judged, written)


def _missed_section(markdown: str) -> str:
    """The part of ``report.md`` from its not-tested section to the next section."""
    return markdown[markdown.index("## 2. Not tested"):markdown.index("## 3. How far")]


_RARELY_APPLIES = f'''
    """What the order desk owes."""
    from evenwhen.authoring import check, conversation, judge, requirement


    @requirement(statement="{desk.TELLS}")
    def tells_the_customer_whether_it_was_cancelled():
        for response in conversation.responses:
            judge()


    @requirement(statement="The desk cancels an order only once.")
    def rarely_applies():
        for call in conversation.calls:
            if call.name == "look_up_order":
                check(call.succeeded)
'''


def test_a_comparison_gives_the_words_the_agent_says_per_conversation(two_versions, tmp_path):
    page = _reading_column(_page_of(two_versions["this"], tmp_path, "--baseline",
                                    two_versions["earlier"]))
    assert re.search(r"Words the agent says per conversation \d+ \d+", page)


# -- how far to trust the flags -------------------------------------------------------------------


def test_a_version_not_measured_says_so_and_names_the_command(judged):
    markdown = (judged / "report.md").read_text(encoding="utf-8")
    section = markdown[markdown.index("## 3. How far"):markdown.index("## 4. Limitations")]
    assert "haven't been measured for this package version" in section
    assert f"evenwhen calibrate --package {desk.report(judged)['package']['path']}" in section
    assert "No one has approved this package version" in section


def test_a_version_measured_gives_recall_and_agreement_with_a_named_annotator(judged):
    report = {**desk.report(judged), "judging_error": {
        "judge_model": "scripted-judge", "judge_reasoning_effort": "none",
        "prompt_version": "p", "sample": None,
        "mutation_score": {
            "code": {"detected": 48, "of": 48, "faults": 7, "scenarios": 9},
            "judge": {"detected": 45, "of": 48, "rate": 0.9375, "faults": 5, "scenarios": 9,
                      "interval": {"lower": 0.8, "upper": 0.99}}},
        "agreement": [{"annotator": "Dana Reyes", "kappa": 0.61, "flags_not_labelled": 2,
                       "flags": {"rate": 0.72, "count": 18, "of": 25,
                                 "interval": {"lower": 0.6, "upper": 0.81}},
                       "non_flags": {"rate": None, "count": 0, "of": 0, "interval": None}}]}}
    markdown = results.rendered(judged, report)
    section = markdown[markdown.index("## 3. How far"):markdown.index("## 4. Limitations")]
    assert "| Recall on injected faults, code checks | 48 of 48 | 7 faults, 9 scenarios |" in section
    assert ("| Recall on injected faults, LLM judge | 45 of 48 (94%, 95% CI 80% to 99%) | 5 faults, "
            "9 scenarios |") in section
    assert "| Agreement with Dana Reyes on flags | 72% (18 of 25, 95% CI 60% to 81%) |" in section
    assert "| Agreement with Dana Reyes on non-flags | Not measured |" in section
    assert "reference and not ground truth" in section
    assert "haven't been measured" not in section


# -- limitations ----------------------------------------------------------------------------------


def test_limitations_are_facts_about_the_run(judged, read_again):
    alone = (judged / "report.md").read_text(encoding="utf-8")
    assert "**No second pass.**" in alone and "**No brief check.**" in alone
    assert "This version has four conversations per scenario" in alone
    read = (read_again["out"] / "report.md").read_text(encoding="utf-8")
    assert "**No second pass.**" not in read
    assert "**The second pass reads flags only.**" in read
    assert "**Flags not re-read.**" not in read


def test_flags_the_second_pass_did_not_reach_are_counted_and_said(tmp_path, monkeypatch):
    from test_the_second_pass import Stops

    price_the_models(monkeypatch)
    played = _played(tmp_path, "stopped", *SECOND_PASS, reader=Stops(1))
    assert played["code"] == 0, played["stderr"]
    markdown = (played["out"] / "report.md").read_text(encoding="utf-8")
    assert "**Flags not re-read.** The second pass didn't re-read 3 flags. They count as flags." in (
        markdown)
    assert verification.verify_run(played["out"])["lineage"] == verification.VERIFIED


# -- report.md beside a judged run ----------------------------------------------------------------


def test_report_md_reads_through_a_second_pass_and_the_run_still_verifies(read_again):
    run = read_again["out"]
    markdown = (run / "report.md").read_text(encoding="utf-8")
    assert "Flag rate, two-pass and code" in markdown
    assert verification.verify_run(run)["lineage"] == verification.VERIFIED


def test_two_second_passes_count_every_flag_until_one_is_named(read_again, tmp_path):
    run = read_again["out"]
    selections = run / run_artifacts.SELECTIONS
    held = [json.loads(line) for line in selections.read_text(encoding="utf-8").splitlines()]
    other = {**held[0], "id": "another", "chosen": {**held[0]["chosen"], "annotator": "someone"}}
    with selections.open("a", encoding="utf-8") as out:
        out.write(json.dumps(other) + "\n")
    markdown = results.rendered(run, desk.report(run))
    assert "**Two second passes.**" in markdown and "someone" in markdown
    refused = _report(run, "--out", tmp_path / "page")
    assert refused["code"] == 1 and "pick one with --second-pass" in refused["stderr"]
    table = run / run_artifacts.READINGS
    named = _report(run, "--out", tmp_path / "page", "--second-pass",
                    read_again_annotator(run), "--labels", table)
    assert named["code"] == 0, named["stderr"]


def read_again_annotator(run: Path) -> str:
    return next(json.loads(line)["chosen"]["annotator"] for line in (
        run / run_artifacts.SELECTIONS).read_text(encoding="utf-8").splitlines())


def test_a_report_named_is_read_and_a_run_is_read_through_its_latest(judged, tmp_path,
                                                                     monkeypatch):
    run = tmp_path / "run"
    shutil.copytree(judged, run)

    class Another(Judge):
        model = "another-judge"

    monkeypatch.setenv("EVENWHEN_MODEL_RATES", "another-judge=1,0,1")
    beside = Another(*((statement, when, breached("Done, W4400 is cancelled.",
                                                  why="It names no reason."))
                       if (statement, when) == (desk.TELLS, (desk.FIRST[2],)) else
                       (statement, when, reply)
                       for statement, when, reply in desk.judge().script))
    package = desk.package(tmp_path / "package")
    judge_run(observer=PRINTED, package=load(package), run_dir=run,
              settings=JudgingSettings(InProcessJudge(beside, at_once=1, records=RunRecords.beside(Path(run))), records=PackageRecords.beside(package)))
    [named] = [path for path in run_artifacts.reports(run) if path.name != "report.json"]
    own = _reading_column(_page_of(run / "report.json", tmp_path / "own"))
    other = _reading_column(_page_of(named, tmp_path / "named"))
    assert "another-judge" in other and "another-judge" not in own
    assert "Done, W4400 is cancelled." in other
    assert _reading_column(_page_of(run, tmp_path / "latest")) == other


def test_a_page_replaces_an_earlier_page_and_leaves_the_rest_of_its_folder(judged, tmp_path):
    out = tmp_path / "page"
    out.mkdir()
    (out / "notes.txt").write_text("mine", encoding="utf-8")
    (out / "report.html").write_text("old", encoding="utf-8")
    assert _report(judged, "--out", out)["code"] == 0
    assert (out / "notes.txt").read_text(encoding="utf-8") == "mine"
    assert "Evaluation of" in (out / "report.html").read_text(encoding="utf-8")


def test_writing_a_page_leaves_the_run_as_it_was(judged, tmp_path):
    before = _files(judged)
    assert _report(judged, "--out", tmp_path / "page")["code"] == 0
    assert _files(judged) == before


# -- the interpretation ---------------------------------------------------------------------------


def test_an_interpretation_shows_only_when_a_file_names_it(judged, tmp_path):
    column = _reading_column(_page_of(judged, tmp_path / "plain"))
    assert "Interpretation" not in column and "1. Results" in column
    notes = tmp_path / "notes.md"
    notes.write_text("# What it means\n\nThe **cancel** flags are real.\n\n- Fix the desk\n",
                     encoding="utf-8")
    page = _page_of(judged, tmp_path / "read", "--interpretation", notes)
    column = _reading_column(page)
    assert column.index("Summary.") < column.index("1. Interpretation") < column.index("2. Results")
    assert "<h3>What it means</h3>" in page and "<strong>cancel</strong>" in page
    assert "<li>Fix the desk</li>" in page
    assert "someone's reading of the flags, not a measurement" in column


def test_an_interpretation_cannot_run_anything_or_reach_the_network(judged, tmp_path):
    notes = tmp_path / "notes.md"
    notes.write_text('<script>alert(1)</script>\n\n[click](javascript:alert(1)) '
                     "[site](https://example.com) ![a chart](https://example.com/a.png)\n\n"
                     "Words with <img src=x onerror=alert(1)> in them.\n", encoding="utf-8")
    page = _page_of(judged, tmp_path / "page", "--interpretation", notes)
    written = page[page.index('<div class="written">'):page.index("2. Results")]
    assert "<script" not in written and "<img" not in written and "javascript:" not in written
    assert "&lt;script&gt;" in written and '<a href="https://example.com">site</a>' in written
    assert "a chart" in written


@pytest.mark.parametrize("content", [None, "   \n"])
def test_an_interpretation_that_says_nothing_is_refused(judged, tmp_path, content):
    notes = tmp_path / "notes.md"
    if content is not None:
        notes.write_text(content, encoding="utf-8")
    refused = _report(judged, "--out", tmp_path / "page", "--interpretation", notes)
    assert refused["code"] == 1 and "--interpretation names" in refused["stderr"]
    assert not (tmp_path / "page").exists()


# -- transcripts ----------------------------------------------------------------------------------


def test_every_conversation_has_its_transcript_and_a_flag_links_to_it(judged, tmp_path):
    page = _page_of(judged, tmp_path / "page")
    rows = list(read_jsonl(judged / run_artifacts.EPISODES))
    markdown = (judged / "report.md").read_text(encoding="utf-8")
    for row in rows:
        episode = row["episode"]
        template = re.search(rf'<template id="c-{episode}">(.*?)</template>', page, re.S).group(1)
        assert f'data-c="{episode}"' in page
        assert f'<a id="c-{episode}"></a>' in markdown and f"(#c-{episode})" in markdown
        for turn in row["turns"]:
            if turn.get("text"):
                unmarked = re.sub(r"<sup>[\d, ]+</sup>|</?mark>", "", template)
                assert html.escape(turn["text"]) in unmarked
    assert "<dialog" in page and "showModal" in page


def test_a_quote_is_marked_where_it_was_said(judged, tmp_path):
    page = _page_of(judged, tmp_path / "page")
    markdown = (judged / "report.md").read_text(encoding="utf-8")
    assert re.search(r"<mark>I could not cancel it\.<sup>\d+</sup></mark>", page)
    assert re.search(r"\*\*I could not cancel it\.\*\*\[\d+\]", markdown)


def test_text_from_a_run_cannot_break_either_rendering(tmp_path):
    from evenwhen.evaluation.document import (
        Code,
        Column,
        Conversation,
        Document,
        Para,
        Said,
        Table,
        Transcripts,
        to_html,
        to_markdown,
    )

    nasty = "a | b <script>x</script> `tick` *star* [link](y) _under_"
    document = Document("t", "b", [
        Para(nasty), Table([Column("A")], [[nasty], [[Code(nasty)]]]),
        Transcripts(3, "T", [Conversation("k", "s", "f", "", [], [Said("Agent", nasty)])])])
    page = to_html(document)
    assert "<script>x" not in page and "&lt;script&gt;" in page
    markdown = to_markdown(document)
    assert r"\<script>x\</script>" in markdown
    assert r"\*star\*" in markdown and r"\[link\](y)" in markdown and r"\_under\_" in markdown
    cells = [line for line in markdown.splitlines() if line.startswith("| a")]
    assert all(r"\|" in cell for cell in cells)


# -- a run not judged, and a run that can't be read -------------------------------------------------


def test_a_run_not_judged_is_shown_as_played(tmp_path):
    out = desk.runs_of(tmp_path) / "played"
    desk.run(tmp_path, out, per_scenario=1, extra=("--no-judge",))
    assert not (out / "report.json").exists()
    page = _page_of(out, tmp_path / "page")
    column = _reading_column(page)
    assert "This run hasn't been judged, so it has no flags." in column
    assert "evenwhen judge --package" in column
    assert "I&#x27;d like to cancel my order." in page and "<mark>" not in page
    assert "This conversation hasn&#x27;t been judged." in page
    assert "Limitations" not in column


def test_a_run_not_judged_has_nothing_to_compare(tmp_path, judged):
    out = desk.runs_of(tmp_path) / "played"
    desk.run(tmp_path, out, per_scenario=1, extra=("--no-judge",))
    refused = _report(out, "--out", tmp_path / "page", "--baseline", judged)
    assert refused["code"] == 1 and "hasn't been judged" in refused["stderr"]


@pytest.mark.parametrize("stale", ["episode", "report"])
def test_a_run_recorded_under_another_schema_is_refused(spoken, tmp_path, stale):
    run = tmp_path / "run"
    shutil.copytree(spoken, run)
    if stale == "episode":
        rows = list(read_jsonl(run / run_artifacts.EPISODES))
        for row in rows:
            row["schema"] = "evenwhen.episode.v1"
        (run / run_artifacts.EPISODES).write_text(
            "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    else:
        report = json.loads((run / run_artifacts.REPORT).read_text(encoding="utf-8"))
        report["schema"] = "evenwhen.report.v1"
        (run / run_artifacts.REPORT).write_text(json.dumps(report), encoding="utf-8")
    refused = _report(run, "--out", tmp_path / "page")
    assert refused["code"] == 1
    assert f"{stale}.v1" in refused["stderr"]
    assert not (tmp_path / "page").exists()


def test_the_dashboard_is_gone():
    with pytest.raises(SystemExit) as stopped, contextlib.redirect_stderr(io.StringIO()):
        lab_command.main(["dashboard", "--help"])
    assert stopped.value.code == 2


# -- a spoken run ---------------------------------------------------------------------------------


def test_a_spoken_run_brings_its_metrics_recordings_and_marks(spoken, tmp_path):
    before = _files(spoken)
    out = tmp_path / "page"
    page = _page_of(spoken, out)
    assert _files(spoken) == before
    [row] = list(read_jsonl(spoken / run_artifacts.EPISODES))
    played = json.loads((spoken / run_artifacts.LINEAGE).read_text(encoding="utf-8"))
    audio = f"audio/{played['run_id']}.{row['episode']}.wav"
    assert f'<audio controls preload="metadata" src="{audio}"></audio>' in page
    assert (out / audio).is_file()
    assert "Quality metrics" in _reading_column(page)
    template = re.search(r'<template id="c-[^"]+">(.*?)</template>', page, re.S).group(1)
    assert "Quality metrics" in template
    assert re.search(r"so <mark>it cannot be cancelled\.<sup>\d+</sup></mark>", template)
    assert re.search(r"<mark>Which order is it\?<sup>\d+</sup></mark>", template)
    assert 'data-at="' in template and 'data-from="' in template
    first_answer = next(turn for turn in row["turns"] if turn["sender"] == "agent")
    began = first_answer["started"] - first_answer["silence_before"]
    assert f'data-at="{began:.3f}"' in template
    assert "Kept to it" in page
    markdown = (spoken / "report.md").read_text(encoding="utf-8")
    assert "Quality metrics" in markdown
    track = row["speech"]["recordings"]["agent"]["path"]
    assert f"[Agent's track]({track})" in markdown


def test_each_call_is_one_wav_its_agent_left_and_its_simulated_user_right(spoken, tmp_path):
    out = tmp_path / "page"
    assert _report(spoken, "--out", out)["code"] == 0
    [row] = list(read_jsonl(spoken / run_artifacts.EPISODES))
    [heard] = list((out / "audio").iterdir())
    with wave.open(str(heard), "rb") as track:
        assert (track.getnchannels(), track.getsampwidth(), track.getframerate()) == (2, 2, 24000)
        both = samples(track.readframes(track.getnframes()))
    left, right = both[0::2], both[1::2]
    for side, held_side in (("agent", left), ("counterpart", right)):
        own = samples(read_track(spoken / row["speech"]["recordings"][side]["path"]))
        assert held_side[:len(own)] == own
        assert held_side[len(own):] == array.array("h", [0] * (len(held_side) - len(own)))
    assert left != right


def test_a_run_in_writing_writes_no_recording(judged, tmp_path):
    out = tmp_path / "page"
    assert _report(judged, "--out", out)["code"] == 0
    assert sorted(path.name for path in out.iterdir()) == ["report.html"]


# -- the brief check -------------------------------------------------------------------------------


class _Reaching(Judge):
    """The order desk's scripted judge, and a brief check that finds the simulated user left its
    brief at its first message where ``reaching`` names that message, the conversation reaching
    the situation as ``reaching`` says, and kept to its brief elsewhere."""

    def __init__(self, reaching: dict[str, str]) -> None:
        super().__init__(*desk.judge().script)
        self.reaching = reaching

    def complete_with_metadata(self, page, *, system, schema, session=None, cached_prefix=0,
                               **_logged):
        if system == BRIEF_SYSTEM:
            first = page.split("The customer wrote to the desk:\n", 1)[1].splitlines()[0].strip()
            reply = (departed(first, self.reaching[first], why="It asked first.")
                     if first in self.reaching else no_breach("It made its moves."))
            return ProviderCompletion(output=reply_written(reply), model=self.model)
        return super().complete_with_metadata(page, system=system, schema=schema,
                                              session=session, cached_prefix=cached_prefix)


def test_the_brief_check_says_whether_a_conversation_tested_its_scenario(tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES",
                       "scripted-customer=0.2,0.02,0.9;scripted-judge=0.2,0.02,1.2")
    out = desk.runs_of(tmp_path) / "briefed"
    reaching = {FIRST[1]: "reached", FIRST[2]: "not_reached", FIRST[3]: "can't tell"}
    desk.run(tmp_path, out, the_judge=_Reaching(reaching),
             extra=("--judge-model", "scripted-judge", "--judge-reasoning-effort", "none",
                    "--brief-check-model", "scripted-judge", "--brief-check-reasoning-effort",
                    "none"))
    markdown = (out / "report.md").read_text(encoding="utf-8")
    table = markdown[markdown.index("### Every conversation\n"):markdown.index(
        "### Every conversation's")]
    assert "Simulated user's brief" in table
    for word in ("Kept to it", "Left it, still tested", "Left it, not tested",
                 "Left it, unclear if tested"):
        assert word in table
    section = markdown[markdown.index("## 2. Not tested"):markdown.index("## 3. How far")]
    assert "the simulated user left its scenario" in section
    assert FIRST[2] in section
    assert "**Simulated users off brief.**" in markdown


def test_a_call_kept_only_in_the_record_is_fetched_for_the_page_and_not_linked_from_the_run(
        spoken, tmp_path, monkeypatch):
    """The run's folder holds no recording and its lineage records none: the page plays the
    call fetched through the record of calls, and neither ``report.md`` nor ``show`` points into
    the run's folder for it."""
    run, kept = tmp_path / "run", tmp_path / "kept"
    shutil.copytree(spoken, run)
    kept.mkdir()
    shutil.move(run / run_artifacts.RECORDINGS_DIR, kept / run_artifacts.RECORDINGS_DIR)
    held = json.loads((run / run_artifacts.LINEAGE).read_text(encoding="utf-8"))
    held["artifacts"] = {name: entry for name, entry in held["artifacts"].items()
                         if not str(entry["path"]).startswith(run_artifacts.RECORDINGS_DIR)}
    (run / run_artifacts.LINEAGE).write_text(json.dumps(held), encoding="utf-8")
    monkeypatch.setattr(in_process, "call_record",
                        lambda folder: InProcessCallRecord(SimpleNamespace(of=lambda run_id: kept)))
    out = tmp_path / "page"
    assert _report(run, "--out", out)["code"] == 0
    [heard] = list((out / "audio").iterdir())
    with wave.open(str(heard), "rb") as track:
        assert track.getnchannels() == 2 and track.getnframes() > 0
    assert "track](" not in results.rendered(run, _report_of(run))
    [row] = list(read_jsonl(run / run_artifacts.EPISODES))
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        assert lab_command.main(["show", str(run), "--conversation", row["episode"]]) in (0, None)
    assert "recording" not in printed.getvalue()
    assert "the agent's clock is" in printed.getvalue()


def test_show_and_the_report_name_the_models_the_run_ran_on(read_again):
    """Each stage's model, as the run's lineage and report record it."""
    run = read_again["out"]
    lineage = json.loads((run / "lineage.json").read_text())
    counterpart = lineage["config"]["counterpart"]
    effort = counterpart["provider"].get("reasoning_effort") or "none"
    simulated = counterpart["model"] + ("" if effort == "none" else f" at {effort}")
    judge = next(row for row in desk.report(run)["cost"]["models"] if row["stage"] == "judge")
    shown = json.loads(desk.printed(["show", str(run), "--json"]))["models"]
    assert [(one["stage"], one["model"]) for one in shown][:2] == [
        ("simulated user", simulated),
        ("judge", judge["model"] if judge.get("reasoning_effort", "none") == "none"
         else f"{judge['model']} at {judge['reasoning_effort']}")]
    assert shown[-1]["stage"] == "second pass"
    printed = desk.printed(["show", str(run)])
    assert "  models         simulated user " + simulated in printed
    assert f"| Simulated user | {simulated} |" in (run / "report.md").read_text(encoding="utf-8")
