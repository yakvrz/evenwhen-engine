"""Offline subprocess subject: real dispatch/runner around explicitly stalled fakes."""
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import evenwhen.cli.judge as judge_cli
import evenwhen.cli.main as cli
import evenwhen.cli.run_command as run_command_cli
from conftest import FakeModel, inline_package, planned_row, write_planned, write_profile
from evenwhen.authoring import Reply
from evenwhen.cli.printed import PRINTED
from evenwhen.core import provider_transport
from evenwhen.episodes import runner
from evenwhen.episodes.model_simulated_user import ModelSimulatedUser
from evenwhen.episodes.settings import Players, PlayingLimits, Spans
from evenwhen.episodes.sources import AgentSource
from evenwhen.jobs import in_process

mode, output, deadline = sys.argv[1:]
root = Path(output)
root.mkdir()


def one_message(messages, session_id, account, traceparent):
    """The agent, in process: its one response says one message and ends
    the episode, so an episode no stall holds completes at once."""
    return Reply(text="A completed message.", done=True)


def blocked_worker():
    threading.Event().wait()


def judging_wait():
    threading.Event().wait()


def blocked_transport(*args, **kwargs):
    threading.Event().wait()


def stage(request):
    if mode == "stage":
        judging_wait()
    elif mode in ("provider", "request_timeout"):
        provider_transport._TRANSPORT.post = blocked_transport
        provider_transport._post_once(url="https://unused.invalid", headers={}, body=b"{}",
                               timeout=0.05 if mode == "request_timeout" else 60)
    else:
        loaded = inline_package(name="stall_subject")
        plan = root / "planned_episodes.jsonl"
        names = (["completed", "blocked", "failure"] if mode == "failure"
                 else ["completed", "blocked"])
        if mode == "success":
            names = ["completed"]
        if mode == "failure":
            names += [f"queued_{i}" for i in range(8)]
        write_planned(plan, [planned_row(episode=name) for name in names])
        original = runner.play_one

        def episode(**kwargs):
            name = kwargs["planned"]["episode"]
            if name == "blocked":
                blocked_worker()
            if name == "failure":
                while not any(p.stat().st_size for p in root.glob("episodes.jsonl*")):
                    time.sleep(0.005)
                (root / "failure_reached").touch()
                raise RuntimeError("injected worker failure")
            if name.startswith("queued"):
                (root / "queued_started").touch()
                blocked_worker()
            return original(**kwargs)

        runner.play_one = episode
        runner.play_episodes(observer=PRINTED,
            package=loaded, planned_path=plan, run_dir=root,
            players=Players(AgentSource(reply=one_message), ModelSimulatedUser(FakeModel())),
            limits=PlayingLimits(max_turns=2, max_parallelism=2,
                                 deadline=request.deadline if mode == "stops" else None),
            spans=Spans())
    return SimpleNamespace(estimate=None, pending=False, failed=False)


cli.STOP_GRACE_SECONDS = 0.3
judge_cli.judge = stage
run_command_cli.play = stage
command = "judge" if mode in ("stage", "provider", "request_timeout") else "run"
profile = write_profile(root.parent / "profile.toml", limits={"deadline_seconds": float(deadline)})
sys.argv = ["evenwhen", command, "--package", "unused", "--profile", str(profile),
            "--max-cost", "1"]
if command == "judge":
    sys.argv += ["--run", str(root)]
else:
    sys.argv += ["--out-dir", str(root), "--simulated-user-model", "fake-model",
                 "--agent-version", "unused"]
# When the command starts, beside the run: the caller times the command from
# here, not from the interpreter's start-up and imports.
(root.parent / "started").write_text(repr(time.time()))
cli.entrypoint(in_process.services())
