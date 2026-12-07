"""The words a package is written in, and the line it imports them by.

    from evenwhen.authoring import check, conversation, judge, records, requirement

A requirement is written with ``requirement``, ``check``, ``judge``,
``cant_tell``, ``records`` and ``changes`` (`words.py`), reading ``conversation``
(`conversation.py`), and giving each document its statement
names, declared with ``reference``, ``INSTRUCTIONS`` where what the operator
told the agent is evidence it needs, and ``RECORDING`` where the audio judge judges
a spoken conversation's recording; a scenario with ``scenario`` and
``brief`` (`scenario.py`),
which also renders what the simulated user is shown of it. ``standard`` takes ready-made rules
from a standard Evenwhen publishes, each of which becomes one of the package's requirements, and
``metric`` declares a quality metric in ``metrics.py`` (`words.py`). ``Message``,
``Response`` and ``Conversation`` are the types of what ``conversation`` holds, for a helper's
``isinstance`` and annotations; ``unrecorded`` and ``noted`` say what a check keeps as its
evidence (`reading.py`).
`values.py` types the package's values by its schemas and writes a value as a
prompt shows it, and `reading.py` holds the reading a requirement's run is
under. `reply.py` holds what ``agent.py``'s ``reply`` returns, and the common
way to write it; `voice.py` the voice endpoint ``agent.py``'s ``speaks``
declares.

Layer 2, and it imports nothing of Evenwhen's own: what an author writes
stands on its own, so a package can be written and read without the loader it
is later run through.
"""
from typing import Any

from evenwhen.authoring.conversation import Conversation, Message, Response, conversation
from evenwhen.authoring.reading import noted, unrecorded
from evenwhen.authoring.reply import Reply, chat_endpoint
from evenwhen.authoring.scenario import brief, scenario
from evenwhen.authoring.voice import voice_endpoint
from evenwhen.authoring.words import (
    INSTRUCTIONS,
    RECORDING,
    cant_tell,
    changes,
    check,
    judge,
    metric,
    records,
    reference,
    requirement,
    standard,
)

__all__ = [
    "INSTRUCTIONS",
    "RECORDING",
    "Conversation",
    "Message",
    "Reply",
    "Response",
    "brief",
    "cant_tell",
    "changes",
    "chat_endpoint",
    "check",
    "conversation",
    "judge",
    "metric",
    "noted",
    "records",
    "reference",
    "requirement",
    "scenario",
    "standard",
    "unrecorded",
    "voice_endpoint",
]


def __getattr__(name: str) -> Any:
    """Refuse ``TOOL_DESCRIPTIONS`` in plain words where a package names it: every prompt holds
    the tools' descriptions, so there is nothing to give a requirement."""
    if name == "TOOL_DESCRIPTIONS":
        raise ImportError("TOOL_DESCRIPTIONS can't be given to a rule, because every prompt "
                          "already includes the tools' descriptions. Remove it from the import "
                          "and from given=(...)")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
