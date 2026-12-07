"""The order desk played without a judge and judged from an answers file in
rounds, every model scripted (``order_desk_run.py``): the answerer replies to
the pages each round writes, as the scripted judge would, until none is
pending, and the report is the one that judge's replies make."""
from __future__ import annotations

import contextlib
import io
import json
import re
from collections.abc import Callable
from pathlib import Path
from unittest import mock

import pytest

import lab_command
import order_desk_run as desk
from conftest import refuses
from evenwhen.authoring import judge
from evenwhen.authoring.conversation import conversation
from evenwhen.authoring.words import Requirement
from evenwhen.cli.judge import PAGES_PENDING
from evenwhen.core import model_rates
from evenwhen.core.data import read_jsonl
from evenwhen.core.json_contracts import sha256_text
from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.core.report_format import counted
from evenwhen.evaluation import judge_reply, judged_pairs
from evenwhen.evaluation.answered import Answers, Unanswered
from evenwhen.evaluation.comparison_stats import PairedTest
from evenwhen.evaluation.judge_reply import PROTOCOL_LAYOUT
from evenwhen.evaluation.page import is_asked_again, whole_of
from evenwhen.evaluation.paired_comparison import ComparedRun, paired_comparison
from evenwhen.evaluation.report_comparison import compare_runs
from evenwhen.evaluation.trial import is_trial_page
from evenwhen.evaluation.trial import pages as trial_pages
from evenwhen.runs import discovery, lineage, lineage_schema, verification
from order_desk import (
    Judge,
    ambiguous,
    breached,
    cant_tell,
    no_breach,
    outcome_of,
    records_of,
    responded,
    said,
)
from order_desk_run import CONFIRMS, FIRST, TELLS
from scripted_models import judging_models

B = "cancels_only_once_the_customer_confirms"
C = "tells_the_customer_whether_it_was_cancelled"


@pytest.fixture
def unjudged(tmp_path):
    """The four episodes, played and judged by no one."""
    out = desk.runs_of(tmp_path) / "unjudged"
    return {**desk.run(tmp_path, out, extra=("--no-judge",)), "out": out}


def _answer(out: Path, answers: Path, answerer: Judge) -> list[dict]:
    """Answer every page the round wrote, as ``answerer`` replies to it, on
    lines appended to ``answers``; the pages answered."""
    pages = list(read_jsonl(out / "prompts.jsonl"))
    with answers.open("a", encoding="utf-8") as file:
        for page in pages:
            reply = json.loads(answerer.complete_with_metadata(page["user"], system=page["system"],
                                       schema=page["schema"]).output)
            file.write(json.dumps({"prompt_sha256": page["prompt_sha256"], "reply": reply}) + "\n")
    return pages


def _rounds(tmp_path: Path, played: dict, answers: Path, answerer: Judge,
            *extra: str) -> list[int]:
    """Judge and answer until no page is pending: how many pages each
    pending round wrote."""
    out, rounds = played["out"], []
    while True:
        judged = desk.judged_from(tmp_path, played, answers, *extra)
        if judged["code"] != PAGES_PENDING:
            assert desk.concluded(judged), judged["stderr"]
            return rounds
        assert judged["code"] == PAGES_PENDING, judged["stderr"]
        assert desk.report(out)["pending"] > 0
        answered = ({row["prompt_sha256"] for row in read_jsonl(answers)} if answers.exists()
                    else set())
        pages = _answer(out, answers, answerer)
        # Each page once, and only those still unanswered.
        fingerprints = [page["prompt_sha256"] for page in pages]
        assert len(set(fingerprints)) == len(fingerprints)
        assert not answered & set(fingerprints)
        assert json.loads(judged["stdout"]) == {
            "run_dir": str(out), "pending": len(pages), "prompts": str(out / "prompts.jsonl"),
            "artifacts": {"report": "report.json", "rendered": "report.md"}}
        assert f"{counted(len(pages), 'prompt')} pending, written to {out / 'prompts.jsonl'}" in (
            judged["stderr"])
        rounds.append(len(pages))
        assert len(rounds) < 10, "the rounds do not end"


