"""How many replies the agent's turns take in a chat, from the package's
recorded runs."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from evenwhen.core import endings
from evenwhen.core.contracts import COUNTERPART_STAGE
from evenwhen.core.data import read_jsonl
from evenwhen.core.report_format import counted
from evenwhen.estimates import token_priors
from evenwhen.runs import artifacts as run_artifacts


def likely_replies(runs: Sequence[Path], max_turns: int) -> tuple[float, str]:
    """How many replies the simulated user is likely to send in a written conversation under
    ``max_turns``, and what that rests on: the mean over this package's recorded runs, ``runs``,
    of each written conversation the agent replied in (``endings.held``), each once and at most
    the replies ``max_turns`` allows, weighed against a starting figure as ``token_priors.blended``
    weighs a measurement. The starting figure is the survey's replies a conversation, at most the
    replies ``max_turns`` allows: a lower limit caps a conversation, and doesn't shorten one that
    ends sooner."""
    most = endings.most_replies(max_turns)
    surveyed = token_priors.HISTORICAL_AVG_CALLS_PER_EPISODE[COUNTERPART_STAGE]
    prior = min(surveyed, float(most))
    replies: dict[str, int] = {}
    for run in runs:
        try:
            rows = list(read_jsonl(run / run_artifacts.EPISODES))
        except (OSError, ValueError):
            continue
        for row in rows:
            if row.get("speech") is None and endings.held(row):
                conversation = str(row.get("session_id") or row.get("episode"))
                replies[conversation] = min(most, endings.simulated_user_replies(row))
    starting = (f"a starting figure of {prior:.1f}, the survey's "
                + (f"{surveyed:.1f} at most the {most} --max-turns {max_turns} allows"
                   if prior < surveyed else f"{surveyed:.1f}"))
    if not replies:
        return prior, (f"{prior:.1f} replies a conversation, {starting}: this package has no "
                       "written conversation recorded")
    mean = sum(replies.values()) / len(replies)
    likely = token_priors.blended(mean, len(replies), prior)
    return likely, (f"{likely:.1f} replies a conversation: {mean:.1f}, the mean of this "
                    f"package's {counted(len(replies), 'recorded conversation')}, each at most "
                    f"{most}, weighted against {starting} as {token_priors.PRIOR_WEIGHT_CALLS} "
                    "conversations")
