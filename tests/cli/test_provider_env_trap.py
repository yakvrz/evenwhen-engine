"""The provider-env trap, closed structurally: an ambient
``EVENWHEN_API_BASE_URL`` — one already sitting in the shell environment
before this invocation loaded any ``--env-file``/``--profile`` — must never
silently become the provider default of the judge or of the counterpart's
model. Prose warnings do not defend against it: a stale shell export flips a
live run onto the wrong provider and bills there without anyone noticing. The
refusal itself is `cli.provider_defaults.refuse_if_ambient_api_base_url`,
unit-tested directly in `test_provider_defaults.py`; this file exercises it
through the real entry point, `cli.main.main`.
"""
from __future__ import annotations

import os

import pytest

import lab_command
from evenwhen.cli import run_command

# `run` carries the flag guarded as the command line is read (`--judge-api-base-url`) and
# reaches the guard (right after `parser.parse_args`, before
# `args.func`) with no file on disk needing to exist — argparse never checks that. The
# counterpart's is guarded once the run knows it plays text (`test_a_spoken_run.py`).
# The handler is stubbed in every test that must get past the guard, so a "proceeds" test
# never does real file IO or reaches a provider (no model call of any kind).
_RUN_ARGV = [
    "run", "--package", "package", "--out-dir", "out",
    "--agent-version", "client-endpoint-label",
]


def _stub_out_the_stage(monkeypatch):
    """The run's own handler. Stubbing it means a "proceeds" test proves only that the
    guard let the call through, never that the run itself did anything."""
    monkeypatch.setattr(run_command, "run", lambda args: None)


def test_ambient_base_url_without_explicit_flag_refuses(monkeypatch, tmp_path):
    """No --env-file/--profile on this invocation, no explicit --judge-api-base-url: the
    ambient value would otherwise flow straight into the judge's provider unannounced.
    The refusal names the variable, its value, the offending flag, and both sanctioned
    outs (an explicit flag, or unsetting the shell export)."""
    monkeypatch.chdir(tmp_path)  # no real .env underfoot to preload
    monkeypatch.setenv("EVENWHEN_API_BASE_URL", "https://ambient.example/v1")
    _stub_out_the_stage(monkeypatch)

    with pytest.raises(SystemExit) as exc_info:
        lab_command.main(_RUN_ARGV)

    message = str(exc_info.value)
    assert "EVENWHEN_API_BASE_URL" in message
    assert "https://ambient.example/v1" in message
    assert "--judge-api-base-url" in message
    assert "unset EVENWHEN_API_BASE_URL" in message


def test_ambient_base_url_with_explicit_flag_proceeds(monkeypatch, tmp_path):
    """The same ambient value is allowed the moment the operator names it explicitly on
    every guarded flag the command carries — an explicit flag always wins, at any
    value."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EVENWHEN_API_BASE_URL", "https://ambient.example/v1")
    _stub_out_the_stage(monkeypatch)

    rc = lab_command.main(_RUN_ARGV + ["--judge-api-base-url", "https://ambient.example/v1",
                                 "--simulated-user-api-base-url", "https://ambient.example/v1"])
    assert rc == 0


def test_base_url_from_named_env_file_proceeds_with_no_ambient_value(monkeypatch, tmp_path):
    """No ambient var exists; the value arrives only via the --env-file this invocation
    named itself. Deliberate, not ambient — never refused."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("EVENWHEN_API_BASE_URL", raising=False)
    _stub_out_the_stage(monkeypatch)
    envf = tmp_path / "provider.env"
    envf.write_text("EVENWHEN_API_BASE_URL=https://proxy.example/v1\n")

    assert lab_command.main(_RUN_ARGV + ["--env-file", str(envf)]) == 0


def test_no_ambient_value_at_all_proceeds(monkeypatch, tmp_path):
    """The usual setup — no EVENWHEN_API_BASE_URL anywhere — pays nothing: with
    no ambient value there is nothing for a parsed flag to match."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("EVENWHEN_API_BASE_URL", raising=False)
    _stub_out_the_stage(monkeypatch)

    rc = lab_command.main(_RUN_ARGV)
    assert rc == 0


def test_help_works_with_ambient_base_url_set(monkeypatch, tmp_path):
    """--help must never be blocked: argparse's own help action exits before the guard
    ever runs, and an ambient value must not change that."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EVENWHEN_API_BASE_URL", "https://ambient.example/v1")

    with pytest.raises(SystemExit) as exc_info:
        lab_command.main(["--help"])
    assert exc_info.value.code == 0


def test_sequential_invocations_in_one_process_do_not_poison_the_ambient_snapshot(tmp_path, monkeypatch):
    """The guard's definition of ambient is per invocation, kept true by
    `main()` restoring `os.environ` on exit. Without the restore, call N's own
    `.env` preload (load_dotenv writes through) survives into call N+1's
    pre-preload snapshot, and the guard refuses a value the invocation's own
    default env-file supplied — every multi-stage orchestration in one process
    (and every test file after the first) then trips on its own tail."""
    monkeypatch.delenv("EVENWHEN_API_BASE_URL", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("EVENWHEN_API_BASE_URL=https://declared.example/v1\n")

    for attempt in ("first", "second"):
        code = lab_command.main(["ls"])
        assert code == 0, f"the {attempt} invocation refused its own env-file's value"
    assert "EVENWHEN_API_BASE_URL" not in os.environ, (
        "main() leaked its env-file load into the process environment")