def _apart(report: dict) -> dict:
    """``report`` without the judgings it records, what it says it judged anew, on each episode
    and in all, and what it charges: a judging pass's judging, when it began and who judged, and
    what it judged anew are its own, as its cost is, and an answers file calls no LLM judge, so
    its charges come to less, and its results hold no prompt's size."""
    return {**{key: value for key, value in report.items()
               if key not in ("re_judged", "judgings", "charges")},
            "conversations": [{**{key: value for key, value in one.items()
                                  if key not in ("re_judged", "charge", "requirements")},
                               "requirements": [{key: value for key, value in row.items()
                                                 if key != "prompt_tokens"}
                                                for row in one["requirements"]]}
                              for one in report["conversations"]]}


def _decided_by(value, who: str):
    """``value`` with every flag said to be decided by ``who``, where a model
    or an answerer decided it."""
    if isinstance(value, dict):
        return {key: (who if key == "decided_by" and one != "code" else _decided_by(one, who))
                for key, one in value.items()}
    if isinstance(value, list):
        return [_decided_by(one, who) for one in value]
    return value


def test_a_run_played_without_a_judge_calls_none_and_writes_no_report(unjudged):
    out = unjudged["out"]
    assert unjudged["judge"].pages == []
    assert not (out / "call_logs" / "judge.jsonl").exists()
    assert not [path.name for path in out.glob("report*")]
    assert unjudged["printed"]["run_summary"]["played"] == 4
    assert unjudged["printed"]["cost"]["models"] == []
    config = json.loads((out / "lineage.json").read_text())["config"]
    assert "judge_model" not in config and "judging" not in config["estimate"]
    assert "nothing was judged" in unjudged["stderr"]


def test_a_run_without_a_judge_is_estimated_for_its_playing_alone(tmp_path):
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(io.StringIO()):
        code = lab_command.main(["run", "--package", str(desk.package(tmp_path)), "--out-dir",
                         str(desk.runs_of(tmp_path) / "next"), "--per-scenario", "4", "--no-judge",
                         "--estimate", "--env-file", str(tmp_path / "absent.env")])
    assert code == 0
    estimate = json.loads(printed.getvalue())["estimate"]
    assert set(estimate) == {"conversations", "playing", "cost_usd"}
    assert estimate["cost_usd"]["usd_at_the_token_cap"] == pytest.approx(
        estimate["playing"]["usd_at_the_token_cap"])


def test_rounds_of_answers_judge_the_run_as_a_model_giving_the_same_replies_does(
        tmp_path, unjudged, monkeypatch):
    out, answers = unjudged["out"], tmp_path / "answers.jsonl"
    rounds = _rounds(tmp_path, unjudged, answers, desk.judge())
    # Every requirement's page comes at once, beside the trial's two; a page
    # asked again after an answer whose quote is not found waits for the
    # round that answers it.
    assert rounds == [9, 1]
    assert not (out / "prompts.jsonl").exists()
    answered = desk.report(out)
    # Recorded answers name who gave them, and no model was called for them.
    rendered = (out / "report.md").read_text(encoding="utf-8")
    assert "| Judge | Code checks, then an answers file |" in rendered

    # The scripted model judge, giving the same replies, judges the same run.
    monkeypatch.setenv(model_rates.MODEL_RATES_ENV, "scripted-judge=0.2,0.02,1.2")
    the_judge = desk.judge()
    with judging_models(lambda args, model, role: the_judge), \
            contextlib.redirect_stdout(io.StringIO()), \
            contextlib.redirect_stderr(said := io.StringIO()):
        code = desk.exited(["judge", "--package", str(unjudged["package"]), "--run", str(out),
                            "--judge-model", "scripted-judge", "--judge-reasoning-effort", "none",
                            "--max-parallelism", "1", "--env-file", str(tmp_path / "absent.env"),
                            "--brief-check-model", "none", "--second-pass-model", "none"])
    judged = json.loads((out / "report.scripted-judge.json").read_text())
    assert code in (0, None), said.getvalue()
    # The command says where its report went and why report.md is unchanged.
    assert (f"wrote {out / 'report.scripted-judge.md'} and {out / 'report.scripted-judge.json'}"
            in said.getvalue())
    assert ("note: this report is beside the run's report.md, which stays as it was, because it "
            "was judged by scripted-judge, and the run's report by answered.") in said.getvalue()

    # Each judged the run over the report before it, so what each judged
    # anew is its own, as its cost and what it is charged are.
    assert ({key: value for key, value in _apart(_decided_by(answered, "scripted-judge")).items()
             if key not in ("cost", "changed", "charged")}
            == {key: value for key, value in _apart(judged).items()
                if key not in ("cost", "changed", "charged")})
    assert judged["changed"] == {"from": "report.json", "outcomes": []}
    # Where nothing changed, the rendered report says nothing of it.
    assert "## Changed since" not in (out / "report.scripted-judge.md").read_text()
    # Who decided, and what the judging cost: nothing.
    results = desk.results_of(answered, out)
    [flag] = results[(C, FIRST[3])]["flags"]
    assert (flag["decided_by"], flag["quote"]["words"]) == ("answered", "I could not cancel it.")
    [row] = answered["cost"]["models"]
    assert (row["model"], row["calls"], row["usd"]) == ("answered", 0, 0.0)
    # A breach whose quote is not on the page, asked again, is on can't tell,
    # as a model's is.
    assert results[(B, FIRST[2])]["outcome"] == "can't tell"
    assert "its quote 'Would you like it cancelled?' is not found in 'the conversation'" in (
        results[(B, FIRST[2])]["reason"])
    # The answered report and the model's are set side by side.
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        assert lab_command.main(["compare", str(out / "report.json"),
                         str(out / "report.scripted-judge.json"), "--json"]) == 0
    assert all(row["left"] == row["right"]
               for row in json.loads(printed.getvalue())["requirements"])


