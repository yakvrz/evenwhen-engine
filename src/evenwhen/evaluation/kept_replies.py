"""The replies kept beside a run: each judging model's, in each stage, by the
page it answers and the protocol it was asked under, each written down as it
is given.
"""
from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import ANSWERS_SCHEMA
from evenwhen.core.data import write_json_object
from evenwhen.core.json_contracts import sha256_text
from evenwhen.evaluation.answered import kept_entries
from evenwhen.evaluation.asking import Replies
from evenwhen.evaluation.judge_reply import protocol_of
from evenwhen.evaluation.page import parts_of, whole_of
from evenwhen.runs import artifacts as run_artifacts


class _Given(Replies):
    """The replies of one model in one stage, each passed to ``keep`` as it
    is given."""

    def __init__(self, entries: Iterable[tuple[str, Any]], keep: Any) -> None:
        self._keep = keep
        super().__init__(entries)

    def __setitem__(self, page: str, reply: Any) -> None:
        super().__setitem__(page, reply)
        self._keep(page, reply)


class Kept:
    """The replies kept beside a run: in each stage of ``judging``, ``{stage:
    name}``, those of the model it names under this protocol, by the page
    each answers, whole, and every other stage's, model's and protocol's,
    kept as they are. Where ``read`` is false, the named models' are not
    read: what this pass is given replaces those it answers again, and the
    rest are kept as they are.

    Each reply this pass is given is written down beside the run as it is
    given (:data:`~evenwhen.runs.artifacts.ANSWERS_GIVEN`), so a pass
    stopped or killed part way keeps every one it paid for; :meth:`write`
    writes them all into the answers file. Each reply kept says which
    judging asked it, ``asked_in``, when that judging began: this pass's,
    ``asked_in``, for each it is given, and its own for each kept before it,
    null for one kept under an answers schema that did not say
    (:data:`~evenwhen.core.contracts.READABLE_ANSWERS_SCHEMAS`). When each
    page this pass met was asked is :meth:`asked_in_of`."""

    def __init__(self, path: Path, judging: Mapping[str, str], *, read: bool = True,
                 asked_in: str) -> None:
        self.path = path
        self.given = path.parent / run_artifacts.ANSWERS_GIVEN
        self.judging = dict(judging)
        self.asked_in = asked_in
        theirs: dict[str, list[Mapping[str, Any]]] = {stage: [] for stage in self.judging}
        self.others: list[Mapping[str, Any]] = []
        for one in kept_entries(path.parent):
            stage = one.get("stage")
            mine = (stage in self.judging and (one.get("decided_by"), one.get("judge_protocol"))
                    == (self.judging[stage], protocol_of(stage)))
            (theirs[stage] if mine else self.others).append(one)
        self._lock = threading.Lock()
        self.answers = {stage: _Given(
            ((whole_of(one["page"]), {"model": one["model"], "reply": one["reply"]})
             for one in (held_here if read else ())), self._keeping(stage))
            for stage, held_here in theirs.items()}
        self._unread = {stage: [] if read else held_here for stage, held_here in theirs.items()}
        #: In each stage, the fingerprint of each page a reply of its model's
        #: under this protocol was kept for before this pass, and which
        #: judging asked it.
        self.before = {stage: {str(one.get("page_sha256")): one.get("asked_in")
                               for one in held_here}
                       for stage, held_here in theirs.items()}
        #: In each stage, which judging asked the reply each page holds, by
        #: the page, whole.
        self._asked_in = {stage: {whole_of(one["page"]): one.get("asked_in")
                                  for one in (held_here if read else ())}
                          for stage, held_here in theirs.items()}

    def asked_in_of(self, stage: str, page: str) -> str | None:
        """When the judging began that asked the reply the page of fingerprint ``page`` was
        answered by in ``stage``: this pass's for a page no reply kept before it answered there,
        of a model or of an answers file; null where the reply was kept before any judging that
        says when."""
        return self.before[stage].get(page) if page in self.before[stage] else self.asked_in

    def _entry(self, stage: str, page: str, answer: Mapping[str, Any]) -> dict[str, Any]:
        return {"stage": stage, "decided_by": self.judging[stage],
                "judge_protocol": protocol_of(stage), "page_sha256": sha256_text(page),
                "page": parts_of(page), **dict(answer),
                "asked_in": self._asked_in[stage].get(page, self.asked_in)}

    def _keeping(self, stage: str) -> Any:
        """What writes down a reply given in ``stage``: one line, appended."""
        def keep(page: str, answer: Mapping[str, Any]) -> None:
            with self._lock:
                self._asked_in[stage][page] = self.asked_in
            # Every character past the first 128 escaped: any text the page
            # holds goes in one line.
            line = json.dumps({"schema": ANSWERS_SCHEMA, **self._entry(stage, page, answer)},
                              sort_keys=True) + "\n"
            with self._lock:
                fd = os.open(self.given, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
                try:
                    os.write(fd, line.encode("utf-8"))
                finally:
                    os.close(fd)
        return keep

    def write(self) -> None:
        """Write every reply into the answers file, in one order whatever
        order they were given in: by stage, by who answered, by protocol and
        by page."""
        mine, unread = [], []
        for stage in self.judging:
            answers = self.answers[stage]
            mine += [self._entry(stage, page, answer) for page, answer in answers.held()]
            unread += [one for one in self._unread[stage]
                       if whole_of(one["page"]) not in answers]
        every = sorted([*({**one, "asked_in": one.get("asked_in")}
                          for one in (*self.others, *unread)), *mine], key=lambda one: tuple(
            str(one.get(field) or "") for field in
            ("stage", "decided_by", "judge_protocol", "page_sha256")))
        with self._lock:
            write_json_object(self.path, {"schema": ANSWERS_SCHEMA, "answers": every})
            self.given.unlink(missing_ok=True)

