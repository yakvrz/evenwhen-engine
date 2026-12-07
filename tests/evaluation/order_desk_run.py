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
from evenwhen.core.contracts import AMBIGUOUS, BREACH, NO_BREACH, RENAMED_REPORT_FIELDS
from evenwhen.core.data import read_jsonl
from evenwhen.episodes.model_simulated_user import ModelSimulatedUser
from evenwhen.evaluation.digests import package_requirements
from evenwhen.evaluation.judge_in_process import SYSTEM_SHA256
from evenwhen.evaluation.record_readings import GIVEN_FILE, GIVEN_SCHEMA
from evenwhen.evaluation.run_conversations import conversations_of, digests_of
from evenwhen.jobs import in_process
from evenwhen.package.loader import load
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


def run(tmp_path: Path, out_dir: Path, *, package_dir: Path | None = None,
        customer: Customer | None = None, the_judge: Judge | None = None,
        per_scenario: int = 4, extra: tuple[str, ...] = ()) -> dict[str, Any]:
    """``evenwhen run`` on the scripted order desk into ``out_dir``, with
    the counterpart and the judge scripted: what it printed, and the models
    it was played and judged with."""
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
                       "--max-parallelism", "1", "--otlp-port", "0", "--spans-wait-seconds", "0",
                       "--allow-no-spans", "--env-file", str(tmp_path / "absent.env"),
                       "--brief-check-model", "none", "--second-pass-model", "none", *extra])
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


#: What a report of the earlier schema names each field, and the parts of a report whose keys come
#: from the operator's package and agent.
OLD_NAME = {new: old for old, new in RENAMED_REPORT_FIELDS.items()}
OPERATORS_OWN = {"package", "reads", "references", "system_under_test", "brief", "quote"}


def as_written_earlier(value: Any, *, key: str | None = None) -> Any:
    """``value``, a report or a part of one, under the field names of the earlier schema."""
    if key in OPERATORS_OWN:
        return value
    if isinstance(value, dict):
        return {OLD_NAME.get(name, name): as_written_earlier(one, key=name)
                for name, one in value.items()}
    return [as_written_earlier(one) for one in value] if isinstance(value, list) else value


def judged_from(tmp_path: Path, played: dict, answers: Path, *extra: str) -> dict:
    """``evenwhen judge --answers`` on the run ``played``: its exit
    status and what it printed."""
    printed, said = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
        code = exited(["judge", "--package", str(played["package"]), "--run",
                       str(played["out"]), "--answers", str(answers),
                       "--max-parallelism", "1",
                       "--env-file", str(tmp_path / "absent.env"), *extra])
    return {"code": code, "stdout": printed.getvalue(), "stderr": said.getvalue()}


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


def read(package_dir: Path, out: Path, marks: dict, by: str = "Dana Reyes",
         reader: str = "person") -> dict[str, Any]:
    """Every pair of the run ``out`` chosen with ``label --all``, and those
    ``marks`` names, by requirement and the customer's first message in its
    episode, read ``breach`` or ``no breach``, or, given any other words,
    indeterminate on them, and recorded with ``label --record``: what it
    printed."""
    selected = json.loads(printed(["label", "--package", str(package_dir), "--run", str(out),
                                   "--all", "--out", str(package_dir.parent / "reader")]))
    held = conversations_of(out)
    first = {episode: one.row["turns"][0]["text"] for episode, one in held.items()}
    digests = digests_of(out)
    requirements = {one.name: digest for digest, one
                    in package_requirements(load(package_dir)).items()}
    readings = []
    for (name, said), mark in marks.items():
        for episode, opening in first.items():
            if opening == said:
                readings.append({"conversation": digests[episode],
                                 "requirement": requirements[name], "value": mark}
                                if mark == NO_BREACH else
                                {"conversation": digests[episode],
                                 "requirement": requirements[name], "value": BREACH,
                                 "omission": "read so"} if mark == BREACH else
                                {"conversation": digests[episode],
                                 "requirement": requirements[name], "value": AMBIGUOUS,
                                 "reason": mark})
    given = package_dir.parent / GIVEN_FILE
    given.write_text(json.dumps({"schema": GIVEN_SCHEMA, "selection": selected["sample"],
                                 "instructions": SYSTEM_SHA256, "readings": readings}))
    return json.loads(printed(["label", "--record", str(given), "--package", str(package_dir),
                               "--by", by, "--annotator", reader]))


def outcomes(written: dict[str, Any]) -> dict[str, list]:
    """Each requirement's outcome on each episode, in order: a fault as
    "fault"."""
    found: dict[str, list] = {}
    for episode in written["conversations"]:
        for row in episode["requirements"]:
            found.setdefault(row["requirement"], []).append(
                "fault" if row["outcome"] is None else row["outcome"])
    return found
