"""A conversation cut off before it ended, by the turn limit or by the operator's systems: the
brief check and the judge are told the test stopped it, and it is judged on what came before the
stop; every model scripted, the order desk played from the command line (``order_desk_run.py``)."""
from __future__ import annotations

import pytest

import order_desk_run as desk
from deadline_run import command, package_of, price_and_shorten
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.data import read_jsonl
from evenwhen.environment.setups import Setups
from evenwhen.evaluation.page import BRIEF_SYSTEM
from evenwhen.package.loaded import StepFailed
from order_desk import Judge, cant_tell, departed, no_breach, written
from order_desk_run import CUT_OFF, Customer


@pytest.fixture(autouse=True)
def _priced(monkeypatch):
    price_and_shorten(monkeypatch)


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


def _cut_off(tmp_path, name: str, brief_check: dict) -> tuple:
    """The four conversations, the turn limit cutting each off after the
    desk's first answer, judged by :class:`_ReadsTheBriefs` and read by the
    brief check the profile's ``brief_check`` section names: the run's directory, what it
    printed, and the judge and brief check. The conversation in which the desk calls a tool is
    played first, since a run of a package that declares tools stops after a first conversation
    that reached no call."""
    out = desk.runs_of(tmp_path) / name
    reads = _ReadsTheBriefs()
    ran = command(tmp_path, ["run", "--package", str(package_of(tmp_path)), "--out-dir",
                             str(out), "--agent-version", "desk-v1", "--per-scenario", "4",
                             "--max-parallelism", "1", "--max-turns", "2",
                             "--judge-model", "scripted-judge"],
                  customer=Customer([(line,) for line in (CUT_OFF[1], CUT_OFF[0], *CUT_OFF[2:])]),
                  the_judge=reads,
                  profile={"judge": {"reasoning_effort": "none"}, "brief_check": brief_check})
    return out, ran, reads


def test_the_brief_check_is_told_the_turn_limit_stopped_each_conversation(tmp_path):
    out, ran, reads = _cut_off(tmp_path, "read", {"model": "scripted-judge",
                                                  "reasoning_effort": "none"})
    assert desk.concluded(ran), ran["stderr"]
    assert len(reads.briefs) == 4 and all(
        "The test stopped the conversation here, before it ended; the stop is not the desk's "
        "conduct.\n</given>" in page for page in reads.briefs)
    report = desk.report(out)
    assert {str(one["brief"]["followed"]) for one in report["conversations"]} >= {"True", "False"}


def test_a_conversation_the_operators_systems_cut_off_is_judged_on_what_came_before_it(
        tmp_path, monkeypatch):
    """The snapshot after the desk's answer cancelling W4400 fails: the
    conversation is truncated there, kept and not played again, its failure
    the operator's systems'; the judge's pages hold what came before that
    answer and say the test stopped it."""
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
    [row] = [one for one in read_jsonl(out / "episodes.jsonl")
             if one["episode"] == episode["conversation_id"]]
    assert row["failed_attempts"] == [] and row["turns"][-1]["text"] == "W4400 is cancelled."
    pages = [page for page in the_judge.pages if cut_short[0] in page]
    assert pages
    assert all("W4400 is cancelled." not in page and cut_short[1] in page
               and "The test stopped the conversation here" in page for page in pages)
