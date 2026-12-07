"""What a run is priced at, as its report records it: each conversation's units and price, and why
where it is not charged, by how the run recorded it ending, the brief check's reading of it,
whether its judging is finished and the prompts its call logs record (`core/pricing.py`), and the
run's totals; every model scripted, the order desk played from the command line
(``order_desk_run.py``)."""
from __future__ import annotations

import json

import pytest

import order_desk_run as desk
from deadline_run import command, package_of, price_and_shorten
from evenwhen.cli.judge import PAGES_PENDING
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.data import read_jsonl
from evenwhen.core.endings import simulated_user_replies
from evenwhen.core.pricing import DEFAULT_RATES, NOT_JUDGED, price_usd
from evenwhen.environment.setups import Setups
from evenwhen.evaluation.page import BRIEF_SYSTEM
from evenwhen.package.loaded import StepFailed
from order_desk import Judge, cant_tell, departed, no_breach, written
from order_desk_run import CUT_OFF, Customer


@pytest.fixture(autouse=True)
def _priced(monkeypatch):
    price_and_shorten(monkeypatch)


def _first(out) -> dict:
    """Each episode's customer's first message, by the episode."""
    return {row["episode"]: row["turns"][0]["text"] for row in read_jsonl(out / "episodes.jsonl")}


def _replies(out) -> dict:
    """Each conversation's simulated user replies, as it was played, by the conversation."""
    return {row["episode"]: simulated_user_replies(row)
            for row in read_jsonl(out / "episodes.jsonl")}


def _rules_judged(episode: dict) -> int:
    """How many rules the judge gave a real answer on on a conversation, as the report says."""
    return sum(1 for row in episode["requirements"]
               if (row.get("set_aside") or row).get("asked") and not row.get("no_answer"))


def test_each_episode_played_to_its_end_and_judged_is_charged(tmp_path):
    """The desk's four conversations each end of their own accord, and are judged: each is
    charged for its replies and the rules read on it, whatever its outcomes came to, a breach and
    an outcome not decided among them. A smoke-test call is on no rule, so it isn't counted."""
    out = desk.runs_of(tmp_path) / "ended"
    desk.run(tmp_path, out)
    written_report = desk.report(out)
    replies = _replies(out)
    for one in written_report["conversations"]:
        rules = _rules_judged(one)
        assert rules > 0
        fee = price_usd(DEFAULT_RATES, simulated_user_replies=replies[one["conversation_id"]],
                        rules_judged=rules)
        assert one["charge"] == {
            "charged": True, "simulated_user_replies": replies[one["conversation_id"]],
            "rules_judged": rules, "fee_usd": fee, "price_usd": fee}
    logged = list(read_jsonl(out / "call_logs" / "judge.jsonl"))
    assert any(call.get("trial") for call in logged)
    total = written_report["charges"]
    assert (total["charged"], total["not_charged"], total["seconds"]) == (4, 0, 0)
    assert total["simulated_user_replies"] == sum(replies.values())
    assert total["rules_judged"] == sum(map(_rules_judged, written_report["conversations"]))
    assert total["price_usd"] == price_usd(DEFAULT_RATES, simulated_user_replies=sum(replies.values()),
                                           rules_judged=total["rules_judged"])
    # What the run cost in model calls is in the report beside it.
    assert "usd" in written_report["cost"]
    # The run's first report judged it over no other.
    assert "re_judged" not in written_report
    assert all("re_judged" not in one for one in written_report["conversations"])


def test_an_episode_whose_judging_is_not_finished_is_charged_once_it_is_judged(tmp_path):
    """Judged from an answers file that answers no page yet, each episode an
    outcome on which waits on a page is not charged; answered, and judged
    again, it is."""
    out = desk.runs_of(tmp_path) / "unjudged"
    played = {**desk.run(tmp_path, out, extra=("--no-judge",)), "out": out}
    answers = tmp_path / "answers.jsonl"
    assert desk.judged_from(tmp_path, played, answers)["code"] == PAGES_PENDING
    partial = desk.report(out)
    waiting = [one for one in partial["conversations"]
               if any(row.get("pending") for row in one["requirements"])]
    assert waiting
    assert all(not one["charge"]["charged"] and one["charge"]["why"] == NOT_JUDGED
               and one["charge"]["price_usd"] == 0.0 for one in waiting)
    assert partial["charges"]["not_charged"] == len(waiting)
    while desk.judged_from(tmp_path, played, answers)["code"] == PAGES_PENDING:
        with answers.open("a", encoding="utf-8") as file:
            for page in read_jsonl(out / "prompts.jsonl"):
                reply = json.loads(desk.judge().complete_with_metadata(
                    page["user"], system=page["system"], schema=page["schema"]).output)
                file.write(json.dumps({"prompt_sha256": page["prompt_sha256"], "reply": reply})
                           + "\n")
    whole = desk.report(out)
    assert "pending" not in whole
    assert all(one["charge"]["charged"] for one in whole["conversations"])
    # Answered from a file, no LLM call read a rule, so judging has no charge.
    assert whole["charges"]["rules_judged"] == 0