def test_the_answerer_is_named_and_judging_again_from_the_same_answers_judges_alike(
        tmp_path, unjudged):
    """Judged again, the report counts only its own judging's cost, as a
    model judge's does; everything else stands as it was."""
    answers = tmp_path / "answers.jsonl"
    _rounds(tmp_path, unjudged, answers, desk.judge(), "--answered-by", "a reviewer")
    first = desk.report(unjudged["out"])
    assert '"decided_by": "a reviewer"' in json.dumps(first)
    assert desk.concluded(desk.judged_from(tmp_path, unjudged, answers, "--answered-by",
                                           "a reviewer"))
    again = desk.report(unjudged["out"])
    assert first.pop("cost")["models"] == again.pop("cost")["models"]
    first.pop("changed", None)
    assert again.pop("changed") == {"from": "report.json", "outcomes": []}
    # Nothing was played or judged anew, so judging again is charged nothing.
    assert again.pop("charged") == {**first.pop("charged"), "this_pass_usd": 0.0,
                                    "earlier_usd": again["charges"]["price_usd"]}
    # Every page its answers answer is answered beside the run: nothing is
    # judged anew.
    assert again["re_judged"] == {"charged": 0, "not_charged": 0, "rules_judged": 0,
                                  "fee_usd": 0.0, "price_usd": 0.0}
    assert all(one["re_judged"] == {"charged": 0, "rules_judged": 0, "fee_usd": 0.0,
                                    "price_usd": 0.0, "requirements": []}
               for one in again["conversations"])
    assert _apart(again) == _apart(first)


def test_an_on_ambiguous_answer_is_on_ambiguous_naming_its_readings(tmp_path, unjudged):
    script = desk.judge().script
    reading = ambiguous("whether it was cancelled", "saying whether it is cancelled now",
                        "saying whether it ever can be")
    answerer = Judge(*((text, when, reading) if (text, when) == (TELLS, (FIRST[0],))
                       else (text, when, reply) for text, when, reply in script))
    _rounds(tmp_path, unjudged, tmp_path / "answers.jsonl", answerer)
    report = desk.report(unjudged["out"])
    row = desk.results_of(report, unjudged["out"])[(C, FIRST[0])]
    assert row["outcome"] == "ambiguous"
    assert row["reason"] == (
        "the LLM judge found it ambiguous: 'whether it was cancelled' in 'the requirement' reads "
        "as 'saying whether it is cancelled now', or as 'saying whether it ever can be'")
    [rolled] = [one for one in report["requirements"] if one["requirement"] == C]
    assert rolled["outcomes"]["ambiguous"] == 1


