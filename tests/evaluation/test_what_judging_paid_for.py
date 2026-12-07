"""What a judging pass paid for stays bought and stays counted: the answers
it was given are on disk as each is given, the run's first report counts
every judging pass the run billed, a run whose judging failed keeps the
settings it was played with and what it cost, and a pass over a run already
reported, whole or partial, keeps the run's whole cost beside its own
(``deadline_run.py``)."""
from __future__ import annotations

import dataclasses
import json
import shutil
from pathlib import Path

import pytest

import order_desk_run as desk
from deadline_run import command, lineage_of, package_of, play, price_and_shorten
from evenwhen.cli.printed import PRINTED
from evenwhen.core.contracts import JUDGE_STAGE
from evenwhen.core.data import read_jsonl
from evenwhen.core.provider_errors import ProviderStatusError
from evenwhen.evaluation.answered import kept_entries
from evenwhen.evaluation.judge_in_process import InProcessJudge
from evenwhen.evaluation.judging import JudgingSettings, judge_run
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.evaluation.page import is_asked_again
from evenwhen.evaluation.run_records import RunRecords
from evenwhen.package.loader import load
from evenwhen.runs import artifacts as run_artifacts
from order_desk import Judge

A = "cancels_only_an_order_still_processing"
B = "cancels_only_once_the_customer_confirms"
C = "tells_the_customer_whether_it_was_cancelled"
# The scripted judge, named as it names itself, so a pass knows the report it rewrites.
SCRIPTED = ("--judge-model", "scripted-judge", "--judge-reasoning-effort", "none")


@pytest.fixture(autouse=True)
def _priced(monkeypatch):
    price_and_shorten(monkeypatch)


class Charged(Judge):
    """The scripted judge, each call charged a tenth of a cent, and failing
    with a bad status from its ``fails_at``-th page on."""

    def __init__(self, *, fails_at: int | None = None, at_page=None) -> None:
        super().__init__(*desk.judge().script)
        self.fails_at, self.at_page = fails_at, at_page

    def complete_with_metadata(self, page, **kwargs):
        if self.at_page is not None:
            self.at_page(len(self.pages))
        if self.fails_at is not None and len(self.pages) >= self.fails_at:
            raise ProviderStatusError("LLM provider HTTP 500: the judge went away", 500)
        completion = super().complete_with_metadata(page, **kwargs)
        return dataclasses.replace(completion, input_tokens=100, output_tokens=10,
                                   charge_usd=0.001)


class Keyed(Charged):
    """The scripted judge, its key read from ``JUDGE_KEY``, as a model's
    provider reads its own."""

    api_key_env = "JUDGE_KEY"


def _played(tmp_path, name="r"):
    out = desk.runs_of(tmp_path) / name
    played = command(tmp_path, ["run", "--package", str(package_of(tmp_path)), "--out-dir",
                                str(out), "--agent-version", "desk-v1", "--per-scenario", "4",
                                "--max-parallelism", "1", "--otlp-port", "0",
                                "--spans-wait-seconds", "0", "--no-judge"])
    assert desk.concluded(played), played["stderr"]
    return out


def _judge(tmp_path, out, the_judge, *extra):
    return command(tmp_path, ["judge", "--package", str(package_of(tmp_path)), "--run",
                              str(out), "--brief-check-model", "none", "--second-pass-model", "none", "--max-parallelism", "1",
                              *extra], the_judge=the_judge)


def test_each_answer_is_on_disk_as_it_is_given_so_a_kill_loses_none(tmp_path):
    """The judging is killed at its sixth page: the run as the kill leaves it
    on disk holds the five answers given, and judging it asks only the pages
    no one has answered."""
    out = _played(tmp_path)
    killed = desk.runs_of(tmp_path) / "killed"

    def at_page(asked):
        if asked == 5:
            shutil.copytree(out, killed)

    judged = _judge(tmp_path, out, Charged(at_page=at_page))
    assert desk.concluded(judged), judged["stderr"]
    assert not (out / run_artifacts.ANSWERS_GIVEN).exists()
    assert len(list(read_jsonl(killed / run_artifacts.ANSWERS_GIVEN))) == 5

    again = Charged()
    judged = _judge(tmp_path, killed, again)
    assert desk.concluded(judged), judged["stderr"]
    # One reply of the script's quotes words the conversation does not hold,
    # so its page is asked once more.
    assert len(again.pages) == len(desk.judge().script) + 1 - 5
    assert not (killed / run_artifacts.ANSWERS_GIVEN).exists()


