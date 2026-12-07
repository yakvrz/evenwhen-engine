"""The code and the environment a run was made by, in words: its commit, its interpreter and
Evenwhen's version, and what to say of a run kept in a linked git worktree."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from evenwhen.runs.code_revision import worktree_holding


def worktree_warning(path: str | Path) -> str | None:
    """What to say of a run kept at ``path`` inside a linked git worktree
    (:func:`~evenwhen.runs.code_revision.worktree_holding`); None where it is not in one."""
    worktree = worktree_holding(path)
    if worktree is None:
        return None
    return (f"{path} is inside the git worktree {worktree}: removing the worktree deletes the "
            "run with it. Keep runs outside a worktree, or copy them out before the worktree "
            "is removed")


def commit_said(revision: Mapping[str, Any] | None) -> str:
    """A code revision in a few characters: its commit, marked where its tree was
    not clean, or that none is recorded."""
    sha = (revision or {}).get("git_sha")
    if not sha:
        return "not recorded"
    return f"{sha[:12]}{'+dirty' if revision.get('dirty') else ''}"


def environment_line(summary: Mapping[str, list[str]]) -> str:
    """One line for a reader: the interpreter and package version."""
    if not summary.get("python") and not summary.get("evenwhen"):
        return "unrecorded (the run recorded no environment)"
    return (f"python {', '.join(summary.get('python') or ['?'])} · "
            f"evenwhen {', '.join(summary.get('evenwhen') or ['?'])}")


def code_revision_line(summary: Mapping[str, Any]) -> str:
    """One line for a reader: the sha and the working-tree state."""
    if summary.get("vcs") != "git":
        return "unrecorded (the run recorded no git revision)"
    shas = ", ".join(s[:12] for s in summary.get("git_shas") or [])
    dirty = summary.get("dirty")
    state = ("with uncommitted changes, so the sha doesn't identify the code" if dirty is True
             else "clean working tree" if dirty is False else "working-tree state unrecorded")
    return f"{shas} ({state})"
