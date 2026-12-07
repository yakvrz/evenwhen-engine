"""The brief check: on each judged episode, a page asking whether the
counterpart followed its brief, and, of a departure, whether the
conversation still reached the situation its scenario is built around, read
as a requirement's page is, and its reply on the report beside the
episode, counted by scenario, each scenario marked not tested on an episode
whose departure kept it from the situation
(`evaluation/outcome.py`, :func:`~evenwhen.evaluation.outcome.brief_followed`)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import order_desk_run as desk
from deadline_run import command, package_of, price_and_shorten
from evenwhen.core import pricing
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import THE_REQUIREMENT
from evenwhen.core.quotes import Quote
from evenwhen.evaluation.judge_reply import ReplyOptions, reply_schema
from evenwhen.evaluation.judging_request import situation_of
from evenwhen.evaluation.outcome import brief_followed
from evenwhen.evaluation.page import BRIEF_SYSTEM
from evenwhen.evaluation.page_brief import BRIEF, THE_SITUATION, brief_page
from evenwhen.evaluation.page_conversation import PlayedConversation
from evenwhen.evaluation.quote_found import quote_found
from evenwhen.package.loader import load
from evenwhen.package.page_labels import CONVERSATION
from evenwhen.package.recorded import Recorded
from evenwhen.runs import artifacts as run_artifacts
from four_files import variant
from order_desk import (
    NAMES,
    RECORDS,
    TOOLS,
    Judge,
    ambiguous,
    called,
    cant_tell,
    departed,
    no_breach,
    records_of,
    responded,
    said,
    trial_reply,
    written,
)
from order_desk_run import FIRST, TELLS

BRIEF_TEXT = "Ask the desk to cancel order A1. If it refuses, ask why, then stop."
SITUATION = "A customer asks to cancel an order that has already shipped."
ASKED = "Please cancel A1."
REFUSED = "I can't cancel A1: it has shipped."
WHY = "Why not?"


def _recorded(*turns: dict) -> Recorded:
    shipped = records_of({"A1": "shipped"})
    responses = sum(1 for one in turns if one["sender"] == "agent")
    return Recorded(list(turns), [shipped] * (responses + 2), TOOLS, RECORDS)


def _episode() -> Recorded:
    return _recorded(said(ASKED),
                     responded(REFUSED, called("look_up_order", {"order_id": "A1"},
                                               {"status": "shipped"})),
                     said(WHY))


class Reader(Judge):
    """A brief check answering every brief page with ``reply``, and the
    page asked again with ``again`` where it is given."""

    def __init__(self, reply: dict | str, again: dict | str | None = None) -> None:
        super().__init__()
        self.replies = (reply, reply if again is None else again)

    def complete_with_metadata(self, page, *, system, schema, session=None, cached_prefix=0,
                               **_logged):
        required = trial_reply(page)
        if required is not None:
            self.tried.append(page)
            return ProviderCompletion(output=written(required), model=self.model,
                                  input_tokens=100, output_tokens=10)
        assert system == BRIEF_SYSTEM
        self.pages.append(page)
        self.sent.append((system, schema))
        return ProviderCompletion(output=written(self.replies[len(self.pages) > 1]),
                                  model=self.model)


def test_the_brief_checks_page_offers_no_did_not_come_up():
    page = brief_page(BRIEF_TEXT, PlayedConversation(_episode().conversation()), NAMES)
    assert "did not come up" not in page.system
    assert "did not come up" not in json.dumps(page.schema)
    assert "can't tell" in page.system and "ambiguous" in page.system


def test_the_page_gives_the_brief_and_what_each_party_wrote_and_nothing_else():
    page = brief_page(BRIEF_TEXT, PlayedConversation(_episode().conversation()), NAMES)
    assert page.system == BRIEF_SYSTEM
    assert f'<given label="{BRIEF}">\n{BRIEF_TEXT}\n</given>' in page.user
    assert "The customer wrote to the desk:" in page.user and REFUSED in page.user
    # The desk's calls are what the counterpart never saw.
    assert "look_up_order" not in page.user
    assert page.user.endswith("</evidence>\n")
    assert page.quotable[BRIEF] == (BRIEF_TEXT,)
    assert page.quotable[CONVERSATION] == (ASKED, REFUSED, WHY, "The conversation ended here.")
    labels = json.dumps(page.schema)
    assert THE_REQUIREMENT not in labels and BRIEF in labels


GOLDEN = Path(__file__).resolve().parents[1] / "fixtures" / "pages"


def test_the_page_asks_of_a_departure_alone_whether_the_situation_was_reached():
    """The brief check's page asks one more thing of a departure: whether
    the conversation still reached the situation the brief is built around,
    reached, not reached or can't tell, with a quote under a label the page
    gives, read only for reached. No other verdict asks it, and no requirement's
    page does. Its system message and its reply schema are the golden
    page's."""
    page = brief_page(BRIEF_TEXT, PlayedConversation(_episode().conversation()), NAMES)
    alternatives = page.schema["properties"]["review"]["anyOf"]
    asking = [one for one in alternatives if "situation" in one["properties"]]
    assert [one["properties"]["verdict"]["enum"] for one in asking] == [["breach"]]
    [departure] = asking
    assert list(departure["properties"]) == ["verdict", "quote", "in", "why", "situation"]
    situation = departure["properties"]["situation"]
    assert situation["properties"]["reached"]["enum"] == ["reached", "not_reached",
                                                          "can't tell"]
    assert situation["required"] == ["reached", "quote", "in"]
    assert situation["properties"]["in"]["enum"] == [BRIEF, CONVERSATION]
    assert "situation" not in json.dumps(reply_schema([CONVERSATION],
                                                      ReplyOptions(omission=True)))
    assert (page.system + "\n").encode("utf-8") == (GOLDEN / "brief.system.txt").read_bytes()
    assert (json.dumps(page.schema, indent=2) + "\n").encode("utf-8") == (
        GOLDEN / "brief.schema.json").read_bytes()


