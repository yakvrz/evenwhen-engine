"""What may not appear in the prose this distribution ships.

The scope: src prose is docstrings and comments; a string constant that is data
(a sentence a model is asked, a field of the agent's API) is not prose, but one
long enough to be a sentence someone is shown — a refusal, a report line, a
``--help`` entry — holds to the same rule as a comment. A page under `docs/`, a
skill and the two root pages are prose whole, every line of them, and hold to
the stricter bar: their reader has the CLI, the library, the docs site and the
skills and nothing else, so a date, a package name or a path into a working
tree resolves to nothing for them.

What lands here is what can fail cleanly with no allowlist:

  1. a calendar date;
  2. a corpus package's multi-word name, derived from the corpus on disk rather
     than listed — a hand-written list misses packages as they land;
  3. a development period named as a thing;
  4. an internal register id, in prose and in what the CLI prints;
  5. prose narrating what the code was;
  6. a pointer into a private record — a backlog, a decision register, a
     working-notes tree, a second checkout;
  7. an internal role, and a coordinate in a document that is not here;
  8. a word written in capitals. Its list of words spelled in capitals names
     words, never lines: an acronym is spelled so wherever it stands, and the
     list exempts nothing a sentence shouts.

The tuning is the work, not the ban list. Most of these shapes have a live
neighbour in this tree: a run is ordered, so "the earlier message" is that
order and not a history; "journal" is an ordinary noun, so the bare word
points nowhere; a replaced schema id is a thing this code refuses by name.
Each pattern is written to the shape with no live sense here, and the note
above it says which sense it gives up. A pattern that fires on correct prose
gets an allowlist, and a gate with an allowlist gets ignored — so a shape
that cannot fail cleanly stays out, and is named as staying out:

  - run-result figures — nothing tells "73.4% on that run" from "95% Wilson".
  - a package's single-word name (`refunds`, `moderation`) — ordinary
    vocabulary prose legitimately uses; only the multi-word names are
    unambiguously provenance.
  - a bare "the journal" meaning a private record — indistinguishable from the
    ordinary noun.
"""
from __future__ import annotations

import ast
import io
import re
import tokenize
from pathlib import Path

from tree import REPO, SKILLS, SRC, TEMPLATES, TESTS, template_files

_DATE = re.compile(r"\b20\d\d-\d\d(-\d\d)?\b")

#: A development period named as a thing — "the streak era", "the conformance
#: era", "this era", "pre-this-era". The one narration shape that is separable
#: by pattern, which is why it lands here and the rest of the narration class
#: does not: `era` is not vocabulary this system has any other use for. A reader
#: holding the CLI and the library cannot resolve which period is meant, and the
#: sentence is stale the moment the next one starts.
#:
#: Word-bounded, so `general`/`operate`/`several` are untouched and `streak-era`
#: is caught (a hyphen is a boundary). `examples/` is out of scope and must
#: stay out: what a package holds is data, not prose.
_DEV_PERIOD = re.compile(r"\bera('?s)?\b", re.I)

#: The one corpus. Tests own their subjects — a suite specimen lives under
#: `tests/fixtures/`, and `examples/` is a living corpus: run output,
#: replaced whenever a package is re-authored and legitimately incomplete
#: mid-run (a package awaiting adoption has no `requirements.py`) — so a test
#: standing on it couples the suite to a research artifact and goes red for
#: reasons that have nothing to do with the code under test.
#:
#: The prose sweep is a different thing and reads `examples/` whole: this
#: doctrine says what a behaviour test may stand on, while `_published_prose`
#: reads the docstrings and comments of everything this distribution ships,
#: asserts nothing about any package's code, and cannot go red for a package's
#: state.
CORPORA = ("examples",)

#: The tree's own root pages, read by every sweep of shipped prose.
ROOT_PAGES = tuple(REPO / name for name in ("README.md", "CONTRIBUTING.md", "CLAUDE.md"))
#: The tree's launchers, shell scripts read for their comments.
LAUNCHERS = (REPO / "evenwhen",)
#: Floors the sweeps hold, so a broken walk cannot pass by finding nothing:
#: the skills, and the pages of each sweep's own scope; and the modules the
#: published sweep reads. Tripwires just under the real counts.
FEWEST_SKILLS = 3
FEWEST_PERIOD_PAGES = 20
FEWEST_PUBLISHED_PAGES = 25
FEWEST_PUBLISHED_MODULES = 80
FEWEST_CAPITALS_PAGES = 30



def _corpus_package_names() -> re.Pattern[str]:
    """Every multi-word package name in the corpus, read off disk.

    Derived, not listed — a hand-written list misses packages and lets their
    names sit in prose with the gate green. Multi-word only: a single-word
    directory name is ordinary English, and gating it would fire on test
    vocabulary rather than on provenance or reliance."""
    names = set()
    for corpus in CORPORA:
        for path in (REPO / corpus).iterdir():
            if path.is_dir() and "_" in path.name and not path.name.startswith("."):
                names.add(path.name)
    assert names, "no package names derived — the scan broke"
    return re.compile(r"\b(" + "|".join(sorted(names, key=len, reverse=True)) + r")\b")


_CORPUS_PACKAGES = _corpus_package_names()


def _prose(path: Path) -> list[tuple[int, str]]:
    """Every comment line and docstring line in the module."""
    text = path.read_text(encoding="utf-8")
    out: list[tuple[int, str]] = []
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.COMMENT:
            out.append((tok.start[0], tok.string))
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                start = body[0].value.lineno
                for i, line in enumerate(body[0].value.value.splitlines()):
                    out.append((start + i, line))
    return out


#: Quoted or backticked spans in a skill: sample data, not the document's own
#: claims — the same exemption the src side gives a string constant. A skill
#: teaching date-format normalization shows `"3/1/2026" vs "2026-03-01"`, which
#: is the format being normalized, not a claim about when anything happened.
#: Provenance is written bare ("owner ruling 2026-08-05") and stays gated.
_QUOTED = re.compile(r"`[^`]*`|\"[^\"]*\"")


def _skill_prose(path: Path) -> list[tuple[int, str]]:
    """A skill is prose whole — there is no code in it to exempt, only data."""
    return [(n, _QUOTED.sub("", line))
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)]


def _scanned() -> list[tuple[Path, list[tuple[int, str]]]]:
    pairs = [(p, _prose(p)) for p in sorted(SRC.rglob("*.py"))]
    pairs += [(p, _skill_prose(p)) for p in sorted(SKILLS.glob("*/SKILL.md"))]
    assert sum(1 for p, _ in pairs if p.suffix == ".md") >= FEWEST_SKILLS, (
        "the skill sweep found nothing")
    return pairs


