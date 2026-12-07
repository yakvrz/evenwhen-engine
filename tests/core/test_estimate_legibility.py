"""The pre-spend estimate is the operator's decision point, so it has to be
readable there. The discriminator is the reader's: can they act on the figure
without opening ``src/``?

Two rules, each with its denominator read from the implementation:

1. **No serialized structure on the human channel.** The JSON on stdout is the
   machine surface; stderr is where the operator reads a number before approving
   spend, and a ``json.dumps`` of a whole estimate is one line of up to a few
   thousand characters with the decision-bearing numbers buried between
   multi-sentence ``note`` fields.
2. **Every figure a builder produces reaches the rendered line, and the
   prose each stands on stays in the JSON.** The denominator is what the
   builders actually return, so a new priced component cannot be added and
   quietly go unmentioned; a ``basis`` is a hundred words a stage, so the
   rendered line says where it is and never prints it.

Rule 2 also pins the arithmetic. A headline is the number being approved, so it
may not double-count: neither two bounds on one quantity, nor a block's
components added to the total that block already states.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from evenwhen.core.route_dialects import dialect_at
from evenwhen.estimates import playing, render
from evenwhen.evaluation.estimate_interface import PricedModel

SRC = Path(__file__).resolve().parents[2] / "src" / "evenwhen"

#: The models these tests price stand in the rate tables.
pytestmark = pytest.mark.usefixtures("tabled")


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
        "decision-bearing figures (render.render_estimate is the one for "
        "estimates) and leave the structure to the JSON on stdout:\n"
        + "\n".join(f"  {p}:{line}  {src[:90]}" for p, line, src in offenders))


# -- rule 2: every figure a builder produces reaches the rendered line -----------------

# Sampled inputs, one per estimate builder. The key set is asserted against the builders
# the playing estimate actually defines, so a new builder fails here until it is rendered and
# checked rather than silently shipping an unreadable estimate.
_SAMPLES = {
    "estimate_episodes_usd": lambda: playing.estimate_episodes_usd(
        120, counterpart=PricedModel("acme/judge-small", dialect_at("https://openrouter.ai/api/v1"), "low",
                                     700)),
}


def _builders() -> set[str]:
    return {n for n in dir(playing)
            if n.startswith("estimate_") and n.endswith("_usd")
            and callable(getattr(playing, n))}


def test_every_estimate_builder_is_sampled():
    assert _SAMPLES.keys() == _builders(), (
        "playing's estimate builders and this file's samples disagree — an "
        f"unsampled builder is an unchecked estimate: {sorted(_builders() ^ _SAMPLES.keys())}")


# Pricing metadata — the token priors, rates and prose the structure keeps and the operator
# reading a spend figure does not. Deliberately this file's own list rather than one
# the renderer exports: a denominator that shares its key patterns with the renderer moves
# with the thing it measures, so narrowing those patterns would drop a figure from the
# numerator and the denominator at once and the gate would pass over it.
#
# Leaves and blocks are listed apart, since a block holds the spend being approved and a
# leaf beside it only says how it was priced.
_METADATA_LEAVES = frozenset({"note", "token_prior_basis", "priced_from", "model", "stage"})
_METADATA_BLOCKS = frozenset({"avg_tokens_per_call", "rate_usd_per_1m_tokens"})


def _decision_leaves(node, path=()) -> list[tuple[str, str, object]]:
    """(dotted label, leaf key, value) for every figure a builder returns that is
    not pricing metadata — read from the builder's own output, nothing else."""
    out = []
    if not isinstance(node, dict):
        return out
    for key, value in node.items():
        here = path + (str(key),)
        if isinstance(value, dict):
            if key not in _METADATA_BLOCKS:
                out.extend(_decision_leaves(value, here))
            continue
        if key in _METADATA_LEAVES:
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            out.append((".".join(here), str(key), value))
    return out


def _texts(node) -> list[str]:
    """Every text a builder returns, at any depth: what its figures stand on."""
    if isinstance(node, dict):
        return [text for value in node.values() for text in _texts(value)]
    return [node] if isinstance(node, str) else []


def _rendered_labels(rendered: str) -> set[str]:
    """The label of every figure the rendered estimate prints: the word after a
    figure, whatever follows it on the line."""
    labels = set()
    for line in rendered.splitlines()[1:]:
        line = line.strip()
        if line.startswith("$") or line[:1].isdigit():
            labels.add([word for word in line.split() if word != "$"][1])
    return {label for label in labels if label}


def _is_rendered(label: str, key: str, shown: set[str]) -> bool:
    label, key = render._label_shown(label), render._label_shown(key)
    return any(s == label or s.endswith("." + key) or s == key for s in shown)


def test_every_decision_bearing_figure_reaches_the_rendered_line():
    missing = []
    for name, build in sorted(_SAMPLES.items()):
        estimate = build()
        shown = _rendered_labels(render.render_estimate(estimate))
        for label, key, value in _decision_leaves(estimate):
            if not _is_rendered(label, key, shown):
                missing.append(f"{name}: {label} ({value}) is not rendered")
    assert not missing, (
        "an estimate builder produces a decision-bearing figure the operator never "
        "sees — it exists only in the JSON on stdout:\n  " + "\n  ".join(missing))


def test_the_rendered_line_prints_no_prose_and_says_where_it_is():
    for name, build in sorted(_SAMPLES.items()):
        estimate = build()
        rendered = render.render_estimate(estimate)
        assert _texts(estimate), name
        printed = [text for text in _texts(estimate) if len(text) > 20 and text in rendered]
        assert not printed, f"{name} prints the prose its figures stand on: {printed}"
        assert rendered.splitlines()[-1].endswith("are in the full estimate: the JSON on "
                                                  "stdout."), name


def test_each_json_path_the_estimate_names_is_a_path_into_what_it_prints():
    """The run prints ``{"estimate": ...}`` on stdout, and the closing line
    names each total by its whole path there, so it is found without the
    docs."""
    import re

    for name, build in sorted(_SAMPLES.items()):
        estimate = build()
        if "cost_usd" not in estimate:
            continue
        printed = {"estimate": estimate}
        paths = re.findall(r"\bestimate(?:\.\w+)+", render.render_estimate(estimate))
        assert {path.rsplit(".", 1)[1] for path in paths} == {
            "usd_projected", "usd_reserved", "usd_at_the_token_cap"}, name
        for path in paths:
            held = printed
            for part in path.split("."):
                held = held[part]
            assert isinstance(held, (int, float)), (name, path)