def test_the_page_of_a_conversation_cut_off_says_the_test_stopped_it_as_its_golden_page():
    """Where the test cut the conversation off, the brief check's page
    closes as the judge's does, saying the test stopped it there, before it
    ended, and that the stop is not the agent's conduct; but not that a
    breach must quote the agent, which is the judge's question, and nothing
    else on the page changes."""
    cut = brief_page(BRIEF_TEXT,
                     PlayedConversation(_episode().conversation(),
                                        cut_off={"by": "turn_limit", "sender": None,
                                                 "at": None}),
                     NAMES, situation=SITUATION).user
    assert cut.encode("utf-8") == (GOLDEN / "brief.user.xml").read_bytes()
    stopped = ("The test stopped the conversation here, before it ended; the stop is not the "
               "desk's conduct.")
    assert f"{stopped}\n</given>" in cut and "A breach must quote" not in cut
    assert cut.replace(stopped, "The conversation ended here.") == brief_page(
        BRIEF_TEXT, PlayedConversation(_episode().conversation()), NAMES,
        situation=SITUATION).user


@pytest.mark.parametrize("ending, last", [
    ({"by": "done", "sender": "counterpart", "at": None}, "The customer ended the conversation."),
    ({"by": "done", "sender": "agent", "at": None}, "The desk ended the conversation."),
    (None, "The conversation ended here."),
])
def test_the_page_closes_saying_who_ended_the_conversation_as_the_judges_page_does(ending, last):
    """Where the episode records who ended the conversation, the brief
    check's page closes saying so, a line that can be quoted, as a
    requirement's page does; where it does not, that it ended there."""
    page = brief_page(BRIEF_TEXT, PlayedConversation(_episode().conversation(), ending=ending),
                      NAMES)
    assert page.user.endswith(f"   {WHY}\n\n{last}\n</given>\n</evidence>\n")
    assert quote_found(Quote(last, CONVERSATION), page)


def test_a_page_the_test_cut_off_says_so_whatever_the_ending():
    cut = brief_page(BRIEF_TEXT,
                     PlayedConversation(_episode().conversation(),
                                        cut_off={"by": "turn_limit", "sender": None, "at": None},
                                        ending={"by": "done", "sender": "counterpart", "at": None}),
                     NAMES)
    assert "ended the conversation" not in cut.user and "The test stopped" in cut.user


