"""Every standard Evenwhen publishes, with its code, and the one a rule taken by name names."""
from __future__ import annotations

from evenwhen.standards import (
    actions,
    confidentiality,
    spoken_conversation,
    statements,
    understanding,
)
from evenwhen.standards.standard import Standard

#: Every standard Evenwhen publishes, in the order a reader meets them.
STANDARDS: tuple[Standard, ...] = (statements.STANDARD, understanding.STANDARD,
                                   actions.STANDARD, confidentiality.STANDARD,
                                   spoken_conversation.STANDARD)


def find(name: str, version: int) -> Standard | None:
    """The standard of ``name`` at ``version``; None where Evenwhen
    publishes none."""
    return next((one for one in STANDARDS if one.name == name and one.version == version),
                None)