def _period_scanned() -> list[tuple[Path, list[tuple[int, str]]]]:
    """Wider than `_scanned()`, deliberately, and it cannot share it.

    A date and a corpus-package name are gated in src and skills only, because
    both are legitimate elsewhere — a test input carries dates, a doc names
    the package it walks through. A dev-period noun is legitimate nowhere a
    reader navigates by, so this reads tests and `docs/` too.

    `examples/` stays out (see `_DEV_PERIOD`).

    The root pages are in: `CONTRIBUTING.md`, the page telling a contributor
    how to write here, is the last place that should break the rule.

    This file is out of its own scope, and that is not an allowlist — it is the
    one place the banned shape has to be written down in order to be banned.
    Nothing else is exempt, and the exemption cannot grow: it is `__file__`,
    not a list."""
    me = Path(__file__).resolve()
    pairs = [(p, _prose(p)) for p in sorted(SRC.rglob("*.py"))]
    pairs += [(p, _prose(p)) for p in sorted((REPO / "tests").rglob("*.py"))
              if "fixtures" not in p.parts and p.resolve() != me]
    pairs += [(p, _skill_prose(p)) for p in sorted(SKILLS.glob("*/SKILL.md"))]
    pairs += [(p, _skill_prose(p)) for p in sorted((REPO / "docs").rglob("*.md"))]
    pairs += [(page, _skill_prose(page)) for page in ROOT_PAGES]
    assert sum(1 for p, _ in pairs if p.suffix == ".md") >= FEWEST_PERIOD_PAGES, (
        "the prose sweep found nothing")
    return pairs


def _offenders(pattern: re.Pattern, corpus=None) -> list[str]:
    found: list[str] = []
    for path, prose in (corpus or _scanned()):
        for lineno, line in prose:
            if pattern.search(line):
                found.append(f"{path.relative_to(REPO)}:{lineno}: {line.strip()[:90]}")
    return found


def test_no_src_or_skill_prose_carries_a_date():
    offenders = _offenders(_DATE)
    assert not offenders, (
        f"{len(offenders)} dated line(s) in src/skill prose — source states "
        "current truth in the present tense, and a measurement with the day it "
        "was taken is not that:\n  " + "\n  ".join(offenders[:40])
        + ("\n  ..." if len(offenders) > 40 else "")
    )


def test_no_src_or_skill_prose_names_a_corpus_package():
    offenders = _offenders(_CORPUS_PACKAGES)
    assert not offenders, (
        f"{len(offenders)} line(s) naming a corpus package in src/skill prose — "
        "packages are falsifiers, never design anchors; state the constraint the "
        "package exposed instead:\n  " + "\n  ".join(offenders[:40])
        + ("\n  ..." if len(offenders) > 40 else "")
    )


def test_no_prose_names_a_development_period():
    offenders = _offenders(_DEV_PERIOD, _period_scanned())
    assert not offenders, (
        f"{len(offenders)} line(s) naming a development period — a reader holding "
        "the CLI and the library cannot resolve which one, and the sentence is "
        "stale the moment the next period starts. State the constraint in the "
        "present tense instead:\n  " + "\n  ".join(offenders[:40])
        + ("\n  ..." if len(offenders) > 40 else "")
    )


def test_the_gate_would_catch_a_regression():
    """Vacuity check: both patterns must fire on the shapes they ban."""
    assert _DATE.search("ruled 2026-07-23, worksheet-2 row 1")
    assert _CORPUS_PACKAGES.search("measured on the airline_desk baseline")
    assert _CORPUS_PACKAGES.search("airline_desk's seed pins")
    # Word-bounded: a name embedded in a longer identifier does not count.
    assert not _CORPUS_PACKAGES.search("the airline_desk_v2 flow")
    # Single-word package names are ordinary vocabulary, deliberately ungated.
    assert not _CORPUS_PACKAGES.search("the refunds path")
    # The dev-period noun, in every shape it was written in.
    assert _DEV_PERIOD.search("the streak-era split")
    assert _DEV_PERIOD.search("what the closure era landed")
    assert _DEV_PERIOD.search("the pre-this-era behavior")
    assert _DEV_PERIOD.search("two eras of edits")
    assert _DEV_PERIOD.search("the era's own count")
    # ...and the words it must not touch.
    for innocent in ("the general rule", "operate on a draw", "several messages",
                     "a federal rule", "the camera field", "literal text"):
        assert not _DEV_PERIOD.search(innocent), innocent


def test_the_skill_sweep_reads_every_skill_and_fires_on_one():
    """The skill scope's own proof of fire. A skill's reader holds the CLI and
    nothing else, so a date or a package name there resolves to nothing — and
    this scope is new, so it says out loud that it can still fail."""
    swept = {p.parent.name for p, _ in _scanned() if p.suffix == ".md"}
    on_disk = {p.parent.name for p in SKILLS.glob("*/SKILL.md")}
    assert swept == on_disk and len(swept) >= FEWEST_SKILLS, (
        f"skill sweep missed {on_disk - swept}")

    planted = _skill_prose_from_text('Ruled 2026-08-05: run it against airline_desk.')
    assert _DATE.search(planted) and _CORPUS_PACKAGES.search(planted)
    # ...and quoted sample data does not fire, which is why no allowlist exists.
    assert not _DATE.search(_skill_prose_from_text('normalizes "3/1/2026" vs "2026-03-01"'))


def _skill_prose_from_text(line: str) -> str:
    return _QUOTED.sub("", line)

# --- the suite's own reliance gate -------------------------------------------

#: Tests own their subjects — the corpus doctrine `CORPORA` states above.
#:
#: Structural, not textual. A literal-string version of this rule would match
#: `examples/` and nothing else, so `REPO_ROOT / "examples" / "a_package"`
#: would walk straight past it and a test could drive a corpus package end to
#: end unnoticed. Three scans are made here and a hit on any one is a
#: reference: the raw text (a comment, a docstring or a string literal naming
#: `<corpus>/<something>`), the module's AST (the corpus name as a `/` operand
#: or as a call argument — `REPO / "examples"`, `Path("examples")`,
#: `os.path.join(root, "examples")`), and its imports.
#:
#: What is not a reference, deliberately: the bare directory token
#: `"examples/"` in a tuple of repo-top prefixes. It reaches into nothing —
#: it is the name of a place, used to recognize paths, and a gate that banned
#: it would force the repo-layout scanners to stop naming the layout they
#: police. Nor is a corpus package's single-word name (`refunds`,
#: `moderation`): ordinary vocabulary a synthetic test package legitimately uses.

#: A path into the corpus: the directory name followed by a path segment.
#: Bounded on the left so `my_examples/` does not fire.
_INTO_A_CORPUS = re.compile(r"(?:^|[^\w.\-/])(" + "|".join(CORPORA) + r")/\w")

#: The whole allowlist, and every entry is a gate whose subject is the corpus
#: state itself rather than a test using a corpus package as a specimen. Each
#: selects live material by an explicit lifecycle predicate rather than assuming
#: every directory is complete.
#:
#: `test_source_hygiene.py` is here because it is this file: a scanner has to
#: name what it scans for.
_CORPUS_STATE_GATES = frozenset({
    "tests/test_source_hygiene.py",
    "tests/test_docs_do_not_drift.py",
    # Its whole subject is which tracked corpus paths are legitimate, which it
    # cannot state without naming the archive it exempts.
    "tests/test_repo_placement.py",
})

#: The suite of an example's app. The app is not a package: it is the program
#: an example ships in place of an operator's own service, code this
#: repository maintains and runs, and its tests stand on it as their subject.
#: One module finds it, and every test of it imports from that module, so the
#: exemption names that module alone.
_EXAMPLE_APP_SUITES = frozenset({
    "tests/example_app/airline_app.py",
})


