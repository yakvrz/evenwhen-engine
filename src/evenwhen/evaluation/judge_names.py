"""The names a judging model goes by: the seat a reason names it in, and the model with the
effort it reasons at."""
from __future__ import annotations

from evenwhen.core.contracts import NO_REASONING

#: The seats a page is asked in, as a reason names the model in each.
THE_JUDGE = "the LLM judge"
THE_BRIEF_CHECK = "the brief check"
THE_HEARING_JUDGE = "the audio judge"


def judge_name(model: str, reasoning_effort: str = NO_REASONING) -> str:
    """A judging model by name: its model, and the effort it reasons at where
    it reasons. A judge is both, so two efforts of one model are two
    judges."""
    return (model if reasoning_effort == NO_REASONING
            else f"{model} reasoning at {reasoning_effort}")


#: Who answered the pages answered from a file, where the operator names no
#: one.
ANSWERED_BY = "answered"