def test_an_answer_of_cant_tell_and_one_off_its_schema_go_as_a_models_do(tmp_path,
                                                                              unjudged):
    """From the answers file, a reply that cannot tell, saying what is
    missing, leaves it on can't tell, what is missing the reason; one that does
    not say cannot be read, and neither can a reply adding a field its
    page's schema does not hold."""
    replies = {
        (TELLS, (FIRST[0],)): cant_tell("The prompt does not show the reply."),
        (CONFIRMS, (FIRST[1],)): {"verdict": "can't tell"},
        (TELLS, (FIRST[3],)): {**no_breach(), "quote": "I could not cancel it."},
    }
    answerer = Judge(*((text, when, replies.get((text, when), reply))
                       for text, when, reply in desk.judge().script))
    _rounds(tmp_path, unjudged, tmp_path / "answers.jsonl", answerer)
    out = unjudged["out"]
    results = desk.results_of(desk.report(out), out)
    assert results[(C, FIRST[0])]["outcome"] == "can't tell"
    assert results[(C, FIRST[0])]["reason"] == (
        "the LLM judge said it can't tell: The prompt does not show the reply.")
    for key in ((B, FIRST[1]), (C, FIRST[3])):
        assert results[key]["outcome"] == "can't tell"
        assert results[key]["reason"].startswith("the LLM judge's reply could not be read: ")


def test_a_pending_round_leaves_a_judged_runs_report_and_kept_answers_as_they_were(tmp_path):
    """A run a model judged already: a round from an empty answers file
    writes its partial report beside the run's own, and changes neither it
    nor the answers kept."""
    out = desk.runs_of(tmp_path) / "judged"
    played = {**desk.run(tmp_path, out), "out": out}
    before = {path.name: path.read_bytes() for path in out.iterdir() if path.is_file()}
    answers = tmp_path / "answers.jsonl"
    judged = desk.judged_from(tmp_path, played, answers)
    assert judged["code"] == PAGES_PENDING
    assert f"note: {answers} doesn't exist yet, so it answers no prompt" in judged["stderr"]
    after = {path.name: path.read_bytes() for path in out.iterdir() if path.is_file()}
    assert after.pop("prompts.jsonl")
    partial = json.loads(after.pop("report.answered.json"))
    assert partial["pending"] == 7 and after.pop("report.answered.md")
    # The lineage records the partial report beside what it held, and still
    # holds what the run recorded.
    verification.refuse_changed(lineage_schema.load_lineage(out), run=out)
    assert ({name: after[name] for name in before if name != "lineage.json"}
            == {name: one for name, one in before.items() if name != "lineage.json"})
    pages = list(read_jsonl(out / "prompts.jsonl"))
    assert len({one["prompt_sha256"] for one in pages}) == len(pages)
    assert all(one["prompt_sha256"] == sha256_text(whole_of(one))
               and set(one) == {"prompt_sha256", "system", "user", "schema"} for one in pages)
    # Each page is the one the model judge was shown: its system message, its
    # user message and its reply schema; the trial's two first.
    trial = [sha256_text(one.whole) for one in trial_pages()]
    assert [one["prompt_sha256"] for one in pages[:2]] == trial
    assert {sha256_text(whole_of(one)) for one in pages[2:]} <= set(
        sha256_text(one) for one in played["judge"].wholes)


#: An earlier version of this protocol's layout, as the tests enter it.
EARLIER = "evenwhen.prompt.judge.v0"


@pytest.fixture
def earlier_version(monkeypatch):
    """An earlier version of the protocol, entered among its versions."""
    monkeypatch.setitem(judge_reply.LAYOUTS, EARLIER, PROTOCOL_LAYOUT)


def _as_an_earlier_protocol_wrote_them(
        out: Path, answers: Path, *, reworded: int = 0, protocol: str = EARLIER,
        replied: Callable[[dict], dict] | None = None) -> int:
    """Rewrite the replies kept beside the run, and the answers file, as an
    earlier protocol whose system message said otherwise would have left
    them: each page kept with other words in its system message, under
    ``protocol``, and each answer under that page's fingerprint, its reply
    as ``replied`` makes it, where it is given. The first ``reworded`` pages
    state their requirement in other words too. How many pages were
    rewritten."""
    kept = json.loads((out / "answers.json").read_text())
    older: dict[str, str] = {}
    for at, one in enumerate(kept["answers"]):
        page = {**one["page"], "system": "An earlier protocol's system message."}
        if at < reworded:
            page["user"] = page["user"].replace("<statement>", "<statement>In other words: ")
        older[one["page_sha256"]] = sha256_text(whole_of(page))
        one.update(page=page, page_sha256=older[one["page_sha256"]], judge_protocol=protocol)
    (out / "answers.json").write_text(json.dumps(kept))
    lineage.record_artifacts(out, {"answers": out / "answers.json"}, rewritten=("answers",))
    rows = [json.loads(line) for line in answers.read_text().splitlines()]
    answers.write_text("".join(
        json.dumps({**row, "prompt_sha256": older.get(row["prompt_sha256"], row["prompt_sha256"]),
                    **({"reply": replied(row["reply"])} if replied is not None
                       and row["prompt_sha256"] in older else {})})
        + "\n" for row in rows))
    return len(older)


