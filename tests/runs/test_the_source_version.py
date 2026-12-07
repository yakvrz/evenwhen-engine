"""runs.code_revision.source_version: the commit a source tree is at, named from its release tags."""
from __future__ import annotations

import subprocess

from evenwhen.runs.code_revision import source_version


def _git(tree, *args):
    subprocess.run(["git", *args], cwd=tree, check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin:/opt/homebrew/bin"})


def test_a_tree_at_a_release_tag_and_after_it_is_named_from_the_tag(tmp_path):
    _git(tmp_path, "init", "-q")
    (tmp_path / "a").write_text("a")
    _git(tmp_path, "add", "a")
    _git(tmp_path, "commit", "-qm", "a")
    _git(tmp_path, "tag", "v0.6.0a2")
    _git(tmp_path, "tag", "v0.7.0")
    assert source_version(tmp_path).startswith("v0.7.0-0-g")
    (tmp_path / "b").write_text("b")
    _git(tmp_path, "add", "b")
    _git(tmp_path, "commit", "-qm", "b")
    assert source_version(tmp_path).startswith("v0.7.0-1-g")
    (tmp_path / "b").write_text("changed")
    assert source_version(tmp_path).endswith("-dirty")


def test_a_tree_git_can_say_nothing_of_is_unknown(tmp_path):
    assert source_version(tmp_path) == "unknown"
