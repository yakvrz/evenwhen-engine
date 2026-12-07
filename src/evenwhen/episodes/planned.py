"""The episodes a run plays: their ids, the seeds their accounts are drawn
from, the manner each one's counterpart writes in, the responses its
counterpart is cued to cut into on a call and the utterances of its paused
partway through, and the row that admits a planned one.

A run plays each selected scenario ``per_scenario`` times, one episode
each, and every attempt at one creates a fresh account of its own. The
episode id is derived: a hash of the scenario's name and the episode's
number among that scenario's, revealing neither. It names the episode in
every artifact a run writes and pairs it with the same episode of another
run. Neither the agent nor ``create_account`` is sent it: every attempt at
an episode is played under a fresh session id of its own.

``create_account`` is sent the episode's seed instead, which the account is
drawn from: an integer derived from the same scenario
name and number by a hash of its own, so it reveals neither them nor the
episode id. It is the same for an episode in every run and every attempt, so
two runs' episodes of one pair start from the same draws.

Where the package declares ``MANNERS``, each episode draws one of them from
its seed: one of those its scenario's ``brief`` names, in the order
``MANNERS`` declares them, or of every one where it names none. It draws by
a hash of its own, so the draw takes nothing from the package's own draws
from the seed. An episode draws the same manner in every run and every
attempt, so long as ``MANNERS`` holds the same texts in the same order and
its scenario names the same ones.

Where a scenario's ``brief`` gives ``interrupts``, the share of the agent's
responses its counterpart is cued to cut into on a call, each response is
chosen or not by a draw from the episode's seed and the response's number,
by a hash of its own, falling below the share. The same responses are
chosen in every run and on every attempt, so long as the share is the same.

Where it gives ``pauses``, the share of its counterpart's utterances paused
partway through on a call, each utterance is chosen the same way, by a hash
of its own, and the same hash draws how long its pause is.

A planned episode is one row of the run's ``planned_episodes.jsonl``: its
id, the scenario it plays and its number among that scenario's. The plan's
order is the order a run's conversations are listed in wherever a person
reads them (:func:`in_planned_order`). Nothing here calls a model.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, TypeVar

from evenwhen.core.contracts import PLANNED_EPISODE_SCHEMA
from evenwhen.core.data import read_jsonl
from evenwhen.core.json_contracts import require_exact_fields, required_str
from evenwhen.core.refusal import RefusedValue
from evenwhen.runs import artifacts as run_artifacts

T = TypeVar("T", bound=Mapping[str, Any])


def episode_id(scenario: str, number: int) -> str:
    """The id that names one episode in a run's artifacts and pairs it
    across runs: a hash of the scenario's name and the episode's number
    among that scenario's, revealing neither."""
    return hashlib.sha256(f"{scenario}\n{number}".encode()).hexdigest()[:32]


