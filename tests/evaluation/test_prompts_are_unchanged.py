"""The text of every prompt is pinned here, whatever the words around it become.

Customer-facing wording changes freely. The judge's prompt, the brief check's prompt and the
simulated user's prompt are what a recorded measurement rests on, so a change to any of them needs a
new prompt version and a new digest here, on purpose.
"""
from __future__ import annotations

import hashlib
import json
from types import ModuleType

import pytest

from evenwhen.core import judge_protocol
from evenwhen.episodes import model_prompt
from evenwhen.evaluation import (
    judge_reply,
    page,
    page_asked_again,
    page_brief,
    page_conversation,
    page_ending,
    page_moments,
    page_recording,
    page_records,
    page_requirement,
    page_text,
    page_tools,
)

#: The sha256 of the judge's system message, whose first ten characters name it in records.
JUDGE_SYSTEM = "e75cca34ca845cd850088aed07fecb7e00a398a7a4a1d935e79145e72916cbdb"
BRIEF_CHECK_SYSTEM = "70622bda6985862da62b76e272a57b9fe27a483a60f378689c391cfae03fdc99"

#: The modules that write the judge's pages and the brief check's.
PAGE_MODULES = (page, page_asked_again, page_brief, page_conversation, page_ending, page_moments,
                page_recording, page_records, page_requirement, page_text, page_tools)

#: The sha256 of every upper-case string constant a prompt's modules hold, by name, as canonical
#: JSON.
CONSTANTS = [
    (PAGE_MODULES, "06f9f06bb7425633d4279305ad648cb3415769b0ecd96a27710c11ab58174753"),
    ((judge_protocol, judge_reply), "7ef7ff56d88ee670cd498f1ec53b9f81493046bd9de94749830d62ea851a8b7c"),
    ((model_prompt,), "f1e1f04441bc288472514934ae580830d31966a5b2f5f09accc96ccea731f119"),
]


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_the_judges_system_message_is_unchanged():
    assert _sha256(page.SYSTEM) == JUDGE_SYSTEM


def test_the_brief_checks_system_message_is_unchanged():
    assert _sha256(page.BRIEF_SYSTEM) == BRIEF_CHECK_SYSTEM


@pytest.mark.parametrize("modules, pinned", CONSTANTS,
                         ids=lambda one: one[0].__name__ if isinstance(one, tuple) else "")
def test_every_string_constant_of_a_prompt_module_is_unchanged(modules: tuple[ModuleType, ...],
                                                                pinned: str):
    held: dict[str, str] = {}
    for module in modules:
        for name, value in vars(module).items():
            if name.isupper() and isinstance(value, str):
                assert held.setdefault(name, value) == value, f"{name} differs between modules"
    assert _sha256(json.dumps(held, sort_keys=True)) == pinned
