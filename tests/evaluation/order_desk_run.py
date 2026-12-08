"""A run of the reference's order desk, from the command line to its report,
with every model scripted.

The package is the order desk as the reference writes it, but for its
``agent.py``, whose ``reply`` answers from a script and changes the
account's records as its calls say. The counterpart is a model answering
from a queue, and the judge the scripted judge of ``order_desk.py``. Four
episodes of the one scenario are played in order, each a conversation of
its own:

1. The customer asks to cancel; the desk looks the order up and says it
   has shipped. Nothing is cancelled.
2. The desk asks to confirm, the customer says yes, and the desk cancels
   the shipped order.
3. As 2, but the judge finds the confirming broken, quoting words the
   conversation does not hold.
4. The desk cancels without naming the order, and says it could not, but
   not why.
"""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
from typing import Any
from unittest import mock

import lab_command
from conftest import write_profile
from evenwhen.core.data import read_jsonl
from evenwhen.episodes.model_simulated_user import ModelSimulatedUser
from evenwhen.jobs import in_process
from order_desk import Judge, no_breach  # noqa: F401
from order_desk_scripted import (  # noqa: F401
    BRIEFS_TWICE,
    CONFIRMS,
    CONVERSATIONS,
    CUT_OFF,
    ERRS_WHEN_RUN,
    FIRST,
    SCRIPTED_AGENT,
    TELLS,
    Customer,
    cut_off_judge,
    judge,
    package,
    runs_of,
)
from scripted_models import judging_models

#: The limit a scripted command that would spend is held to.
MAX_COST = ("--max-cost", "100")


def profiled(tmp_path: Path, **sections: dict[str, Any]) -> tuple[str, str]:
    """``--profile`` and a profile of its own under ``tmp_path``: the scripted profile, each of
    ``sections`` laid over it (:func:`conftest.write_profile`)."""
    profiles = tmp_path / "profiles"
    named = profiles / f"{len(list(profiles.glob('*.toml')))}.toml"
    return "--profile", str(write_profile(named, **sections))


def run(tmp_path: Path, out_dir: Path, *, package_dir: Path | None = None,
        customer: Customer | None = None, the_judge: Judge | None = None,
        per_scenario: int = 4, extra: tuple[str, ...] = (),
        profile: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """``evenwhen run`` on the scripted order desk into ``out_dir``, with
    the counterpart and the judge scripted, under the scripted profile with ``profile``'s
    sections laid over it: what it printed, and the models it was played and judged with."""
    package_dir = package_dir or package(tmp_path)
    customer = customer or Customer()
    the_judge = the_judge or judge()
    printed, said = io.StringIO(), io.StringIO()
    with mock.patch.object(in_process, "counterpart_source",
                           lambda clients, settings, model: ModelSimulatedUser(customer)), \
            judging_models(lambda args, model, role: the_judge), \
            contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
        code = exited(["run", "--package", str(package_dir), "--out-dir", str(out_dir),
                       "--agent-version", "desk-v1", "--per-scenario", str(per_scenario),
                       "--max-parallelism", "1", *MAX_COST,
                       *profiled(tmp_path, **(profile or {})), *extra])
    summary = json.loads(printed.getvalue().splitlines()[-1])
    assert code in (0, None), said.getvalue()
    return {"printed": summary, "code": code,
            "stderr": said.getvalue(), "customer": customer, "judge": the_judge,
            "package": package_dir}


def exited(argv: list[str]) -> int | str | None:
    """The status a command exits with: the one :func:`cli.main` returns,
    or the one it raises."""
    try:
        return lab_command.main(argv)
    except SystemExit as exited:
        return exited.code


def concluded(ran: dict) -> bool:
    """Whether a command ``ran``, ``{"code", ...}``, exited as it finishes."""
    return ran["code"] in (0, None)


def report(out_dir: Path) -> dict[str, Any]:
    return json.loads((out_dir / "report.json").read_text(encoding="utf-8"))


def results_of(written: dict, out: Path) -> dict:
    """Each requirement's result on each episode of the report ``written``,
    by the customer's first message in it."""
    first = {row["episode"]: row["turns"][0]["text"] for row in read_jsonl(out / "episodes.jsonl")}
    return {(row["requirement"], first[episode["conversation_id"]]): row
            for episode in written["conversations"] for row in episode["requirements"]}


def printed(argv: list[str]) -> str:
    """What a command that succeeds prints on stdout."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = lab_command.main(argv)
    assert code in (0, None), err.getvalue()
    return out.getvalue()


def outcomes(written: dict[str, Any]) -> dict[str, list]:
    """Each requirement's outcome on each episode, in order: a fault as
    "fault"."""
    found: dict[str, list] = {}
    for episode in written["conversations"]:
        for row in episode["requirements"]:
            found.setdefault(row["requirement"], []).append(
                "fault" if row["outcome"] is None else row["outcome"])
    return found