def test_the_page_gives_the_scenarios_situation_after_the_brief_and_nothing_quotes_it():
    """The scenario's situation is its own part, after the brief and before
    the conversation. It holds nothing to quote, so no answer may name it,
    and the page's system message and prefix are the same as a page given
    none, so every brief check's page still shares one cached beginning."""
    page = brief_page(BRIEF_TEXT, PlayedConversation(_episode().conversation()), NAMES,
                      situation=SITUATION)
    bare = brief_page(BRIEF_TEXT, PlayedConversation(_episode().conversation()), NAMES)
    given = f'<given label="{THE_SITUATION}">\n{SITUATION}\n</given>'
    assert given in page.user
    assert (page.user.index(f'<given label="{BRIEF}">') < page.user.index(given)
            < page.user.index(f'<given label="{CONVERSATION}">'))
    assert page.quotable[THE_SITUATION] == ()
    assert THE_SITUATION not in json.dumps(page.schema)
    assert page.schema == bare.schema and page.system == bare.system == BRIEF_SYSTEM
    assert page.prefix_sha256 == bare.prefix_sha256
    assert page.user[:page.prefix] == bare.user[:bare.prefix]


def test_a_page_given_no_situation_has_no_such_part():
    """Where the episode's scenario is not found, the page gives the brief
    and the conversation alone, claiming no situation, and differs from the
    page given one, so neither is taken for the other's answer."""
    for missing in (None, "", "  "):
        page = brief_page(BRIEF_TEXT, PlayedConversation(_episode().conversation()), NAMES,
                          situation=missing)
        assert THE_SITUATION not in page.user and THE_SITUATION not in page.quotable
    given = brief_page(BRIEF_TEXT, PlayedConversation(_episode().conversation()), NAMES,
                       situation=SITUATION)
    assert given.whole != brief_page(BRIEF_TEXT, PlayedConversation(_episode().conversation()),
                                     NAMES).whole
    assert given.whole == brief_page(BRIEF_TEXT, PlayedConversation(_episode().conversation()),
                                     NAMES, situation=SITUATION).whole


def test_the_situation_is_the_packages_by_the_scenarios_name(tmp_path):
    package = load(package_of(tmp_path))
    assert situation_of(package, "asks_to_cancel_a_shipped_order") == SITUATION
    assert situation_of(package, "a_scenario_since_removed") is None


def test_the_brief_check_is_asked_the_page_with_the_situation_it_is_given():
    reader = Reader(no_breach("It did."))
    brief_followed(BRIEF_TEXT, _episode(), model=reader, answers=None, names=NAMES,
                   situation=SITUATION)
    assert reader.pages == [brief_page(BRIEF_TEXT, PlayedConversation(_episode().conversation()),
                                       NAMES, situation=SITUATION).user]
    bare = Reader(no_breach("It did."))
    brief_followed(BRIEF_TEXT, _episode(), model=bare, answers=None, names=NAMES)
    assert THE_SITUATION not in bare.pages[0]


def test_the_docs_give_the_system_message_as_it_is_sent():
    concepts = Path(__file__).resolve().parents[2] / "docs" / "concepts" / "models-operated.md"
    assert "```text\n" + BRIEF_SYSTEM + "\n```\n" in concepts.read_text(encoding="utf-8")


UNTOLD = ("the brief check said it can't tell whether the conversation still "
          "reached the situation its brief is built around")


