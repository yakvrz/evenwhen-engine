"""The skills a coding agent uses, and the standards beside them, written to a directory. The
engine ships the lab's own skills; the developer's install writes its own, from its own folder."""
from __future__ import annotations

from dataclasses import dataclass
from importlib.resources.abc import Traversable
from pathlib import Path

from evenwhen.core.observer import Observer
from evenwhen.core.refusal import Refusal
from evenwhen.package.library import library
from evenwhen.standards.reference_page import render_standards_beside_the_skills


@dataclass(frozen=True)
class SkillsRequest:
    """Which skills to write, each ``<name>/SKILL.md`` in the folder ``skills``, and where: the
    directory ``out``."""

    out: str
    observer: Observer
    skills: Traversable


def write_skills(request: SkillsRequest) -> list[Path]:
    """Write each skill of the request's folder, ``<name>/SKILL.md``, to
    ``<out>/<name>/SKILL.md``, and beside them the standards
    reference the mutation-testing skill points to, ``<out>/standards.md``,
    rendered from the library's listing as the documentation's page is. Every file
    already there is read first: where one holds other text, nothing is
    written. Each file is said as it is written or kept; the files written."""
    shipped = request.skills
    files = {f"{one.name}/SKILL.md": ("the skill", one.joinpath("SKILL.md").read_bytes())
             for one in shipped.iterdir() if one.joinpath("SKILL.md").is_file()}
    files["standards.md"] = ("the standards reference",
                             render_standards_beside_the_skills(library().listing()).encode("utf-8"))
    out = Path(request.out)
    order = [*sorted(name for name in files if name != "standards.md"), "standards.md"]
    other = [str(out / name) for name in order
             if (out / name).exists() and not _holds(out / name, files[name][1])]
    if other:
        there = f"{', '.join(other)} already there with other text"
        raise Refusal(f"{there}, so nothing was written",
                      cli_statement=f"{there}; move it aside, or name another --out-dir. Nothing "
                      "was written")
    written = []
    for name in order:
        what, text = files[name]
        path = out / name
        if path.exists():
            request.observer.output(f"kept {path}: it already has {what}")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text)
        written.append(path)
        request.observer.output(f"wrote {path}")
    other = "" if out.parts[-2:] == (".claude", "skills") else ", such as .claude/skills"
    request.observer.status(f"The skills are in {out}.", quotes=False,
                            advice=" If your coding agent loads skills from another directory"
                            f"{other}, name it with --out-dir.")
    return written


def _holds(path: Path, text: bytes) -> bool:
    """Whether ``path`` is a file holding ``text``, byte for byte."""
    try:
        return path.is_file() and path.read_bytes() == text
    except OSError:
        return False
