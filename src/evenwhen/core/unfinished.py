"""How a run that stopped short of its report can be finished from the files it left."""
from __future__ import annotations

from dataclasses import dataclass

#: How a run is finished: resuming it plays the conversations it didn't play and judges it;
#: judging it judges the conversations it holds, all of them recorded. A run resumed with every
#: conversation recorded and none judged is judged where the resume asks to finish it
#: (:attr:`~evenwhen.jobs.play_settings.PlaySettings.finish`).
BY_RESUMING, BY_JUDGING = "resuming", "judging"
#: What stopped a run whose judging a refusal stopped once its conversations were recorded, as
#: where a judging model's provider failed or the package's code faulted on a prompt.
REFUSED = "refused"


@dataclass(frozen=True)
class Unfinished:
    """A run that stopped short of its report, and can be finished from its files: what stopped
    it, ``stopped_by``, by the key its run summary records the stop under (``deadline``,
    ``price_limit``, ``cancelled``, ``unreachable``, ``no_spans``), ``budget`` where a judging
    stopped at what its grant had left, or :data:`REFUSED`; how it is finished, ``finished_by``,
    :data:`BY_RESUMING` or :data:`BY_JUDGING`; and whether the resume that finishes it must allow no
    spans (:attr:`~evenwhen.jobs.play_settings.PlaySettings.allow_no_spans`), as for a run that
    stopped because no span from its agent reached it, which a resume refuses otherwise."""

    stopped_by: str
    finished_by: str
    allow_no_spans: bool = False