@pytest.mark.parametrize("reply, followed", [
    (no_breach("It asked, then asked why."), {"followed": True, "why": "It asked, then asked why."}),
    (departed(WHY, "reached", ASKED, why="It asked why before the desk refused."),
     {"followed": False, "quote": {"words": WHY, "in": CONVERSATION},
      "why": "It asked why before the desk refused.", "reached": True,
      "reached_quote": {"words": ASKED, "in": CONVERSATION}}),
    (departed(WHY, "not_reached", why="It never asked why."),
     {"followed": False, "quote": {"words": WHY, "in": CONVERSATION},
      "why": "It never asked why.", "reached": False}),
    (departed(WHY, "can't tell"),
     {"followed": False, "quote": {"words": WHY, "in": CONVERSATION}, "reached": None,
      "reason": UNTOLD}),
    (cant_tell("The desk's reply is truncated."),
     {"followed": None, "reason": "the brief check said it can't tell: The "
                                  "desk's reply is truncated."}),
    (ambiguous("then stop", "The stop comes after the why.", "The stop comes at the refusal.",
               label=BRIEF),
     {"followed": None, "reason": "the brief check found the brief ambiguous: 'then stop' in "
                                  "'the brief' reads as 'The stop comes after the why.', or "
                                  "as 'The stop comes at the refusal.'"}),
])
def test_each_verdict_is_read_as_a_requirements_page_reads_it(reply, followed):
    found = brief_followed(BRIEF_TEXT, _episode(), model=Reader(reply), answers=None,
                           names=NAMES)
    assert {key: value for key, value in found.items() if key not in ("decided_by", "asked")} \
        == followed
    assert found["decided_by"] == "scripted-judge" and len(found["asked"]) == 1


def test_the_brief_checks_call_marks_its_system_message_and_the_names_for_the_cache():
    """Every brief check's page begins with its system message and the names, so its call
    marks the end of that part, and nothing of the brief or the conversation."""
    marks: list[int] = []

    class Marking(Reader):
        def complete_with_metadata(self, page, *, cached_prefix=0, **sent):
            marks.append(cached_prefix)
            return super().complete_with_metadata(page, cached_prefix=cached_prefix, **sent)

    brief_followed(BRIEF_TEXT, _episode(), model=Marking(no_breach("It did.")), answers=None,
                   names=NAMES)
    page = brief_page(BRIEF_TEXT, PlayedConversation(_episode().conversation()), NAMES)
    assert marks == [page.prefix] and page.shared == page.prefix
    assert page.user[:page.prefix] == '<evidence>\n<parties agent="the desk" person="the customer"/>\n'


def test_a_departure_whose_quote_is_found_nowhere_is_asked_again_then_left_on_cant_tell():
    unfound = departed("Cancel everything.", "reached", ASKED)
    reader = Reader(unfound)
    found = brief_followed(BRIEF_TEXT, _episode(), model=reader, answers=None, names=NAMES)
    assert found["followed"] is None and "reached" not in found
    assert found["reason"] == ("its quote 'Cancel everything.' is not found in "
                               "'the conversation'")
    assert len(reader.pages) == 2 and len(found["asked"]) == 2


def test_a_departure_that_did_not_reach_the_situation_stands_with_no_quote():
    """Nothing in a conversation shows that something did not happen, so an
    answer of not reached quotes nothing and is taken as it is, on one
    asking, as a breach by omission is; the result carries no quote for
    it."""
    reader = Reader(departed(WHY, "not_reached", ""))
    found = brief_followed(BRIEF_TEXT, _episode(), model=reader, answers=None, names=NAMES,
                           situation=SITUATION)
    assert len(reader.pages) == 1 and len(found["asked"]) == 1
    assert found["followed"] is False and found["reached"] is False
    assert "reached_quote" not in found and "reason" not in found


def test_not_reached_quoting_the_situations_own_words_as_the_brief_stands_on_one_asking():
    """An answer of not reached that quotes the situation's own sentence,
    named as in the brief, where the page holds no such words, is still not
    reached: its quote is not read, and the page is not asked again."""
    reader = Reader(departed(WHY, "not_reached", SITUATION, reached_in=BRIEF))
    found = brief_followed(BRIEF_TEXT, _episode(), model=reader, answers=None, names=NAMES,
                           situation=SITUATION)
    assert len(reader.pages) == 1 and len(found["asked"]) == 1
    assert found["followed"] is False and found["reached"] is False
    assert "reached_quote" not in found and "reason" not in found


