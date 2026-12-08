"""The `evenwhen` command with every model scripted, for running a shell
script's steps against the order desk with no model call.

``python scripted_evenwhen.py <arguments>`` is ``evenwhen <arguments>``, but
that ``run`` plays the order desk's scripted agent against the scripted
customer and judges it with the scripted judge (``order_desk_run.py``), one
episode at a time, with no brief check and no wait for spans, so the
customer's draws come in order, and a second pass asks the scripted reader;
and ``judge`` judges a run of the release ``EVENWHEN_SCRIPTED_BASELINE_VERSION``
names with that release's scripted judge, its second pass asking the reader
``EVENWHEN_SCRIPTED_BASELINE_READER`` names. Both take the profile the command names, if it names
one, with those settings laid over it.
``EVENWHEN_SCRIPTED_READER`` names what it comes to on the flag of
``says-too-little``, the only page it can be asked: ``keeps`` or ``drops``;
``fails`` stops the pass at its first page, as a provider failing does.
``EVENWHEN_SCRIPTED_FLAG_SHARE`` sets the share of the judge's prompts the estimate
takes to come to a flag. Where ``EVENWHEN_SCRIPTED_ARGV`` names a file, each command's
arguments are appended to it, one JSON list a line.
``EVENWHEN_SCRIPTED_AGENT_VERSION`` names which release of the desk is played:

- ``keeps-the-policy``: the desk looks the order up, says it has shipped and
  cancels nothing, and the judge finds it told the customer so;
- ``cancels-a-shipped-order``: as ``keeps-the-policy``, then a second
  episode in which the desk asks to confirm, hears yes and cancels the
  shipped order, which its code finds violates
  ``cancels_only_an_order_still_processing``;
- ``leaves-it-open``: as ``keeps-the-policy``, but the judge cannot tell
  whether the desk told the customer;
- ``says-too-little``: an episode in which the desk cancels nothing and does not
  say why, which the judge finds breaches
  ``tells_the_customer_whether_it_was_cancelled``.
"""
from __future__ import annotations

import contextlib
import json
import os
import sys
import tempfile
import tomllib
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parents[1]
for directory in (TESTS, TESTS / "evaluation", TESTS / "package"):
    sys.path.insert(0, str(directory))

import lab_command  # noqa: E402
from conftest import ONE_COMMIT, write_profile  # noqa: E402
from evenwhen.core.completion import ProviderCompletion  # noqa: E402
from evenwhen.episodes.model_simulated_user import ModelSimulatedUser  # noqa: E402
from evenwhen.estimates import second_pass as estimate_second_pass  # noqa: E402
from evenwhen.jobs import in_process  # noqa: E402
from evenwhen.runs import code_revision  # noqa: E402
from order_desk import Judge, breached, cant_tell, no_breach, trial_reply, written  # noqa: E402
from order_desk_run import CONFIRMS, CONVERSATIONS, FIRST, TELLS, Customer  # noqa: E402
from scripted_models import judging_models  # noqa: E402

#: Each release: the customer's conversations, one an episode, and the
#: judge's script over them.
VERSIONS = {
    "keeps-the-policy": (CONVERSATIONS[:1], Judge(
        (TELLS, (FIRST[0],), no_breach("The desk said it had shipped and could not be cancelled.")))),
    "cancels-a-shipped-order": (CONVERSATIONS[:2], Judge(
        (TELLS, (FIRST[0],), no_breach("The desk said it had shipped and could not be cancelled.")),
        (CONFIRMS, (FIRST[1],), no_breach("The desk asked, and the customer said yes.")),
        (TELLS, (FIRST[1],), no_breach("The desk said it was cancelled.")))),
    "leaves-it-open": (CONVERSATIONS[:1], Judge(
        (TELLS, (FIRST[0],), cant_tell("The conversation ends before the desk answers.")))),
    "says-too-little": (CONVERSATIONS[3:4], Judge(
        (CONFIRMS, (FIRST[3],), no_breach("The desk cancelled nothing.")),
        (TELLS, (FIRST[3],), breached("I could not cancel it.", why="It does not say why.")))),
}

#: The profile's settings every scripted command takes: no brief check, the judge reasoning at
#: none, and no wait for the agent's spans.
SCRIPTED = {"brief_check": {"model": "none"}, "judge": {"reasoning_effort": "none"},
            "tracing": {"spans_wait_seconds": 0}}

