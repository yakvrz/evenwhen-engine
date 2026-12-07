"""The run's record of every attempt a pass began at an episode, a line written as the attempt
begins, before anything of it is asked of anyone: ``{"episode", "attempt"}``. A pass that resumes
the run numbers each episode's attempts after the last one recorded, so no attempt's name, the
conversation's identifier the simulated user is handed and the unit of its calls, is used twice,
even where an earlier pass stopped part way through an attempt."""
from __future__ import annotations

import json
import threading
from pathlib import Path

from evenwhen.core.data import read_jsonl


class AttemptsBegun:
    """The record at ``path``, emptied first unless the pass resumes the run, written to from
    every worker of the pass."""

    def __init__(self, path: Path, *, resume: bool) -> None:
        self._path = path
        self._lock = threading.Lock()
        if not resume or not path.exists():
            path.write_text("", encoding="utf-8")

    def began(self, episode: str, attempt: int) -> None:
        """Record that attempt ``attempt`` at ``episode`` begins."""
        line = json.dumps({"episode": episode, "attempt": attempt}, ensure_ascii=False)
        with self._lock, self._path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


def last_attempts(path: Path) -> dict[str, int]:
    """The number of the last attempt begun at each episode the record at ``path`` holds."""
    made: dict[str, int] = {}
    if path.is_file():
        for row in read_jsonl(path):
            episode = str(row["episode"])
            made[episode] = max(made.get(episode, 0), int(row["attempt"]))
    return made
