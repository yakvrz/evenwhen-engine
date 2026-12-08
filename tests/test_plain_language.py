"""Everything a customer or their coding agent reads uses the project's standard terms: the docs,
the README, the skills, the scaffold and ``--help``.

A term a stored file or a code sample still uses may appear as code, in backticks or a fenced block,
since that names something literally. Prose may not use it. "(s)" as a plural is banned everywhere,
and "release" may only mean Evenwhen's own software releases, as the short list below allows.
"""
from __future__ import annotations

import contextlib
import io
import re
from pathlib import Path

import pytest

from evenwhen.cli.main import PLAYING_AND_JUDGING, build_parser
from evenwhen.package import skeleton
from tree import REPO, SKILLS

pytestmark = pytest.mark.gate

#: What each replaced term is replaced with. Only the terms with no
#: other meaning in these pages are here: "page", "kept", "reading" and "measures" have ordinary
#: senses, so they stay out.
REPLACED = {
    r"--release\b": "--agent-version",
    r"\brelease (check|run)s?\b": "CI check, CI run",
    r"\bplanted\b": "injected",
    r"\bfired\b|\bfiring\b": "triggered",
    r"\bfirst reader\b": "first pass",
    r"\bsecond (look|reading)\b": "second pass",
    r"\bsecond reader\b": "second-pass annotator",
    r"\bnot kept\b": "rejected",
    r"\bnot read again\b": "not re-read",
    r"\breaders?\b": "annotator",
    r"\breadings\b": "labels",
    r"\btable of readings\b": "label table",
    r"\bgrants?\b": "budget",
    r"\bceiling\b": "budget limit, upper bound",
    r"\bcounterparts?\b": "simulated user",
    r"\bepisodes?\b": "conversation",
    r"\bdesks?\b": "agent",
    r"\bseats?\b": "role",
    r"\bhappenings?\b": "event",
    r"\bjudged anew\b": "re-judged",
    r"\bOpus backs\b": "precision against a named reference",
    r"\bfalse flags\b": "false positives",
    r"\bstand-in\b": "mock",
    r"\bcut off\b": "truncated",
    r"\bjudging setup\b": "judge configuration",
    r"\bjudge protocol\b": "prompt version",
    r"\bthe judge that hears\b": "audio judge",
    r"\breceipts?\b": "run summary",
    r"\bcandidates?\b": "this version",
    r"\bbreach(es|ed)?\b": "flag",
    r"\bverdicts?\b": "result",
}

#: Evenwhen's own software releases, the one sense "release" keeps on these pages.
RELEASE = re.compile(r"\breleases?\b", re.I)
OWN_RELEASES = ("release wheel", "product releases", "at every release")

#: A wrong plural.
PLURAL = re.compile(r"\w\((s|es)\)")

#: Code, and what is about to be read as code.
_FENCE = re.compile(r"^( *)(```|~~~).*?^\1(```|~~~) *$", re.M | re.S)
_INLINE = re.compile(r"`[^`]*`")


def _prose(text: str) -> str:
    """``text`` without its fenced blocks and inline code, line for line."""
    def blanked(match: re.Match) -> str:
        return "\n" * match.group(0).count("\n")
    return _INLINE.sub(blanked, _FENCE.sub(blanked, text))


def _pages() -> list[Path]:
    return [*sorted((REPO / "docs").rglob("*.md")), REPO / "README.md",
            *sorted(SKILLS.rglob("SKILL.md"))]


def _found(text: str, where: str) -> list[str]:
    """Each use of a replaced term in ``text``, named by where it is."""
    found = []
    for number, line in enumerate(text.splitlines(), start=1):
        for pattern, term in REPLACED.items():
            for match in re.finditer(pattern, line, re.I):
                found.append(f"{where}:{number}: {match.group(0)!r}, use {term!r}: {line.strip()}")
        if RELEASE.search(line) and not any(own in line for own in OWN_RELEASES):
            found.append(f"{where}:{number}: 'release', use 'agent version': {line.strip()}")
        if PLURAL.search(line):
            found.append(f"{where}:{number}: '(s)' as a plural: {line.strip()}")
    return found


def test_no_page_uses_a_replaced_term():
    found = [one for page in _pages()
             for one in _found(_prose(page.read_text(encoding="utf-8")),
                               str(page.relative_to(REPO)))]
    assert not found, "\n".join(found)


def test_no_page_shows_a_flag_the_parser_does_not_have_under_a_replaced_name():
    shown = [f"{page.relative_to(REPO)}: --release" for page in _pages()
             if "--release" in page.read_text(encoding="utf-8")]
    assert not shown, "\n".join(shown)


def test_the_ci_workflow_says_ci_run_and_new_version():
    text = (REPO / "docs" / "guides" / "ci-check.yml").read_text(encoding="utf-8")
    found = _found(text, "ci-check.yml")
    assert not found, "\n".join(found)
    assert not re.search(r"\bbuilds?\b", text, re.I)


def _help_of(argv: list[str]) -> str:
    said = io.StringIO()
    with contextlib.redirect_stdout(said), pytest.raises(SystemExit):
        build_parser().parse_args([*argv, "--help"])
    return said.getvalue()


#: Every command the parser has.
COMMANDS = ["init", "validate", "tools", "skills", "standards", *PLAYING_AND_JUDGING, "show",
            "report", "compare", "verify", "recheck", "calibrate"]


@pytest.mark.parametrize("command", COMMANDS)
def test_no_help_uses_a_replaced_term(monkeypatch, command):
    monkeypatch.setenv("COLUMNS", "1000")
    found = _found(_help_of([command]), f"{command} --help")
    assert not found, "\n".join(found)


def test_the_top_level_help_uses_no_replaced_term(monkeypatch):
    monkeypatch.setenv("COLUMNS", "1000")
    found = _found(_help_of([]), "evenwhen --help")
    assert not found, "\n".join(found)


@pytest.mark.parametrize("voice", [False, True], ids=["chat", "voice"])
def test_the_scaffold_uses_no_replaced_term(tmp_path, voice):
    """The scaffold's files as ``evenwhen init`` writes them. A name such as ``order_desk`` or
    ``order-desk-v1`` is the example's own, and code keeps the operator's words."""
    package = tmp_path / "evals"
    skeleton.write(package, skeleton.VOICE if voice else skeleton.CHAT)
    found = []
    for path in sorted(tmp_path.rglob("*")):
        if path.is_file() and path.suffix in (".py", ".md", ".json", ".toml"):
            text = path.read_text(encoding="utf-8")
            text = re.sub(r"order[-_]desk[-\w]*", "", text)
            found += _found(_prose(text), str(path.relative_to(tmp_path)))
    assert not found, "\n".join(found)


def test_a_replaced_term_in_prose_is_found():
    assert _found("The candidate came to a breach 3 time(s).", "here")
    assert not _found(_prose("The field is `episode`, in `episodes.jsonl`."), "here")
    assert not _found(_prose("```\nbreach\n```\n"), "here")
    assert _found("A new release of your agent.", "here")
    assert not _found("Install the release wheel.", "here")