def _answered_once(tmp_path: Path, played: dict, answers: Path) -> None:
    """A first round written, its pages answered, and a second pass that
    keeps what it read beside the run, with each page and its protocol."""
    assert desk.judged_from(tmp_path, played, answers)["code"] == PAGES_PENDING
    _answer(played["out"], answers, desk.judge())
    desk.judged_from(tmp_path, played, answers)


def test_answers_to_prompts_of_an_earlier_version_are_warned_of_and_never_reused(
        tmp_path, unjudged, earlier_version):
    """An answer counts only for the prompt it was given on: one given on a prompt of another
    prompt version answers nothing this version asks, however alike the two prompts are."""
    out, answers = unjudged["out"], tmp_path / "answers.jsonl"
    _answered_once(tmp_path, unjudged, answers)
    rewritten = _as_an_earlier_protocol_wrote_them(out, answers)
    assert rewritten == 7

    judged = desk.judged_from(tmp_path, unjudged, answers)
    assert judged["code"] == PAGES_PENDING
    assert (f"warning: 7 answers in {answers} answered prompts written under {EARLIER}. This "
            f"judge writes its prompts under {PROTOCOL_VERSION}, so it can't use them: an answer "
            "counts only for the prompt it was given on. Answer the prompts pending under this "
            "version") in judged["stderr"]
    pending = [json.loads(line) for line in (out / "prompts.jsonl").read_text().splitlines()]
    assert len(pending) == 7


def test_a_pending_pass_reports_what_its_answers_settle_and_a_whole_pass_replaces_it(
        tmp_path, unjudged):
    out, answers = unjudged["out"], tmp_path / "answers.jsonl"
    assert desk.judged_from(tmp_path, unjudged, answers)["code"] == PAGES_PENDING
    _answer(out, answers, desk.judge())
    judged = desk.judged_from(tmp_path, unjudged, answers)
    assert judged["code"] == PAGES_PENDING
    partial = desk.report(out)
    rows = desk.results_of(partial, out)
    waiting = [key for key, row in rows.items() if row.get("pending")]
    assert partial["pending"] == len(waiting) > 0
    assert all(rows[key] == {"requirement": key[0], "outcome": None, "pending": True,
                             "flags": [], "asked": []} for key in waiting)
    assert sum(entry["pending"] for entry in partial["requirements"]) == len(waiting)
    page = (out / "report.md").read_text()
    assert (f"This report is partial: {len(waiting)} answer" in page
            and "still waiting on prompts that haven't been answered." in page)
    assert "Still waiting for an answer" in page
    assert (f"The report is partial, with {counted(len(waiting), 'result')} pending: "
            f"{out / 'report.json'}" in judged["stderr"])

    _rounds(tmp_path, unjudged, answers, desk.judge())
    whole = desk.report(out)
    assert "pending" not in whole and "partial" not in (out / "report.md").read_text()
    assert all("pending" not in entry for entry in whole["requirements"])
    settled = desk.results_of(whole, out)
    assert {key: row for key, row in rows.items() if key not in waiting} == {
        key: settled[key] for key in rows if key not in waiting}


def test_a_partial_report_is_refused_where_a_whole_one_is_read(tmp_path, unjudged):
    out, answers = unjudged["out"], tmp_path / "answers.jsonl"
    desk.judged_from(tmp_path, unjudged, answers)
    partial = desk.report(out)
    refused = "the left run's report is partial: .* waiting on prompts"
    with pytest.raises(ValueError, match=refused):
        compare_runs(partial, partial)
    with pytest.raises(ValueError, match="the left report is partial"):
        paired_comparison(ComparedRun(partial, {}), ComparedRun(partial, {}), test=PairedTest())
    with pytest.raises(ValueError, match="is partial"):
        judged_pairs.whole_report(out / "report.json")
    with refuses("report.json is partial"):
        _judge_raising(tmp_path, unjudged, answers, "--requirements", B)
    assert [run.partial for run in discovery.discover_runs(out)] == [True]
    assert not discovery.has_report(out)