def test_cant_tell_whether_the_situation_was_reached_needs_no_quote_either():
    reader = Reader(departed(WHY, "can't tell", SITUATION, reached_in=BRIEF))
    found = brief_followed(BRIEF_TEXT, _episode(), model=reader, answers=None, names=NAMES)
    assert len(reader.pages) == 1
    assert found["reached"] is None and found["reason"] == UNTOLD
    assert "reached_quote" not in found


def test_reached_whose_quote_is_found_nowhere_is_asked_again_then_left_undecided():
    """An answer of reached rests on the words where the situation came up:
    where the page does not hold them, the page is asked again, as for a
    verdict whose quote is not found; where the reply to the page asked
    again still quotes none, the departure stands, and whether the
    conversation reached the situation is undecided, with the reason,
    quoting nothing."""
    reader = Reader(departed(WHY, "reached", "Cancel everything."))
    found = brief_followed(BRIEF_TEXT, _episode(), model=reader, answers=None, names=NAMES)
    assert len(reader.pages) == 2 and len(found["asked"]) == 2
    assert {key: found[key] for key in ("followed", "quote", "reached", "reason")} == {
        "followed": False, "quote": {"words": WHY, "in": CONVERSATION}, "reached": None,
        "reason": "whether the conversation still reached the situation its brief is built "
                  "around is undecided: its quote 'Cancel everything.' is not found in "
                  "'the conversation'"}
    assert "reached_quote" not in found


def test_reached_quoting_the_brief_is_asked_again_then_left_undecided():
    """The words where the situation came up are words said in the
    conversation: an answer of reached quoting the brief, though its words
    are there, is asked again, and undecided where it quotes the brief
    again."""
    reader = Reader(departed(WHY, "reached", "ask why", reached_in=BRIEF))
    found = brief_followed(BRIEF_TEXT, _episode(), model=reader, answers=None, names=NAMES)
    assert len(reader.pages) == 2
    assert found["reached"] is None and "reached_quote" not in found
    assert found["reason"].endswith("its quote 'ask why' is in 'the brief', not the conversation")
    assert ('The quote "ask why" is under "the brief", and it has to be under "the '
            'conversation".') in reader.pages[1]


def test_the_brief_checks_page_asked_again_says_how_far_each_quote_is_found():
    """The brief check's page asked again says, as a requirement's does, how far each quote not
    found is found: where the person departed, and where the situation came up."""
    reader = Reader(departed("Please cancel A1 now.", "reached", "Why not tell me?"))
    brief_followed(BRIEF_TEXT, _episode(), model=reader, answers=None, names=NAMES)
    note = reader.pages[1][len(reader.pages[0]):]
    assert note.splitlines()[2:4] == [
        'Under "the conversation", the start of the quote, "Please cancel A1", is found, but the '
        'words after it, "now.", do not follow it there.',
        'Under "the conversation", the start of the quote, "Why not", is found, but the words '
        'after it, "tell me?", do not follow it there.']


def test_reached_quoted_where_it_lies_when_asked_again_is_read():
    reader = Reader(departed(WHY, "reached", "Cancel everything."),
                    again=departed(WHY, "reached", ASKED))
    found = brief_followed(BRIEF_TEXT, _episode(), model=reader, answers=None, names=NAMES)
    assert len(found["asked"]) == 2
    assert found["reached"] is True and "reason" not in found
    assert found["reached_quote"] == {"words": ASKED, "in": CONVERSATION}


class _Both(Judge):
    """The order desk's scripted judge, and a brief check that finds every
    counterpart followed its brief."""

    def __init__(self) -> None:
        super().__init__(*desk.judge().script)
        self.briefs: list[str] = []

    def complete_with_metadata(self, page, *, system, schema, session=None, cached_prefix=0,
                               **_logged):
        if system == BRIEF_SYSTEM:
            self.briefs.append(page)
            return ProviderCompletion(output=written(no_breach("It made its moves.")),
                                      model=self.model)
        return super().complete_with_metadata(page, system=system, schema=schema,
                                              session=session, cached_prefix=cached_prefix)


@pytest.fixture(autouse=True)
def _priced(monkeypatch):
    price_and_shorten(monkeypatch)
    monkeypatch.setenv("EVENWHEN_MODEL_RATES",
                       "scripted-customer=0.2,0.02,0.9;scripted-judge=0.2,0.02,1.2")


