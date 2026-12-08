"""The maintainers' scripts under ``scripts/`` import and answer ``--help``,
so one that names something the product no longer holds is caught here and
not the next time someone reaches for it."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


@pytest.mark.parametrize("script", sorted(SCRIPTS.glob("*.py")), ids=lambda path: path.name)
def test_a_script_imports_and_answers_help(script):
    answered = subprocess.run([sys.executable, str(script), "--help"], capture_output=True,
                              text=True, timeout=60)
    assert "Traceback" not in answered.stderr, answered.stderr
    assert answered.returncode in (0, 2), answered.stderr
    assert (answered.stdout + answered.stderr).strip()


def test_the_survey_rows_script_reads_a_run_with_no_lineage(tmp_path):
    answered = subprocess.run([sys.executable, str(SCRIPTS / "survey-rows.py"), str(tmp_path)],
                              capture_output=True, text=True, timeout=60)
    assert answered.returncode == 1 and "holds no lineage.json" in answered.stderr


def test_the_survey_rows_script_adds_a_played_runs_rows(tmp_path):
    import order_desk_run

    order_desk_run.run(tmp_path, tmp_path / "run")
    run_id = json.loads((tmp_path / "run" / "lineage.json").read_text())["run_id"]
    survey = tmp_path / "survey.json"
    survey.write_text(json.dumps({"token_rows": [[run_id, "judge", 1, 1.0, 0.0, 1.0]],
                                  "episode_rows": [], "cold_cache_rows": [],
                                  "spread_rows": []}))
    # The run's models are priced as a run of them would be: from the rates
    # the environment names.
    rates = {**os.environ, "EVENWHEN_MODEL_RATES":
             "scripted-customer=0.2,0.02,0.9; scripted-judge=0.2,0.02,0.9"}
    answered = subprocess.run([sys.executable, str(SCRIPTS / "survey-rows.py"),
                               str(tmp_path / "run"), "--survey", str(survey)],
                              capture_output=True, text=True, timeout=60, env=rates)
    assert answered.returncode == 0, answered.stderr
    tables = json.loads(survey.read_text())
    assert [1.0, 0.0, 1.0] not in [row[3:] for row in tables["token_rows"]]
    assert {row[0] for row in tables["token_rows"]} == {run_id}
    assert "simulated_user" in {row[1] for row in tables["token_rows"]}
    assert [row[0] for row in tables["episode_rows"]] == [run_id]


def test_the_counterpart_script_lists_each_message_and_counts_those_that_follow_the_brief(
        tmp_path):
    import order_desk_run

    order_desk_run.run(tmp_path, tmp_path / "run")
    script = str(SCRIPTS / "counterpart-messages.py")
    listed = subprocess.run([sys.executable, script, "items", str(tmp_path / "run")],
                            capture_output=True, text=True, timeout=60)
    assert listed.returncode == 0, listed.stderr
    items = json.loads(listed.stdout)["items"]
    assert items and {"id", "about", "message", "given", "transcript"} <= set(items[0])
    answers = [{"id": items[0]["id"], "answer": "no"},
               {"id": items[1]["id"], "answer": "yes"},
               {"id": items[2]["id"], "answer": "cannot tell", "reason": "It does not show."}]
    (tmp_path / "items.json").write_text(listed.stdout)
    (tmp_path / "answers.json").write_text(json.dumps({"answers": answers}))
    scored = subprocess.run([sys.executable, script, "score", str(tmp_path / "items.json"),
                             str(tmp_path / "answers.json")], capture_output=True, text=True,
                            timeout=60)
    assert scored.returncode == 0, scored.stderr
    assert "1 of 2 answered message(s) follow the brief." in scored.stdout
    assert f"{items[0]['about']} in {items[0]['episode']} does not follow" in scored.stdout
    assert "could not tell: It does not show." in scored.stdout
