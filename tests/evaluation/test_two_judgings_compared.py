"""Two judgings of one recorded run compared (`compare --paired` on two reports of the same run),
and a comparison of two runs on different models saying so first.

The fixture is a recorded run of the retail desk judged by openai/gpt-6-luna and its flags read
again by openai/gpt-6.1-terra. What each side flagged is read here from the two reports directly,
and the comparison must name exactly those pairs."""
from __future__ import annotations

import contextlib
import io
import json
import shutil
from pathlib import Path

import lab_command
from evenwhen.evaluation.comparison_text import render_comparison
from evenwhen.evaluation.report_comparison import compare_runs

RUN = Path(__file__).resolve().parents[1] / "fixtures" / "two_judgings"
LUNA = RUN / "report.json"
TERRA = RUN / "report.openai%2Fgpt-6.1-terra+reasoning-high+selection-bde014067faa.json"


def _said(*argv: str) -> tuple[object, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = lab_command.main(list(argv))
        except SystemExit as exited:
            code = exited.code
    return code, out.getvalue(), err.getvalue()


def _flagged_by_one(first: Path, second: Path) -> dict[str, set[tuple[str, str]]]:
    """Each pair, conversation and rule, both reports decided and only one flagged, by side."""
    def outcomes(path: Path) -> dict[tuple[str, str], str]:
        report = json.loads(path.read_text())
        return {(one["conversation_id"], row["requirement"]): row["outcome"]
                for one in report["conversations"] for row in one["requirements"]
                if row.get("outcome") is not None}

    mine, theirs = outcomes(first), outcomes(second)
    both = mine.keys() & theirs.keys()
    return {"left": {key for key in both if mine[key] == "breach" != theirs[key]},
            "right": {key for key in both if theirs[key] == "breach" != mine[key]}}


def _named(comparison: dict, side: str) -> set[tuple[str, str]]:
    return {(one["conversation_id"], one["requirement"])
            for one in comparison[f"only_the_{side}_flagged"]}


def test_the_comparison_names_every_flag_one_judging_raised_and_the_other_did_not():
    expected = _flagged_by_one(LUNA, TERRA)
    assert expected["left"] and not expected["right"]
    code, out, err = _said("compare", "--paired", str(LUNA), str(TERRA), "--json")
    assert code in (0, None), err
    comparison = json.loads(out)
    assert comparison["schema"] == "evenwhen.judgings_compared.v1"
    assert (comparison["left"]["judged_by"], comparison["right"]["judged_by"]) == (
        "openai/gpt-6-luna reasoning at high", "openai/gpt-6.1-terra reasoning at high")
    assert {side: _named(comparison, side) for side in ("left", "right")} == expected
    for pair in comparison["only_the_left_flagged"]:
        assert pair["left"]["outcome"] == "breach" and pair["left"]["flags"][0]["why"]
        assert pair["right"]["outcome"] != "breach"
    code, out, err = _said("compare", "--paired", str(TERRA), str(LUNA), "--json")
    assert code in (0, None), err
    assert _named(json.loads(out), "right") == expected["left"]


def test_the_printed_comparison_names_each_pair_with_both_judges_reasons():
    code, out, err = _said("compare", "--paired", str(LUNA), str(TERRA))
    assert code in (0, None), err
    assert out.startswith("# Two judgings of one run")
    assert "by openai/gpt-6-luna reasoning at high" in out.split("\n\n")[1]
    rows = out[out.index("## Flagged on the left only"):out.index("## Flagged on the right only")]
    report = json.loads(LUNA.read_text())
    whys = {(one["conversation_id"], row["requirement"]): row["flags"][0].get("why", "")
            for one in report["conversations"] for row in one["requirements"] if row["flags"]}
    for conversation, rule in _flagged_by_one(LUNA, TERRA)["left"]:
        [line] = [line for line in rows.splitlines() if f"| {rule} |" in line
                  and conversation in line]
        assert " ".join(whys[(conversation, rule)].split()) in line
    assert "## Flagged on the right only\n\nNone." in out


def test_the_two_reports_side_by_side_say_first_that_their_judges_differ():
    luna, terra = (json.loads(path.read_text()) for path in (LUNA, TERRA))
    comparison = compare_runs(luna, terra)
    assert comparison["models_differ"] == [{
        "stage": "judge", "left": "openai/gpt-6-luna reasoning at high",
        "right": "openai/gpt-6.1-terra reasoning at high"}]
    assert render_comparison(comparison).split("\n\n")[1] == (
        "Not like for like: these were judged on different models. The judge is "
        "openai/gpt-6-luna reasoning at high on the left and openai/gpt-6.1-terra reasoning at "
        "high on the right. A difference below may come from the models rather than the agent.")
    assert compare_runs(luna, luna)["models_differ"] == []
    assert "Not like for like" not in render_comparison(compare_runs(luna, luna))


def test_two_runs_judged_on_different_models_are_refused_naming_the_models(tmp_path):
    other = tmp_path / "judged_by_another"
    shutil.copytree(RUN, other)
    report = json.loads(LUNA.read_text())
    report["run"]["run_id"] = "another-run"
    for row in [*report["cost"]["models"], *report["judgings"]]:
        if row.get("stage", "judge") == "judge":
            row.update({"model": "openai/gpt-6.1-terra"} if "stage" in row
                       else {"judge_model": "openai/gpt-6.1-terra"})
    (other / "report.json").write_text(json.dumps(report))
    lineage = json.loads((RUN / "lineage.json").read_text())
    (other / "lineage.json").write_text(json.dumps({**lineage, "run_id": "another-run"}))
    for argv in (("compare", str(RUN), str(other)), ("compare", "--paired", str(RUN), str(other))):
        code, out, err = _said(*argv)
        assert code not in (0, None) and out == ""
        first, second = [line for line in err.splitlines() if not line.startswith("note: ")][:2]
        assert first == ("error: These runs ran on different models, so they aren't like for like "
                         "and can't be combined:")
        assert second == (f"- the judge: openai/gpt-6-luna reasoning at high for {RUN}; "
                          f"openai/gpt-6.1-terra reasoning at high for {other}")