def test_the_runs_first_report_counts_a_failed_judging_pass(tmp_path):
    """The run's judge fails after five pages. Its lineage keeps the
    settings it was played with and what it cost so far; the `judge` that
    finishes it asks the rest, and its report counts every judging call the
    run billed."""
    out = desk.runs_of(tmp_path) / "r"
    played = play(tmp_path, out, "--judging-max-parallelism", "1", the_judge=Charged(fails_at=5))
    assert played["code"] == 1
    held = lineage_of(out)
    assert held["config"]["max_turns"] == 32
    assert held["config"]["judge_model"]
    # The trial's two calls, five answered pages and the call that failed,
    # which got no response and billed nothing.
    assert held["cost"]["models"][0]["calls"] == 8
    assert held["cost"]["models"][0]["usd"] == pytest.approx(0.007)

    finishing = Charged()
    judged = _judge(tmp_path, out, finishing)
    assert desk.concluded(judged), judged["stderr"]
    logged = list(read_jsonl(run_artifacts.call_log(out, "judge")))
    # The pass that finishes it asks the trial again, then the rest.
    assert len(finishing.tried) == 2
    assert len(logged) == 8 + len(finishing.tried) + len(finishing.pages)
    cost = desk.report(out)["cost"]
    assert cost["models"][0]["calls"] == len(logged)
    assert cost["models"][0]["usd"] == pytest.approx(0.001 * (len(logged) - 1))


def test_a_page_asked_again_is_a_call_of_its_own_and_the_cost_counts_it(tmp_path):
    """One reply of the script's quotes words the conversation does not
    hold, so its page is asked again: a call logged and billed as any other,
    its page kept beside the run, and the judge's line of the cost says how
    many of its calls asked a page again, in the report and its rendering."""
    out = _played(tmp_path)
    judged = _judge(tmp_path, out, Charged())
    assert desk.concluded(judged), judged["stderr"]
    logged = list(read_jsonl(run_artifacts.call_log(out, "judge")))
    again = [row for row in logged if is_asked_again(row["prompt"])]
    assert len(again) == 1 and again[0]["status"] == "accepted"
    assert again[0]["prompt_sha256"] in {one["page_sha256"] for one in kept_entries(out)}
    [judge] = desk.report(out)["cost"]["models"]
    assert (judge["calls"], judge["asked_again"]) == (len(logged), 1)
    assert judge["usd"] == pytest.approx(0.001 * len(logged))


def test_chained_partial_passes_keep_the_runs_whole_cost(tmp_path):
    out = _played(tmp_path)
    package = load(package_of(tmp_path))
    whole = judge_run(observer=PRINTED, package=package, run_dir=out, settings=JudgingSettings(InProcessJudge(Charged(), at_once=1, records=RunRecords.beside(Path(out))), records=PackageRecords.beside(package.path)))["cost"]
    assert whole["usd"] > 0
    first = judge_run(observer=PRINTED, package=package, run_dir=out, only=[B],
                      settings=JudgingSettings(InProcessJudge(Charged(), at_once=1, records=RunRecords.beside(Path(out))), records=PackageRecords.beside(package.path)))["cost"]
    second = judge_run(observer=PRINTED, package=package, run_dir=out, only=[C],
                       settings=JudgingSettings(InProcessJudge(Charged(), at_once=1, records=RunRecords.beside(Path(out))), records=PackageRecords.beside(package.path)))["cost"]
    assert (first["earlier_usd"], first["earlier_calls"]) == (whole["usd"], whole["calls"])
    assert second["earlier_usd"] == pytest.approx(whole["usd"] + first["usd"])
    assert second["earlier_calls"] == whole["calls"] + first["calls"]



def test_judging_a_run_again_states_its_own_cost_beside_the_runs(tmp_path):
    """A whole pass over a run already reported counts its own calls, beside
    the figures of the report it judged after, so its report never reads as
    though nothing ran."""
    out = _played(tmp_path)
    package = load(package_of(tmp_path))
    whole = judge_run(observer=PRINTED, package=package, run_dir=out, settings=JudgingSettings(InProcessJudge(Charged(), at_once=1, records=RunRecords.beside(Path(out))), records=PackageRecords.beside(package.path)))["cost"]
    again = judge_run(observer=PRINTED, package=package, run_dir=out, settings=JudgingSettings(InProcessJudge(Charged(), at_once=1, records=RunRecords.beside(Path(out))), records=PackageRecords.beside(package.path)))["cost"]
    assert (again["earlier_usd"], again["earlier_calls"]) == (whole["usd"], whole["calls"])