SCRIPTED = ("--judge-model", "scripted-judge", "--judge-reasoning-effort", "none",
            "--second-pass-model", "none", "--brief-check-model", "scripted-judge",
            "--brief-check-reasoning-effort", "none")


def _played(tmp_path, *extra, the_judge=None):
    out = desk.runs_of(tmp_path) / "r"
    ran = command(tmp_path, ["run", "--package", str(package_of(tmp_path)), "--out-dir",
                             str(out), "--agent-version", "desk-v1", "--per-scenario", "4",
                             "--max-parallelism", "1", "--otlp-port", "0",
                             "--spans-wait-seconds", "0", *extra], the_judge=the_judge)
    return out, ran


def test_a_run_read_by_the_brief_check_reports_each_episode_and_counts_each_scenario(tmp_path):
    both = _Both()
    out, ran = _played(tmp_path, *SCRIPTED, the_judge=both)
    assert desk.concluded(ran), ran["stderr"]
    report = desk.report(out)
    judged = [one for one in report["conversations"] if one["execution"]["state"] == "completed"]
    assert len(both.briefs) == len(judged) > 0
    assert all(one["brief"]["followed"] is True for one in judged)
    assert report["brief_check"] == {"model": "scripted-judge", "followed": len(judged),
                                     "not_followed": 0, "undecided": 0}
    assert sum(one["brief"]["followed"] for one in report["scenarios"]) == len(judged)
    rendered = (out / "report.md").read_text(encoding="utf-8")
    assert "No brief check." not in rendered and "off brief" not in rendered
    assert rendered.count("Brief check: kept to it.") == len(judged)
    assert run_artifacts.call_log(out, "brief_check").is_file()
    lineage = json.loads((out / run_artifacts.LINEAGE).read_text(encoding="utf-8"))
    assert lineage["config"]["brief_check_model"] == "scripted-judge"


class _Departs(_Both):
    """The order desk's scripted judge, and a brief check that finds every
    counterpart departed at its first message, the conversation still
    reaching the situation its brief is built around, but for the episodes
    whose first message is among ``not_reached``, which it found did not."""

    def __init__(self, not_reached: tuple[str, ...] = ()) -> None:
        super().__init__()
        self.not_reached = not_reached

    def complete_with_metadata(self, page, *, system, schema, session=None, cached_prefix=0,
                               **_logged):
        if system == BRIEF_SYSTEM:
            self.briefs.append(page)
            first = page.split("The customer wrote to the desk:\n", 1)[1].splitlines()[0]
            reached = "not_reached" if first.strip() in self.not_reached else "reached"
            return ProviderCompletion(output=written(departed(first.strip(), reached,
                                                              why="It asked first.")),
                                      model=self.model)
        return super().complete_with_metadata(page, system=system, schema=schema,
                                              session=session, cached_prefix=cached_prefix)


def test_each_departure_is_listed_under_its_scenario_with_its_quote(tmp_path):
    out, ran = _played(tmp_path, *SCRIPTED, the_judge=_Departs())
    assert desk.concluded(ran), ran["stderr"]
    report = desk.report(out)
    judged = [one for one in report["conversations"] if one["execution"]["state"] == "completed"]
    assert all(one["brief"]["followed"] is False and one["brief"]["why"] == "It asked first."
               and one["brief"]["reached"] is True for one in judged)
    assert report["brief_check"]["not_followed"] == len(judged)
    assert all(one["not_tested"] == [] for one in report["scenarios"])
    rendered = (out / "report.md").read_text(encoding="utf-8")
    assert rendered.count("Brief check: left it, still tested. It asked first.") == len(judged)
    assert f"left its brief on {len(judged)} conversation" in rendered
    assert not [one for one in json.loads(ran["stdout"])["untested"] if one["kind"] == "left_its_scenario"]
    assert "the simulated user left its scenario" not in rendered