def _corpus_references(path: Path) -> list[tuple[int, str]]:
    """Every line of `path` that reaches into the corpus, by any of the three
    scans. Line numbers, so the message points at the fix."""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    hits: set[int] = set()

    for lineno, line in enumerate(lines, 1):
        if _INTO_A_CORPUS.search(line) or _CORPUS_PACKAGES.search(line):
            hits.add(lineno)

    def _is_a_corpus_name(node: ast.AST, *, exact: bool) -> bool:
        """A string constant naming the corpus directory. `exact` refuses a
        trailing slash: `"examples/"` handed to a call is a prefix being
        matched against, while `Path("examples")` is the directory itself. A
        `/` operand is a path join either way, so that scan takes both."""
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            return False
        return node.value in CORPORA or (not exact and node.value.rstrip("/") in CORPORA)

    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            if any(_is_a_corpus_name(side, exact=False) for side in (node.left, node.right)):
                hits.add(node.lineno)
        elif isinstance(node, ast.Call):
            if any(_is_a_corpus_name(arg, exact=True) for arg in
                   (*node.args, *(kw.value for kw in node.keywords))):
                hits.add(node.lineno)
        elif isinstance(node, ast.Import):
            if any(alias.name.split(".")[0] in CORPORA for alias in node.names):
                hits.add(node.lineno)
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] in CORPORA:
                hits.add(node.lineno)

    return [(n, lines[n - 1].strip()[:90]) for n in sorted(hits)]


def test_every_corpus_state_gate_still_reads_the_corpus():
    """The allowlist's own rot direction, policed the way the cycle gate and
    the dead-symbol gate police theirs: an entry whose file does not reach
    into the corpus is an exemption someone fixed and left behind —
    and a left-behind exemption silently re-opens the corpus to that file."""
    stale = [rel for rel in sorted(_CORPUS_STATE_GATES | _EXAMPLE_APP_SUITES)
             if not _corpus_references(TESTS.parent / rel)]
    assert not stale, (
        f"_CORPUS_STATE_GATES or _EXAMPLE_APP_SUITES entr{'ies' if len(stale) > 1 else 'y'} "
        f"whose file does not reference the corpus: {stale} — remove the exemption(s)")


def test_the_suite_stands_on_its_own_specimens():
    offenders: list[str] = []
    for path in sorted(TESTS.rglob("*.py")):
        rel = path.relative_to(TESTS.parent).as_posix()
        if rel in _CORPUS_STATE_GATES | _EXAMPLE_APP_SUITES:
            continue
        offenders += [f"{rel}:{lineno}: {line}" for lineno, line in _corpus_references(path)]
    assert not offenders, (
        f"{len(offenders)} line(s) reaching into examples/ — tests own "
        "their subjects, so a specimen belongs under tests/fixtures/ and the living "
        "corpus is never test material. A gate whose subject is the corpus state "
        "joins _CORPUS_STATE_GATES above, deliberately:\n  "
        + "\n  ".join(offenders[:30]) + ("\n  ..." if len(offenders) > 30 else "")
    )


def test_the_reliance_gate_would_catch_a_regression(tmp_path):
    """Vacuity check: every evasion spelling fires, and the tokens the rule
    deliberately tolerates do not."""
    def _lines(source: str) -> list[int]:
        planted = tmp_path / "planted.py"
        planted.write_text(source, encoding="utf-8")
        return [lineno for lineno, _ in _corpus_references(planted)]

    # A string literal naming a path into the corpus...
    assert _lines('load("examples/some_pkg")\n') == [1]
    assert _lines('T = "examples/a_package/scenarios.py"\n') == [1]
    # ...the Path-joined spelling a literal match would miss...
    assert _lines('P = REPO_ROOT / "examples" / "a_package"\n') == [1]
    assert _lines('for p in (REPO / "examples").iterdir():\n    pass\n') == [1]
    # ...the corpus name handed to a call rather than joined with `/`...
    assert _lines('P = Path("examples")\n') == [1]
    assert _lines('P = os.path.join(root, "examples")\n') == [1]
    # ...an import of a corpus package...
    assert _lines("import examples.tutoring\n") == [1]
    assert _lines("from examples.a_package import package\n") == [1]
    # ...a comment, which no AST walk can see...
    assert _lines("# fed from examples/a_package\n") == [1]
    # ...and a package named with no path around it at all.
    assert _lines('NOTE = "the airline_desk calibration"\n') == [1]

    # Tolerated, each for the reason the rule states above.
    assert _lines('_REPO_TOPS = ("src/", "examples/", "docs/")\n') == []
    assert _lines('if path.startswith("examples/"):\n    pass\n') == []
    assert _lines('TOP_LEVEL = {"examples", "src"}\n') == []
    assert _lines('CHECK = "flow_conformance__enrollment"\n') == []
    assert _lines('NOTE = "the refunds path"\n') == []


# --- 4. an internal register id, in prose a reader has and in output they read ---

#: The dev registers' id shapes: a backlog item, a problem, a ruling, a friction
#: row, a language defect. Word-bounded on both sides so a version string, a
#: model name and an ordinary hyphenated word are untouched. The same shape
#: `tests/test_skill_self_sufficiency.py` already bans from the skill library,
#: applied one layer in.
_REGISTER_ID = re.compile(r"\b(?:B|P|R|FR|L)-\d+\b")

#: The unhyphenated cousins — `R1`, `R3.4`, `A3`, `V5`, `K3`, `C2`, `U2`, `P8`,
#: `D-1(b)`, `K-f`, `F5a`: undeclared schemes, where one id can name unrelated
#: things. They are gated in emitted strings only, which is where the reader is
#: outside this repository and can decode none of them.
_SCHEME_ID = re.compile(r"\b(?:[RAKVCUP]\d+(?:\.\d+)?|[DSC]-\d+|K-[a-z]|F\d+[a-z]?)\b")


def test_no_prose_cites_an_internal_register_id():
    """An id points at a row this tree does not contain.

    There is no backlog, problem list or defect register here, so a citation of
    one is a dead pointer the moment it is written — for the reader of the code
    exactly as for the reader of a refusal, which is why the same ban applies to
    emitted strings below.

    The remedy is never to add the register. State the constraint the citation
    was standing in for; if what the id named is genuinely still owed, the
    sentence has to say so in its own words, because that is the only form a
    reader can act on."""
    dangling: list[str] = []
    for path, prose in _scanned():
        for lineno, line in prose:
            found = sorted(set(_REGISTER_ID.findall(line)))
            if found:
                dangling.append(f"{path.relative_to(REPO)}:{lineno}: {', '.join(found)}")
    assert not dangling, (
        f"{len(dangling)} line(s) citing an internal register id — no document "
        "here resolves one, so the pointer names nothing on a fresh clone. "
        "State the constraint instead:\n  " + "\n  ".join(dangling[:40])
        + ("\n  ..." if len(dangling) > 40 else "")
    )


def test_the_register_id_gate_would_catch_a_regression():
    """Vacuity check: the shape fires, and the tokens it must not touch do not."""
    assert _REGISTER_ID.search("the B-406 recall problem")
    assert _REGISTER_ID.search("closed by FR-41")
    for innocent in ("gpt-5.6-luna", "a 3-message horizon", "the E-mail field"):
        assert not _REGISTER_ID.search(innocent), innocent




