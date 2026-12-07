"""The tree the repo-wide gates scan: where its package's source, its tests,
its docs and its skills are. Every gate reads its paths from here.
"""
from __future__ import annotations

from pathlib import Path

#: The tree's root: the directory holding its `pyproject.toml`.
REPO = Path(__file__).resolve().parents[1]
#: The import name of the tree's package.
PACKAGE = "evenwhen"
#: The package's source.
SRC = REPO / "src" / PACKAGE
TESTS = REPO / "tests"
DOCS = REPO / "docs"
MKDOCS = REPO / "mkdocs.yml"
#: The skills the package ships, each `<name>/SKILL.md`.
SKILLS = SRC / "skills"
#: The templates of the files `evenwhen init` writes.
TEMPLATES = SRC / "package" / "templates"


def template_files() -> list[Path]:
    """Every template under `TEMPLATES`, in path order."""
    return sorted(path for path in TEMPLATES.rglob("*") if path.is_file())