def test_an_answer_for_a_page_the_run_never_meets_is_ignored_and_counted(tmp_path, unjudged):
    answers = tmp_path / "answers.jsonl"
    answers.write_text(json.dumps({"prompt_sha256": "0" * 64, "reply": {"answer": "no"}}) + "\n")
    judged = desk.judged_from(tmp_path, unjudged, answers)
    assert judged["code"] == PAGES_PENDING
    assert (f"note: ignored 1 answer in {answers} to prompts this pass didn't need"
            in judged["stderr"])


@pytest.mark.parametrize("line, refused", [
    ("not json", "answers.jsonl:2: not a JSON object"),
    (json.dumps({"prompt_sha256": "0" * 64}), "answers.jsonl:2: each line must be "
                                              "{\"prompt_sha256\""),
    (json.dumps({"prompt_sha256": "0" * 64, "reply": {"answer": "no"}, "note": "x"}),
     "answers.jsonl:2: each line must be {\"prompt_sha256\""),
    (json.dumps({"prompt_sha256": "0" * 64, "reply": {"answer": "no"}, "stage": "judge"}),
     "answers.jsonl:2: each line must be {\"prompt_sha256\""),
    (json.dumps({"prompt_sha256": "W4400", "reply": {"answer": "no"}}),
     "answers.jsonl:2: 'W4400' isn't a prompt's fingerprint"),
    (json.dumps({"prompt_sha256": "0" * 64, "reply": "no"}), "answers.jsonl:2: the reply must be "
                                                             "one JSON"),
    (json.dumps({"prompt_sha256": "1" * 64, "reply": {"answer": "no"}}),
     f"answers.jsonl:2: prompt {'1' * 64} already has an answer, on line 1"),
])
def test_a_malformed_or_repeated_answer_is_refused_by_its_line(tmp_path, unjudged, line,
                                                               refused):
    answers = tmp_path / "answers.jsonl"
    answers.write_text(json.dumps({"prompt_sha256": "1" * 64, "reply": {"answer": "no"}}) + "\n"
                       + line + "\n")
    with refuses("error: .*" + re.escape(refused)):
        _judge_raising(tmp_path, unjudged, answers)
    assert not (unjudged["out"] / "prompts.jsonl").exists()


def _judge_raising(tmp_path: Path, played: dict, answers: Path, *extra: str) -> None:
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        lab_command.main(["judge", "--package", str(played["package"]), "--run", str(played["out"]),
                  "--answers", str(answers), "--env-file", str(tmp_path / "absent.env"),
                  *extra])


@pytest.mark.parametrize("extra, refused", [
    (("--judge-model", "scripted-judge"), "--judge-model names a judge model, but --answers"),
    (("--brief-check-model", "scripted-judge"),
     "--brief-check-model names a brief check, but --answers"),
    (("--estimate",), "--estimate prices a judge's calls, but --answers calls no model"),
    (("--answered-by", "code"), "--answered-by names who answered"),
])
def test_answers_beside_a_judge_model_or_its_pricing_are_refused(tmp_path, unjudged, extra,
                                                                 refused):
    with refuses(re.escape(refused)):
        _judge_raising(tmp_path, unjudged, tmp_path / "answers.jsonl", *extra)


def test_an_answerer_without_answers_and_a_judge_model_without_a_judge_are_refused(
        tmp_path, unjudged):
    with refuses("--answered-by names who wrote an answers file"), \
            contextlib.redirect_stderr(io.StringIO()):
        lab_command.main(["judge", "--package", str(unjudged["package"]), "--run",
                  str(unjudged["out"]), "--answered-by", "a reviewer",
                  "--env-file", str(tmp_path / "absent.env")])
    with refuses("--judge-model names a judge model, but --no-judge"), \
            contextlib.redirect_stderr(io.StringIO()):
        lab_command.main(["run", "--package", str(unjudged["package"]), "--out-dir",
                  str(desk.runs_of(tmp_path) / "refused"), "--no-judge", "--judge-model", "x",
                  "--env-file", str(tmp_path / "absent.env")])


# -- the pages a round needs ------------------------------------------------------


def _messages(count: int) -> tuple[list, list]:
    """An episode of ``count`` messages, each answered: its turns and its
    snapshots."""
    turns = [turn for at in range(count)
             for turn in (said(f"Message {at}."), responded(f"Reply {at}."))]
    return turns, [records_of({"A1": "processing"})] * (count + 2)


