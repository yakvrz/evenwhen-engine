"""A judging model that answers later: the replies an answerer wrote to the
pages a run's requirements put to the judge, read from a file in place of a
model's.

The answers file is JSONL, one answer a line, ``{"page_sha256", "reply"}``:
the page's fingerprint, as a report's ``asked`` names it, and the reply as the
page's schema holds a model's reply to it. A reply taken from it goes the way a model's reply goes
(`evaluation/outcome.py`): the protocol reads it, its quote is looked for on
the page and its why is kept with its answer.

A page the file does not answer cannot be decided yet: :class:`Unanswered`
names it, and the requirement waits on it. The pages still unanswered are
written beside the run, ``pages.jsonl``, each ``{"page_sha256", "system",
"user", "schema"}``: its fingerprint and the page as a model is shown it,
its system message, its user message and the schema its reply must satisfy.
The trial's pages (`evaluation/trial.py`) are pages like any other. Answering
them can surface new pages: a page asked again after a reply whose quote is
not found. So judging runs in rounds until no page is pending.

A page's fingerprint is of the whole page, its system message and its reply
schema included (:attr:`~evenwhen.evaluation.page.Page.whole`), so a new
version of the protocol can give a page whose evidence and requirement are
unchanged a new fingerprint, which the file's earlier answer does not
answer. An answer counts only for the page it was given on: one given under
another prompt version is never moved to a page of this one, since that would
build a judging on a verdict of another version. Each pass keeps the replies
it read beside the run, with each page and the protocol it was written under
(`evaluation/kept_replies.py`), so :func:`orphaned` can name the file's answers to
pages of another version that this pass did not meet. The replies kept beside
a run are read here (:func:`kept_entries`), below the judging that writes them
and the calibration and validation that read them.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from evenwhen.core import logged_calls
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import JUDGE_STAGE, READABLE_ANSWERS_SCHEMAS
from evenwhen.core.data import read_json_object_or_none as read_json_or_none
from evenwhen.core.data import write_jsonl
from evenwhen.core.json_contracts import sha256_text, strict_json_loads
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation.page import parts_of, whole_of
from evenwhen.runs import artifacts as run_artifacts

_FINGERPRINT = re.compile(r"[0-9a-f]{64}")


class Unanswered(BaseException):
    """Pages the answers file does not answer yet, each whole
    (:attr:`~evenwhen.evaluation.page.Page.whole`)."""

    def __init__(self, *pages: str) -> None:
        super().__init__(", ".join(sha256_text(page) for page in pages))
        self.pages = pages


class Answers:
    """The answers file as the judge: each page's reply by its fingerprint,
    given as ``model`` gave it, read from the file at ``file``, empty where
    none is named. Every page asked is kept in ``met``, whole, by its
    fingerprint."""

    def __init__(self, replies: Mapping[str, Mapping[str, Any]], model: str,
                 file: str | Path = "") -> None:
        self.replies = dict(replies)
        self.model = model
        self.file = str(file)
        self.met: dict[str, str] = {}

    @property
    def route(self) -> str:
        """Where its replies come from, as a refusal names it: the answers
        file; empty where it names none."""
        return f"the answers file {self.file}" if self.file else ""

    def complete_with_metadata(self, user: str, *, system: str, schema: Mapping[str, Any],
                               cached_prefix: int = 0, requirement: str | None = None,
                               prefix_sha256: str | None = None,
                               heard: Any = None,
                               earlier_breakpoints: Sequence[int] = ()) -> ProviderCompletion:
        """The reply the file gives the page of ``system``, ``user`` and
        ``schema``, as a model's completion; a page it does not answer is
        :class:`Unanswered`. Nothing is cached or logged, so ``cached_prefix``,
        ``earlier_breakpoints``, ``requirement`` and ``prefix_sha256`` say nothing
        here, and a page's recording, ``heard``, is no part of its
        fingerprint: the replies kept beside a run answer a page that hears
        as they answer any other."""
        page = whole_of({"system": system, "user": user, "schema": schema})
        fingerprint = sha256_text(page)
        self.met[fingerprint] = page
        reply = self.replies.get(fingerprint)
        if reply is None:
            raise Unanswered(page)
        return ProviderCompletion(output=json.dumps(reply, ensure_ascii=False),
                                  model=self.model)

    def unmet(self) -> int:
        """How many of the file's answers answer a page the pass did not
        ask."""
        return len(self.replies.keys() - self.met)


def kept_entries(run: str | Path) -> list[dict[str, Any]]:
    """Every reply kept beside the run: those
    :data:`~evenwhen.runs.artifacts.ANSWERS` holds and those a pass wrote
    down as it was given them and has not yet written into it, one entry for
    each stage, model, protocol and page, the later standing, each under a
    schema of :data:`~evenwhen.core.contracts.READABLE_ANSWERS_SCHEMAS`. A
    line a kill cut short is passed over."""
    run = Path(run)
    held = read_json_or_none(run / run_artifacts.ANSWERS) or {}
    entries = (list(held.get("answers") or ())
               if held.get("schema") in READABLE_ANSWERS_SCHEMAS else [])
    for line in logged_calls.logged_rows(run / run_artifacts.ANSWERS_GIVEN):
        if line.get("schema") in READABLE_ANSWERS_SCHEMAS:
            entries.append({key: value for key, value in line.items() if key != "schema"})
    by_key = {(one.get("stage"), one.get("decided_by"), one.get("judge_protocol"),
               one.get("page_sha256")): one for one in entries}
    return list(by_key.values())


def kept_answers(run_dir: str | Path, judge: str, protocol: str,
                 stage: str = JUDGE_STAGE) -> dict[str, dict[str, Any]]:
    """The replies kept beside a run, by the fingerprint of the page each
    answers: those ``judge`` gave under ``protocol`` in ``stage``."""
    return {one["page_sha256"]: one for one in kept_entries(run_dir)
            if (one.get("stage"), one.get("decided_by"), one.get("judge_protocol"))
            == (stage, judge, protocol)}


def kept_pages(run: str | Path) -> dict[str, tuple[str, str]]:
    """Each page a reply is kept for beside the run, by its fingerprint: the
    protocol it was written under, and the page, whole."""
    return {one["page_sha256"]: (one["judge_protocol"], whole_of(one["page"]))
            for one in kept_entries(run)}


def orphaned(answers: Answers, earlier: Mapping[str, str]) -> list[str]:
    """The ``earlier`` pages, each whole by its fingerprint, that the file answers and the pass
    did not meet."""
    return [fingerprint for fingerprint in earlier
            if fingerprint in answers.replies and fingerprint not in answers.met]


#: One answer as a line of the file gives it: its page's fingerprint and its
#: reply.
Line = tuple[str, Mapping[str, Any]]


def answer_lines(path: str | Path) -> Iterator[tuple[int, Line | str]]:
    """Each line of the answers file at ``path`` that is not blank, by its
    number: its page's fingerprint and its reply, or, where the line is not
    ``{"page_sha256": <fingerprint>, "reply": {...}}``, why. A file not yet
    written has none."""
    if not Path(path).exists():
        return
    text = Path(path).read_text(encoding="utf-8")
    for number, line in enumerate(text.splitlines(), start=1):
        if line.strip():
            yield number, _answer_line(line)


def _answer_line(line: str) -> Line | str:
    try:
        row = strict_json_loads(line)
    except ValueError as exc:
        return f"not a JSON object: {exc}"
    if not isinstance(row, dict) or set(row) != {"prompt_sha256", "reply"}:
        return 'each line must be {"prompt_sha256": <fingerprint>, "reply": {...}} and nothing else'
    page, reply = row["prompt_sha256"], row["reply"]
    if not isinstance(page, str) or not _FINGERPRINT.fullmatch(page):
        return f"{page!r} isn't a prompt's fingerprint: 64 lowercase hexadecimal characters"
    if not isinstance(reply, dict):
        return "the reply must be one JSON object, as the prompt's schema asks"
    return page, reply


def read_answers(path: str | Path, model: str) -> Answers:
    """The answers the file at ``path`` gives, given as ``model`` gave them.
    A line :func:`answer_lines` reads no answer from is refused, naming it,
    and so is a page answered twice; a blank line is no answer, and a file
    not yet written answers nothing."""
    replies: dict[str, Mapping[str, Any]] = {}
    lines: dict[str, int] = {}
    for number, held in answer_lines(path):
        where = f"{path}:{number}"
        if isinstance(held, str):
            raise RefusedValue(f"{where}: {held}")
        page, reply = held
        if page in replies:
            raise RefusedValue(f"{where}: prompt {page} already has an answer, on line "
                               f"{lines[page]}")
        replies[page], lines[page] = reply, number
    return Answers(replies, model, path)


def write_pages(path: str | Path, pages: Iterable[str]) -> int:
    """Write the pages still unanswered to ``path``, each whole, once, in the
    order given: ``{"page_sha256", "system", "user", "schema"}``, so a page
    answered offline is what a model is shown. How many were written."""
    held = list(dict.fromkeys(pages))
    write_jsonl(path, ({"prompt_sha256": sha256_text(page), **parts_of(page)} for page in held))
    return len(held)