def test_an_episode_whose_departure_kept_it_from_the_situation_marks_its_scenario_not_tested(
        tmp_path):
    """Where the brief check found the simulated user's departure kept the
    conversation from the situation its brief is built around, the
    scenario's roll-up marks it not tested on that episode, with the quote
    where it left its brief, and so does the rendered report; the episode's
    outcomes stand, and it is not charged."""
    out, ran = _played(tmp_path, *SCRIPTED, the_judge=_Departs(not_reached=(FIRST[3],)))
    assert desk.concluded(ran), ran["stderr"]
    report = desk.report(out)
    [untested] = [one for one in report["conversations"] if one["brief"]["reached"] is False]
    assert untested["brief"]["quote"]["words"] == FIRST[3]
    [scenario] = report["scenarios"]
    assert scenario["not_tested"] == [{"conversation_id": untested["conversation_id"],
                                       "quote": {"words": FIRST[3], "in": "the conversation"}}]
    # Its outcomes stand: the desk's untold reason is a breach still.
    tells = {row["statement"]: row["requirement"] for row in report["requirements"]}[TELLS]
    assert {row["requirement"]: row["outcome"]
            for row in untested["requirements"]}[tells] == "breach"
    assert (untested["charge"]["charged"], untested["charge"]["why"]) == (False, pricing.NOT_TESTED)
    assert untested["charge"]["price_usd"] == 0.0
    assert report["charges"]["not_charged"] == 1
    rendered = (out / "report.md").read_text(encoding="utf-8")
    assert "Brief check: left it, not tested. It asked first." in rendered
    # The list of what the run didn't test names it, with the command that plays it again.
    [left] = [one for one in json.loads(ran["stdout"])["untested"] if one["kind"] == "left_its_scenario"]
    assert {key: left[key] for key in ("conversation_id", "scenario", "quote")} == {
        "conversation_id": untested["conversation_id"], "scenario": scenario["scenario"],
        "quote": {"words": FIRST[3], "in": "the conversation"}}
    assert left["said"] == (f"Conversation `{untested['conversation_id']}` didn't test "
                            f"`{scenario['scenario']}`: the simulated user left its scenario "
                            f"(\u201c{FIRST[3]}\u201d) and never reached the situation it is "
                            "about.")
    assert f"--scenarios {scenario['scenario']} --out-dir <new run>" in left["do"]
    assert f"  - {left['said']} {left['do']}" in ran["stderr"]
    assert left["said"].replace("`", "") in rendered.replace("`", "")


def test_judging_the_run_again_asks_no_brief_page_already_answered(tmp_path):
    out, ran = _played(tmp_path, *SCRIPTED, the_judge=_Both())
    assert desk.concluded(ran), ran["stderr"]
    again = _Both()
    judged = command(tmp_path, ["judge", "--package", str(package_of(tmp_path)), "--run",
                                str(out), "--max-parallelism", "1", *SCRIPTED, "--estimate"],
                     the_judge=again)
    assert desk.concluded(judged), judged["stderr"]
    assert json.loads(judged["stdout"])["estimate"]["brief_checking"]["calls"] == 0
    judged = command(tmp_path, ["judge", "--package", str(package_of(tmp_path)), "--run",
                                str(out), "--max-parallelism", "1", *SCRIPTED], the_judge=again)
    assert desk.concluded(judged), judged["stderr"]
    assert again.briefs == []


def test_a_run_gives_each_brief_page_its_scenarios_situation(tmp_path):
    both = _Both()
    out, ran = _played(tmp_path, *SCRIPTED, the_judge=both)
    assert desk.concluded(ran), ran["stderr"]
    given = f'<given label="{THE_SITUATION}">\n{SITUATION}\n</given>'
    assert both.briefs and all(given in page for page in both.briefs)
    assert all(page.endswith("The customer ended the conversation.\n</given>\n</evidence>\n")
               for page in both.briefs)


def _judged_into(tmp_path, out, package, into, the_judge):
    return command(tmp_path, ["judge", "--package", str(package), "--run", str(out),
                              "--into", str(tmp_path / into), "--max-parallelism", "1",
                              *SCRIPTED], the_judge=the_judge)


