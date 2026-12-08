"""The estimate is read before anything is spent, so it has to be readable: no serialized
structure on stderr, and ``--estimate`` prints each stage's likely cost and high figure, their
totals and what the high figure is, in words and with no field names. The whole estimate is
printed only with ``--json``."""
from __future__ import annotations

import ast
import re
from pathlib import Path

from evenwhen.estimates import render

SRC = Path(__file__).resolve().parents[2] / "src" / "evenwhen"

# -- rule 1: the human channel carries no serialized structure -------------------------


def _stderr_prints() -> list[tuple[str, int, str]]:
    """Every ``print(..., file=sys.stderr)`` in src/, with its message source."""
    out = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "print" and node.args):
                continue
            if not any(kw.arg == "file" and "stderr" in ast.unparse(kw.value)
                       for kw in node.keywords):
                continue
            out.append((str(path), node.lineno, ast.unparse(node.args[0])))
    return out


def test_the_human_channel_sweep_has_a_denominator():
    """Vacuity guard: if the AST walk stopped finding stderr prints, the rule below
    would pass by having nothing to check."""
    sites = _stderr_prints()
    assert len(sites) >= 15, (
        f"only {len(sites)} print(..., file=sys.stderr) sites found in {SRC} — the "
        "sweep is not seeing the human channel it claims to measure")


def test_no_serialized_structure_on_the_human_channel():
    offenders = [(p, line, src) for p, line, src in _stderr_prints()
                 if "json.dumps" in src]
    assert not offenders, (
        "stderr is where the operator reads a number before approving spend; a "
        "json.dumps of the whole structure is not readable there. Render the "
        "figures (render.render_estimate is the one for estimates) and leave the "
        "structure to --json:\n"
        + "\n".join(f"  {p}:{line}  {src[:90]}" for p, line, src in offenders))


# -- what --estimate prints ----------------------------------------------------------------


def _stage(usd: float, reserved: float) -> dict:
    return {"usd": usd, "usd_reserved": reserved, "basis": "a hundred words of what it rests on"}


_JUDGED = {"conversations": 2, "playing": _stage(0.009, 0.0235),
           "judging": _stage(0.0026, 0.0049), "second_pass": _stage(0.0099, 0.0298),
           "cost_usd": {"usd_projected": 0.0215, "usd_reserved": 0.0582}}


def _rows(rendered: str) -> dict[str, tuple[str, str]]:
    """Each row of the table: its stage, and its likely and high figures."""
    return {line.rsplit(None, 2)[0].strip(): tuple(line.split()[-2:])
            for line in rendered.splitlines() if line.startswith("  ") and "$" in line}


def test_it_prints_each_stage_and_the_total_likely_and_high():
    rendered = render.render_estimate(_JUDGED, verb="play")
    assert rendered.splitlines()[0] == "2 conversations to play"
    assert _rows(rendered) == {"playing": ("$0.0090", "$0.0235"),
                               "judging": ("$0.0026", "$0.0049"),
                               "second pass": ("$0.0099", "$0.0298"),
                               "total": ("$0.0215", "$0.0582")}


def test_it_names_no_field_and_prints_no_basis():
    rendered = render.render_estimate(_JUDGED, verb="play")
    assert not re.search(r"\w_\w|\w\.\w+_", rendered.replace("--max-cost", "")), rendered
    assert "a hundred words" not in rendered


def test_its_last_line_says_what_the_high_figure_allows_for_and_what_max_cost_must_be():
    last = render.render_estimate(_JUDGED, verb="play").splitlines()[-1]
    assert "9 in 10 recorded runs" in last
    assert "twice the likely number of flags in the second pass" in last
    assert "--max-cost must be at least the high figure" in last
    unjudged = {key: value for key, value in _JUDGED.items() if key != "second_pass"}
    assert "flags" not in render.render_estimate(unjudged, verb="play")


def test_a_call_names_its_transcriber_and_what_its_high_figure_allows_for():
    spoken = {**_JUDGED, "transcribing": _stage(0.001, 0.002)}
    rendered = render.render_estimate(spoken, verb="play")
    assert _rows(rendered)["transcribing"] == ("$0.0010", "$0.0020")
    assert "longer calls and conversations played again" in rendered.splitlines()[-1]


def test_a_resumed_runs_judging_of_what_it_played_counts_in_its_judging():
    resumed = {**_JUDGED, "played": {"judging": _stage(0.001, 0.002)}}
    assert _rows(render.render_estimate(resumed, verb="play"))["judging"] == ("$0.0036",
                                                                              "$0.0069")


def test_judging_counts_the_conversations_it_judges():
    judged = {key: value for key, value in _JUDGED.items() if key != "playing"}
    assert render.render_estimate(judged, verb="judge").splitlines()[0] == (
        "2 conversations to judge")
