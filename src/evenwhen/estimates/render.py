"""An estimate as a command prints it: the JSON's words, and the lines the operator reads."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

# A one-line JSON dump of an estimate buries the decision-bearing numbers (usd,
# calls) between multi-sentence ``note`` fields — the JSON-key-as-notification
# shape that lets a judge-call count balloon past the operator unannounced. The
# structure stays the machine surface, the JSON on stdout; this renders the human one.
#
# Deliberately generic over every estimate shape rather than one renderer per shape:
# ``tests/core/test_estimate_legibility.py`` reads its denominator from what the builders
# actually return, so a new priced component that this misses fails the gate.

# Every figure an estimate carries is shown except pricing metadata. An allowlist of
# interesting keys is how a figure goes missing (a key-pattern match silently drops
# whichever count explains where a judge-call total comes from); a denylist of
# metadata is not.
_SUPPRESSED = ("seconds_a_call", "seconds_a_call_reserved", "played_again_share",
               "calls_measured", "note", "avg_tokens_per_call", "rate_usd_per_1m_tokens",
               "token_prior_basis", "priced_from", "model", "stage", "second_pass")

#: The suppressed keys whose value is a block of metadata, not figures. A second pass's
#: figures are said apart: they rest on what it assumes.
_METADATA_BLOCKS = ("avg_tokens_per_call", "rate_usd_per_1m_tokens", "second_pass")

# What a figure stands on, its ``basis`` among the texts, is prose of a hundred
# words a stage: it stays in the JSON on stdout, and the printed view says where.


def estimate_figures(estimate: Mapping[str, Any]) -> list[tuple[str, str, float, bool]]:
    """Every figure in an estimate, as ``(kind, label, value, evenwhen_side)`` with
    ``kind`` in {"usd", "count"}. Walks the structure rather than naming fields, so a
    builder that grows a component does not silently drop out of the rendered line.

    ``evenwhen_side`` is False under an ``*_informational`` subtree — the
    agent's turns run on the operator's infrastructure and are never our spend, so
    folding them into one headline number would overstate what the operator is
    approving.

    A numeric leaf repeating an ancestor's key and value is reported once,
    unless it belongs to a block priced at its own model, which is a component
    of its own.
    """
    found: list[tuple[str, str, float, bool]] = []

    def walk(node: Any, path: tuple[str, ...], seen: frozenset) -> None:
        if not isinstance(node, Mapping):
            return
        here_seen = set(seen)
        for key, value in node.items():
            if key in _SUPPRESSED or isinstance(value, Mapping):
                continue
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                here_seen.add((str(key), float(value)))
        for key, value in node.items():
            # A suppressed key names metadata; a block filed under one of its
            # words — the counterpart's spend under its stage — is figures.
            if key in _SUPPRESSED and not (isinstance(value, Mapping)
                                           and key not in _METADATA_BLOCKS):
                continue
            here = path + (str(key),)
            if isinstance(value, Mapping):
                # A block priced at its own model is its own component. Its
                # figures are its own even where one coincides with a figure of
                # the block above — a second model judging the same sentences
                # makes the same number of calls, and printing one of them
                # would leave the other's spend unaccounted for.
                walk(value, here, frozenset() if "model" in value else frozenset(here_seen))
                continue
            label = ".".join(here)
            evenwhen_side = not any(p.endswith("_informational") for p in here)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                if (str(key), float(value)) in seen:
                    continue  # the same quantity, re-stated one level down
                if str(key) == "usd" or str(key).startswith("usd_"):
                    found.append(("usd", label, float(value), evenwhen_side))
                else:
                    found.append(("count", label, float(value), evenwhen_side))

    walk(estimate, (), frozenset())
    return found


def _count(value: float) -> str:
    """A count as the estimate holds it. A projected count is a mean over
    recorded episodes and carries its fraction; rounding it to a whole
    number would print a figure the estimate does not contain."""
    return format(value, ",.10g")


#: What the estimate's printed JSON calls a key a run's lineage keeps under another name.
_PRINTED_KEYS = {"counterpart": "simulated_user", "hearing": "audio_judge",
                 "attempts_per_episode": "attempts_per_conversation",
                 "attempted_episodes_upper_bound": "attempted_conversations_upper_bound",
                 "ceiling": "upper_bound_basis"}


def estimate_as_printed(value: Any) -> Any:
    """An estimate as a command prints it, in the words the report uses."""
    if isinstance(value, Mapping):
        return {_PRINTED_KEYS.get(key, key): (_PRINTED_KEYS.get(one, one) if key == "stage"
                                              else estimate_as_printed(one))
                for key, one in value.items()}
    if isinstance(value, (list, tuple)):
        return [estimate_as_printed(one) for one in value]
    return value


def _label_shown(label: str) -> str:
    """A figure's label as the estimate prints it, in the words the report uses."""
    return (label.replace("counterpart", "simulated_user").replace("episode", "conversation")
            .replace("hearing", "audio_judge"))


