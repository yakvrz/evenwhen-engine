"""The code and the environment a run was made by: the git revision of Evenwhen's own source
tree, the interpreter and Evenwhen's version, as a run's lineage records them, and the linked git
worktree a run is kept in."""

from __future__ import annotations

import importlib.metadata
import platform
import subprocess
import tomllib
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

#: How ``capture_environment`` marks Evenwhen running from a checkout,
#: where its version alone does not name its code and the git sha does.
SOURCE_TREE = "(source tree)"
#: The engine's distribution, which this source tree's pyproject.toml declares.
ENGINE_DISTRIBUTION = "evenwhen-engine"
#: The distributions that install the engine, in the order its version is read from them: the
#: engine's own, and ``evenwhen``, the developer's install, which holds the engine's developer
#: side.
DISTRIBUTIONS = (ENGINE_DISTRIBUTION, "evenwhen")


def _find_repo_root(start: Path) -> Path | None:
    """Walk `start` and every parent looking for a `.git` entry. `.git` may be
    a directory (an ordinary checkout) or a file (a git worktree's `gitdir:`
    pointer) — `Path.exists()` treats both as found, which is exactly what a
    worktree needs. `None` when the walk runs out of parents — never a
    guessed root."""
    for candidate in (start, *start.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


@lru_cache(maxsize=1)
def worktree_holding(path: str | Path) -> Path | None:
    """The linked git worktree ``path`` is inside, by its top directory:
    removing that worktree deletes what it holds, a run among it. None where
    ``path`` is in a repository's main working tree, in no repository, or
    where git cannot say."""
    held = Path(path).resolve()
    while not held.is_dir() and held != held.parent:
        held = held.parent
    try:
        found = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir",
             "--show-toplevel"], cwd=held, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    lines = found.stdout.splitlines()
    if found.returncode != 0 or len(lines) != 3:
        return None
    git_dir, common, top = lines
    return Path(top) if Path(git_dir).resolve() != Path(common).resolve() else None


def _source_tree() -> Path | None:
    """Evenwhen's own source tree, where the code running was imported from
    one: the directory two above the package's, ``<tree>/src/evenwhen``,
    whose ``pyproject.toml`` declares the project ``evenwhen-engine``. None for an
    installed distribution, wherever it is installed: inside a project's own
    checkout, the checkout is the project's, not Evenwhen's."""
    code_dir = Path(__file__).resolve().parents[1]
    tree = code_dir.parents[1]
    pyproject = tree / "pyproject.toml"
    if code_dir.name != "evenwhen" or code_dir.parent.name != "src" or not pyproject.is_file():
        return None
    try:
        declared = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    project = declared.get("project")
    if isinstance(project, dict) and project.get("name") == ENGINE_DISTRIBUTION:
        return tree
    return None


def capture_code_revision() -> dict[str, Any]:
    """The git revision of the code running this run, so a run names the
    exact code that produced it: recorded only where the code runs from
    Evenwhen's own source tree (:func:`_source_tree`), and
    ``{"vcs": "unavailable"}`` otherwise, or where git is absent or the
    tree is no checkout. An installed distribution has no revision of its
    own: the checkout around it, a project it is installed into, is
    another's code.

    Anchored on this module's own ``__file__``, never the CWD: a command can
    be invoked from anywhere, and the checkout that matters is the one this
    code ships from. The stamp names the checkout as it was read, not a proof
    that every line executing after it was read from that same checkout.

    ``dirty`` is whether the tree holds a tracked file changed, or an untracked
    file ``.gitignore`` does not ignore: what is ignored is no part of the tree.
    """
    tree = _source_tree()
    root = _find_repo_root(tree) if tree is not None else None
    if root is None:
        return {"vcs": "unavailable"}
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root,
                              capture_output=True, text=True, timeout=5)
        if head.returncode != 0:
            return {"vcs": "unavailable"}
        status = subprocess.run(["git", "status", "--porcelain"], cwd=root,
                                capture_output=True, text=True, timeout=5)
        dirty = bool(status.stdout.strip()) if status.returncode == 0 else None
        return {"vcs": "git", "git_sha": head.stdout.strip(), "dirty": dirty}
    except (OSError, subprocess.SubprocessError):
        return {"vcs": "unavailable"}


def source_version(tree: Path) -> str:
    """The commit a source tree is at, as ``git describe`` names it from the release tags,
    ``v0.7.0-3-g1a2b3c4``, with ``-dirty`` where it holds uncommitted changes; "unknown" where
    git can't say."""
    try:
        described = subprocess.run(
            ["git", "describe", "--dirty", "--tags", "--long", "--always",
             "--match", "v[0-9]*.[0-9]*.[0-9]*", "--exclude", "v*[!0-9.]*"],
            cwd=tree, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return described.stdout.strip() if described.returncode == 0 and described.stdout.strip() \
        else "unknown"


def capture_environment() -> dict[str, str]:
    """The interpreter and the package that produced a run: the versions a
    reader needs beside the git sha to reproduce a prompt-building run.
    ``evenwhen`` is the installed distribution's version and ``code_dir`` is
    the directory the running package was imported from — the two differ when
    the code ran from a checkout while another install holds the metadata.
    Dependency versions are not recorded; the package pins them."""
    code_dir = Path(__file__).resolve().parents[1]
    tree = _source_tree()
    if tree is not None:
        # Running from a checkout: the checkout's own commit, not whichever
        # distribution happens to own the metadata on this machine.
        package = f"{source_version(tree)} {SOURCE_TREE}"
    else:
        package = next(
            (one for one in map(_installed, DISTRIBUTIONS) if one is not None), "unavailable")
    return {"python": platform.python_version(), "evenwhen": package, "code_dir": str(code_dir)}


def _installed(distribution: str) -> str | None:
    """The version of ``distribution`` installed, or None where it is not."""
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return None


def environment_summary(lineage: Mapping[str, Any] | None) -> dict[str, list[str]]:
    """The interpreter and package version the run recorded."""
    env = (lineage or {}).get("environment")
    if not isinstance(env, Mapping):
        return {"python": [], "evenwhen": []}
    out: dict[str, list[str]] = {"python": [], "evenwhen": []}
    for key in out:
        value = env.get(key)
        if isinstance(value, str):
            out[key].append(value)
    return out


def code_revision_summary(lineage: Mapping[str, Any] | None) -> dict[str, Any]:
    """The code that produced a run, read off its recorded revision: the git
    sha, and whether it ran from a working tree with uncommitted changes.
    `dirty: True` means the code is not identified by the sha alone.
    `vcs: "unavailable"` when the run recorded no git revision."""
    rev = (lineage or {}).get("code_revision")
    if not isinstance(rev, Mapping) or rev.get("vcs") != "git":
        return {"vcs": "unavailable"}
    sha = rev.get("git_sha")
    shas = [sha] if isinstance(sha, str) else []
    if not shas:
        return {"vcs": "unavailable"}
    dirty = rev.get("dirty") if isinstance(rev.get("dirty"), bool) else None
    return {"vcs": "git", "git_shas": shas, "dirty": dirty}