class _ReadsTheBriefs(Judge):
    """The order desk's judge of the conversations the turn limit truncates,
    and a brief check reading each by the customer's first message in it:
    followed, departed from at it, or that it cannot tell."""

    def __init__(self) -> None:
        super().__init__(*desk.cut_off_judge().script)
        self.briefs: list[str] = []
        self.readings = {CUT_OFF[0]: no_breach("It asked to cancel."),
                         CUT_OFF[1]: departed(CUT_OFF[1], why="It said yes before asked."),
                         CUT_OFF[2]: cant_tell("The conversation stops too soon."),
                         CUT_OFF[3]: no_breach("It asked to cancel.")}

    def complete_with_metadata(self, page, *, system, schema, session=None, cached_prefix=0,
                               **_logged):
        if system == BRIEF_SYSTEM:
            self.briefs.append(page)
            first = page.split("The customer wrote to the desk:\n", 1)[1].splitlines()[0]
            return ProviderCompletion(output=written(self.readings[first.strip()]),
                                      model=self.model)
        return super().complete_with_metadata(page, system=system, schema=schema,
                                              session=session, cached_prefix=cached_prefix)


def _cut_off(tmp_path, name: str, *brief_check: str) -> tuple:
    """The four conversations, the turn limit cutting each off after the
    desk's first answer, judged by :class:`_ReadsTheBriefs` and read by the
    brief check ``brief_check`` names: the run's directory, what it printed,
    and the judge and brief check."""
    out = desk.runs_of(tmp_path) / name
    reads = _ReadsTheBriefs()
    ran = command(tmp_path, ["run", "--package", str(package_of(tmp_path)), "--out-dir",
                             str(out), "--agent-version", "desk-v1", "--per-scenario", "4",
                             "--max-parallelism", "1", "--otlp-port", "0",
                             "--spans-wait-seconds", "0", "--allow-no-spans", "--max-turns", "2",
                             "--judge-model", "scripted-judge", "--judge-reasoning-effort",
                             "none", "--second-pass-model", "none", *brief_check],
                  customer=Customer([(line,) for line in CUT_OFF]),
                  the_judge=reads)
    return out, ran, reads


def test_a_conversation_the_turn_limit_cut_off_is_charged_for_what_ran(tmp_path):
    """The brief check read each brief, one kept, one left and one it could not tell, and none of
    that bears on the charge: the customer pays for the reply and the rules read."""
    out, ran, reads = _cut_off(tmp_path, "read", "--brief-check-model", "scripted-judge",
                               "--brief-check-reasoning-effort", "none")
    assert desk.concluded(ran), ran["stderr"]
    # Each brief page says the test stopped its conversation before it ended.
    assert len(reads.briefs) == 4 and all(
        "The test stopped the conversation here, before it ended; the stop is not the desk's "
        "conduct.\n</given>" in page for page in reads.briefs)
    report = desk.report(out)
    assert {str(one["brief"]["followed"]) for one in report["conversations"]} >= {"True", "False"}
    assert all(one["charge"]["charged"] and "why" not in one["charge"]
               and one["charge"]["simulated_user_replies"] == 1 for one in report["conversations"])
    assert (report["charges"]["charged"], report["charges"]["not_charged"]) == (4, 0)
    assert report["charges"]["price_usd"] > 0


def test_a_conversation_the_turn_limit_cut_off_is_charged_where_no_brief_check_read_it(
        tmp_path):
    out, ran, _reads = _cut_off(tmp_path, "unread", "--brief-check-model", "none", "--second-pass-model", "none")
    assert desk.concluded(ran), ran["stderr"]
    report = desk.report(out)
    assert all(one["charge"]["charged"] for one in report["conversations"])
    assert (report["charges"]["charged"], report["charges"]["not_charged"]) == (4, 0)


def test_a_conversation_the_operators_systems_cut_off_is_judged_on_what_came_before_it(
        tmp_path, monkeypatch):
    """The snapshot after the desk's answer cancelling W4400 fails: the
    conversation is truncated there, kept and not played again, its failure
    the operator's systems'; the judge's pages hold what came before that
    answer and say the test stopped it; and it is charged."""
    taken = Setups.after_turn
    asked: list[int] = []

    def after_turn(setups, setup, turn):
        asked.append(turn)
        # The desk's second answer in the second conversation.
        if len(asked) == 4:
            raise StepFailed("snapshot raised ConnectionError: the store did not answer")
        return taken(setups, setup, turn)

    monkeypatch.setattr(Setups, "after_turn", after_turn)
    out = desk.runs_of(tmp_path) / "unread"
    the_judge = desk.judge()
    cut_short = desk.CONVERSATIONS[1][:2]
    desk.run(tmp_path, out, the_judge=the_judge, customer=Customer(
        (desk.CONVERSATIONS[0], cut_short, *desk.CONVERSATIONS[2:])))
    written_report = desk.report(out)
    [episode] = [one for one in written_report["conversations"] if one["truncated"] is not None]
    assert episode["truncated"] == {"by": "snapshot_failed", "sender": None, "at": None}
    assert episode["execution"] == {
        "state": "invalid", "stop_reason": "snapshot_failed",
        "why": "snapshot raised ConnectionError: the store did not answer",
        "charged_to": "the operator's systems"}
    assert episode["charge"]["charged"] is True and "why" not in episode["charge"]
    [row] = [one for one in read_jsonl(out / "episodes.jsonl")
             if one["episode"] == episode["conversation_id"]]
    assert row["failed_attempts"] == [] and row["turns"][-1]["text"] == "W4400 is cancelled."
    pages = [page for page in the_judge.pages if cut_short[0] in page]
    assert pages
    assert all("W4400 is cancelled." not in page and cut_short[1] in page
               and "The test stopped the conversation here" in page for page in pages)
    assert written_report["charges"]["charged"] == 4