def test_judging_a_run_again_from_answers_kept_adds_nothing_to_its_price(tmp_path):
    """The judge pays for each prompt once. A second pass asks nothing new, so it charges nothing
    more, and the report still names the judge that gave its answers."""
    out = _played(tmp_path)
    assert desk.concluded(_judge(tmp_path, out, Charged()))
    price = desk.report(out)["charges"]["price_usd"]
    again = Charged(fails_at=0)
    judged = _judge(tmp_path, out, again)
    assert desk.concluded(judged), judged["stderr"]
    assert again.pages == [] and again.tried == []
    written = desk.report(out)
    assert written["charges"]["price_usd"] == price
    assert written["re_judged"]["price_usd"] == 0.0
    rendered = (out / "report.md").read_text()
    assert "again on this pass adds" not in rendered
    assert "| Judge | Code checks, then scripted-judge |" in rendered


class Reasoning(desk.Customer):
    """The scripted customer, its provider's run parameters naming the effort
    it reasons at."""

    def to_run_parameters(self) -> dict:
        return {**super().to_run_parameters(), "reasoning_effort": "low"}


@pytest.mark.parametrize("customer, effort, said", [
    (desk.Customer, "none", "without reasoning"), (Reasoning, "low", "reasoning at low")])
def test_the_cost_names_the_effort_the_counterparts_model_reasoned_at(tmp_path, customer,
                                                                      effort, said):
    """The counterpart's line of the cost names its model and the effort the
    run's lineage records its provider reasoning at; a run that records none
    played it without reasoning."""
    out = desk.runs_of(tmp_path) / "r"
    played = play(tmp_path, out, customer=customer())
    assert desk.concluded(played), played["stderr"]
    counterpart = desk.report(out)["cost"]["simulated_user"]
    assert counterpart["reasoning_effort"] == effort
    assert f"- the simulated user, played by the model scripted-customer, {said}: " in (
        out / run_artifacts.EPISODES_SUMMARY_RENDERED).read_text()


def test_judging_named_requirements_on_a_run_with_no_report_judges_those_alone(tmp_path):
    """A run played without a judge has no report: a pass naming one
    requirement reports it alone, and a pass naming another then adds it,
    in the package's order."""
    out = _played(tmp_path)
    package = load(package_of(tmp_path))
    first = judge_run(observer=PRINTED, package=package, run_dir=out, only=[C],
                      settings=JudgingSettings(InProcessJudge(Charged(), at_once=1, records=RunRecords.beside(Path(out))), records=PackageRecords.beside(package.path)))
    assert [one["requirement"] for one in first["requirements"]] == [C]
    assert first["run_summary"]["requirements_in_scope"] == [C]
    assert {row["requirement"] for episode in first["conversations"]
            for row in episode["requirements"]} == {C}
    assert first["cost"]["partial"] == [C] and "earlier_usd" not in first["cost"]
    second = judge_run(observer=PRINTED, package=package, run_dir=out, only=[B],
                       settings=JudgingSettings(InProcessJudge(Charged(), at_once=1, records=RunRecords.beside(Path(out))), records=PackageRecords.beside(package.path)))
    assert [one["requirement"] for one in second["requirements"]] == [B, C]
    assert second["run_summary"]["requirements_in_scope"] == [B, C]