def _reserve_on_a_call(estimate: Mapping[str, Any]) -> list[str]:
    """On a spoken run, how long the likely figure and the one a budget must cover take a call
    to last, and what else the second allows for, in a line; on any other, nothing."""
    playing = estimate.get("playing") or {}
    if "transcribing" not in estimate or "seconds_a_call" not in playing:
        return []
    likely, longest = float(playing["seconds_a_call"]), float(playing["max_call_seconds"])
    reserved = float(playing.get("seconds_a_call_reserved", likely))
    measured = int(playing.get("calls_measured") or 0)
    source = ("--max-call-seconds" if likely == longest
              else f"from this package's {measured} recorded calls" if measured
              else "a typical call")
    again = float(playing.get("played_again_share", 1.0))
    return [f"  The likely figure takes each call to last {likely:g} seconds, {source}; what a "
            f"budget must cover takes {reserved:g} seconds, allows for {again:.0%} of the "
            "conversations being played again, as one that fails before the agent replies is, "
            "and for the judging's measured spread."]


def render_estimate(estimate: Mapping[str, Any]) -> str:
    """The operator-facing form of what a run costs in model calls, which ``--budget`` limits:
    the likely bill and what a
    grant must cover on the first line, the ceiling on the second, then each
    stage's figures, a line each, then two lines on what the figures are
    and where what each stands on is. Never the whole structure, and never
    the prose a figure stands on, which the JSON on stdout holds.

    The first line is ``cost_usd.usd_projected``, the likely bill, and
    ``cost_usd.usd_reserved``, the figure the grant gate reserves; the
    second, ``cost_usd.usd_at_the_token_cap``, named as the ceiling it is
    and with what it assumes: on a spoken run, which prices its transcriber,
    every attempt's call lasting ``--max-call-seconds`` besides every reply
    at its token cap. On a spoken run a line between the two says what call
    length both figures take and what else the reserve allows for
    (:func:`_reserve_on_a_call`). The first line of an estimate that states none says
    so. A second pass counts in those figures, and is said last, with what it
    assumes."""
    stated = estimate.get("cost_usd")
    if stated is None:
        lines = ["model cost: no total stated"]
    else:
        calls = ("every attempt's call lasting --max-call-seconds, and "
                 if "transcribing" in estimate else "")
        lines = [f"model cost: likely ${float(stated['usd_projected']):.4f}, and a budget must "
                 f"cover ${float(stated['usd_reserved']):.4f}: Evenwhen's model calls on your "
                 "provider keys, which --budget limits. The agent's own model calls aren't "
                 "included", *_reserve_on_a_call(estimate),
                 f"model cost upper bound: ${float(stated['usd_at_the_token_cap']):.4f}. This "
                 f"isn't a forecast, and a budget doesn't have to cover it: it assumes {calls}"
                 "every possible model call, at its model's most expensive route, with its reply "
                 "at the token limit"]
    for kind, label, value, evenwhen_side in estimate_figures(estimate):
        shown = f"${value:>10.4f}" if kind == "usd" else f"{_count(value):>11}"
        note = "" if evenwhen_side else "   (the agent's side: your key pays)"
        lines.append(f"  {shown}  {_label_shown(label)}{note}")
    lines.append("  In the JSON, the likely cost is estimate.cost_usd.usd_projected, what a "
                 "budget must cover is estimate.cost_usd.usd_reserved and the upper bound is "
                 "estimate.cost_usd.usd_at_the_token_cap.")
    lines.append("  Each stage's basis and spread_basis, which explain each figure, are in the "
                 "full estimate: the JSON on stdout.")
    second_pass = estimate.get("second_pass")
    if second_pass is not None:
        every = float(second_pass["usd_every_prompt_flagged"])
        lines.append(f"second pass: likely ${float(second_pass['usd']):.4f} by "
                     f"{second_pass['model']}, ${every:.4f} if every prompt gets a flag. The "
                     "figures above include the likely cost. Its flags aren't known yet, so it's "
                     "priced again under the same budget once they are, and skipped with a "
                     f"warning if it doesn't fit. It assumes {second_pass['assumes']}.")
    return "\n".join(lines)
