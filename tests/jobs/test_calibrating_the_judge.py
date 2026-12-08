"""``calibrate`` on a judged run of the scripted order desk: ``--sample`` writes the sheet of the
pairs the LLM judge decided for a person to answer, and ``--labels`` scores the answered sheet
against the judge. Calls no model."""
from __future__ import annotations

import csv
import json

import pytest

import order_desk_run as desk
from evenwhen.core.data import read_jsonl
from order_desk_scripted import FIRST

CONFIRMS = "cancels_only_once_the_customer_confirms"
TELLS = "tells_the_customer_whether_it_was_cancelled"

#: What the person answers on each pair, by its rule and the customer's first message in its
#: conversation; a pair left out is left blank. The judge flags `TELLS` on the fourth
#: conversation alone, and gives no answer on `CONFIRMS` on the third.
ANSWERS = {(CONFIRMS, FIRST[1]): "no breach", (CONFIRMS, FIRST[3]): "breach",
           (TELLS, FIRST[0]): "breach", (TELLS, FIRST[1]): "no breach",
           (TELLS, FIRST[3]): "breach"}


@pytest.fixture(scope="module")
def judged(tmp_path_factory):
    here = tmp_path_factory.mktemp("calibrated")
    out = desk.runs_of(here) / "first"
    played = desk.run(here, out)
    return {"here": here, "out": out, "package": played["package"]}


def _calibrate(judged, *argv: str) -> str:
    return desk.printed(["calibrate", "--run", str(judged["out"]), "--package",
                         str(judged["package"]), *argv])


def _sheet(judged, name: str) -> list[dict[str, str]]:
    said = _calibrate(judged, "--sample", "10", "--out", str(judged["here"] / name))
    assert "6 pairs of a conversation and a rule, over 2 rules" in said
    with (judged["here"] / name / "sheet.csv").open(newline="", encoding="utf-8") as sheet:
        return list(csv.DictReader(sheet))


def test_the_sample_is_every_pair_the_llm_judge_answered_with_its_transcript(judged):
    rows = _sheet(judged, "sheet")
    first = {row["episode"]: row["turns"][0]["text"]
             for row in read_jsonl(judged["out"] / "episodes.jsonl")}
    assert sorted((row["rule"], first[row["conversation_id"]]) for row in rows) == sorted(
        [(CONFIRMS, FIRST[1]), (CONFIRMS, FIRST[3]),
         *((TELLS, said) for said in FIRST[:4])])
    assert {row["answer"] for row in rows} == {""}
    assert all(row["statement"] for row in rows)
    transcripts = judged["here"] / "sheet" / "conversations"
    assert sorted(one.stem for one in transcripts.iterdir()) == sorted(first)


def test_the_answered_sheet_gives_precision_recall_and_kappa_per_rule_and_overall(judged):
    rows = _sheet(judged, "answered")
    first = {row["episode"]: row["turns"][0]["text"]
             for row in read_jsonl(judged["out"] / "episodes.jsonl")}
    for row in rows:
        row["answer"] = ANSWERS.get((row["rule"], first[row["conversation_id"]]), "")
    labels = judged["here"] / "answered.csv"
    with labels.open("w", newline="", encoding="utf-8") as sheet:
        writer = csv.DictWriter(sheet, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    agreement = json.loads(_calibrate(judged, "--labels", str(labels), "--json"))
    assert agreement["skipped"] == 1

    def figures(held):
        return (held["pairs"], held["judge_flags"], held["person_flags"],
                held["precision"]["value"], held["recall"]["value"], held["kappa"]["value"])

    assert figures(agreement["rules"][CONFIRMS]) == (2, 0, 1, None, 0.0, 0.0)
    assert figures(agreement["rules"][TELLS]) == (3, 1, 2, 1.0, 0.5, 0.4)
    assert figures(agreement["overall"]) == (5, 1, 3, 1.0, 0.3333, 0.2857)
    interval = agreement["overall"]["kappa"]["interval"]
    assert interval["lower"] <= 0.2857 <= interval["upper"]
    assert agreement["rules"][CONFIRMS]["precision"]["interval"] is None
    text = _calibrate(judged, "--labels", str(labels))
    assert text.startswith(f"Agreement of the LLM judge with the person, run {judged['out']}")
    assert "1 row left blank was skipped." in text