def test_judging_part_of_a_run_under_a_changed_package_says_what_it_set_aside(tmp_path,
                                                                              monkeypatch):
    """A partial pass builds only on a report judged under the same version of
    Evenwhen, the package as it stands among it. The package changes after a
    partial pass: the next pass, naming one rule, judges every rule in full,
    and the command says which report it set aside, why, and where it is
    kept: under ``set_aside/`` in the run, with its rendering, as it was."""
    monkeypatch.setenv("EVENWHEN_MODEL_RATES",
                       "scripted-customer=0.2,0.02,0.9;scripted-judge=0.2,0.02,1.2")
    out = _played(tmp_path)
    package_dir = package_of(tmp_path)
    whole = _judge(tmp_path, out, Charged(), *SCRIPTED)
    assert desk.concluded(whole), whole["stderr"]
    with (package_dir / "agent.py").open("a") as agent:
        agent.write("\n# The first change.\n")
    first = _judge(tmp_path, out, Charged(), *SCRIPTED, "--requirements", B)
    assert desk.concluded(first), first["stderr"]
    assert "its rows are not kept" not in first["stderr"]
    [beside] = out.glob("report.*.json")
    was = beside.read_bytes(), beside.with_suffix(".md").read_bytes()
    began = json.loads(was[0])["judgings"][-1]["judged_at"]
    with (package_dir / "agent.py").open("a") as agent:
        agent.write("\n# The second change.\n")
    judged = _judge(tmp_path, out, Charged(), *SCRIPTED, "--requirements", C)
    assert desk.concluded(judged), judged["stderr"]
    kept = out / run_artifacts.set_aside_name(beside.name, began)
    assert (f"note: --requirements replaces rows only in a report judged under this version of "
            f"Evenwhen, and {beside} wasn't, because it was judged under another version of "
            "Evenwhen: the package version it was judged under, ") in judged["stderr"]
    assert "Every rule is judged in full, and the earlier report is kept" in judged["stderr"]
    assert f"note: the earlier report, {beside}, is kept as {kept}" in judged["stderr"]
    assert (kept.read_bytes(), kept.with_suffix(".md").read_bytes()) == was
    assert [path.name for path in run_artifacts.set_aside_files(out)] == [
        kept.with_suffix(".json").name, kept.with_suffix(".md").name]
    held = json.loads(beside.read_text(encoding="utf-8"))
    assert sorted(held["run_summary"]["requirements_in_scope"]) == [A, B, C]
    assert {row["requirement"] for episode in held["conversations"]
            for row in episode["requirements"]} == {A, B, C}
    again = _judge(tmp_path, out, Charged(), *SCRIPTED, "--requirements", B)
    assert desk.concluded(again), again["stderr"]
    assert "its rows are not kept" not in again["stderr"]
    assert sorted(json.loads(beside.read_text(encoding="utf-8"))["run_summary"][
        "requirements_in_scope"]) == [A, B, C]


def test_a_judging_lists_what_changed_from_the_report_it_writes_beside(tmp_path, monkeypatch):
    """A changed package that flips what a check computes: the report the
    next pass writes beside the run's own lists each outcome that moved, with
    both sides, and a pass that moves nothing lists none."""
    monkeypatch.setenv("EVENWHEN_MODEL_RATES",
                       "scripted-customer=0.2,0.02,0.9;scripted-judge=0.2,0.02,1.2")
    out = _played(tmp_path)
    package_dir = package_of(tmp_path)
    assert desk.concluded(_judge(tmp_path, out, Charged(), *SCRIPTED))
    whole = json.loads((out / run_artifacts.REPORT).read_text(encoding="utf-8"))
    assert "changed" not in whole
    again = _judge(tmp_path, out, Charged(), *SCRIPTED)
    assert desk.concluded(again), again["stderr"]
    assert json.loads((out / run_artifacts.REPORT).read_text(encoding="utf-8"))["changed"] == {
        "from": run_artifacts.REPORT, "outcomes": []}
    requirements = package_dir / "requirements.py"
    requirements.write_text(requirements.read_text(encoding="utf-8").replace(
        'order["status"] == "processing"', 'order["status"] != "processing"'), encoding="utf-8")
    flipped = _judge(tmp_path, out, Charged(), *SCRIPTED, "--requirements", A)
    assert desk.concluded(flipped), flipped["stderr"]
    [beside] = out.glob("report.*.json")
    changed = json.loads(beside.read_text(encoding="utf-8"))["changed"]
    decided = [one["conversation_id"] for one in whole["conversations"] for row in one["requirements"]
               if row["requirement"] == A and row["outcome"] in ("breach", "no breach")]
    assert changed["from"] == run_artifacts.REPORT and decided
    assert sorted(one["conversation_id"] for one in changed["outcomes"]) == sorted(decided)
    assert {(one["before"]["outcome"], one["after"]["outcome"])
            for one in changed["outcomes"]} <= {("no breach", "breach"), ("breach", "no breach")}
    assert all((one["before"] if one["before"]["outcome"] == "breach" else one["after"])
               ["flags"][0]["decided_by"] == "code" for one in changed["outcomes"])
    written = beside.with_suffix(".md").read_text(encoding="utf-8")
    assert f"{len(decided)} answers differ from {run_artifacts.REPORT}" in written
    assert "Changes since this run was last judged" in written