def setup_seed(scenario: str, number: int) -> int:
    """The seed ``create_account`` is sent for one episode: an integer from 0
    to 2**32 - 1, derived from the scenario's name and the episode's number
    among that scenario's alone, so it is the same in every run, process and
    machine."""
    digest = hashlib.sha256(json.dumps(["seed", scenario, number]).encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big")


def drawn_manner(manners: Sequence[str], seed: int) -> str | None:
    """The manner an episode's counterpart writes in: one of ``manners``,
    those its episode may draw, drawn from the episode's ``seed``; None
    where there are none."""
    if not manners:
        return None
    digest = hashlib.sha256(json.dumps(["manner", seed]).encode("utf-8")).digest()
    return manners[int.from_bytes(digest[:8], "big") % len(manners)]


def cued(share: float | None, seed: int, response: int) -> bool:
    """Whether the agent's response ``response``, counted from 1 over its
    utterances on a call, is one its counterpart is cued to cut into: a draw
    from the episode's ``seed`` and the response's number, from 0 up to 1,
    falls below ``share``; never where ``share`` is None."""
    if share is None:
        return False
    digest = hashlib.sha256(json.dumps(["cue", seed, response]).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / 2 ** 64 < share


#: How long a pause put into an utterance of the counterpart's lasts, in
#: seconds: from the first to the second.
PAUSE_SECONDS = (2.0, 3.0)


def paused(share: float | None, seed: int, utterance: int) -> float | None:
    """How long a pause is put into the counterpart's utterance ``utterance``,
    counted from 1 over its utterances on a call, in seconds, from the first
    of :data:`PAUSE_SECONDS` to the second: where a draw from the episode's
    ``seed`` and the utterance's number, from 0 up to 1, falls below
    ``share``, a second draw from the same hash sets how long. None where it
    does not, and where ``share`` is None."""
    if share is None:
        return None
    digest = hashlib.sha256(json.dumps(["pause", seed, utterance]).encode("utf-8")).digest()
    if int.from_bytes(digest[:8], "big") / 2 ** 64 >= share:
        return None
    shortest, longest = PAUSE_SECONDS
    return shortest + (longest - shortest) * int.from_bytes(digest[8:16], "big") / 2 ** 64


def episodes(scenarios: Sequence[str], per_scenario: int = 1) -> list[dict[str, Any]]:
    """The episodes a run plays: ``per_scenario`` of each scenario, in the
    scenarios' order, each under its derived id and its number."""
    if per_scenario < 1:
        raise RefusedValue("the number of conversations per scenario must be 1 or more",
                           cli_statement="--per-scenario must be 1 or more")
    return [{"episode": episode_id(scenario, number), "scenario": scenario, "number": number}
            for scenario in scenarios for number in range(1, per_scenario + 1)]


def load_planned(path: str | Path) -> list[dict[str, Any]]:
    """Every planned episode in ``path``, each checked by
    :func:`planned_episode`, and none sharing an id with another (a
    duplicate would silently let one episode shadow another). Refused where
    the file is empty: a run given no episode is a caller error, not a run
    that measured nothing."""
    rows = list(read_jsonl(path))
    if not rows:
        raise RefusedValue(f"{path} has no planned conversations")
    planned = []
    seen: set[str] = set()
    for index, row in enumerate(rows):
        one = planned_episode(row, context=f"{Path(path).name} row {index + 1}")
        if one["episode"] in seen:
            raise ValueError(f"two planned conversations have the same id {one['episode']!r}")
        seen.add(one["episode"])
        planned.append(one)
    return planned


def in_planned_order(run: Path, held: Iterable[T], key: str) -> list[T]:
    """``held``, each naming its conversation's id under ``key``, in the order the run ``run``
    planned its conversations (by scenario, then by number within it), not the order they
    finished playing in. One the plan doesn't name, or every one of a run with no plan, keeps
    its place after those it names."""
    at = run / run_artifacts.PLANNED_EPISODES
    places = ({str(one.get("episode")): place for place, one in enumerate(read_jsonl(at))}
              if at.is_file() else {})
    return sorted(held, key=lambda one: places.get(str(one.get(key)), len(places)))


def planned_episode(value: Any, *, context: str) -> dict[str, Any]:
    """One planned episode, checked field by field: its id, the scenario it
    plays and its number among that scenario's — nothing else."""
    if not isinstance(value, Mapping):
        raise ValueError(f"{context} must be an object")
    require_exact_fields(value, {"schema", "episode", "scenario", "number"}, context)
    if value["schema"] != PLANNED_EPISODE_SCHEMA:
        raise ValueError(f"{context}.schema must be {PLANNED_EPISODE_SCHEMA!r}")
    number = value["number"]
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        raise ValueError(f"{context}.number must be an integer from 1")
    return {
        "schema": PLANNED_EPISODE_SCHEMA,
        "episode": required_str(value, "episode", context),
        "scenario": required_str(value, "scenario", context),
        "number": number,
    }
