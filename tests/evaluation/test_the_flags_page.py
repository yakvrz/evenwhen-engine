"""``label --flags --out`` writes the page a person confirms or rejects each flag on: each flag
with its rule's statement, what the judge gave back and the conversation with its tool calls,
and the ``label --mark`` command that records each mark; never the judge's prompt."""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

import order_desk_run as desk
from evenwhen.core import contracts
from evenwhen.evaluation.page import SYSTEM


@pytest.fixture
def written(tmp_path):
    """The scripted order desk played and judged, and its flags page written."""
    out = desk.runs_of(tmp_path) / "first"
    played = desk.run(tmp_path, out)
    chosen = json.loads(desk.printed(["label", "--package", str(played["package"]), "--run",
                                      str(out), "--out", str(tmp_path / "flags"), "--flags"]))
    page = (tmp_path / "flags" / "flags.html").read_text(encoding="utf-8")
    return {**played, "out": out, "chosen": chosen, "page": page}


def _flags_by_a_model(out) -> list[dict]:
    return [row for episode in desk.report(out)["conversations"]
            for row in episode["requirements"]
            if row["outcome"] == "breach" and row["decided_by"] != "code"]


def test_each_flag_is_shown_with_what_the_judge_gave_back_and_its_conversation(written):
    page, flags = written["page"], _flags_by_a_model(written["out"])
    assert written["chosen"]["pairs"] == len(flags) == page.count('<section class="card flag"')
    for row in flags:
        quote = row["flags"][0]["quote"]["words"]
        assert f"<q>{quote}</q>" in page or quote in page
    assert '<span class="who">Agent</span>' in page and "Tool call: " in page
    assert ", the judge, answered <b>breach</b>" in page


def test_the_page_holds_no_sentence_of_the_judges_prompt(written):
    page = " ".join(written["page"].split())
    assert not [line for line in SYSTEM.splitlines() if len(line.split()) >= 6
                and " ".join(line.split()) in page]


@pytest.mark.skipif(shutil.which("node") is None, reason="the page's script runs in node")
def test_the_command_the_page_gives_records_the_mark(written):
    data = json.loads(re.search(r"const theFlags=(\{.*?\});", written["page"]).group(1))
    script = re.search(r"<script>const theFlags=\{.*?\};(.*)</script>", written["page"],
                       re.S).group(1)
    run = (f"const theFlags={json.dumps(data)};{script}\n"
           "console.log(JSON.stringify(commandsOf(theFlags,['false'],'Ana Silva')));")
    [command] = json.loads(subprocess.run(["node", "-e", run], capture_output=True, text=True,
                                          check=True).stdout)
    argv = [part.strip("'") for part in re.findall(r"'[^']*'|\S+", command)][1:]
    assert desk.exited(argv) in (0, None)
    table = written["chosen"]["table"]
    [label] = [json.loads(line) for line in open(table, encoding="utf-8")
               if json.loads(line).get("reader") == "Ana Silva"]
    assert label["value"] == contracts.NO_BREACH
