"""A run kept inside a linked git worktree is deleted with the worktree:
``run`` and ``judge`` warn where the run's directory is inside one, and say
nothing in a repository's main working tree or outside any repository."""
from __future__ import annotations

import shutil
import subprocess

import pytest

from evenwhen.runs.code_revision import worktree_holding
from evenwhen.runs.code_revision_text import worktree_warning

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def _git(*args, cwd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def repository(tmp_path):
    """A repository with one commit, and a worktree of it linked beside it."""
    main = tmp_path / "main"
    main.mkdir()
    _git("init", "-q", cwd=main)
    _git("commit", "-q", "--allow-empty", "-m", "start", cwd=main)
    _git("worktree", "add", "-q", str(tmp_path / "linked"), cwd=main)
    return main, (tmp_path / "linked").resolve()


def test_a_run_inside_a_linked_worktree_is_named_with_its_worktree(repository):
    _main, linked = repository
    run = linked / "runs" / "first"
    assert worktree_holding(run) == linked
    warning = worktree_warning(run)
    assert warning.startswith(f"{run} is inside the git worktree {linked}: removing the "
                              "worktree deletes the run with it")


def test_a_run_in_the_main_working_tree_or_in_no_repository_is_said_nothing_of(
        repository, tmp_path):
    main, _linked = repository
    assert worktree_holding(main / "runs" / "first") is None
    outside = tmp_path / "elsewhere" / "runs"
    outside.mkdir(parents=True)
    assert worktree_warning(outside) is None
