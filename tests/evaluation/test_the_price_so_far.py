"""The most a run is charged so far counts each prompt of a rule the judge answered once, and
not the prompt asked again because a quote in its first answer wasn't found."""
from __future__ import annotations

import json

from evenwhen.core.contracts import JUDGE_STAGE, STATUS_ACCEPTED
from evenwhen.core.json_contracts import sha256_text
from evenwhen.core.pricing import DEFAULT_RATES
from evenwhen.evaluation.page import QUOTED_AGAIN_OPENS, whole_of
from evenwhen.evaluation.price_so_far import price_so_far
from evenwhen.runs import artifacts as run_artifacts


def _answered(prompt: str) -> dict:
    return {"status": STATUS_ACCEPTED, "requirement": "confirms_first", "prompt": prompt,
            "prompt_sha256": sha256_text(prompt)}


def test_a_prompt_asked_again_for_a_quote_not_found_is_no_rule_judged(tmp_path):
    first = whole_of({"system": "Judge the rule.", "user": "<conversation/>\n", "schema": {}})
    again = whole_of({"system": "Judge the rule.", "schema": {},
                      "user": f"<conversation/>\n{QUOTED_AGAIN_OPENS} here.\n</note>\n"})
    other = whole_of({"system": "Judge the rule.", "user": "<conversation>2</conversation>\n",
                      "schema": {}})
    log = run_artifacts.call_log(tmp_path, JUDGE_STAGE)
    log.parent.mkdir(parents=True)
    log.write_text("".join(json.dumps(_answered(one)) + "\n" for one in (first, again, other)))

    assert price_so_far(tmp_path, DEFAULT_RATES, 0.1) == round(0.1 + 2 * 0.004, 6)
