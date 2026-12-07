"""No sentence of a prompt Evenwhen writes reaches what the developer's side writes.

The judge and the simulated user write their prompts behind their interfaces, and keep the
record of each call with its prompt, and their saved answers, beside the run. Everything else the
engine writes is the developer's side's: the run's other files, the report and its rendering, the
results page, the export, the page a person confirms flags on, the causes page and what the
estimates print. The scripted order desk is played and judged, judged again, its results page
written, the run exported, its flags page written, a flag marked false and the causes page
written, and the run and its judging estimated; none of those files holds a sentence of any
prompt constant of the modules that write the prompts, read from the modules themselves so the
list stays true when a prompt changes.
"""
from __future__ import annotations

import ast
import contextlib
import io
import re
from pathlib import Path

import lab_command
import order_desk_run as desk
from evenwhen.core.contracts import DEFAULT_JUDGE_MODEL
from scripted_models import judging_models
from test_judge_boundary import JUDGE_SIDE
from tree import SRC

#: The modules behind the simulated user's interface that write its prompt, beside the judge's.
SIMULATED_USER_SIDE = ("episodes/model_prompt.py", "episodes/model_simulated_user.py")

#: The files of a run the judge and the simulated user keep for themselves, by their paths in it.
THEIR_OWN = re.compile(r"^(call_logs/.*|answers\.json|\.answers\.jsonl|prompts\.jsonl)$")

#: How many words a part of a prompt constant needs to count as one of its sentences, so a label
#: or a heading alone, which a report may name, is no sentence.
WORDS = 6


def _constants(source: str) -> list[str]:
    """Every text a module's top level assigns, each piece of a formatted one apart."""
    found = []
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None:
            found += [one.value for one in ast.walk(node.value)
                      if isinstance(one, ast.Constant) and isinstance(one.value, str)]
    return found


def prompt_sentences() -> set[str]:
    """Each sentence of the prompt constants of the modules that write a prompt: every part of
    a constant between sentence ends, line breaks, tags and the places it is filled in, of at
    least :data:`WORDS` words, its spacing folded."""
    sentences = set()
    for relative in (*JUDGE_SIDE, *SIMULATED_USER_SIDE):
        for text in _constants((SRC / relative).read_text(encoding="utf-8")):
            for part in re.split(r"(?<=[.!?:;])\s+|\n|<[^>]*>|\{[^}]*\}", text):
                words = part.split()
                if len(words) >= WORDS and sum(word.isalpha() for word in words) >= WORDS - 2:
                    sentences.add(" ".join(words))
    return sentences


def _ran(argv: list[str], printed: Path | None = None) -> None:
    """Run the command line on ``argv``, and write what it printed at ``printed``, where
    given."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            code = lab_command.main(argv)
        except SystemExit as exited:
            code = exited.code
    assert code in (0, None), (argv, out.getvalue())
    if printed is not None:
        printed.write_text(out.getvalue(), encoding="utf-8")


def written_by_the_developers_side(tmp_path: Path) -> list[Path]:
    """The scripted order desk played and judged, judged again, its results page written, the
    run exported, its flags page written, a flag marked false, its causes page written, and the
    run and its judging estimated: every file of all that the developer's side wrote, and what
    the estimates printed."""
    out = desk.runs_of(tmp_path) / "judged"
    played = desk.run(tmp_path, out)
    with judging_models(lambda args, model, role: desk.judge()):
        _ran(["judge", "--package", str(played["package"]), "--run", str(out),
              "--max-parallelism", "1", "--env-file", str(tmp_path / "absent.env"),
              "--brief-check-model", "none", "--second-pass-model", "none"])
    _ran(["report", str(out), "--out", str(tmp_path / "results")])
    _ran(["export", str(out), "--out", str(tmp_path / "record"), "--package",
          str(played["package"])])
    package = str(played["package"])
    _ran(["label", "--package", package, "--run", str(out), "--out", str(tmp_path / "flags"),
          "--flags"])
    flag = next(row for episode in desk.report(out)["conversations"]
                for row in episode["requirements"]
                if row["outcome"] == "breach" and row["decided_by"] != "code")
    episode = next(one["conversation_id"] for one in desk.report(out)["conversations"]
                   if flag in one["requirements"])
    _ran(["label", "--package", package, "--run", str(out), "--conversation", str(episode),
          "--rule", flag["requirement"], "--mark", "false", "--by", "Ana Silva"])
    pages = tmp_path / "pages"
    pages.mkdir()
    _ran(["calibrate", "--package", package, "--run", str(out), "--causes-page",
          str(pages / "causes.html")])
    _ran(["judge", "--package", package, "--run", str(out), "--judge-model", DEFAULT_JUDGE_MODEL,
          "--estimate", "--env-file", str(tmp_path / "absent.env")], pages / "judge_estimate.txt")
    _ran(["run", "--package", package, "--agent-version", "desk-v1", "--out-dir",
          str(tmp_path / "unplayed"), "--estimate", "--env-file", str(tmp_path / "absent.env")],
         pages / "run_estimate.txt")
    run_files = [path for path in out.rglob("*")
                 if path.is_file() and not THEIR_OWN.match(path.relative_to(out).as_posix())]
    return [*run_files, *(path for folder in ("results", "record", "flags", "pages")
                          for path in (tmp_path / folder).rglob("*") if path.is_file())]


def holding_a_prompt(files: list[Path], sentences: set[str]) -> dict[str, list[str]]:
    """Each of ``files`` that holds one of ``sentences``, its spacing folded, with those it
    holds."""
    found = {}
    for path in files:
        try:
            text = " ".join(path.read_text(encoding="utf-8").split())
        except UnicodeDecodeError:
            continue
        text = text.replace("\\n", " ").replace('\\"', '"')
        held = sorted(one for one in sentences if one in text)
        if held:
            found[str(path)] = held
    return found


def test_the_list_of_sentences_is_read_from_the_prompts():
    from evenwhen.episodes.model_prompt import OPENING
    from evenwhen.evaluation.page import SYSTEM
    sentences = prompt_sentences()
    assert len(sentences) > 50
    assert any(one in " ".join(SYSTEM.split()) for one in sentences)
    assert " ".join(OPENING.split()[4:]) in sentences


def test_nothing_the_developers_side_writes_holds_a_sentence_of_a_prompt(tmp_path, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES",
                       "scripted-customer=0.2,0.02,0.9;scripted-judge=0.2,0.02,1.2")
    files = written_by_the_developers_side(tmp_path)
    assert any(path.name == "check.py" for path in files)
    assert {"flags.html", "causes.html", "judge_estimate.txt", "run_estimate.txt"} <= {
        path.name for path in files}
    causes = next(path for path in files if path.name == "causes.html")
    assert "Disagreement 1 of" in causes.read_text(encoding="utf-8")
    priced = next(path for path in files if path.name == "judge_estimate.txt")
    assert re.search(r"^\s*[1-9][\d,]*\s+judging\.calls$", priced.read_text(encoding="utf-8"),
                     re.MULTILINE)
    assert holding_a_prompt(files, prompt_sentences()) == {}


def test_the_check_finds_a_sentence_of_a_prompt_put_back(tmp_path):
    from evenwhen.evaluation.page import SYSTEM
    written = tmp_path / "report.md"
    written.write_text(f"# Results\n\n{SYSTEM}\n", encoding="utf-8")
    assert holding_a_prompt([written], prompt_sentences())
