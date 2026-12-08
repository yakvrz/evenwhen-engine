from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
import sys
from collections.abc import Iterator, Mapping, Sequence
from functools import cache
from pathlib import Path
from typing import Any

import pytest


@pytest.fixture(autouse=True)
def _os_environ_is_restored_after_every_test():
    """Every test gets the environ it started with, and leaves it that way.

    A test that drives a CLI entry below the hermetic ``main()`` wrappers can
    reach a ``load_dotenv`` that writes the repo's real ``.env`` through into
    ``os.environ`` — and on an xdist worker that pollution is permanent, so a
    later test on the same worker meets an "ambient" ``EVENWHEN_*`` value
    nobody exported and its refusal guard fires. The failure depends on test
    order and worker, and shows only where a ``.env`` file is present.
    Restoring per test makes the whole class inexpressible instead of chasing
    each leaking entry point."""
    before = dict(os.environ)
    yield
    for key in set(os.environ) - set(before):
        del os.environ[key]
    for key, value in before.items():
        if os.environ.get(key) != value:
            os.environ[key] = value


#: The commit every run a test plays and judges is played and judged by.
ONE_COMMIT = {"vcs": "git", "git_sha": "1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b", "dirty": False}


@pytest.fixture(autouse=True, scope="session")
def _variables_from_the_environment():
    """A package's endpoints, reached by a test below a job, look the variables the package
    names up in the environment, as the command line has every job do; a job given its own
    lookup uses that one."""
    from evenwhen.authoring.reply import variables_from

    with variables_from(os.environ.get):
        yield


@pytest.fixture(autouse=True, scope="session")
def _rates_declared_in_the_environment():
    """The operator's rate card is read from the environment, as the command line has every
    command do."""
    from evenwhen.cli.env_profile import declared_rates
    from evenwhen.core.model_rates import declared_by

    with declared_by(declared_rates):
        yield


@pytest.fixture(autouse=True, scope="session")
def _the_library_in_this_process():
    """A test below a job reaches the library of standards in this process, as the command line
    has every command do."""
    from evenwhen.evaluation.library_in_process import InProcessLibrary
    from evenwhen.package.library import used

    with used(InProcessLibrary()):
        yield


@pytest.fixture(autouse=True, scope="session")
def _the_record_of_calls_in_this_process():
    """A test below a job reaches the record of a run's calls kept beside the run, as the command
    line has every command do."""
    from evenwhen.evaluation.call_record_in_process import call_record
    from evenwhen.package.call_record import used

    with used(call_record):
        yield


@pytest.fixture(autouse=True, scope="session")
def _one_commit():
    """Every run a test plays and judges is played and judged by :data:`ONE_COMMIT`, whatever
    state the checkout the tests run from is in: the commit is part of a run's version, and runs
    of one version are what a command combines. Set for the session, so a fixture that plays
    runs for a whole module gets it too; a test of another version sets its own."""
    from evenwhen.runs import code_revision

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(code_revision, "capture_code_revision", lambda: dict(ONE_COMMIT))
        yield


