"""What of the judge's protocol a verdict carries onto the developer's machine: the version
of the text a judge's answer was given under, the verdict of an answer moment by moment, and an
ambiguous answer's readings. How a page asks the judge and how its reply is read back is on
Evenwhen's side (`evaluation/judge_reply.py`).
"""
from __future__ import annotations

from dataclasses import dataclass

from evenwhen.core.quotes import Quote

#: The verdict of a reply that answers moment by moment.
EACH_MOMENT = "each moment"

#: The version of the text a model is asked in: this protocol and the pages
#: written on it (`evaluation/page.py` and the `evaluation/page_*.py` modules).
#: Every kept answer carries the version it was given under, and an answer
#: given under other words is never taken for one given under these.
PROTOCOL_VERSION = "evenwhen.prompt.judge.v49"


@dataclass(frozen=True)
class Ambiguous:
    """A reply saying the requirement, or a text the verdict rests on, reads
    two ways that decide it differently: each reading, the one under which
    the agent broke the requirement first, and the quote of the words that
    bear them."""

    readings: tuple[str, ...]
    quote: Quote
