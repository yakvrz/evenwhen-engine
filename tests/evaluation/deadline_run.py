"""Runs of the order desk's four episodes stopped by their deadline and
resumed, from the command line, every model scripted
(``order_desk_run.py``): the episodes played one at a time, the customer
held at the first message of the third episode until the deadline has
passed, and the commands that play, resume and judge them. A run cut short
has its deadline pass the moment the customer is held, never on the clock,
so how long the episodes before it take, however loaded the machine, does
not decide where it stops (:func:`stopped_by_its_deadline`)."""
from __future__ import annotations

import concurrent.futures
import contextlib
import io
import json
import threading
import time
from pathlib import Path
from unittest import mock

import lab_command
import order_desk_run as desk
from evenwhen.cli import main as cli
from evenwhen.core.completion import ProviderCompletion
from evenwhen.episodes.model_simulated_user import ModelSimulatedUser
from evenwhen.jobs import in_process
from order_desk import Judge, trial_reply
from order_desk_run import CONVERSATIONS, Customer
from scripted_models import judging_models

#: The deadline the runs are played under.
DEADLINE = "2"


class Held(Customer):
    """The customer, held before it draws ``hold`` until released, or, where
    ``returns_while_stopping``, until the run its deadline stopped waits for
    the calls in flight: the episode it opens is in flight when the deadline
    passes."""

    def __init__(self, conversations=CONVERSATIONS, *, hold: str | None = None,
                 returns_while_stopping: bool = False) -> None:
        super().__init__(conversations)
        self.hold, self.returns_while_stopping = hold, returns_while_stopping
        self.reached, self.release, self.left, self.stopping = (
            threading.Event(), threading.Event(), threading.Event(), threading.Event())

    def complete_with_metadata(self, prompt: str, *, system: str,
                               session: str | None = None, cached_prefix: int = 0):
        held = self.hold is not None and self.draws and self.draws[0] == self.hold
        if held:
            self.reached.set()
            (self.stopping if self.returns_while_stopping else self.release).wait(60)
        try:
            return super().complete_with_metadata(prompt, system=system, session=session)
        finally:
            if held:
                self.left.set()


class Billed(Held):
    """The held customer, at a model the rate tables price that answers
    without reasoning, as the customer records none, its calls large enough
    that what they bill shows on a grant."""

    model = "deepseek/deepseek-v4.1-flash"

    def complete_with_metadata(self, prompt: str, *, system: str,
                               session: str | None = None, cached_prefix: int = 0):
        drawn = super().complete_with_metadata(prompt, system=system, session=session)
        return ProviderCompletion(output=drawn.output, model=self.model,
                                  input_tokens=200_000, output_tokens=20_000)


def command(tmp_path: Path, argv: list[str], *, customer=None, the_judge=None,
            by_model=None) -> dict:
    """One command, the counterpart and the judge scripted, each judging model ``by_model``
    gives for its name where it is given, and a paid one reading no env file: its exit status
    and what it printed."""
    if argv[0] in ("run", "judge"):
        argv = [*argv, "--env-file", str(tmp_path / "absent.env")]
    printed, said = io.StringIO(), io.StringIO()
    with mock.patch.object(in_process, "counterpart_source",
                           lambda clients, settings, model: ModelSimulatedUser(customer or Customer())), \
            judging_models(lambda args, model, role: by_model(model) if by_model is not None
                           else the_judge or desk.judge()), \
            contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
        try:
            code = lab_command.main(argv)
        except SystemExit as exited:
            # As the executable says it: a message is printed, and exits 1.
            code = 1 if isinstance(exited.code, str) else exited.code
            if isinstance(exited.code, str):
                print(exited.code, file=said)
    return {"code": code, "stdout": printed.getvalue(), "stderr": said.getvalue()}


def price_and_shorten(monkeypatch) -> None:
    """The scripted customer's and judge's models priced, as a resumed run estimates the
    rest at the model it was played with; and a grace of a second after the
    deadline, two thirds of which a run its deadline stopped waits for the
    calls in flight."""
    monkeypatch.setenv("EVENWHEN_MODEL_RATES",
                       "scripted-customer=0.2,0.02,0.9;scripted-judge=0.2,0.02,1.2")
    monkeypatch.setattr(cli, "STOP_GRACE_SECONDS", 1.0)


def package_of(tmp_path: Path) -> Path:
    """The scripted order desk, written once for the test."""
    written = tmp_path / "order_desk"
    return written if written.is_dir() else desk.package(tmp_path)


