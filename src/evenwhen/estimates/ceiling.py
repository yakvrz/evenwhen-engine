"""The least ceiling a run or a judging pass finishes under where its fee is what is likely and its
models cost no more than the estimate reserves for them, and the units Evenwhen's service holds
for while it serves them, by the name the estimate gives each: a reply of the simulated user's on
chat, a call, a rule the judge reads, a rule the audio judge hears with the call's recording, a
conversation's brief check and a prompt the second pass reads again."""
from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

REPLY = "simulated_user_reply"
CALL = "call"
RULE = "rule_judged"
HEARD = "rule_heard"
BRIEF_CHECK = "brief_check"
SECOND_PASS = "second_pass_prompt"


def with_the_ceiling(price: Mapping[str, Any], largest: tuple[str, float],
                     charged_usd: float) -> dict[str, Any]:
    """``price``, of a run or a judging pass, with the least ceiling the work finishes under where
    its fee is what is likely and its models cost no more than the estimate reserves for them, to
    the cent above: ``charged_usd``, what the run was charged before, the likely fee, the models'
    reserve, and ``largest``, ``(unit, usd)``, the most Evenwhen's service holds for one unit while
    it is served, the largest of the units the work issues. A unit is served once what the run is
    charged and the unit's hold fit under the ceiling, so where the work costs no more than that,
    the last unit's hold fits beside everything charged before it. The likely price alone would
    leave no room for models that cost more than is likely."""
    unit, hold = largest
    covered = float(price["fee"]["usd_likely"]) + float(price["models"]["usd_covered"])
    least = math.ceil(round((charged_usd + covered + hold) * 100, 6)) / 100
    return {**price, "charged_usd": round(charged_usd, 6), "largest_hold": unit,
            "largest_hold_usd": round(hold, 6), "least_ceiling_usd": least}