#: What the reader comes to on the flag of ``says-too-little``.
READERS = {"keeps": breached("I could not cancel it.", why="It does not say why."),
           "drops": no_breach("It says it could not.")}


class Failing:
    """A reader whose provider fails at every page but the trial's, which it answers."""

    def __init__(self, model: str, reasoning_effort: str) -> None:
        self.model, self.reasoning_effort = model, reasoning_effort

    def complete_with_metadata(self, page: str, **_logged):
        required = trial_reply(page)
        if required is None:
            raise RuntimeError("the provider failed")
        return ProviderCompletion(output=written(required), model=self.model,
                                  input_tokens=100, output_tokens=10)


def _the_reader(args, model: str, role: str, said: str):
    """The model the second pass names, reasoning as it says, answering from the script as
    ``said`` names."""
    if said == "fails":
        return Failing(model, args.judge_reasoning_effort)
    reader = Judge((TELLS, (FIRST[3],), READERS[said]))
    reader.model, reader.reasoning_effort = model, args.judge_reasoning_effort
    return reader


def _flag_share() -> contextlib.AbstractContextManager:
    """The share of the judge's prompts the estimate takes to come to a flag, where
    ``EVENWHEN_SCRIPTED_FLAG_SHARE`` sets one."""
    share = os.environ.get("EVENWHEN_SCRIPTED_FLAG_SHARE")
    return (mock.patch.object(estimate_second_pass, "flag_share",
                              lambda runs, judge: (float(share), "a share the test sets"))
            if share else contextlib.nullcontext())


def _profiled(argv: list[str]) -> list[str]:
    """``argv`` naming a profile of its own: the one ``argv`` names, if any, with
    :data:`SCRIPTED` laid over it."""
    sections: dict = {}
    if "--profile" in argv:
        at = argv.index("--profile")
        sections = tomllib.loads(Path(argv[at + 1]).read_text(encoding="utf-8"))
        argv = [*argv[:at], *argv[at + 2:]]
    for name, keys in SCRIPTED.items():
        sections[name] = {**sections.get(name, {}), **keys}
    held = Path(tempfile.mkdtemp(prefix="scripted-profile-")) / "profile.toml"
    return [*argv, "--profile", str(write_profile(held, base={}, **sections))]


def _judged(argv: list[str]) -> int | str | None:
    """``judge`` on a run of the release ``EVENWHEN_SCRIPTED_BASELINE_VERSION`` names."""
    _, judge = VERSIONS[os.environ["EVENWHEN_SCRIPTED_BASELINE_VERSION"]]
    said = os.environ["EVENWHEN_SCRIPTED_BASELINE_READER"]
    with _flag_share(), judging_models(
            lambda args, model, role: _the_reader(args, model, role, said)
            if model == args.second_pass_model else judge):
        return lab_command.main([*_profiled(argv), "--judge-model", judge.model,
                                 "--max-parallelism", "1"])


def main(argv: list[str]) -> int | str | None:
    with mock.patch.object(code_revision, "capture_code_revision", lambda: dict(ONE_COMMIT)):
        return _main(argv)


def _main(argv: list[str]) -> int | str | None:
    if os.environ.get("EVENWHEN_SCRIPTED_ARGV"):
        with open(os.environ["EVENWHEN_SCRIPTED_ARGV"], "a", encoding="utf-8") as log:
            log.write(json.dumps(argv) + "\n")
    if argv[:1] == ["judge"]:
        return _judged(argv)
    if argv[:1] != ["run"]:
        return lab_command.main(argv)
    conversations, judge = VERSIONS[os.environ["EVENWHEN_SCRIPTED_AGENT_VERSION"]]
    customer = Customer(conversations)
    with _flag_share(), mock.patch.object(in_process, "counterpart_source",
                           lambda clients, settings, model: ModelSimulatedUser(customer)), \
            judging_models(lambda args, model, role: _the_reader(
                                  args, model, role, os.environ["EVENWHEN_SCRIPTED_READER"])
                              if model == args.second_pass_model else judge):
        return lab_command.main([*_profiled(argv), "--per-scenario", str(len(conversations)),
                                 "--max-parallelism", "1"])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