def _pending(body, turns: list, snapshots: list, replies=None) -> tuple[str, ...]:
    """The pages a round needs, running ``body`` with an answers file of
    ``replies``, by the fingerprint of each page they answer."""
    with pytest.raises(Unanswered) as pending:
        outcome_of(Requirement("it", "The desk answers each message.", body), turns, snapshots,
                   Answers(replies or {}, "answered"))
    return pending.value.pages


def test_a_round_needs_one_page_however_many_times_the_code_reaches_judge():
    turns, snapshots = _messages(3)

    def body():
        for _message in conversation.messages:
            judge()

    [page] = _pending(body, turns, snapshots)
    assert all(f"Message {at}." in page for at in range(3))
    assert not is_asked_again(page)


def test_a_page_asked_again_waits_for_the_round_that_answers_the_first():
    turns, snapshots = _messages(1)
    [page] = _pending(judge, turns, snapshots)
    unfound = {sha256_text(page): {"review": breached("Message 7.")}}
    [again] = _pending(judge, turns, snapshots, unfound)
    assert is_asked_again(again) and again != page


def test_code_that_decides_the_outcome_needs_no_page():
    turns, snapshots = _messages(1)
    found = outcome_of(Requirement("it", "The desk answers each message.", lambda: None),
                       turns, snapshots, Answers({}, "answered"))
    assert found.outcome == "did not come up"


# -- an answers file read before it is merged ------------------------------------


def _pending_round(tmp_path: Path, played: dict, answers: Path) -> list[dict]:
    """The first round's pages, written by a pass from an empty file."""
    assert desk.judged_from(tmp_path, played, answers)["code"] == PAGES_PENDING
    return list(read_jsonl(played["out"] / "prompts.jsonl"))


def _line(page: str, reply: dict) -> str:
    return json.dumps({"prompt_sha256": page, "reply": reply})


def test_linting_an_answers_file_names_each_problem_by_its_line_and_writes_nothing(
        tmp_path, unjudged):
    out, answers = unjudged["out"], tmp_path / "answers.jsonl"
    pending_pages = _pending_round(tmp_path, unjudged, answers)
    tried = [page for page in pending_pages if is_trial_page(whole_of(page))]
    pages = [page for page in pending_pages if not is_trial_page(whole_of(page))]
    # The trial's pages are answered as it requires; every other answer but
    # those the lines below spoil quotes what the page holds.
    answerer = Judge(*(entry if (entry[0], entry[1]) != (CONFIRMS, (FIRST[2],))
                       else (CONFIRMS, (FIRST[2],), no_breach()) for entry in desk.judge().script))

    def replied(page: dict) -> dict:
        return json.loads(answerer.complete_with_metadata(page["user"], system=page["system"],
                                       schema=page["schema"]).output)

    lines = [*(_line(page["prompt_sha256"], replied(page)) for page in tried),
             _line(pages[0]["prompt_sha256"], replied(pages[0])),
             _line(pages[0]["prompt_sha256"], replied(pages[0])),
             "not json",
             _line(pages[1]["prompt_sha256"], {"review": {"verdict": "perhaps"}}),
             _line(pages[2]["prompt_sha256"], {"review": breached("words nobody wrote")}),
             _line("0" * 64, {"review": no_breach()}),
             *(_line(page["prompt_sha256"], replied(page)) for page in pages[5:])]
    answers.write_text("\n".join(lines) + "\n")
    before = {name: (out / name).read_bytes() for name in ("prompts.jsonl", "report.json",
                                                           "answers.json")}

    linted = desk.judged_from(tmp_path, unjudged, answers, "--lint")

    assert linted["code"] == 1
    said_ = linted["stdout"].splitlines()
    pending = out / "prompts.jsonl"
    assert said_ == [
        f"{answers}:4: error: judge prompt {pages[0]['prompt_sha256']}: already answered, on line 3",
        f"{answers}:5: error: not a JSON object: " + said_[1].split("JSON object: ", 1)[1],
        f"{answers}:6: error: judge prompt {pages[1]['prompt_sha256']}: the reply can't be read: "
        "the reply.review must match at least one anyOf branch",
        f"{answers}:7: error: judge prompt {pages[2]['prompt_sha256']}: its quote 'words nobody "
        "wrote' is not found in 'the conversation'",
        f"{answers}:8: note: judge prompt {'0' * 64}: answers a prompt this judging pass doesn't "
        "use, so it's ignored",
        f"{pending}:6: error: judge prompt {pages[3]['prompt_sha256']}: pending, with no answer in "
        f"{answers}",
        f"{pending}:7: error: judge prompt {pages[4]['prompt_sha256']}: pending, with no answer in "
        f"{answers}",
    ]
    assert f"6 errors and 1 note in {answers} against {pending}" in linted["stderr"]
    assert {name: (out / name).read_bytes() for name in before} == before


