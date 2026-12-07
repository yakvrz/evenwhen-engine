"""Reading an answers file against the pages pending beside a run, as judging
from it reads it, and writing nothing.
"""
from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from evenwhen.core.contracts import JUDGE_STAGE
from evenwhen.core.data import read_jsonl
from evenwhen.core.json_contracts import sha256_text
from evenwhen.evaluation import judged_episodes
from evenwhen.evaluation.answered import Answers, answer_lines
from evenwhen.evaluation.asked_conversations import Model, asked, seats
from evenwhen.evaluation.asking import Replies
from evenwhen.evaluation.judge_in_process import asked_of
from evenwhen.evaluation.judge_interface import PageRead
from evenwhen.evaluation.judged_episodes import PlayedEpisodes, request_of
from evenwhen.evaluation.judging import refuse_unheard
from evenwhen.evaluation.quote_found import misread
from evenwhen.evaluation.trial import Trial, is_trial_page
from evenwhen.package.loaded import Package
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs.evidence import episode_snapshots


class Problem(NamedTuple):
    """One thing wrong with an answers file, or worth knowing of it: the file
    and the line it is on, the page it concerns, what it is,
    and whether judging from the file would refuse it or leave a page
    unanswered (``refuses``), or would go on past it."""

    file: str
    line: int
    page: str
    said: str
    refuses: bool

    def __str__(self) -> str:
        page = f"{JUDGE_STAGE} prompt {self.page}: " if self.page else ""
        return f"{self.file}:{self.line}: {'error' if self.refuses else 'note'}: {page}{self.said}"


def lint_answers(*, package: Package, run_dir: str | Path, path: str | Path,
                  answered_by: str, only: Sequence[str] | None = None,
                  max_parallelism: int = 12,
                  drawn: Collection[tuple[str, str]] | None = None
                  ) -> tuple[list[Problem], int]:
    """Read the answers file at ``path`` against the pages pending beside the
    run, as judging from it reads it, and write nothing: every requirement in
    scope run on every played episode with the file's answers, ``answered_by``
    who wrote them, or only the pairs ``drawn`` names. The problems, in the order
    of their files and lines, and how many pages the answers reach that are not
    pending yet, the next round's.

    Judging from the file refuses a line that is no answer and a page
    answered twice, and leaves a pending page unanswered where
    no line answers it, where the reply cannot be read, and
    where a quote it rests on is not found where it says it is; and it
    refuses the pass where an answer to a page of the trial is not the one
    the trial requires (`evaluation/trial.py`): each of those ``refuses``. An
    answer to a page the pass does not meet is ignored, and is a note. No answers
    file hears a recording, so reading one refuses where a requirement in scope
    is given ``RECORDING``."""
    out_path = Path(run_dir)
    in_scope = judged_episodes.in_scope(package, only, drawn)
    refuse_unheard(in_scope, None)
    file = str(path)
    problems: list[Problem] = []
    given: dict[str, Mapping[str, Any]] = {}
    lines: dict[str, int] = {}
    for number, held in answer_lines(path):
        if isinstance(held, str):
            problems.append(Problem(file, number, "", held, True))
            continue
        page, reply = held
        if page in lines:
            problems.append(Problem(file, number, page,
                                    f"already answered, on line {lines[page]}", True))
            continue
        lines[page] = number
        given[page] = reply
    rows = list(read_jsonl(out_path / run_artifacts.EPISODES))
    answers = Answers(given, answered_by)
    model = Model(JUDGE_STAGE, answered_by, answers, Replies())
    unanswered: list[str] = []
    trial = Trial(seats([model]), refuse=False)
    request = request_of(package, PlayedEpisodes(rows, episode_snapshots(out_path, rows),
                                                 out_path, ""),
                         in_scope, asked_in="", brief=False, drawn=drawn)
    for _judged in asked(asked_of(request, out_path)[0], request.facts, [model],
                         max_parallelism, unanswered,
                         read_of=lambda _stage, page: PageRead(page, None), trial=trial):
        pass
    failed = {sha256_text(one.page): one for one in trial.failed}
    pending: dict[str, int] = {}
    pages = out_path / run_artifacts.PAGES
    if pages.is_file():
        for number, row in enumerate(read_jsonl(pages), start=1):
            pending[str(row["prompt_sha256"])] = number
    for page, number in pending.items():
        if page not in given:
            problems.append(Problem(str(pages), number, page,
                                    f"pending, with no answer in {file}", True))
    for page, reply in answers.replies.items():
        number = lines[page]
        if page not in answers.met:
            problems.append(Problem(file, number, page,
                                    "answers a prompt this judging pass doesn't use, so it's "
                                    "ignored", False))
            continue
        if is_trial_page(answers.met[page]):
            trial_failed = failed.get(page)
            if trial_failed is not None:
                problems.append(Problem(file, number, page,
                                        f"a smoke test prompt: {trial_failed.said}, so judging "
                                        "from this file will be refused", True))
            continue
        written = model.replies.written[answers.met[page]]
        problems += [Problem(file, number, page, said, True)
                     for said in misread(json.dumps(reply, ensure_ascii=False), written)]
    ahead = {sha256_text(text) for text in unanswered} - set(pending)
    return sorted(problems, key=lambda one: (one.file != file, one.file, one.line)), len(ahead)
