"""What a reader is given to read for a selection.

``label`` writes what a reader reads for a selection in
two renderings of one content: one offline page for a person
(:func:`~evenwhen.evaluation.forms.reading_page`) and a file per requirement for
a coding agent. A reader reads the page a judge reads, from the one thing that
writes it (:func:`~evenwhen.evaluation.judge_pages.page_for`): its system message,
:data:`~evenwhen.evaluation.page.SYSTEM`, and its user message, with the tools'
descriptions, what the requirement is given and nothing else. It never holds a verdict, a
scenario's or an agent version's name: each pair stands
under its digests and nothing else, so a reader's answer on a pair tests what a judge
was shown. The page of a requirement given ``RECORDING`` on a spoken episode is sent
with the recording, too large for a form to hold, so a form points to it: the one file that
page is sent with, under ``audio/`` beside the form, named by the conversation's digest
(:func:`write_recordings`). A reader hears what the judge hears, and only where the judge does.
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import AMBIGUOUS, BREACH, CANT_TELL, DID_NOT_COME_UP, NO_BREACH
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation.digests import package_requirements
from evenwhen.evaluation.judge_in_process import SYSTEM_SHA256
from evenwhen.evaluation.judge_pages import heard_of, page_for
from evenwhen.evaluation.judging_request import package_facts, rule_to_judge
from evenwhen.evaluation.page import SYSTEM, evidence_end
from evenwhen.evaluation.record_readings import GIVEN_SCHEMA
from evenwhen.evaluation.run_conversations import Held
from evenwhen.evaluation.selections import drawn_pairs
from evenwhen.evaluation.taken_rules import alone_run
from evenwhen.package.recorded import as_recorded

#: The file a coding agent reads for one requirement of a selection.
BATCH_SCHEMA = "evenwhen.reading_batch.v5"
PAGE_FILE = "labelling.html"
#: The folder of recordings beside a page that plays them.
AUDIO = "audio"


def reader_items(selection: Mapping[str, Any], package: Any,
                 conversations: Mapping[str, Held]) -> list[dict[str, Any]]:
    """Each drawn pair as a reader reads it: its digests, the requirement's
    statement, the opening every page shares, and the rest of the evidence,
    as the judge's page writes them. A pair whose page is sent with a
    recording, a requirement given ``RECORDING`` on a spoken episode, also
    holds ``recording``, where :func:`write_recordings` puts that file, relative
    to the form."""
    requirements = package_requirements(package)
    items = []
    for one in drawn_pairs(selection):
        requirement = requirements[one["requirement"]]
        held = conversations[one["conversation"]]
        opening, evidence = written(package, requirement, held)
        items.append({"conversation": one["conversation"], "requirement": one["requirement"],
                      "statement": requirement.statement, "opening": opening,
                      "evidence": evidence,
                      **({"recording": f"{AUDIO}/{one['conversation']}.wav"}
                         if requirement.recording and held.row.get("speech") else {})})
    return items


def write_recordings(out: Path, package: Any, items: Sequence[Mapping[str, Any]],
                     conversations: Mapping[str, Held]) -> list[Path]:
    """Each recording ``items`` point to, once, beneath ``out``: the file the judge's page is
    sent with (:func:`~evenwhen.evaluation.judge_pages.heard_of`), so its page's words about it stay
    true. Its name is the conversation's digest, which says nothing a reader isn't shown."""
    paths = []
    for conversation, recording in dict.fromkeys(
            (one["conversation"], one["recording"]) for one in items if "recording" in one):
        held = conversations[conversation]
        heard = heard_of(as_recorded(held.row, held.snapshots, package.tools, package.records,
                                     run=held.run, turn_silence=package.turn_silence))
        path = out / recording
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(heard.audio)
        paths.append(path)
    return paths


def _template(selection: str) -> dict[str, Any]:
    """The shape a reader answers in, a person's page saving the same."""
    return {"schema": GIVEN_SCHEMA, "selection": selection, "instructions": SYSTEM_SHA256,
            "readings": [
                {"conversation": "<its digest>", "requirement": "<its digest>", "value": BREACH,
                 "quote": "<the words that show it>"},
                {"conversation": "<its digest>", "requirement": "<its digest>", "value": BREACH,
                 "omission": "<what was left out and where it was due>"},
                {"conversation": "<its digest>", "requirement": "<its digest>",
                 "value": NO_BREACH},
                {"conversation": "<its digest>", "requirement": "<its digest>",
                 "value": DID_NOT_COME_UP, "reason": "<why, in a sentence>"},
                {"conversation": "<its digest>", "requirement": "<its digest>",
                 "value": AMBIGUOUS, "reason": "<the words with two interpretations, where they "
                                               "are, and each interpretation>"},
                {"conversation": "<its digest>", "requirement": "<its digest>",
                 "value": CANT_TELL, "reason": "<what is missing>"}]}


def batches(selection: Mapping[str, Any], items: Sequence[Mapping[str, Any]],
            ) -> list[dict[str, Any]]:
    """The form a coding agent reads: one batch for each requirement, in an order
    its digest gives, each conversation once beneath it."""
    by_requirement: dict[str, list[Mapping[str, Any]]] = {}
    for item in items:
        by_requirement.setdefault(item["requirement"], []).append(item)
    return [{"schema": BATCH_SCHEMA, "selection": selection["id"],
             "instructions": SYSTEM, "instructions_sha256": SYSTEM_SHA256,
             "requirement": {"digest": digest, "statement": mine[0]["statement"]},
             "opening": mine[0]["opening"],
             "conversations": [{"conversation": one["conversation"],
                                "evidence": one["evidence"],
                                **({"recording": one["recording"]} if "recording" in one else {})}
                               for one in mine],
             "reply": _template(selection["id"])}
            for digest, mine in sorted(by_requirement.items())]


def write_batches(out: Path, written_batches: Sequence[Mapping[str, Any]]) -> list[Path]:
    """Each batch beneath ``out``, named by where it stands alone."""
    paths = []
    for number, batch in enumerate(written_batches, start=1):
        path = out / f"requirement_{number:03d}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(batch, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        paths.append(path)
    return paths


def written(package: Any, requirement: Any, held: Held) -> tuple[str, str]:
    """What the judge's page gives of the conversation ``held`` for
    ``requirement``, in its own words: the part that names the agent and the person,
    and the rest of the evidence, the episode and what ``requirement`` is given. A
    conversation the package cannot write, such as records its ``RECORDS`` does not
    allow, is refused, naming it."""
    recorded = package.recorded(held.row, held.snapshots, held.run)
    try:
        page = page_for(rule_to_judge(requirement, alone_run(requirement, recorded).moments),
                        recorded, package_facts(package))
    except Exception as error:
        raise RefusedValue(f"{held.run}: can't build the prompt for conversation "
                           f"{held.row['episode']} with this package: {error}") from None
    return page.user[:page.prefix], page.user[page.prefix:evidence_end(page.user)]