@pytest.fixture(scope="session")
def built_once(tmp_path_factory):
    """``built_once(name, build)``: the directory ``build`` fills, built once
    in the test session whichever workers ask for it, by the first under a
    lock the others wait on. The directory is shared, so a test copies what
    it changes."""
    root = tmp_path_factory.getbasetemp()
    if os.environ.get("PYTEST_XDIST_WORKER"):
        # Each worker's base directory sits in the session's own.
        root = root.parent
    root = root / "built_once"
    root.mkdir(exist_ok=True)

    def built(name: str, build) -> Path:
        where, done = root / name, root / f"{name}.done"
        with open(root / f"{name}.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not done.exists():
                shutil.rmtree(where, ignore_errors=True)
                where.mkdir()
                build(where)
                done.touch()
        return where

    return built


#: The profile a scripted run is played and judged under: no env file, no brief check, no
#: second pass and no wait for the agent's spans.
SCRIPTED_PROFILE = {"brief_check": {"model": "none"}, "second_pass": {"model": "none"},
                    "tracing": {"spans_wait_seconds": 0}}


def write_profile(path: Any, *, base: Mapping[str, Mapping[str, Any]] = SCRIPTED_PROFILE,
                  **sections: Mapping[str, Any]) -> Path:
    """A profile at ``path`` (`cli/env_profile.py`): ``base``, by default
    :data:`SCRIPTED_PROFILE`, with an env file that isn't there beside it, and each of
    ``sections`` laid over it."""
    path = Path(path)
    held: dict[str, dict[str, Any]] = {
        "provider": {"env_file": str(path.parent / "absent.env")},
        **{name: dict(keys) for name, keys in base.items()}}
    for name, keys in sections.items():
        held.setdefault(name, {}).update(keys)
    lines = []
    for name, keys in held.items():
        lines.append(f"[{name}]")
        lines.extend(f"{json.dumps(key)} = {json.dumps(value)}" for key, value in keys.items())
    return write_file(path, "\n".join(lines) + "\n")


# The mirrored test tree keeps one flat module namespace: every subdirectory is
# importable so tests can borrow another module's helpers (test file basenames
# stay unique). REPO_ROOT is the one spelling for repo-relative test paths.
TESTS_ROOT = Path(__file__).resolve().parent
REPO_ROOT = TESTS_ROOT.parent
for _d in sorted(d for d in TESTS_ROOT.iterdir() if d.is_dir() and not d.name.startswith("__")):
    sys.path.insert(0, str(_d))
sys.path.insert(0, str(TESTS_ROOT))


@contextlib.contextmanager
def refuses(match: str) -> Iterator[Any]:
    """The command run in the block through ``main`` is refused with a message ``match`` finds,
    the refusal raised as the exit that carries what the command prints."""
    from unittest import mock

    from evenwhen.cli import main as cli_main
    from evenwhen.core.refusal import Refusal

    real = cli_main.dispatch

    def dispatch(args, before=None):
        command = args.func

        def raising(given):
            try:
                command(given)
            except Refusal as refused:
                raise SystemExit(f"error: {refused.cli_text}") from None

        args.func = raising
        return real(args, before)

    with mock.patch.object(cli_main, "dispatch", dispatch), \
            pytest.raises(SystemExit, match=match) as caught:
        yield caught


def write_file(path: Any, value: Any = "{}") -> Any:
    """The suite's one test-file writer: create parent dirs and write ``value``
    (a str verbatim; anything else as compact JSON)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")
    return path


#: Two models the rate tables price beside the default, for the tests that
#: read the tables: each its rate at the route a call is sent to and at the
#: dearest route, as a curated row holds them.
TABLED_RATES = {
    "acme/judge-small": ((0.20, 0.02, 1.20, 0.25), (0.80, 0.08, 3.60, 1.00)),
    "acme/judge-large": ((2.00, 0.20, 12.00, 2.50), (8.00, 0.80, 36.00, 10.00)),
}


@pytest.fixture
def tabled(monkeypatch):
    """The rate tables, with :data:`TABLED_RATES` among their rows."""
    from evenwhen.core import model_rates

    for model, (sent_to, dearest) in TABLED_RATES.items():
        monkeypatch.setitem(model_rates.BUILTIN_MODEL_RATES, model, sent_to)
        monkeypatch.setitem(model_rates.HIGHEST_ROUTE_RATES, model, dearest)


#: The agent and the counterpart, as a turn names its sender.
AGENT, COUNTERPART = "agent", "counterpart"


def card_sent(result):
    return result["ok"]


#: The tools an in-memory package's agent is read against: ``send_card``,
#: whose result says whether it succeeded.
INLINE_TOOLS = {"send_card": {
    "description": "Sends a card.",
    "arguments": {"type": "object", "properties": {"card": {"type": "string"}}},
    "result": {"type": "object", "properties": {"ok": {"type": "boolean"}},
               "required": ["ok"]},
    "succeeded_when": card_sent}}


@cache
def _order_desk() -> Any:
    from evenwhen.package.loader import load

    return load(TESTS_ROOT / "fixtures" / "packages" / "order_desk")


def inline_package(*, name: str, scenarios: Sequence[Any] | None = None,
                   reply: Any = None, tools: Mapping[str, Any] | None = None) -> Any:
    """The order desk of the tests' fixtures, loaded, under ``name``: its
    ``reply`` (by default one that says "Noted."), its tools (by default
    :data:`INLINE_TOOLS`) and its scenarios (by default
    :func:`inline_scenario`) replaced."""
    from dataclasses import replace

    from evenwhen.authoring import Reply
    from hosted import with_code

    return with_code(replace(_order_desk(), name=name),
                     reply=reply or (lambda *_: Reply(text="Noted.")),
                     tools=dict(INLINE_TOOLS if tools is None else tools),
                     scenarios=tuple(scenarios if scenarios is not None
                                     else (inline_scenario(),)))


# ---------------------------------------------------------------------------
# The two tiers
# ---------------------------------------------------------------------------

#: Repo-wide invariant gates, by path. Each of these walks the whole source
#: tree to answer a question about the repo's internal consistency — dead
#: symbols, duplicate implementations, import cycles, docstring paths, doc
#: drift. Their defining property is what makes them a tier rather than slow
#: tests: their work does not depend on which change is being made, so
#: re-running them on every inner-loop iteration re-derives an identical
#: answer at full cost. They are the suite's slowest tail and belong at a
#: landing boundary, run once, and that is what the `gate` marker buys:
#: `pytest` iterates, `pytest -m gate` clears the landing.
#:
#: A new whole-repo scan goes in this list; a test that merely happens to be
#: slow does not — slowness is a reason to fix the test, and only
#: change-independence earns the marker.
#:
#: A new scan also ships a proof of fire: a test that feeds the scan a known
#: offender and asserts it fails, because a scan that cannot fail looks
#: exactly like a scan with nothing to find.
GATE_TEST_PATHS = frozenset({
    "tests/test_dead_symbol_gate.py",
    "tests/test_library_boundary.py",
    "tests/test_duplicate_implementation_gate.py",
    "tests/test_source_hygiene.py",
    "tests/test_docstring_module_paths.py",
    "tests/test_import_cycles.py",
    "tests/test_import_sources.py",
    "tests/test_docs_do_not_drift.py",
    "tests/test_repo_placement.py",
    "tests/core/test_stage_id_registry.py",
    "tests/test_import_layering.py",
    "tests/test_schema_inventory.py",
    "tests/test_package_charters.py",
    "tests/test_skill_self_sufficiency.py",
    "tests/test_schema_docs_sync.py",
    "tests/test_docs_site.py",
    "tests/test_stop_reason_docs_sync.py",
    "tests/test_sizes.py",
    "tests/test_parameters.py",
    "tests/test_package_code_boundary.py",
    "tests/test_statements_name_no_command.py",
})

_REPO_ROOT = Path(__file__).resolve().parent.parent

#: An entry that matches no file is a scanner that has lost its marker: the
#: landing gate quietly stops running a whole-repo sweep. Checked at collection
#: so a scanner's rename fails in the same commit that makes it.
_missing = sorted(p for p in GATE_TEST_PATHS if not (_REPO_ROOT / p).exists())
assert not _missing, f"GATE_TEST_PATHS names files that do not exist: {_missing}"


def pytest_collection_modifyitems(items):
    """Mark every test in `GATE_TEST_PATHS` `gate`, in one place rather than a
    `pytestmark` line per file — the marker is a property of what the file
    scans, so the list of scanners is the reviewable artifact, and a reader
    asking "what does the landing gate cost me?" reads one tuple."""
    for item in items:
        try:
            rel = Path(item.fspath).resolve().relative_to(_REPO_ROOT).as_posix()
        except ValueError:  # a test outside the repo tree; not ours to tier
            continue
        if rel in GATE_TEST_PATHS:
            item.add_marker(pytest.mark.gate)


# -- a fake model ------------------------------------------------------------------------

class FakeModel:
    """A provider that answers from a queue of raw completions, each consumed
    once, and keeps every prompt and system message; when the queue is empty
    it answers one message of the counterpart's."""

    model = "fake-model"
    temperature = 0.0

    def __init__(self, completions: Sequence[str] | None = None) -> None:
        self.queue = list(completions or ())
        self.prompts: list[str] = []
        self.systems: list[str] = []

    def complete_with_metadata(self, prompt: str, *, system: str, session: str | None = None,
                               cached_prefix: int = 0):
        from evenwhen.core.completion import ProviderCompletion

        self.prompts.append(prompt)
        self.systems.append(system)
        raw = self.queue.pop(0) if self.queue else json.dumps(
            {"next": "continue", "message": "I say what my brief has me say."})
        return ProviderCompletion(output=raw, model=self.model, input_tokens=10, output_tokens=5)

    def to_run_parameters(self) -> dict:
        return {"provider": "fake-model", "model": self.model}


#: The brief a hand-built scenario row is played from.
INLINE_BRIEF = "Say one thing, then stop."


def inline_scenario(*, name: str = "inline_scenario", brief: str = INLINE_BRIEF,
                    given: Mapping[str, Any] | None = None) -> Any:
    """A scenario that sets nothing up, and briefs the counterpart with
    ``brief`` and ``given``."""
    from evenwhen.authoring import brief as briefing
    from evenwhen.authoring.scenario import Scenario

    def body(account):
        briefing(brief, dict(given or {}))

    return Scenario(name, "A simulated user with one thing to say.", body)


def planned_row(**overrides: Any) -> dict:
    """A planned episode for an inline package, for a test that builds the
    plan by hand."""
    from evenwhen.core.contracts import PLANNED_EPISODE_SCHEMA

    return {"schema": PLANNED_EPISODE_SCHEMA, "episode": "episode_001",
            "scenario": "inline_scenario", "number": 1, **overrides}


def write_planned(path: Any, rows: Sequence[Mapping[str, Any]]) -> Path:
    """Write planned episodes to ``path``, as a run writes its plan."""
    from evenwhen.core.data import write_jsonl

    path = Path(path)
    write_jsonl(path, list(rows))
    return path