def test_a_judging_its_kept_answers_answer_whole_needs_no_key(tmp_path, monkeypatch):
    """The judge's key is needed only once a call is sent: a pass the
    answers kept beside the run answer whole judges without it, and a pass
    that must ask a page fails as it would send the call, naming the key,
    with no call logged."""
    out = _played(tmp_path)
    monkeypatch.setenv("JUDGE_KEY", "never sent")
    assert desk.concluded(_judge(tmp_path, out, Keyed(), *SCRIPTED))
    monkeypatch.delenv("JUDGE_KEY")
    asked = Keyed()
    again = _judge(tmp_path, out, asked, *SCRIPTED)
    assert desk.concluded(again), again["stderr"]
    assert asked.pages == [] and asked.tried == []
    fresh = _played(tmp_path, "fresh")
    refused = _judge(tmp_path, fresh, Keyed(), *SCRIPTED)
    assert refused["code"] == 1
    assert ("--judge-api-key-env names JUDGE_KEY, but JUDGE_KEY isn't set in the environment: "
            "set it, or load it with --env-file") in refused["stderr"]
    log = run_artifacts.call_log(fresh, JUDGE_STAGE)
    assert not log.is_file() or not log.read_text(encoding="utf-8").strip()


def test_an_answer_whose_page_holds_a_line_separator_is_kept_whole(tmp_path):
    """A page holding a line or paragraph separator is written down as one
    line and read back as one answer."""
    from evenwhen.evaluation.kept_replies import Kept
    from evenwhen.evaluation.page import whole_of
    from evenwhen.runs.artifacts import ANSWERS as ANSWERS_FILE

    kept = Kept(tmp_path / ANSWERS_FILE, {"judge": "acme/judge"},
                 asked_in="2026-10-31T09:00:00.000+00:00")
    pages = [whole_of({"system": "s", "user": user, "schema": {}})
             for user in ("the customer wrote: one two three\u0085four", "a plain prompt")]
    for page in pages:
        kept.answers["judge"][page] = {"model": "acme/judge", "reply": "{}"}
    assert sorted(whole_of(one["page"]) for one in kept_entries(tmp_path)) == sorted(pages)


def test_a_page_whose_text_holds_a_lone_surrogate_is_asked_fingerprinted_and_kept(tmp_path):
    """A lone surrogate in the package's text or values is written on the
    page as its escape, so the page is fingerprinted and kept beside the run
    whole, and what may be quoted from it is written alike."""
    from evenwhen.authoring.reply import COUNTERPART_SENDER
    from evenwhen.core.json_contracts import sha256_text
    from evenwhen.evaluation.kept_replies import Kept
    from evenwhen.evaluation.page import whole_of
    from evenwhen.evaluation.page_conversation import PlayedConversation
    from evenwhen.evaluation.page_requirement import requirement_page
    from evenwhen.package.recorded import Recorded
    from evenwhen.runs.artifacts import ANSWERS as ANSWERS_FILE

    conversation = Recorded([{"sender": COUNTERPART_SENDER, "text": "ends \udc80", "calls": []}],
                            [{}] * 2, {}, {}).conversation()
    page = requirement_page("The note says \udc80 at the end.", PlayedConversation(conversation),
                            {}, {}, {}, ("the desk", "the customer"))
    assert "\\udc80" in page.user and page.whole.encode("utf-8")
    assert page.quotable["the conversation"] == ("ends \\udc80", "The conversation ended here.")
    sha256_text(page.whole)
    kept = Kept(tmp_path / ANSWERS_FILE, {"judge": "acme/judge"},
                 asked_in="2026-10-31T09:00:00.000+00:00")
    kept.answers["judge"][page.whole] = {"model": "acme/judge", "reply": "{}"}
    assert [whole_of(one["page"]) for one in kept_entries(tmp_path)] == [page.whole]
    kept.write()
    assert [whole_of(one["page"]) for one in kept_entries(tmp_path)] == [page.whole]


def test_the_answers_file_is_written_in_one_order_whatever_order_the_replies_came_in(tmp_path):
    """Replies come back in whatever order their calls finish; the file
    they are written into is the same bytes either way."""
    from evenwhen.evaluation.kept_replies import Kept
    from evenwhen.evaluation.page import whole_of
    from evenwhen.runs.artifacts import ANSWERS as ANSWERS_FILE

    pages = [whole_of({"system": "s", "user": f"prompt {n}", "schema": {}}) for n in range(6)]
    written = []
    for order in (pages, pages[::-1]):
        run = tmp_path / str(len(written))
        run.mkdir()
        kept = Kept(run / ANSWERS_FILE, {"judge": "acme/judge"},
                     asked_in="2026-10-31T09:00:00.000+00:00")
        for page in order:
            kept.answers["judge"][page] = {"model": "acme/judge", "reply": "{}"}
        kept.write()
        written.append((run / ANSWERS_FILE).read_bytes())
    assert written[0] == written[1]
