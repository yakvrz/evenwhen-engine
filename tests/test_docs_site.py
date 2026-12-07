"""Docs-site structure gate: nav completeness, link integrity, layout canon.

The published docs (docs/, served by mkdocs) get mechanized drift protection
alongside the sweeps in `tests/test_docs_do_not_drift.py`: every page is reachable
from the mkdocs nav, every internal link resolves, and the layout convention
(section directories with lowercase-hyphen names; the root holds only
index.md) cannot silently regress. The nav and the headings are parsed
textually so the gates do not depend on the `docs` optional extra
(pyyaml/mkdocs) — with one exception that says so and skips without it: the
check that the heading-slug rule reproduced here still matches what the
renderer emits.

Link integrity includes the anchor. mkdocs reports a dead `#anchor` at `INFO`,
so `mkdocs build --strict` goes green over one and the reader lands at the top
of the right page with nothing saying they missed.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from tree import DOCS, MKDOCS, REPO, SKILLS

_NAV_PAGE = re.compile(
    r"^\s+-\s+(?:\"[^\"]*\":\s+|'[^']*':\s+|[^:\"']+:\s+)?([A-Za-z0-9_./-]+\.md)\s*$", re.M
)
_MD_LINK = re.compile(r"\[[^\]]*\]\(([^)()\s]+)\)")


def _nav_pages() -> set[Path]:
    text = MKDOCS.read_text(encoding="utf-8")
    nav_start = text.index("\nnav:")
    return {DOCS / m.group(1) for m in _NAV_PAGE.finditer(text[nav_start:])}


def _doc_pages() -> set[Path]:
    return set(DOCS.rglob("*.md"))


def test_every_docs_page_is_in_the_nav():
    missing = {p.relative_to(DOCS) for p in _doc_pages() - _nav_pages()}
    assert not missing, (
        f"docs prompts not reachable from the mkdocs nav: {sorted(map(str, missing))}. "
        "Add each to mkdocs.yml under its section, or delete the prompt."
    )


def test_every_nav_entry_exists():
    ghosts = {p.relative_to(DOCS) for p in _nav_pages() - _doc_pages()}
    assert not ghosts, (
        f"mkdocs nav lists prompts that don't exist: {sorted(map(str, ghosts))}. "
        "The prompt was moved or deleted without updating the nav."
    )


#: The heading slug rule Python-Markdown's `toc` extension applies, which is
#: what puts the `id` on every rendered heading and therefore what an
#: intra-page `#anchor` has to match. Reproduced rather than imported so this
#: gate keeps working without the `docs` optional extra, and pinned by
#: `test_the_anchor_rule_matches_the_headings_the_site_actually_emits`.
#: Backticks and asterisk emphasis vanish from the rendered text; an
#: underscore does not — it is a `\w` character the slug keeps, so
#: `run_summary.json` anchors as `run_summaryjson`. Stripping it here would
#: manufacture anchors the renderer never emits, which the instrument check
#: below catches.
_INLINE_MARKUP = re.compile(r"`|\*\*|\*")
_EXPLICIT_ID = re.compile(r"\{\s*#([A-Za-z0-9_-]+)\s*\}\s*$")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")


def _slug(text: str) -> str:
    text = _INLINE_MARKUP.sub("", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[^\w\s-]", "", text).strip().lower()
    return re.sub(r"[-\s]+", "-", text)


def _anchors(md: Path) -> set[str]:
    """Every `#anchor` one page offers, duplicate headings numbered the way the
    toc extension numbers them."""
    seen: dict[str, int] = {}
    out: set[str] = set()
    fence = False
    for line in md.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith("```"):
            fence = not fence
            continue
        if fence:
            continue
        found = _HEADING.match(line)
        if not found:
            continue
        title = found.group(2)
        explicit = _EXPLICIT_ID.search(title)
        slug = explicit.group(1) if explicit else _slug(_EXPLICIT_ID.sub("", title))
        if not slug:
            continue
        count = seen.get(slug, 0)
        seen[slug] = count + 1
        out.add(slug if count == 0 else f"{slug}_{count}")
    return out


def _outside_fences(text: str) -> str:
    """The page with its fenced blocks blanked, line for line.

    A page that shows a command's output shows it verbatim, and this surface's
    own pages print citations as `[path](path)`. Inside a fence that is a
    character sequence the renderer never renders as a link, so a gate over
    links reads the prose only — and keeps the line numbers the prose sits on.
    """
    kept, fence = [], False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fence = not fence
            kept.append("")
            continue
        kept.append("" if fence else line)
    return "\n".join(kept)


def test_every_internal_docs_link_resolves():
    broken: list[str] = []
    for md in sorted(_doc_pages()):
        text = _outside_fences(md.read_text(encoding="utf-8"))
        for m in _MD_LINK.finditer(text):
            target = m.group(1)
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            path_part, _, anchor = target.partition("#")
            if not path_part:
                continue
            destination = (md.parent / path_part).resolve()
            line = text[: m.start()].count("\n") + 1
            if not destination.exists():
                broken.append(f"{md.relative_to(REPO)}:{line} -> {target}")
            elif anchor and destination.suffix == ".md" and anchor not in _anchors(destination):
                # The half that rots quietly. mkdocs reports a dead anchor at
                # `INFO`, so even `--strict` builds green over one, and a
                # cross-page link into a renamed section lands the reader at
                # the top of the right page with no sign anything is wrong.
                broken.append(f"{md.relative_to(REPO)}:{line} -> {target} (prompt exists, anchor does not)")
    assert not broken, "broken internal docs links:\n" + "\n".join(broken)


def test_docs_layout_canon():
    """Every page lives in a section directory with a lowercase-hyphen name;
    the docs root holds only index.md."""
    offenders: list[str] = []
    for md in sorted(_doc_pages()):
        rel = md.relative_to(DOCS)
        if len(rel.parts) == 1:
            if rel.name != "index.md":
                offenders.append(f"{rel} (root may hold only index.md)")
        elif not re.fullmatch(r"[a-z0-9-]+\.md", rel.name):
            offenders.append(f"{rel} (prompt names are lowercase-hyphen)")
    assert not offenders, (
        "docs layout canon breached:\n" + "\n".join(offenders)
    )


def test_the_anchor_rule_matches_the_headings_the_site_actually_emits():
    """Verify the instrument. `_slug` reproduces a rule that lives in another
    package, so it is checked against that package's real output rather than
    against itself: build the site and compare, page by page, the anchors this
    gate believes exist with the heading ids the renderer emitted.

    Skipped without the `docs` extra, which is the honest cost of not making
    mkdocs a test dependency — the link gate above still runs, on a rule this
    check confirms whenever the extra is installed.
    """
    mkdocs_config = pytest.importorskip("mkdocs.config", reason="the `docs` extra is not installed")
    mkdocs_build = pytest.importorskip("mkdocs.commands.build")
    import tempfile

    with tempfile.TemporaryDirectory() as out:
        config = mkdocs_config.load_config(str(MKDOCS), site_dir=out)
        config["plugins"].run_event("startup", command="build", dirty=False)
        mkdocs_build.build(config)
        config["plugins"].run_event("shutdown")
        disagreements: list[str] = []
        for md in sorted(_doc_pages()):
            rel = md.relative_to(DOCS).with_suffix("")
            rendered = Path(out) / rel / "index.html"
            if not rendered.exists():
                continue
            emitted = {m.group(1) for m in
                       re.finditer(r'<h[1-6][^>]*\sid="([^"]+)"', rendered.read_text(encoding="utf-8"))}
            missed = _anchors(md) - emitted
            if missed:
                disagreements.append(f"{md.relative_to(REPO)}: this gate claims {sorted(missed)}, "
                                     f"the renderer emitted {sorted(emitted)}")
    assert not disagreements, (
        "the anchor rule disagrees with the renderer, so the link gate above is "
        "checking against a fiction:\n" + "\n".join(disagreements)
    )


#: A block of Python a page shows that declares a requirement or a scenario.
_DECLARES = re.compile(r"^@(requirement|scenario)\b", re.M)

#: What a page's shown code runs under beside the scaffold's own: the words,
#: and Python's times, which a requirement computes with.
_PRELUDE = ("from datetime import date, datetime, time, timedelta\n"
            "from evenwhen.authoring import *  # noqa: F403\n")


def _declared_in(page: Path) -> tuple[list[str], list[str]]:
    """The blocks of Python a page shows that declare a requirement, and those
    that declare a scenario."""
    blocks = re.findall(r"```python\n(.*?)```", page.read_text(encoding="utf-8"), re.S)
    kinds = [set(_DECLARES.findall(block)) for block in blocks]
    return ([block for block, kind in zip(blocks, kinds, strict=True) if "requirement" in kind],
            [block for block, kind in zip(blocks, kinds, strict=True) if "scenario" in kind])


def _shown_code_faults(page: Path, directory: Path) -> list[str]:
    """What is wrong with the requirements and scenarios ``page`` shows, run
    as a package: the scaffold's files with the page's blocks added to
    `requirements.py` and `scenarios.py`. A scenario that gives `parameters=`
    runs in the scaffold `init` writes, reached through a registration, and any
    other in the order desk reached in Python, :data:`IN_PYTHON`, whose
    `environment.py` has `place_order`. The load refusing it is wrong, and so is
    anything it warns of on a line the page gave it."""
    from evenwhen.package import skeleton

    requirements, scenarios = _declared_in(page)
    registered = [block for block in scenarios if "parameters=" in block]
    scaffold = {rel.split("/", 1)[1]: text for rel, text in skeleton.files("order_desk").items()
                if rel.startswith("order_desk/") and rel.endswith((".py", ".json"))}
    faults = _faults_as_a_package(directory / "order_desk", scaffold, requirements, registered)
    in_python = [block for block in scenarios if block not in registered]
    if in_python:
        written = {one.name: one.read_text(encoding="utf-8") for one in IN_PYTHON.glob("*.py")}
        faults += _faults_as_a_package(directory / "in_python" / "order_desk", written, [],
                                       in_python)
    return faults


#: The order desk reached in Python, with no registration: the package a page's
#: scenario that gives no `parameters=` runs in.
IN_PYTHON = REPO / "tests" / "fixtures" / "packages" / "order_desk"


def _faults_as_a_package(package: Path, written: dict[str, str], requirements: list[str],
                         scenarios: list[str]) -> list[str]:
    from evenwhen.package.loaded import Refused
    from evenwhen.package.loader import load

    given = {"requirements.py": requirements, "scenarios.py": scenarios}
    ends = {}
    package.mkdir(parents=True)
    for name, text in written.items():
        ends[name] = len(text.splitlines()) + len(_PRELUDE.splitlines())
        added = "\n\n".join(given.get(name, ()))
        (package / name).write_text(
            text + ("\n" + _PRELUDE + "\n" + added if added else ""), encoding="utf-8")
    try:
        loaded = load(package)
    except Refused as refused:
        return [f"refused: {reason}" for reason in refused.reasons]
    named = {match.group(1) for block in requirements
             for match in re.finditer(r"^def ([a-z_][a-z0-9_]*)\(", block, re.M)}
    faults = []
    for warning in loaded.warnings:
        place = re.match(r"(requirements|scenarios)\.py:(\d+)", warning)
        untested = re.match(r"the requirement (\w+) records no check", warning)
        if (place and int(place.group(2)) > ends[f"{place.group(1)}.py"]) or (
                untested and untested.group(1) in named):
            faults.append(f"warned: {warning}")
    return faults


def _pages_showing_code() -> list[Path]:
    pages = [*sorted(DOCS.rglob("*.md")), *sorted(SKILLS.glob("*/SKILL.md")),
             REPO / "README.md"]
    return [page for page in pages if any(_declared_in(page))]


#: The pages known to show a requirement or a scenario: the sweep finding fewer
#: has stopped reading them.
SHOWN_CODE_PAGES = frozenset({
    "docs/reference/specification.md", "docs/concepts/language.md",
    "docs/getting-started/quickstart.md", "src/evenwhen/skills/package-authoring/SKILL.md"})


def test_every_requirement_and_scenario_a_page_shows_loads(tmp_path):
    """A reader can paste each requirement and scenario a page shows into the
    package `evenwhen init` writes: it loads, and its dry run warns of
    nothing on a line the page gave it — a name `RECORDS` and `TOOLS` do not
    declare, a line no synthetic episode ran, a requirement nothing tests.

    The scaffold is the base because it is the package every page's examples
    are written against: the order desk, its records and its tools. What a
    page shows beside it runs under the words and Python's times, which is
    what the pages tell an author to import."""
    pages = _pages_showing_code()
    shown = {str(page.relative_to(REPO)) for page in pages}
    assert SHOWN_CODE_PAGES <= shown, f"the sweep found code on only {sorted(shown)}"
    wrong = {}
    for number, page in enumerate(pages):
        directory = tmp_path / str(number)
        directory.mkdir()
        faults = _shown_code_faults(page, directory)
        if faults:
            wrong[str(page.relative_to(REPO))] = faults
    assert not wrong, f"prompt(s) showing code that does not load clean: {wrong}"


def test_the_shown_code_gate_catches_a_requirement_that_does_not_load(tmp_path):
    """Vacuity check: a page showing a requirement over a field `RECORDS` does
    not declare, one showing a requirement without its statement, and one
    asking a fact with parts as one phrase typed by an object, are each
    caught."""
    undeclared = tmp_path / "undeclared.md"
    undeclared.write_text(
        '```python\n@requirement(statement="The desk names the item of every order.")\n'
        "def names_the_item():\n"
        '    for order in records(at="end")["orders"]:\n'
        '        check(order["item"] != "")\n```\n', encoding="utf-8")
    (tmp_path / "a").mkdir()
    assert any("'item'" in fault for fault in _shown_code_faults(undeclared, tmp_path / "a"))

    undocumented = tmp_path / "undocumented.md"
    undocumented.write_text(
        "```python\n@requirement\ndef says_nothing():\n    check(True)\n```\n",
        encoding="utf-8")
    (tmp_path / "b").mkdir()
    faults = _shown_code_faults(undocumented, tmp_path / "b")
    assert faults and faults[0].startswith("refused:"), faults

    faulting = tmp_path / "faulting.md"
    faulting.write_text(
        '```python\n@requirement(statement="The desk cancels an order by its number.")\n'
        "def adds_to_an_order_id():\n"
        "    for call in conversation.calls:\n"
        '        if call.name == "cancel_order":\n'
        '            check(call.arguments["order_id"] + 1 > 0)\n```\n', encoding="utf-8")
    (tmp_path / "c").mkdir()
    [fault] = _shown_code_faults(faulting, tmp_path / "c")
    assert fault.startswith("refused:") and "TypeError" in fault, fault