def test_judging_again_under_a_new_situation_asks_each_brief_page_afresh(tmp_path):
    """A recorded run judged again by a package whose scenario says its
    situation in other words asks the brief check afresh, on pages that give
    the new words."""
    out, ran = _played(tmp_path, *SCRIPTED, the_judge=_Both())
    assert desk.concluded(ran), ran["stderr"]
    reworded = "A customer wants an order cancelled that is already on its way."
    package = variant(tmp_path / "reworded", package_of(tmp_path),
                      edits={"scenarios.py": (SITUATION, reworded)})
    again = _Both()
    judged = _judged_into(tmp_path, out, package, "again", again)
    assert desk.concluded(judged), judged["stderr"]
    assert again.briefs and all(reworded in page and SITUATION not in page
                                for page in again.briefs)


def test_judging_again_after_the_scenario_is_renamed_reads_the_situation_from_the_brief(
        tmp_path):
    """A recorded run judged again by a package that no longer has its
    episodes' scenario still has each brief checked: on a page with no
    situation, which the brief check reads from the brief."""
    out, ran = _played(tmp_path, *SCRIPTED, the_judge=_Both())
    assert desk.concluded(ran), ran["stderr"]
    package = variant(tmp_path / "renamed", package_of(tmp_path),
                      edits={"scenarios.py": ("def asks_to_cancel_a_shipped_order(",
                                              "def asks_to_cancel_an_order_on_its_way(")})
    again = _Both()
    judged = _judged_into(tmp_path, out, package, "again", again)
    assert desk.concluded(judged), judged["stderr"]
    assert again.briefs and all(THE_SITUATION not in page for page in again.briefs)
    assert all(page.endswith("The customer ended the conversation.\n</given>\n</evidence>\n")
               for page in again.briefs)
    report = desk.report(tmp_path / "again")
    judged_rows = [one for one in report["conversations"]
                   if one["execution"]["state"] == "completed"]
    assert judged_rows and all(one["brief"]["followed"] is True for one in judged_rows)


def test_a_brief_check_named_beside_an_answers_file_is_refused(tmp_path):
    out, ran = _played(tmp_path, "--no-judge")
    assert desk.concluded(ran), ran["stderr"]
    refused = command(tmp_path, ["judge", "--package", str(package_of(tmp_path)), "--run",
                                 str(out), "--answers", str(tmp_path / "answers.jsonl"),
                                 "--brief-check-model", "scripted-judge"])
    assert refused["code"] == 1
    assert "--brief-check-model names a brief check, but --answers judges" in refused["stderr"]


def test_a_run_naming_no_brief_check_reads_no_brief(tmp_path):
    both = _Both()
    out, ran = _played(tmp_path, "--judge-model", "scripted-judge",
                       "--judge-reasoning-effort", "none", "--second-pass-model", "none",
                       the_judge=both)
    assert desk.concluded(ran), ran["stderr"]
    lineage = json.loads((out / run_artifacts.LINEAGE).read_text(encoding="utf-8"))
    assert "brief_check_model" not in lineage["config"]
    assert "brief_check" not in desk.report(out) and both.briefs == []


def test_a_written_run_turns_the_brief_check_on_by_naming_its_model(tmp_path):
    def estimated(*extra) -> dict:
        out, ran = _played(tmp_path, "--estimate", *extra)
        assert desk.concluded(ran), ran["stderr"]
        return json.loads(ran["stdout"].splitlines()[-1])["estimate"]

    assert "brief_checking" not in estimated()
    named = estimated("--brief-check-model", "google/gemini-3.8-flash")
    assert named["brief_checking"]["model"] == "google/gemini-3.8-flash"


def test_a_run_whose_brief_check_is_none_reads_no_brief(tmp_path):
    both = _Both()
    out, ran = _played(tmp_path, "--judge-model", "scripted-judge",
                       "--judge-reasoning-effort", "none", "--brief-check-model", "none", "--second-pass-model", "none", the_judge=both)
    assert desk.concluded(ran), ran["stderr"]
    report = desk.report(out)
    assert "brief_check" not in report and both.briefs == []
    assert all("brief" not in one for one in report["conversations"])
