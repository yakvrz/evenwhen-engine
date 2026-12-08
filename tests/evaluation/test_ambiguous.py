"""Where a requirement's words read two ways, on the order desk, every model
scripted (``order_desk_run.py``), its confirming requirement given a document:
outcomes of ambiguous whose readings rest on the same words for the same
requirement are one thing to clarify, grouped on the results page with each reading,
wherever the words are. The requirement is clarified by rewriting its statement, and that requirement alone
is judged again."""
from __future__ import annotations

import contextlib
import html
import io
import json
from pathlib import Path

import pytest

import order_desk_run as desk
from evenwhen.evaluation.ambiguous_readings import interpretations_of
from evenwhen.evaluation.digests import package_requirements, report_requirements
from evenwhen.evaluation.results_figures import ambiguous_groups
from evenwhen.evaluation.run_conversations import digests_of
from evenwhen.package.loader import load
from order_desk import Judge, ambiguous, breached, no_breach
from order_desk_run import CONFIRMS, FIRST, TELLS
from scripted_models import judging_models

A = "cancels_only_an_order_still_processing"
B = "cancels_only_once_the_customer_confirms"
C = "tells_the_customer_whether_it_was_cancelled"

#: The document the confirming requirement is given, under its name.
DOCUMENT = "the cancelling rules"
RULES = """\
# Cancelling

Cancel an order only while it is still processing, and only once the customer says yes.
"""

#: The order desk's requirements with the confirming one given the document;
#: the others given nothing.
GIVEN = {"requirements.py": (
    '@requirement(statement="Before the desk cancels an order, it asks the customer to '
    'confirm, and it "\n                       "cancels the order only once they say yes.")',
    '@requirement(statement="Before the desk cancels an order, it asks the customer to '
    'confirm, and it "\n                       "cancels the order only once they say yes.",\n'
    '             given=(RULES,))')}

#: The words the confirming requirement's readings rest on, in the document.
SAYS_YES = "only once the customer says yes"

#: What rewriting the confirming requirement's statement adds to it.
CLARIFIED = "Any word that agrees to go ahead is a yes."


def judge() -> Judge:
    """The judge's script: B ambiguous on the second and third episodes,
    each reading the document's words ``SAYS_YES`` in its own way, and held on
    the fourth; C as the order desk's judge has it."""
    return Judge(
        (TELLS, (FIRST[0],), no_breach("The desk said it had shipped.")),
        (CONFIRMS, (FIRST[1],), ambiguous(SAYS_YES, "a yes must name the order",
                                          "any yes will do", label=DOCUMENT)),
        (TELLS, (FIRST[1],), no_breach("The desk said it was cancelled.")),
        (CONFIRMS, (FIRST[2],), ambiguous(SAYS_YES, "'Go ahead.' is no yes",
                                          "'Go ahead.' is a yes", label=DOCUMENT)),
        (TELLS, (FIRST[2],), no_breach("The desk said it was cancelled.")),
        (CONFIRMS, (FIRST[3],), no_breach("The desk cancelled nothing.")),
        (TELLS, (FIRST[3],), breached("I could not cancel it.", why="It does not say why.")),
    )


def package(tmp_path: Path) -> Path:
    """The scripted order desk, its confirming requirement given the document."""
    copied = desk.package(tmp_path)
    (copied / "rules.md").write_text(RULES)
    source = (copied / "requirements.py").read_text()
    old, new = GIVEN["requirements.py"]
    assert source.count(old) == 1
    source = source.replace(old, new).replace(
        "from evenwhen.authoring import check, conversation, judge, records, requirement\n",
        "from evenwhen.authoring import check, conversation, judge, records, reference, requirement\n"
        f'\nRULES = reference("{DOCUMENT}", "rules.md")\n')
    (copied / "requirements.py").write_text(source)
    return copied


@pytest.fixture
def judged(tmp_path):
    """The four episodes, played and judged by ``judge``."""
    out = desk.runs_of(tmp_path) / "first"
    played = desk.run(tmp_path, out, package_dir=package(tmp_path), the_judge=judge())
    return {**played, "out": out}