def play(tmp_path: Path, out: Path, *extra: str, customer=None, the_judge=None) -> dict:
    """``run`` of the order desk's four episodes into ``out``, one at a time."""
    return command(tmp_path, ["run", "--package", str(package_of(tmp_path)), "--out-dir",
                            str(out), "--agent-version", "desk-v1", "--per-scenario", "4",
                            "--max-parallelism", "1", "--otlp-port", "0", "--spans-wait-seconds", "0",
                            "--brief-check-model", "none", "--second-pass-model", "none", *extra],
                 customer=customer, the_judge=the_judge)


@contextlib.contextmanager
def passing_when_held(customer: Held):
    """The playing's deadline passing the moment ``customer`` is held, never
    on the clock: the run's wait for its episodes, each collected as it
    finishes, times out then, as it does once its deadline passes; and
    ``customer.stopping`` is set as the run, stopped, waits for the calls in
    flight."""
    wait = concurrent.futures.wait

    def as_completed(futures, timeout=None):
        pending = set(futures)
        while pending:
            done, pending = wait(pending, timeout=0.05,
                                 return_when=concurrent.futures.FIRST_COMPLETED)
            yield from done
            if customer.reached.is_set():
                yield from [one for one in pending if one.done()]
                raise concurrent.futures.TimeoutError

    def stopping(futures, timeout=None, return_when=concurrent.futures.ALL_COMPLETED):
        customer.stopping.set()
        return wait(futures, timeout=timeout, return_when=return_when)

    with mock.patch.object(concurrent.futures, "as_completed", as_completed), \
            mock.patch.object(concurrent.futures, "wait", stopping):
        yield


def stopped_by_its_deadline(tmp_path: Path, out: Path, *extra: str, customer: Held | None = None) -> dict:
    """A run of the four episodes its deadline stops in the third: the
    deadline passes as the customer is held there (:func:`passing_when_held`),
    the customer is released once the run has stopped, and its call returns
    to a run that keeps nothing of it."""
    customer = customer or Held(hold=CONVERSATIONS[2][0])
    the_judge = desk.judge()
    try:
        with passing_when_held(customer):
            played = play(tmp_path, out, "--deadline-seconds", DEADLINE, *extra,
                          customer=customer, the_judge=the_judge)
    finally:
        customer.release.set()
    assert customer.reached.is_set(), played["stderr"]
    assert customer.left.wait(30)
    return {**played, "customer": customer, "judge": the_judge}


def resume(tmp_path: Path, out: Path, *extra: str, customer=None, the_judge=None) -> dict:
    return command(tmp_path, ["run", "--resume", "--out-dir", str(out), "--max-parallelism", "1",
                            "--otlp-port", "0", "--spans-wait-seconds", "0", *extra],
                 customer=customer, the_judge=the_judge)


def lineage_of(out: Path) -> dict:
    return json.loads((out / "lineage.json").read_text())


class Interrupted(Customer):
    """The customer, interrupted, as by Ctrl-C, once it has drawn ``drawn``
    messages."""

    def __init__(self, conversations, *, drawn: int) -> None:
        super().__init__(conversations)
        self.drawn = drawn

    def complete_with_metadata(self, prompt: str, *, system: str,
                               session: str | None = None, cached_prefix: int = 0):
        if len(self.prompts) >= self.drawn:
            raise KeyboardInterrupt
        return super().complete_with_metadata(prompt, system=system, session=session)


class Routed(Held):
    """The held customer, called through a route of its own."""

    def to_run_parameters(self) -> dict:
        return {**super().to_run_parameters(), "base_url": "https://scripted.invalid/v1"}


class Reasoned(Held):
    """The held customer, recorded as reasoning at medium."""

    def to_run_parameters(self) -> dict:
        return {**super().to_run_parameters(), "reasoning_effort": "medium"}


class Late(Judge):
    """The scripted judge, answering the trial at once and its first page
    only once ``until`` has passed on the monotonic clock."""

    def __init__(self, until: float) -> None:
        super().__init__(*desk.judge().script)
        self.until = until

    def complete_with_metadata(self, page: str, **kwargs):
        if not self.pages and trial_reply(page) is None:
            threading.Event().wait(max(0.0, self.until - time.monotonic()))
        return super().complete_with_metadata(page, **kwargs)


class Stuck(Judge):
    """The scripted judge, whose second page is answered only once
    released."""

    def __init__(self) -> None:
        super().__init__(*desk.judge().script)
        self.release = threading.Event()

    def complete_with_metadata(self, page: str, **kwargs):
        if len(self.pages) == 1:
            self.release.wait(60)
        return super().complete_with_metadata(page, **kwargs)
