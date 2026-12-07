"""Scripted judging models, put in place of the ones the command line reaches.

``judging_models(choose)`` has the command line's model clients give, for every judging model,
what ``choose(asked, model, role)`` returns: ``asked`` with the ``second_pass_model`` it is, where
it is the second pass's, and its ``judge_reasoning_effort``; ``model`` its name; and ``role`` the
prefix of its flags. The simulated user's model is reached as it is.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any
from unittest import mock

from evenwhen.core.contracts import BRIEF_CHECK_STAGE, COUNTERPART_STAGE, HEARING_STAGE, JUDGE_STAGE
from evenwhen.core.model_clients import SECOND_PASS_STAGE, TextModel
from evenwhen.evaluation.page_moments import MOMENT_HEADING
from evenwhen.jobs.direct_clients import DirectClients
from evenwhen.jobs.models import AUDIO_JUDGE, BRIEF_CHECK, JUDGE
from evenwhen.package.page_labels import MOMENTS

ROLE = {JUDGE_STAGE: JUDGE, SECOND_PASS_STAGE: JUDGE, BRIEF_CHECK_STAGE: BRIEF_CHECK,
        HEARING_STAGE: AUDIO_JUDGE}

_DIRECT = DirectClients.text


def judged_by(choose: Callable[[Any, str, str], Any]) -> Callable[..., Any]:
    """A ``DirectClients.text`` that gives each judging model what ``choose`` returns."""
    def text(self: DirectClients, stage: str, model: TextModel) -> Any:
        if stage == COUNTERPART_STAGE:
            return _DIRECT(self, stage, model)
        asked = SimpleNamespace(
            second_pass_model=model.model if stage == SECOND_PASS_STAGE else None,
            judge_reasoning_effort=model.reasoning_effort)
        return choose(asked, model.model, ROLE[stage])
    return text


def judging_models(choose: Callable[[Any, str, str], Any]) -> Any:
    """Patch the command line's judging models with what ``choose`` returns."""
    return mock.patch.object(DirectClients, "text", judged_by(choose))


#: A moment's heading on a prompt, at the start of a line of what it states.
_MOMENT_HEADING = re.compile(r"^" + re.escape(MOMENT_HEADING).replace(r"\{number\}", r"\d+"),
                             re.MULTILINE)


def moments_stated(user: str) -> int:
    """How many moments a prompt states, from its user message, as a scripted judge reads it:
    the headings under :data:`~evenwhen.package.page_labels.MOMENTS`, none where it gives
    none."""
    opens = f'<given label="{MOMENTS}">\n'
    if opens not in user:
        return 0
    block = user[user.index(opens) + len(opens):]
    return len(_MOMENT_HEADING.findall(block[:block.index("\n</given>")]))