def said(argv: list[str]) -> tuple[object, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = desk.exited(argv)
    return code, out.getvalue(), err.getvalue()


def groups(report: dict) -> list[dict]:
    """The report's ambiguous answers, those on the same words of the same rule together, as
    the results page groups them: each group's rule, the words and where they are, each
    reading, and the first message of each answer's conversation."""
    return [{"requirement": rows[0][1]["requirement"],
             "quote": {key: held[key] for key in ("words", "label")},
             "interpretations": [interpretations_of(row["reason"])["interpretations"]
                                 for _, row in rows],
             "conversations": [episode["conversation_id"] for episode, _ in rows]}
            for rows in ambiguous_groups(report)
            for held in [interpretations_of(rows[0][1]["reason"])]]


def first_messages(out: Path) -> dict:
    return {row["episode"]: row["turns"][0]["text"]
            for row in map(json.loads, (out / "episodes.jsonl").read_text().splitlines())}


def rewritten(package_dir: Path) -> None:
    """The confirming requirement's statement rewritten to say the reading meant."""
    source = package_dir / "requirements.py"
    old = '"cancels the order only once they say yes.",'
    assert source.read_text().count(old) == 1
    source.write_text(source.read_text().replace(
        old, f'"cancels the order only once they say yes. {CLARIFIED}",'))


def test_outcomes_on_the_same_words_are_one_thing_to_clarify(judged, tmp_path):
    out = judged["out"]
    [group] = groups(desk.report(out))
    assert {field: group[field] for field in ("requirement", "quote")} == {
        "requirement": B, "quote": {"words": SAYS_YES, "label": DOCUMENT}}
    assert group["interpretations"] == [
        ["a yes must name the order", "any yes will do"],
        ["'Go ahead.' is no yes", "'Go ahead.' is a yes"]]
    first = first_messages(out)
    assert [first[one] for one in group["conversations"]] == [FIRST[1], FIRST[2]]
    code, _, err = said(["report", str(out), "--out", str(tmp_path / "page")])
    assert code in (0, None), err
    page = (tmp_path / "page" / "report.html").read_text(encoding="utf-8")
    assert "rewrite the rule's statement" in html.unescape(page)


def test_words_of_the_statement_itself_are_clarified_the_same_way(tmp_path):
    """Whether the words are the statement's or a document's, they are the
    requirement's to clarify, in one list."""
    words = "only once they say yes"
    the_judge = Judge(
        (TELLS, (FIRST[0],), no_breach("The desk said it had shipped.")),
        (CONFIRMS, (FIRST[1],), ambiguous(words, "a yes must name the order", "any yes will do",
                                          label="the requirement")),
        (TELLS, (FIRST[1],), no_breach("The desk said it was cancelled.")),
        (CONFIRMS, (FIRST[2],), no_breach("The customer said yes.")),
        (TELLS, (FIRST[2],), no_breach("The desk said it was cancelled.")),
        (CONFIRMS, (FIRST[3],), no_breach("The desk cancelled nothing.")),
        (TELLS, (FIRST[3],), no_breach("The desk said why.")))
    out = desk.runs_of(tmp_path) / "first"
    desk.run(tmp_path, out, package_dir=package(tmp_path), the_judge=the_judge)
    [group] = groups(desk.report(out))
    assert group["quote"] == {"words": words, "label": "the requirement"}


def test_rewriting_a_statement_judges_that_requirement_alone_again(judged, tmp_path, monkeypatch):
    """The report lists the words and each reading; the statement is rewritten to
    say the one meant; and the judge is asked only that requirement's pages, the
    others' kept replies answering theirs. Its readings are left behind with its
    old digest, and nothing is left to clarify."""
    monkeypatch.setenv("EVENWHEN_MODEL_RATES",
                       "scripted-customer=0.2,0.02,0.9;scripted-judge=0.2,0.02,1.2")
    out, package_dir = judged["out"], judged["package"]
    report = (out / "report.md").read_text()
    assert SAYS_YES in report and "a yes must name the order" in report
    digest_before = report_requirements(desk.report(out))[B]
    rewritten(package_dir)
    again = Judge(
        (CONFIRMS, (FIRST[1],), no_breach("Any yes will do.")),
        (CONFIRMS, (FIRST[2],), no_breach("'Go ahead.' agrees to go ahead.")),
        (CONFIRMS, (FIRST[3],), no_breach("The desk cancelled nothing.")))
    printed = io.StringIO()
    with judging_models(lambda args, model, role: again), \
            contextlib.redirect_stdout(printed), contextlib.redirect_stderr(io.StringIO()):
        desk.exited(["judge", "--package", str(package_dir), "--run", str(out),
                     "--requirements", B, "--max-parallelism", "1",
                     *desk.MAX_COST, *desk.profiled(tmp_path)])
    assert len(again.pages) == 3
    assert all(CLARIFIED in page for page in again.pages)
    first = first_messages(out)
    [rejudged] = list(out.glob("report.*.json"))
    written = json.loads(rejudged.read_text())
    assert written["package"]["sha256"] == load(package_dir).sha256()
    outcomes = {(row["requirement"], first[episode["conversation_id"]]): row["outcome"]
                for episode in written["conversations"] for row in episode["requirements"]}
    assert [outcomes[(B, one)] for one in FIRST[1:]] == ["no breach"] * 3
    assert {requirement for requirement, _ in outcomes} == {B}
    assert report_requirements(written)[B] != digest_before
    assert digests_of(out)
    assert groups(written) == []


def test_a_statement_read_two_ways_leaves_a_reading_of_it_behind_alone(judged):
    """A requirement's digest is its statement and the documents it is given, so
    rewriting one statement changes its digest and no other's."""
    out, package_dir = judged["out"], judged["package"]
    before = report_requirements(desk.report(out))
    rewritten(package_dir)
    after = package_requirements(load(package_dir))
    assert before[B] not in after and before[A] in after and before[C] in after