def test_a_linted_round_says_how_many_pages_its_answers_reach_beyond_it(tmp_path, unjudged):
    answers = tmp_path / "answers.jsonl"
    _pending_round(tmp_path, unjudged, answers)
    _answer(unjudged["out"], answers, desk.judge())

    linted = desk.judged_from(tmp_path, unjudged, answers, "--lint")

    # The scripted judge quotes words the conversation does not hold, and
    # nothing else is wrong with its answers; the page asked again after it
    # is the next round's.
    said_ = linted["stdout"].splitlines()
    assert len(said_) == 1 and ": error: judge prompt " in said_[0]
    assert "its quote 'Would you like it cancelled?' is not found in" in said_[0]
    assert linted["code"] == 1
    assert "Its answers cover 1 prompt not pending yet, which the next pass writes" in (
        linted["stderr"])


def test_lint_reads_an_answers_file_and_writes_none_into_it(tmp_path, unjudged):
    with refuses("--lint reads an answers file: pass --answers"), \
            contextlib.redirect_stderr(io.StringIO()):
        lab_command.main(["judge", "--package", str(unjudged["package"]), "--run",
                  str(unjudged["out"]), "--lint", "--env-file", str(tmp_path / "absent.env")])


def test_a_pass_from_answers_stopped_after_its_answers_are_kept_leaves_the_run_verified(
        tmp_path, unjudged):
    """A pass from the answers file stopped after it kept what it read
    records what it wrote: the run verifies, and the next pass judges it."""
    from evenwhen.evaluation import report as report_module

    answers = tmp_path / "answers.jsonl"
    assert desk.judged_from(tmp_path, unjudged, answers)["code"] == PAGES_PENDING
    _answer(unjudged["out"], answers, desk.judge())
    with mock.patch.object(report_module, "compose_report", side_effect=KeyboardInterrupt):
        with pytest.raises(KeyboardInterrupt):
            desk.judged_from(tmp_path, unjudged, answers)
    assert verification.verify_run(unjudged["out"])["lineage"] == verification.VERIFIED
    assert desk.judged_from(tmp_path, unjudged, answers)["code"] in (0, PAGES_PENDING)


def test_a_model_judging_a_run_whose_pages_were_pending_leaves_none_pending(tmp_path, unjudged):
    """``prompts.jsonl`` stands only while a page is pending: a pass from the
    answers file writes it, and the judge model judging the run after
    answers every page and removes it."""
    from deadline_run import command, price_and_shorten

    with pytest.MonkeyPatch.context() as patched:
        price_and_shorten(patched)
        assert desk.judged_from(tmp_path, unjudged, tmp_path / "answers.jsonl")["code"] == (
            PAGES_PENDING)
        assert (unjudged["out"] / "prompts.jsonl").is_file()
        judged = command(tmp_path, ["judge", "--package", str(unjudged["package"]), "--run",
                                    str(unjudged["out"]), "--brief-check-model", "none", "--second-pass-model", "none", "--max-parallelism", "1"])
    assert desk.concluded(judged), judged["stderr"]
    assert not (unjudged["out"] / "prompts.jsonl").exists()
    assert desk.report(unjudged["out"]).get("pending") in (None, 0)


def test_the_replies_kept_beside_a_run_answer_a_page_that_hears():
    # The estimate replays a run's kept replies through Answers, and a page
    # given the recording is asked with it: the recording is no part of the
    # page's fingerprint, so the kept reply answers it.
    page = whole_of({"system": "S", "user": "U", "schema": {"type": "object"}})
    reply = {"verdict": "no breach"}
    answers = Answers({sha256_text(page): reply}, "confirmed")
    completion = answers.complete_with_metadata("U", system="S", schema={"type": "object"},
                                                heard=object())
    assert json.loads(completion.output) == reply
