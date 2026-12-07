"""The built-in measures of a call as a report names and pools them: each figure, by its path in
a conversation's measures, with its unit; which are lists; the deciles a report gives of each; and
the refusal of a run whose spoken conversations were recorded under a schema the measures don't
read. The measures themselves are computed from the recording on Evenwhen's side
(`package/speech_measures.py`).
"""
from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import EPISODE_SCHEMA, EPISODE_SCHEMAS_READ
from evenwhen.core.refusal import RefusedValue

#: Each built-in metric, by its path in an episode's measures, with the unit a
#: report gives it in.
FIGURES: tuple[tuple[str, str], ...] = (
    ("response_latency", "seconds"),
    ("talk_over.responses", "responses"),
    ("talk_over.seconds", "seconds"),
    ("barge_in.seconds", "seconds"),
    ("barge_in.spoken_through", "messages"),
    ("longest_silence", "seconds"),
    ("silence_share", "share of the speech span"),
    ("talk_share", "share of the speech"),
    ("speech_rate.agent", "words a minute"),
    ("speech_rate.simulated_user", "words a minute"),
    ("first_response", "seconds"),
    ("duration", "seconds"),
    ("simulated_user_transcript_error", "word error rate"),
    ("agent_transcript_error", "word error rate"),
    ("agent_words_missing", "words"),
    ("loudness.agent.median", "dBFS"),
    ("loudness.agent.spread", "dB"),
    ("loudness.simulated_user.median", "dBFS"),
    ("loudness.simulated_user.spread", "dB"),
    ("clipping.agent", "share of samples"),
    ("clipping.simulated_user", "share of samples"),
    ("dropouts.agent", "dropouts"),
)
#: The figures whose value on an episode is a list, every item of which is
#: pooled.
LISTS = frozenset({"response_latency", "barge_in.seconds"})



def refuse_stale(rows: Sequence[Mapping[str, Any]], where: str | Path) -> None:
    """Refuse a run's episodes, ``rows``, read from ``where``, where a
    spoken one was recorded under a schema
    :data:`~evenwhen.core.contracts.EPISODE_SCHEMAS_READ` does not hold: its speech record is
    not the one the metrics read, so the run is stale and is played again."""
    found = sorted({str(row.get("schema")) for row in rows if row.get("speech")}
                   - EPISODE_SCHEMAS_READ)
    if found:
        raise RefusedValue(f"{where} has spoken conversations recorded under {', '.join(found)}, "
                           f"but this version of Evenwhen reads {EPISODE_SCHEMA}. The run is out "
                           "of date, so play it again")


def deciles(values: Sequence[float]) -> list[float]:
    """The nine deciles of ``values``, each interpolated linearly between the
    two values nearest it; of one value, that value."""
    if len(values) == 1:
        return [values[0]] * 9
    return statistics.quantiles(values, n=10, method="inclusive")
