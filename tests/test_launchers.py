"""`./evenwhen` — the committed launcher, smoke-tested for real.

It exists to kill one class outright: in a git worktree, a bare `python3 -m
evenwhen...` resolves to the pip-editable install of the main checkout — no
error, just a silently wrong CLI surface that may lack the commands the
worktree's branch added. pytest is immune because
`pyproject.toml` pins `pythonpath = ["src"]`, which makes the trap worse:
the suite says one thing and a hand check says another.

So this test runs it the way a hand check does — as a subprocess, through
whatever `/bin/sh` is — rather than importing anything. A launcher that only
works when the suite's own sys.path is already correct would be a launcher that
does not do its job. It is run from a directory that is not the repo, because
resolving its own location is the whole mechanism.
"""
from __future__ import annotations

import shutil
import subprocess

import pytest

from conftest import REPO_ROOT


def _usage_prog() -> str:
    """The parser's own `prog`, read off the parser — never transcribed, so a
    renamed program fails here instead of drifting past a hardcoded string."""
    from evenwhen.cli.main import build_parser

    return build_parser().prog


def test_the_launcher_runs_the_current_checkouts_cli(tmp_path):
    if shutil.which("sh") is None:  # pragma: no cover - POSIX-less host
        pytest.skip("no POSIX sh on this host")
    script = REPO_ROOT / "evenwhen"
    assert script.is_file(), "./evenwhen is missing"

    result = subprocess.run(
        ["sh", str(script), "--help"],
        cwd=tmp_path, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert f"usage: {_usage_prog()}" in result.stdout


def test_the_launcher_is_executable():
    """It is typed as `./evenwhen`, not `sh evenwhen` — the mode bit is part of the
    deliverable, and a launcher that has to be prefixed is one more thing to
    remember at exactly the moment the shadow bites."""
    import os

    script = REPO_ROOT / "evenwhen"
    assert os.access(script, os.X_OK), "./evenwhen is not executable (chmod +x)"