def _emitted_strings(path: Path):
    """Every string constant that is not a docstring, with its line. These are
    what a reader can actually be shown: a refusal, a report line, a `--help`
    entry, a prompt. A template of a file `init` writes is one string: the
    file it writes."""
    if path.is_relative_to(TEMPLATES):
        yield 1, path.read_text(encoding="utf-8")
        return
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) \
                and body and isinstance(body[0], ast.Expr) \
                and isinstance(body[0].value, ast.Constant) \
                and isinstance(body[0].value.value, str):
            docstrings.add(id(body[0].value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and id(node) not in docstrings:
            yield node.lineno, node.value


def test_no_emitted_string_carries_an_internal_register_id():
    """A comment is prose for whoever reads the code; a string is prose for
    whoever runs it, and the two are not held to the same rule.

    A backlog id in a refusal, a report line or a `--help` entry hands the
    operator a pointer into a tracker they do not have and cannot get. The
    unhyphenated schemes (`R1`, `A3`, `K-f`) are banned here too: none is
    declared, and one id can name unrelated things."""
    offenders: list[str] = []
    for path in [*sorted(SRC.rglob("*.py")), *template_files()]:
        for lineno, text in _emitted_strings(path):
            if len(text) <= 25:
                continue  # a short constant is an id or a key, never a sentence
            found = sorted(set(_REGISTER_ID.findall(text)) | set(_SCHEME_ID.findall(text)))
            if found:
                offenders.append(f"{path.relative_to(REPO)}:{lineno}: {', '.join(found)}")
    assert not offenders, (
        f"{len(offenders)} emitted string(s) carrying an internal register id — the "
        "reader runs the CLI and holds no register, so it names "
        "nothing they can open:\n  " + "\n  ".join(offenders[:40])
        + ("\n  ..." if len(offenders) > 40 else "")
    )


# --- 5. the published surface pointing into the working tree -------------------

#: An internal role named on the published surface. "Owner" can stand for
#: whoever rules on a check's text, whoever samples a pass, or no one at all
#: (which of two parties a construction is for). A reader holding the CLI and
#: the library can resolve none of them, and the word cannot be defined out of
#: the collision because the senses are separate concepts.
#:
#: Word-bounded and narrow. `owns`, `ownership` and "the owner of X" are
#: ordinary English about a relation and stay: what is banned is the bare noun
#: standing for a person the reader cannot name.
_INTERNAL_ROLE = re.compile(r"\bowners?\b(?!hip)")


def test_no_published_page_names_an_internal_role():
    """The published pages and skills, whole, and the comments and docstrings of
    src/ and tests/, where a note that some person ruled a thing is the history
    of a decision rather than a description of the code."""
    offenders: list[str] = []
    for path in [*sorted((REPO / "docs").rglob("*.md")),
                 *sorted(SKILLS.glob("*/SKILL.md"))]:
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if _INTERNAL_ROLE.search(line):
                offenders.append(f"{path.relative_to(REPO)}:{lineno}: {line.strip()[:90]}")
    me = Path(__file__).resolve()
    offenders += _offenders(_INTERNAL_ROLE, [
        (path, _prose(path)) for root in (SRC, REPO / "tests") for path in sorted(root.rglob("*.py"))
        if path.resolve() != me])
    assert not offenders, (
        f"{len(offenders)} published line(s) naming an internal role — say what the "
        "reader can do (\"whoever can amend the check text\", \"a human reviewer\") "
        "so the reader can tell whether it is them:\n  " + "\n  ".join(offenders[:40])
        + ("\n  ..." if len(offenders) > 40 else "")
    )


# --- 6. a coordinate in a document the tree does not contain ------------------

#: A section coordinate — `§2.4`, `spec §6.2`, `Appendix A.5`, `plan §4.1`.
#: These cite a document this tree does not contain, and a section number is
#: the worst shape for a dead pointer to take: it reads as precise, so it
#: invites a reader to go looking.
_DOC_COORDINATE = re.compile(r"§|\bAppendix [A-Z]\b")


def test_no_prose_cites_a_section_of_a_document_that_is_not_here():
    offenders: list[str] = []
    for path, prose in _scanned():
        for lineno, line in prose:
            if _DOC_COORDINATE.search(line):
                offenders.append(f"{path.relative_to(REPO)}:{lineno}: {line.strip()[:90]}")
    assert not offenders, (
        f"{len(offenders)} line(s) citing a section of a document this tree does not "
        "contain. State the rule the coordinate was standing in for — it is usually "
        "already written a few lines away:\n  " + "\n  ".join(offenders[:40])
        + ("\n  ..." if len(offenders) > 40 else "")
    )


# --- 7. prose narrating what the code was, and pointers into a private record ---

def _md_lines(path: Path) -> list[tuple[int, str]]:
    """A published page read as written, every line of it.

    No quoted-span exemption here, unlike `_skill_prose`: a date inside
    backticks is sample data, but a path into a working tree inside backticks
    is exactly the shape that sends a reader somewhere this distribution does
    not have, and narration is narration wherever it is quoted."""
    return list(enumerate(path.read_text(encoding="utf-8").splitlines(), start=1))


def _emitted_prose(path: Path) -> list[tuple[int, str]]:
    """Every line of every emitted string long enough to be a sentence.

    A comment is prose for whoever reads the code; a refusal, a report line and
    a ``--help`` entry are prose for whoever runs it, and the two hold to the
    same rule. The length cut is the register-id check's: a short constant is an
    id or a key, never a sentence."""
    out: list[tuple[int, str]] = []
    for lineno, text in _emitted_strings(path):
        if len(text) > 25:
            out += [(lineno + offset, line) for offset, line in enumerate(text.splitlines())]
    return out


def _published_prose() -> list[tuple[Path, list[tuple[int, str]]]]:
    """Every line of prose this distribution ships, which is a wider surface
    than any other sweep in this file takes.

    A date and a corpus-package name are gated in src and skills only, because
    both are legitimate elsewhere. The two shapes below are legitimate nowhere:
    a sentence about what the code was is unreadable by whoever arrives next —
    they cannot know which half of it is still true — and a pointer into a
    working record resolves to nothing on a fresh clone. So this reads the
    modules, the corpus packages' own prose, every published page, both
    skills, the root pages — `README.md`, `CONTRIBUTING.md` and `CLAUDE.md` —
    the pages under `.github/`, and each example package's README.

    A corpus package is in, for its docstrings and comments only. Its data
    stays out, as everywhere else in this file. Its prose is not
    — a worked package is read as a worked example, line by line, by someone
    deciding how to write their own. This is a prose gate over the whole
    shipped tree and is not the corpus doctrine `CORPORA` states: that doctrine
    is about what a behaviour test may stand on, and reading a package's
    docstrings asserts nothing about its code.

    `tests/` is in, for its prose, with one file out: this one, which has to
    write the banned shapes down in order to ban them. The exemption is
    `__file__` and cannot grow. A suite's prose is read by whoever arrives at
    the suite, and they are as unable to open a private record as anybody else.

    `CHANGELOG.md` is out and stays out: a changelog records what each release
    did, which is what a release note is for and not prose about the code."""
    me = Path(__file__).resolve()
    pairs = [(p, _prose(p) + _emitted_prose(p)) for p in sorted(SRC.rglob("*.py"))]
    pairs += [(p, _emitted_prose(p)) for p in template_files()]
    pairs += [(p, _prose(p)) for p in sorted((REPO / "tests").rglob("*.py"))
              if p.resolve() != me]
    for corpus in CORPORA:
        pairs += [(p, _prose(p)) for p in sorted((REPO / corpus).rglob("*.py"))]
    pairs += [(p, _md_lines(p)) for p in sorted((REPO / "docs").rglob("*.md"))]
    pairs += [(p, _md_lines(p)) for p in sorted(SKILLS.glob("*/SKILL.md"))]
    pairs += [(page, _md_lines(page)) for page in ROOT_PAGES]
    pairs += [(p, _md_lines(p)) for p in (*sorted((REPO / ".github").rglob("*.md")),
                                          *sorted((REPO / "examples").rglob("README.md")))]
    assert sum(1 for p, _ in pairs if p.suffix == ".md") >= FEWEST_PUBLISHED_PAGES, (
        "the page sweep found nothing")
    assert sum(1 for p, _ in pairs if p.suffix == ".py") >= FEWEST_PUBLISHED_MODULES, (
        "the module sweep found nothing")
    return pairs


#: A comment's own marker, which is punctuation and not a word of the
#: sentence. A wrapped phrase in a comment block has the marker sitting
#: between its halves — "# a figure that no" / "#: longer means what it says"
#: — so the marker is taken off each line before the two are joined, or the
#: join reads `no #: longer` and the seam sees nothing.
_COMMENT_MARKER = re.compile(r"^\s*#:?\s*")


def _hits(pattern: re.Pattern, corpus) -> list[str]:
    """`_offenders`, plus what matched, and it reads across the line break.

    Two things `_offenders` does not do, both needed here. It names what
    matched, because each pattern below holds a dozen shapes and the fix
    depends on which one fired. And it joins each line to the next before
    searching again: prose here wraps at about eighty columns, so a two-word
    phrase lands either side of a break as often as not — "a figure that no /
    longer means what it says" is one sentence — and a line-at-a-time scan is
    blind to exactly the shapes these patterns are made of. A joined match
    counts only when it straddles the join, so nothing is reported twice, and
    two lines are joined only when they really are consecutive."""
    found: list[str] = []
    for path, prose in corpus:
        ordered = sorted(prose)
        for index, (lineno, line) in enumerate(ordered):
            matched = {match.group(0) for match in pattern.finditer(line)}
            following = ordered[index + 1] if index + 1 < len(ordered) else None
            if following and following[0] == lineno + 1:
                left = _COMMENT_MARKER.sub("", line)
                seam = len(left)
                joined = left + " " + _COMMENT_MARKER.sub("", following[1])
                matched |= {match.group(0) for match in pattern.finditer(joined)
                            if match.start() < seam and match.end() > seam + 1}
            if matched:
                found.append(f"{path.relative_to(REPO)}:{lineno}: "
                             + ", ".join(repr(m) for m in sorted(matched))
                             + f" — {line.strip()[:80]}")
    return found


#: Prose narrating what the code was. Every line here describes what is: a
#: sentence about a shape the tree does not have asks its reader to hold two
#: designs at once and tells them nothing about which one they are looking at,
#: and it is never load-bearing — what a reader needs is the design that is
#: here, in one sentence about the present.
#:
#: Word-bounded and case-insensitive. The tuning is the whole work: several
#: near neighbours of these shapes are live vocabulary in this tree, and a
#: pattern that fires on correct prose gets an allowlist and then gets ignored.
#: So each shape below is one with no live sense here, and what is deliberately
#: left out is named with the sense it would have destroyed:
#:
#:   - a bare `earlier`. A run is ordered, so "the earlier message", "the
#:     earlier row", "the earlier judging pass" and "the earlier report" are that
#:     order, not a history. `the earlier <design noun>` has no such sense
#:     and is gated. `the earlier version` alone is the version of an agent the
#:     results report compares this one with; `the earlier version of` is gated.
#:   - a bare `used to`. "a name used to group the run selector" is the
#:     passive, not a past tense. `used to be` and `<pronoun> used to` are gated.
#:   - `renamed to`. The runner writes a file as ``<file>.staged`` while it
#:     runs, then renames it to ``<file>``. `was renamed` is gated.
#:   - `older`. A replaced schema id is a live thing this code refuses by
#:     name, and "an older log" is a file on disk today.
#:   - `the old <noun>`. "refuse the old shape loudly" is the instruction a
#:     reader follows when they meet a document written to a shape this code
#:     does not carry: it is about a document in front of someone now.
#:   - `no longer`. "an episode no longer open" and "a flight the database
#:     no longer carries" are states a run reaches while it runs, not a note
#:     about this tree's history.
#:   - `replaces`. A second judging pass replaces the rows on a report as it
#:     runs. The past tense with a pronoun subject — "it replaced two
#:     hand-written callables" — is narration and is gated, as is `was
#:     replaced by`.
#:   - `retired`. Nothing here is retired: a stage's demolition takes its ids
#:     with it, so the word only ever describes what is absent.
#:   - a bare `previous`. Said of order in one episode — the message
#:     previous to another — the word alone is order, not history.
#:     `the previous <noun>` has no such sense and is gated, with `a`, `an`
#:     and `its` beside `the`.
_ARCHAEOLOGY = re.compile(r"""(?ix)
    \b(?:
        previously | formerly | historically | legacy | deprecated | retired
      | former | originally
      | (?: the | a | an | its ) \s+ previous \s+ \w+
      | used \s+ to \s+ be
      | (?: it | this | that | they | we | these | those | which ) \s+ used \s+ to
      | (?: was | were | has \s+ been | have \s+ been ) \s+ renamed
      | (?: it | this | these | those | they ) \s+ replaced
      | (?: was | were ) \s+ replaced \s+ by
      | this \s+ replaces
      | old \s+ surface
      | the \s+ earlier \s+ version \s+ of
      | the \s+ earlier \s+ (?: design | shape | name | naming | surface
                              | form | spelling | implementation | scheme | api
                              | interface | approach | mechanism | module )
      | at \s+ one \s+ point | back \s+ when | in \s+ the \s+ past | until \s+ recently
    )\b
""")

#: A pointer into a record this tree does not contain. There is no backlog, no
#: decision register, no roadmap, no working-notes tree and no second checkout
#: here, so a citation of one is a dead pointer the moment it is written — and
#: a precise-looking one invites the reader to go and look.
#:
#: Named by their file shapes, not by their nouns, because the nouns are
#: ordinary words: an operator keeps a journal, a run has notes, and the bare
#: word points nowhere. The record's own forms — the uppercase file names, a `journal/` path or
#: `journal.md`, a file under `dev/`, the working checkout's name, a backlog id —
#: mean nothing else. A bare "the journal" meaning the record is what this shape
#: gives up, and it is the right trade: gating the noun would fire on correct
#: prose that uses the ordinary word.
#:
#: `B-\d{2,3}` is the backlog id. `_REGISTER_ID` above already bans a wider id
#: alphabet across src and skills; this carries the backlog id onto the
#: published pages and into the corpus too.
#:
#: The `dev/` shape is a file under it, never the bare token, so "the dev/prod
#: split" stays ordinary prose about development.
_INTERNAL_REFERENCE = re.compile(
    r"\bB-\d{2,3}\b"
    r"|\b(?:DECISIONS|BACKLOG|ROADMAP)\b(?:\.md)?"
    r"|\bSTATE\.md\b"
    r"|\b(?:DESIGN|DIALECT)\.md\b"
    r"|\b(?:PROPOSAL|READING)_"
    r"|\bLEDGER_"
    r"|(?i:\bjournal\.md\b)"
    r"|(?<![\w.\-/])journal/"
    r"|evenwhen-dev"
    r"|(?<![\w./-])dev/[A-Za-z0-9_]+(?:\.md|/)")


def test_no_shipped_prose_narrates_what_the_code_was():
    """Source states current truth in the present tense.

    There is no allowlist and none is needed: where a shape could not separate
    narration from live meaning it is not in the pattern, and the note above
    says which sense it gives up. The remedy for a hit is never to exempt the
    line — it is to say what the design is, in one sentence, or to delete the
    sentence, because a note explaining a change is archaeology."""
    offenders = _hits(_ARCHAEOLOGY, _published_prose())
    assert not offenders, (
        f"{len(offenders)} line(s) narrating what this code was — a reader cannot "
        "tell which half of such a sentence is still true, and the shape it "
        "describes is not here to be looked at. State the present design in one "
        "sentence, or delete it:\n  " + "\n  ".join(offenders[:40])
        + ("\n  ..." if len(offenders) > 40 else "")
    )


def test_no_shipped_prose_points_into_a_private_record():
    """A reader holding the CLI, the library, the docs site and the skills has
    no backlog, no decision register and no working-notes tree, so a pointer at
    one names nothing they can open. The remedy is never to add the register:
    state the constraint the citation was standing in for, or say where the
    reader can see it enforced — a gate, a refusal, a command."""
    offenders = _hits(_INTERNAL_REFERENCE, _published_prose())
    assert not offenders, (
        f"{len(offenders)} line(s) pointing into a record this tree does not "
        "contain:\n  " + "\n  ".join(offenders[:40])
        + ("\n  ..." if len(offenders) > 40 else "")
    )


def test_the_archaeology_gate_would_catch_a_regression():
    """Vacuity check: every shape fires, and the live neighbour of each does not."""
    for narration in (
            "the field was previously called `name`",
            "the previous spelling of the field",
            "a previous invocation's entry",
            "formerly the runner's own job",
            "the former name of the stage",
            "originally a flag on the call",
            "historically the scorer did this",
            "kept for the legacy reader",
            "deprecated in favour of the judge",
            "the self-reported event stays retired",
            "this used to take a (queue, row) pair",
            "it used to be a flag on the call",
            "the module was renamed when the package split",
            "it replaced two hand-written callables",
            "the walker was replaced by a visitor",
            "the two flags were replaced by one field",
            "this replaces the hand-rolled walker",
            "an old surface nothing calls",
            "the earlier design put it on the message",
            "the earlier spelling of the same field",
            "the earlier version of this module",
            "at one point the report carried both",
            "back when the stage was one pass",
            "the rule was looser in the past",
            "until recently the loader guessed"):
        assert _ARCHAEOLOGY.search(narration), narration

    for live in (
            # order inside one run, not history
            "the earlier desk message", "the earlier row arrives as a seed",
            "stay as the earlier judging pass left them", "the earlier report's rows",
            # the version of an agent a results report compares this one with
            "on a rule and scenario where the earlier version had none",
            # the passive, not a past tense
            "a name used to group the run selector",
            "an evaluator used to check a value against a schema",
            # what the runner does while it runs
            "the staged file is renamed to `episodes.jsonl`",
            "their rows replace the ones on the report already there",
            # a document in front of a reader now, and the instruction for it
            "refuse the old shape loudly",
            # a state a run reaches while it runs
            "an episode no longer open", "a flight the database no longer carries",
            # order in one episode
            "the message previous to it",
            # live comparisons and long words
            "an older log with no `model` field", "a run of an older schema",
            "an episode that ran long", "no longitudinal claim is made",
            "the golden rule", "hold the whole draw"):
        assert not _ARCHAEOLOGY.search(live), live


def test_the_private_record_gate_would_catch_a_regression():
    """Vacuity check: every shape fires, and the live nouns it must not touch
    do not. The working-notes shapes are in here because this check is the only
    one that holds them, across every surface rather than `docs/` alone."""
    for pointer in (
            "closes B-406", "the B-47 recall",
            "ruled in DECISIONS.md", "see DECISIONS",
            "logged on BACKLOG", "the BACKLOG.md row",
            "phase 3 of the ROADMAP", "recorded in STATE.md",
            "the LEDGER_SPEND row", "kept in dev/notes.md", "under dev/plans/",
            "the journal.md entry", "a journal/2026 page",
            "the evenwhen-dev checkout", "as DESIGN.md rules", "the DIALECT.md table",
            "PROPOSAL_language.md, section 10", "the READING_blind_duties notes"):
        assert _INTERNAL_REFERENCE.search(pointer), pointer

    for live in (
            # the nouns as ordinary words
            "the operator's incident journal", "one journal entry per day",
            # ordinary words that merely contain a banned one
            "the decisions the judge makes", "a roadmap phase is not a design",
            "the state document the world draws",
            # development as a subject, not a path
            "the dev/prod split", "a developer running the suite"):
        assert not _INTERNAL_REFERENCE.search(live), live


def test_the_seam_catches_a_phrase_the_prose_wrapped():
    """A wrapped phrase is the phrase. Without this, the two-word shapes that
    make up most of both patterns are caught only when the author happened not
    to hit the margin, which is a coin toss rather than a gate."""
    wrapped = [(1, "both halves of the walker were replaced"), (2, "by one visitor")]
    assert _hits(_ARCHAEOLOGY, [(REPO / "a.md", wrapped)])
    # ...once, not once per line, and not at all when the break is a real gap
    assert len(_hits(_ARCHAEOLOGY, [(REPO / "a.md", [(1, "it used to be here"),
                                                     (2, "and that is all")])])) == 1
    assert not _hits(_ARCHAEOLOGY, [(REPO / "a.md", [(1, "the walker was replaced"),
                                                     (9, "by one visitor")])])
    # A comment's marker is not a word of the sentence. Most of the prose this
    # gate reads is comment lines, where the marker sits between the halves of
    # every wrapped phrase — a seam that could not read past it would be blind
    # to the surface it reads most of.
    assert _hits(_ARCHAEOLOGY, [(REPO / "a.py", [(1, "    # the walker was replaced"),
                                                 (2, "    # by one visitor")])])
    assert _hits(_ARCHAEOLOGY, [(REPO / "a.py", [(1, "#: the walker was replaced"),
                                                 (2, "#: by one visitor")])])


def test_the_published_sweep_reaches_every_surface_it_claims():
    """The scope's own proof: a sweep that quietly stopped reading a surface
    would go green for the best possible reason and the worst possible one at
    the same time."""
    swept = {path for path, _ in _published_prose()}
    for expected in (*SRC.rglob("*.py"), *(REPO / "docs").rglob("*.md"),
                     *SKILLS.glob("*/SKILL.md"),
                     REPO / "README.md", REPO / "CONTRIBUTING.md"):
        assert expected in swept, expected
    for corpus in CORPORA:
        for module in (REPO / corpus).rglob("*.py"):
            assert module in swept, module
    # The suite is in, this file alone is out, and the changelog is out.
    for module in (REPO / "tests").rglob("*.py"):
        assert (module in swept) is (module.resolve() != Path(__file__).resolve()), module
    assert REPO / "CHANGELOG.md" not in swept

    # and the src side reads what the CLI prints, not only what it documents
    printed = dict(_published_prose())[SRC / "cli" / "main.py"]
    assert any("--" in line for _, line in printed), "emitted strings are not being read"


# --- 8. capitals -------------------------------------------------------------

#: A word in capitals: two capital letters or more, standing as a word of a
#: sentence. Capitals shout. A sentence says what is in plain case, and a word
#: it needs to stress is carried by the words around it.
#:
#: A word joined to a digit, an underscore, a dot, a slash, `=`, `(` or `[` is
#: part of a name and is not read (`UTF-8`, `MODEL_RATES`, `KEY=VALUE`,
#: `README.md`), and a hyphenated run of capitals is one word (`WORD-BOUNDED`).
_SHOUTED = re.compile(
    r"(?<![\w`./$:=+-])[A-Z][A-Z'’]*[A-Z](?:-[A-Z][A-Z'’]*)*(?![\w`/(=\[]|-\w|\.\w)")

#: What a sentence quotes or names rather than says: a code span, a quotation
#: and a ``{placeholder}``. A constant the code binds is written in backticks
#: like any other identifier, so its capitals are its spelling.
_NOT_SAID = re.compile(r"``[^`]*``|`[^`]*`|\"[^\"]*\"|\{[^}]*\}")

#: Words spelled in capitals: acronyms, banking's, telecoms' and airlines' among them, the HTTP methods a route names and the
#: SIP request a call is placed with, the date format a refusal asks for, `RECORDS`, `TOOLS` and `MANNERS`, the
#: constants a package declares, and `INSTRUCTIONS` and `RECORDING`, which a
#: requirement is given, each of which a refusal names bare.
_SPELLED_IN_CAPITALS = frozenset({
    "AI", "API", "ASCII", "ASR", "AST", "CDF", "CI", "CLI", "CPU", "CSS", "CWD", "DNS", "EOF", "EST",
    "FAQ", "FD", "HTML", "HTTP", "HTTPS", "IANA", "ID", "IO", "ISO", "JSON", "JSONL",
    "LLM", "MIT", "OS", "OTLP", "PCM", "POSIX", "README", "SDK", "SIP", "SNR", "SQL", "SSE", "TCP", "TLS",
    "TOML",
    "ULID", "SKU", "URL", "USD", "UTC", "UTF", "WAV", "YAML",
    "GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "INVITE",
    "YYYY-MM-DD", "YYYY-MM-DDTHH",
    "RECORDS", "TOOLS", "MANNERS", "INSTRUCTIONS", "RECORDING", "MCP",
    "OWASP", "PNAS",
    "ATM", "CFPB", "CFR", "DSS", "EU", "FFIEC", "PCI", "PIN", "UK",
    "AT", "BT", "CPNI", "FCC", "GB", "SIM", "US",
    "BCCRT", "FR",
})

def _shouted_words(line: str) -> list[str]:
    """The words of one line written in capitals that are not spelled so."""
    return [word for word in _SHOUTED.findall(_NOT_SAID.sub("", line))
            if re.sub(r"['’]S$", "", word) not in _SPELLED_IN_CAPITALS]


def _is_python_source(text: str) -> bool:
    """A string that is a module the scaffolder writes out, which is code."""
    if "\n" not in text.strip():
        return False
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return False
    return any(not isinstance(node, ast.Expr) for node in tree.body)


def _sentences_shown(path: Path) -> list[tuple[int, str]]:
    """Every line of every string a reader can be shown: a ``--help`` entry, a
    refusal, a report or status line, and what a model is asked. A string of
    Python source is code, and a line with no lowercase letter is a name a
    reader matches on, not a sentence."""
    out: list[tuple[int, str]] = []
    for lineno, text in _emitted_strings(path):
        if len(text) <= 25 or _is_python_source(text):
            continue
        out += [(lineno + offset, line) for offset, line in enumerate(text.splitlines())
                if re.search("[a-z]", _NOT_SAID.sub("", line))]
    return out


def _shell_comments(path: Path) -> list[tuple[int, str]]:
    return [(n, line) for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if line.lstrip().startswith("#") and not line.startswith("#!")]


def _outside_fences(path: Path) -> list[tuple[int, str]]:
    """A page's lines outside its fenced blocks: a fence holds code, a
    command or what a program prints, spelled as it is."""
    out: list[tuple[int, str]] = []
    fenced = False
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced:
            out.append((lineno, line))
    return out


def _toml_comments(path: Path) -> list[tuple[int, str]]:
    return [(n, line.split("#", 1)[1])
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if "#" in line and not re.match(r"\s*\[", line)]


#: Root pages a maintainer keeps on their own machine, which the repository
#: ignores and never ships.
LOCAL_PAGES = frozenset({"CLAUDE.local.md"})


def _capitals_scanned() -> list[tuple[Path, list[tuple[int, str]]]]:
    """The comments and docstrings of every module in src, the suite, the corpus
    and the scripts, the shell scripts' and the TOML files' comments, every
    sentence src can show a reader or a model, and every page of the docs, the
    skills and the root, outside its fenced blocks."""
    pairs = [(p, _prose(p) + _sentences_shown(p)) for p in sorted(SRC.rglob("*.py"))]
    pairs += [(p, _sentences_shown(p)) for p in template_files()]
    pairs += [(p, _prose(p)) for p in sorted((REPO / "tests").rglob("*.py"))]
    for corpus in CORPORA:
        pairs += [(p, _prose(p)) for p in sorted((REPO / corpus).rglob("*.py"))]
    pairs += [(p, _prose(p)) for p in sorted((REPO / "scripts").glob("*.py"))]
    pairs += [(p, _shell_comments(p))
              for p in [*LAUNCHERS, *sorted((REPO / "scripts").glob("*.sh"))]]
    pairs += [(p, _toml_comments(p)) for p in [*sorted(REPO.glob("*.toml")),
                                               *sorted((REPO / "profiles").glob("*.toml"))]]
    pages = [*sorted((REPO / "docs").rglob("*.md")), *sorted(SKILLS.rglob("*.md")),
             *sorted(page for page in REPO.glob("*.md")
                     if not page.is_symlink() and page.name not in LOCAL_PAGES),
             *sorted((REPO / "examples").rglob("README.md"))]
    assert len(pages) >= FEWEST_CAPITALS_PAGES, "the page sweep found nothing"
    pairs += [(p, _outside_fences(p)) for p in pages]
    return pairs


def _shouting(corpus) -> list[str]:
    return [f"{path.relative_to(REPO)}:{lineno}: {', '.join(words)} — {line.strip()[:80]}"
            for path, prose in corpus for lineno, line in prose
            for words in [_shouted_words(line)] if words]


def test_no_prose_shouts_in_capitals():
    """Comments, docstrings, what the CLI prints, what a model is asked and
    every page say what is in plain case. The remedy for a hit is the same
    sentence in sentence case; a name in capitals goes in backticks."""
    offenders = _shouting(_capitals_scanned())
    assert not offenders, (
        f"{len(offenders)} line(s) written in capitals:\n  " + "\n  ".join(offenders[:40])
        + ("\n  ..." if len(offenders) > 40 else ""))


def test_the_capitals_gate_would_catch_one(tmp_path):
    """Vacuity check: a shouted run and a shouted word fire in a comment, in a
    docstring past its first line and in help text, and a name spelled in
    capitals does not."""
    planted = tmp_path / "planted.py"
    planted.write_text(
        '"""One module.\n\nTHE EVIDENCE IS RECORDED THE MOMENT PLAY ENDS."""\n'
        "import argparse\n\n"
        "# a count that is NOT a ceiling\n"
        "def grant():\n"
        '    """One grant, one run, EVERY time."""\n'
        "argparse.ArgumentParser().add_argument('--x', help='THE pre-spend verdict, no calls')\n",
        encoding="utf-8")
    found = {lineno: _shouted_words(line)
             for lineno, line in _prose(planted) + _sentences_shown(planted)
             if _shouted_words(line)}
    assert found == {3: ["THE", "EVIDENCE", "IS", "RECORDED", "THE", "MOMENT", "PLAY", "ENDS"],
                     6: ["NOT"], 8: ["EVERY"], 9: ["THE"]}, found

    for plain in ("JSON on stdout is the machine surface.",
                  "A URL naming no host is refused, and so is a body that is not UTF-8.",
                  "`STATE` is the schema of what read returns.",
                  "a rate is MODEL=in,hit,out, read from MODEL_RATES",
                  "GET /customers/{customer_id} answers the customer",
                  "an api party's API and the CLI's --help"):
        assert not _shouted_words(plain), plain


def test_the_capitals_sweep_reaches_every_surface_it_claims():
    swept = dict(_capitals_scanned())
    for expected in (*SRC.rglob("*.py"), *(REPO / "tests").rglob("*.py"),
                     *(REPO / "examples").rglob("*.py"), *(REPO / "scripts").iterdir(),
                     REPO / "evenwhen"):
        assert expected in swept, expected
    assert Path(__file__).resolve() in {path.resolve() for path in swept}
    assert any("--" in line for _, line in swept[SRC / "cli" / "main.py"]), \
        "help text is not being read"
    assert swept[REPO / "evenwhen"], "the launcher's comments are not being read"
    for page in (REPO / "CLAUDE.md", REPO / "docs" / "index.md",
                 SKILLS / "package-authoring" / "SKILL.md", REPO / "pyproject.toml",
                 REPO / "examples" / "airline_desk" / "README.md"):
        assert swept[page], page


#: The modules whose strings a model is shown, by their paths in the
#: package, which the capitals scan reads whole.
_PROMPT_MODULES = ("core/judge_protocol.py", "evaluation/judge_reply.py", "evaluation/page.py", "evaluation/page_asked_again.py",
                   "evaluation/page_brief.py", "evaluation/page_conversation.py",
                   "evaluation/page_ending.py", "evaluation/page_moments.py",
                   "evaluation/page_recording.py", "evaluation/page_records.py",
                   "evaluation/page_requirement.py", "evaluation/page_text.py",
                   "evaluation/page_tools.py", "episodes/model_prompt.py")

#: Three capitalised words or more in a row: a heading or an instruction
#: shouted at a model. Read in every string of a prompt module, however short
#: and whether or not it holds a lower-case letter, since a heading a model is
#: shown is a sentence it reads.
_SHOUTED_RUN = re.compile(
    r"(?<![\w`])[A-Z][A-Z'’]*[A-Z](?:\s+[A-Z][A-Z'’]*[A-Z]){2,}(?![\w`])")


def _prompt_shouting(path: Path) -> list[tuple[int, str]]:
    return [(lineno, run) for lineno, text in _emitted_strings(path)
            for run in _SHOUTED_RUN.findall(text)]


def test_no_prompt_shouts_a_run_of_capitalised_words():
    offenders = [f"{path.relative_to(REPO)}:{lineno}: {run}"
                 for path in (SRC / module for module in _PROMPT_MODULES)
                 for lineno, run in _prompt_shouting(path)]
    assert not offenders, "a prompt written in capitals:\n  " + "\n  ".join(offenders)


def test_the_prompt_gate_would_catch_a_short_heading_with_no_lower_case(tmp_path):
    planted = tmp_path / "planted.py"
    planted.write_text('SHARED = "THE MATERIAL FOR EVERY QUESTION BELOW:"\n'
                       'HEADING = f"THE STATE READ {1}:"\n'
                       'PLAIN = "Return only JSON, in this shape:"\n', encoding="utf-8")
    assert [run for _lineno, run in _prompt_shouting(planted)] == [
        "THE MATERIAL FOR EVERY QUESTION BELOW", "THE STATE READ"]


# -- the agent and the counterpart by their names --------------------------------

#: An episode is played between the agent and the counterpart. Wording that
#: names either otherwise — a party, "the user", a user simulator — says
#: something the design does not hold. A third party, as in a charge from one,
#: names neither. This file holds the pattern and the offenders that prove it
#: fires, and is the one file the sweep leaves out.
_ANOTHER_NAME = re.compile(
    r"(?<!third-)(?<!third )\bpart(y|ies)('s)?\b|\bthe users?\b|\buser simulators?\b"
    r"|\bsimulators?\b",
    re.IGNORECASE)


def test_the_pattern_tells_another_name_from_the_two():
    for other in ("the other party's message", "both parties", "the user stopped",
                  "a user simulator", "an api party"):
        assert _ANOTHER_NAME.search(other), other
    for named in ("the agent's message", "the counterpart's brief", "party_size",
                  "asks_for_a_party_of_one", "AGENT_STAGE", "a third-party charge",
                  "billing for third party services"):
        assert not _ANOTHER_NAME.search(named), named


#: The words a model's page names the agent and the person by, to the model
#: that reads it: the page's own tag, ``<parties>``,
#: which its system messages point to, and that tag among the page's tags.
#: They are the page's words for its reader, never the engine's for the two.
_THE_PAGES_TAG = re.compile(r'</?parties\b|\bThe parties are named in\b|"parties"')


#: An example agent's own code, and the tools its adapted package imported from it, in the
#: agent's own words.
_AN_AGENTS_OWN_WORDS = (TESTS / "fixtures" / "kits" / "retail" / "retail_desk_app",
                        TESTS / "fixtures" / "kits" / "retail" / "retail_desk" / "agent.py")


def test_src_and_the_tests_name_the_agent_and_the_counterpart():
    """Every module and test calls the two who play an episode the agent and
    the counterpart, but where a model's page names them to it in its own
    tag, and where an example agent speaks in its own words."""
    here = Path(__file__).resolve()
    found = [f"{path.relative_to(REPO)}:{number}"
             for path in (*SRC.rglob("*.py"), *(REPO / "tests").rglob("*.py"))
             if path.resolve() != here
             and not any(path.is_relative_to(one) for one in _AN_AGENTS_OWN_WORDS)
             for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
             if _ANOTHER_NAME.search(_THE_PAGES_TAG.sub("", line))]
    assert not found, f"the agent or the counterpart named otherwise: {found}"
