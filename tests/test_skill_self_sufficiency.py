"""The self-sufficiency gate: every skill in the library reads whole to a
stranger.

What that reader holds. A skill is read by an agent holding the skills library
as `evenwhen skills` writes it, the skills and beside them `standards.md`,
the standards reference rendered from the code as the site's page is, and
the `evenwhen` CLI, and nothing else — no repository, no private notes, no
`docs/` site (`pyproject.toml` packages `src` only, so a pip-installed
reader has neither the site's files nor the repo's).

Two classes of defect, both structural, and both fatal to that reader:

1. A reliance they cannot resolve — a repo path, a register id, a
   `[[wiki-link]]` into a private library, an internal Python module path. The
   reader can open none of them, so a sentence standing on one says nothing to
   them at all.
2. A command that does not exist. Every command a skill names is read back
   against the CLI's own parser tree, in each spelling a skill writes one:
   an explicit `evenwhen <namespace> <command>`, a flat hyphenated token at
   the head of a backtick span, and a backticked `<namespace> <command>` pair.

It sweeps the whole library. Both checks read every `skills/*/SKILL.md`, and so
does the framing check, which holds each skill to its leading `**Reader.** /
**Access.** / **API.**` block. A gate scoped to a declared list reads the
skills someone has already worked on and skips the ones most likely to have
gone stale, which certifies nothing — so the scope is the glob, and
`test_the_sweep_reads_the_whole_library` is its sentinel.

What is deliberately not read, because it cannot fail cleanly: an unbackticked
scan of the YAML `description:`. With no backticks to go by, a hyphenated token
reads as a command whenever two of its segments are CLI words, so "per-check
standing" trips on `per` and `check`. That infers meaning from prose and fires
on correct English, and a gate that needs an allowlist to point at correct
English gets ignored. A description naming a command as `evenwhen <cmd>` is
caught by the explicit idiom anyway.

The specimens at the bottom are this gate's vacuity check: each extractor is run
over text carrying the defect it is written for, and over the live prose it
must not touch.
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

from tree import DOCS, REPO, SKILLS


def _skill_files() -> list[Path]:
    files = sorted(SKILLS.glob("*/SKILL.md"))
    assert files, "no skills found — the sweep would certify an empty library"
    return files


# --- 1. reliances a stranger cannot resolve -----------------------------------

#: Repo directories a skill may not name. `.evenwhen` is the run-root
#: convention and belongs to an operator's own tree, not to a skill's prose.
_REPO_DIRS = ("dev/", "tests/", "docs/", "src/evenwhen", ".evenwhen")

#: A private register's id: one of six capitals and a number, a `K` and a
#: letter, or a bare front letter cited as an authority. Word-bounded on both
#: sides, so a version string and an ordinary hyphenated word are untouched.
_REGISTER_ID = re.compile(r"\b(?:[PBDSRC]-\d+|K-[a-z]|F-[A-Z])\b")

#: A wiki-link. The target is outside this repository by construction — nothing
#: in the distribution resolves one — so the shape itself is the defect.
_WIKI_LINK = re.compile(r"\[\[[^\]]+\]\]")

#: The modules a package legally imports. Everything else under `evenwhen.`
#: is an internal, and a skill that instructs one has told its reader to import
#: something the reader cannot reach.
_AUTHOR_FACING_ROOTS = ("evenwhen.authoring",)


def _internal_module_names() -> tuple[str, ...]:
    """The top-level names under `evenwhen/`, read off the installed package
    rather than listed — so a new subpackage is covered with no edit here."""
    import evenwhen

    root = Path(evenwhen.__file__).parent
    return tuple(sorted(
        p.stem for p in root.iterdir()
        if (p.is_dir() and (p / "__init__.py").exists()) or (p.suffix == ".py" and p.stem != "__init__")
    ))


def _module_path_patterns() -> tuple[re.Pattern[str], re.Pattern[str], re.Pattern[str]]:
    """Three spellings of one defect.

    The prefix-stripped forms are the point: `package.load.load` or
    `package/synthetic.py` written without its
    `evenwhen.`/`src/` prefix is invisible to a path gate anchored on those
    prefixes.
    Two dotted continuations are required so a filename (`world.json`) is never
    mistaken for a module.
    """
    names = "|".join(_internal_module_names())
    # A schema identifier (`evenwhen.agent.v1`) is exempt: a
    # version-suffixed dotted name is a string a package legitimately writes,
    # not a module anyone is being told to import.
    #
    # The exemption is per segment, not a trailing lookahead.
    # `(?:\.[a-z_][a-z0-9_]*){2,}(?!\.v\d)` looks right and is not: the greedy
    # repetition swallows the `.v1` itself, and the lookahead then passes on the
    # closing backtick — so an inline schema-id mention would trip the gate as if
    # it were a module path. Refusing a version segment inside the repetition is
    # what exempts it.
    segment = r"(?:\.(?!v\d)[a-z_][a-z0-9_]*)"
    return (
        re.compile(rf"\bevenwhen{segment}{{2,}}"),
        re.compile(rf"\b(?:{names}){segment}{{2,}}"),
        re.compile(rf"\b(?:{names})/[a-z_][a-z0-9_/]*\.py\b"),
    )


def _fenced_spans(text: str) -> list[tuple[int, int]]:
    """Character spans of ``` fenced blocks, so a code sample is exempt from the
    module-path rule (a sample legitimately shows an import)."""
    spans = []
    for match in re.finditer(r"```.*?```", text, re.DOTALL):
        spans.append(match.span())
    return spans


def _outside_fences(text: str, spans: list[tuple[int, int]], match: re.Match) -> bool:
    return not any(start <= match.start() < end for start, end in spans)


def _unresolvable_reliances(text: str) -> dict[str, list[str]]:
    """Every stranger-unresolvable reliance in one skill, by class."""
    found: dict[str, list[str]] = {}
    fences = _fenced_spans(text)

    paths = sorted({d for d in _REPO_DIRS if d in text})
    if paths:
        found["repo path"] = paths

    ids = sorted(set(_REGISTER_ID.findall(text)))
    if ids:
        found["register id"] = ids

    links = sorted(set(_WIKI_LINK.findall(text)))
    if links:
        found["wiki-link"] = links

    modules = sorted({
        m.group(0)
        for pattern in _module_path_patterns()
        for m in pattern.finditer(text)
        if _outside_fences(text, fences, m)
        and not m.group(0).startswith(_AUTHOR_FACING_ROOTS)
    })
    if modules:
        found["internal module path"] = modules

    return found


def test_no_skill_relies_on_something_a_stranger_cannot_resolve():
    offenders = {}
    for path in _skill_files():
        found = _unresolvable_reliances(path.read_text(encoding="utf-8"))
        if found:
            offenders[path.relative_to(REPO).as_posix()] = found
    assert not offenders, (
        "skill(s) naming something their annotator cannot reach — the "
        "annotator holds this library and the CLI and nothing else, so a repo path, a "
        "register id, a wiki-link or an internal module path is a dead end with no way "
        f"to find that out: {offenders}"
    )


# --- 2. command liveness, against the actual parser ---------------------------
#
# The command set is derived from the argparse tree at test time. A hardcoded
# list goes blind: it holds the commands it was written with and cannot see a
# name that has left the tree.

def _parser_tree() -> tuple[set[tuple[str, ...]], set[str]]:
    """(every command path, every hyphen-split token the CLI's own surface uses).

    The second is the word-stock — command segments and long-flag names — and it
    is what tells a dead command name apart from ordinary hyphenated prose.
    Both are read off the argparse tree at call time, so a command the CLI gains
    or drops moves this with it and a hardcoded list cannot go stale against it.
    """
    from evenwhen.cli.main import build_parser

    commands: set[tuple[str, ...]] = set()
    vocabulary: set[str] = set()

    def walk(parser, prefix=()):
        for action in parser._actions:
            for option in action.option_strings:
                if option.startswith("--"):
                    vocabulary.update(option[2:].split("-"))
            if isinstance(action, argparse._SubParsersAction):
                for name, sub in action.choices.items():
                    commands.add(prefix + (name,))
                    vocabulary.update(name.split("-"))
                    walk(sub, prefix + (name,))

    walk(build_parser())
    return commands, vocabulary


#: Idiom 1: an explicit invocation. `evenwhen review --package <dir>`.
_INVOCATION = re.compile(r"evenwhen\s+([a-z][a-z0-9-]*)(?:\s+([a-z][a-z0-9-]*))?")

#: Idiom 2: the first token of a backtick span, when it is flat and hyphenated.
#: This is the spelling a dead flat command wears
#: (`prepare-calibration-labels --stage fact-families`), and matching only the
#: leading token keeps a hyphenated argument after a live command out of it.
_LEADING_FLAT_TOKEN = re.compile(r"`([a-z][a-z0-9]*(?:-[a-z0-9]+)+)(?=[\s`])")

#: Idiom 3: a backticked `<word> <word>` pair.
_PAIR = re.compile(r"`([a-z][a-z0-9-]*)\s+([a-z][a-z0-9-]*)(?![a-z0-9*-])")

def _dead_commands(text: str, known: set[tuple[str, ...]], vocabulary: set[str]) -> set[str]:
    tops = {c[0] for c in known}
    namespaces = {c[0] for c in known if len(c) > 1}
    #: every name that exists only as a subcommand, and is not a namespace of
    #: its own.
    subcommands = {c[-1] for c in known if len(c) > 1} - tops
    dead: set[str] = set()

    for match in _INVOCATION.finditer(text):
        one, two = match.group(1), match.group(2)
        if one not in tops:
            dead.add(one)
        elif two and two != "--help" and one in namespaces and (one, two) not in known:
            dead.add(f"{one} {two}")
        elif two and one in tops and one not in namespaces:
            # A leaf command trailed by a bare lowercase token (`validate
            # everything`): argparse rejects the extra positional, and the
            # namespace idiom above cannot see it. A leaf's real positionals
            # are spelled as `<placeholders>` or paths, which this does not
            # match.
            dead.add(f"{one} {two}")

    for match in _LEADING_FLAT_TOKEN.finditer(text):
        token = match.group(1)
        if (token,) in known:
            continue
        # Command-like, empirically: at least one of its hyphen-separated
        # segments is a word the CLI's own surface uses. `prepare-calibration-
        # labels` reaches `labels`.
        if set(token.split("-")) & vocabulary:
            dead.add(token)

    for match in _PAIR.finditer(text):
        one, two = match.group(1), match.group(2)
        if two == "--help":
            continue
        if one in namespaces and (one, two) not in known:
            dead.add(f"{one} {two}")
        elif one in subcommands:
            # a subcommand written as though it were a namespace
            dead.add(f"{one} {two}")

    return dead


#: Fewer commands than this, or words in the CLI's word-stock, and the parser
#: walk broke: tripwires just under the real counts.
FEWEST_COMMANDS = 7
FEWEST_WORDS = 20
#: Fewer skills than this, and the library walk broke.
FEWEST_SKILLS = 3


def test_no_skill_names_a_command_that_does_not_exist():
    known, vocabulary = _parser_tree()
    assert len(known) >= FEWEST_COMMANDS, (
        "the parser walk found almost nothing — the gate would pass vacuously")
    assert len(vocabulary) > FEWEST_WORDS, "the CLI word-stock came back nearly empty"

    offenders = {}
    for path in _skill_files():
        dead = _dead_commands(path.read_text(encoding="utf-8"), known, vocabulary)
        if dead:
            offenders[path.relative_to(REPO).as_posix()] = sorted(dead)
    assert not offenders, (
        "skill(s) naming a command the parser does not have — the "
        "annotator has no repository to check against and no way to discover the rename: "
        f"{offenders}"
    )




#: `package-authoring` is exempt from the framing law, deliberately: the skill
#: keeps the judgment no mechanism can decide and one card of the authoring
#: language, which no command prints; the surface teaches its own mechanics. An
#: access table describing the package directory would restate schemas the
#: reader can list and read; an API table would restate `evenwhen --help`
#: and each command's own `--help`. So the discoverability lives where a
#: customer's agent — which never sees a skill — actually looks: the parser's
#: help text and `docs/reference/cli.md`, which
#: `test_the_cli_teaches_every_authoring_command` below holds to it.
_FRAMING_LAW_EXEMPT = {"package-authoring"}


def test_every_skill_declares_its_reader_access_and_api():
    """The framing law: a skill opens by saying who it is for, what that reader
    holds, and which commands it uses. Checked structurally because it is the
    one part of the standard a rewrite can satisfy in spirit and lose on the
    next edit."""
    checked = 0
    for path in _skill_files():
        if path.parent.name in _FRAMING_LAW_EXEMPT:
            continue
        checked += 1
        head = "\n".join(path.read_text(encoding="utf-8").splitlines()[:60]).upper()
        for declaration in ("WHO THIS IS FOR", "WHAT YOU NEED", "COMMANDS"):
            assert f"**{declaration}." in head or f"**{declaration}**" in head, (
                f"{path.relative_to(REPO)} does not declare {declaration} in its leading "
                "section — every skill names its annotator, that annotator's access, "
                "and the exact commands it uses"
            )
    assert checked >= 1, f"only {checked} skills reached the framing law — the scope broke"


def test_the_exempt_skill_carries_judgment_and_not_a_restatement_of_the_surface():
    """The exemption's own price. Dropping the framing law for one skill is only
    honest if that skill holds judgment and the language card rather than a
    restatement of the surface, so the thing the law stopped caring about is
    pinned from the other side: the card and the judgment sections are
    present, and the two tables stay out."""
    text = (SKILLS / "package-authoring" / "SKILL.md").read_text(encoding="utf-8")
    for heading in ("The language",
                    "Name the failure first",
                    "The statement says everything the agent must do",
                    "When it applies, and what it requires",
                    "What code decides and what the judge decides",
                    "Decide where a statement applies",
                    "When the records don't have the field you need",
                    'A "may" is a permission',
                    "What not to write as a rule",
                    "Put the pressure in the brief"):
        assert f"## {heading}" in text, f"the judgment section {heading!r} was cut"
    assert "**What you need." not in text and "**Commands." not in text, (
        "the package-authoring skill grew back a what-you-need or commands table — the surface "
        "teaches its own mechanics, and a table here restates it and rots separately")
    # A ceiling one line above the file, so any growth fails here and the
    # addition has to argue that it is judgment, or language the card needs,
    # rather than surface. Raising it is the decision this failure forces; it
    # is not a formality.
    assert len(text.splitlines()) < 368, (
        f"the skill is {len(text.splitlines())} lines; it holds the language card and "
        "judgment only")


def test_the_order_of_work_audits_the_package_before_any_judging():
    """The audit is part of authoring: a step of its own in the order of
    work, after the package validates and before anything is played."""
    text = (SKILLS / "package-authoring" / "SKILL.md").read_text(encoding="utf-8")
    order = text.split("## Order of work\n", 1)[1].split("\n## ", 1)[0]
    steps = re.findall(r"^\d+\. (.*(?:\n   .*)*)", order, re.M)
    [audit] = [at for at, step in enumerate(steps) if "Audit a package against its statements"
               in step]
    [validate] = [at for at, step in enumerate(steps) if step.startswith("Validate until")]
    [play] = [at for at, step in enumerate(steps) if "play the scenarios" in step]
    assert validate < audit < play


#: The CLI reference a stranger reads for the authoring commands.
CLI_PAGE = DOCS / "reference" / "cli.md"


def test_the_cli_teaches_every_authoring_command():
    """A customer's agent authoring a package never sees this skill library,
    so every command authoring needs must be findable from the parser's own help and from
    the CLI reference — with a line saying what it is for, not only what it
    emits."""
    known, _ = _parser_tree()
    page = CLI_PAGE.read_text(encoding="utf-8")
    for command in ("init", "validate", "tools"):
        assert (command,) in known, f"{command} left the parser"
        assert f"`{command}`" in page, (
            f"`{command}` is not in {CLI_PAGE.relative_to(REPO)} — an authoring "
            "command the annotator cannot find is one the skill cannot table")


# --- 4. vacuity checks: a specimen of each defect -----------------------------
#
# A gate that only validates a clean library certifies nothing about a defective
# one, so lines carrying each defect are run through the extractors above.

_CALIBRATION_LABELING_SPECIMEN = """\
`fact_family_labels.v5` requires `labeller_kind: "agent"` ... (B-31).
**Why this tier exists** (the verification cascade, docs/concepts/trust.md):
This is not model-verifies-model in the sense [[verification-bottoms-out]] forbids,
3. Validate with `package.load.load`.
- **Order is part of the answer** (B-82). An item marked `ordered: true` ...
- **Value extraction items** (D-1(b)). An item carrying `domain` ...
  basis `short_window` (D-2 stance, 2026-07-22: ...
"""

_DSL_AUTHORING_SPECIMEN = """\
into a `evenwhen.authoring.dsl.Program`. The full language specification
is `docs/reference/dsl-authoring.md`, and the constructor-by-constructor
reference is `docs/reference/authoring-api.md`; see `docs/reference/expressions.md`.
Never read the package's existing `package/evaluation/` when authoring.
(Mind the trap P-75 names.)
`docs/reference/cli.md` describes what each row means.
"""

_DEAD_COMMANDS_SPECIMEN = """\
---
name: narrator-fidelity-labeling
description: Label a queue (prepare-narrator-labels output) — is the message faithful?
---
1. `prepare-calibration-labels --stage fact-families` (or an existing queue).
4. `calibrate-judge --stage fact-families` — deterministic join, no spend.
5. `relabel-sample` — the blind subsample for the human second labeller.
7. `composition-report` (zero labels) predicts pair agreement.
**Window audit**: `window-audit-queue` lays the flagged items out; then `window-audit`.
- **Preview findings** — detected at `preview-authoring`, before any spend.
the test row carries `operand` as structure, `verdict explain` renders it.
`prepare-narrator-labels` ... `relabel-narrator-sample` ... `calibrate-narrator`
"""


def test_the_reliance_gate_catches_every_unresolvable_reliance():
    found = _unresolvable_reliances(_CALIBRATION_LABELING_SPECIMEN)
    assert found["wiki-link"] == ["[[verification-bottoms-out]]"], found
    assert found["register id"] == ["B-31", "B-82", "D-1", "D-2"], found
    assert found["repo path"] == ["docs/"], found
    # The prefix-stripped import, which a prefix-anchored path gate cannot see.
    assert found["internal module path"] == [
        "package.load.load"], found

    found = _unresolvable_reliances(_DSL_AUTHORING_SPECIMEN)
    assert found["repo path"] == ["docs/"], found
    assert found["register id"] == ["P-75"], found
    # ...while the author-facing module a package legally imports is not flagged,
    # so the gate is not simply rejecting every dotted name.
    assert "internal module path" not in found, found

    # The other prefix-stripped spelling: a `src/evenwhen/` module written as a
    # bare relative path, invisible to a gate anchored on `src/`.
    found = _unresolvable_reliances("the deterministic floor is `package/synthetic.py`")
    assert found == {"internal module path": ["package/synthetic.py"]}, found


def test_the_reliance_gate_does_not_fire_on_ordinary_skill_prose():
    """The other half of the vacuity check: a gate that flags everything is a
    gate nobody reads. Ordinary skill idioms must come back clean."""
    clean = """\
Write `judge()` where the statement decides, and `check(...)` where code does.
The label file is bound to your queue file by its exact hash — re-author means re-label.
`evenwhen validate --package <package>` runs every requirement on synthetic episodes.
An episode's id is a hash of its scenario's name and its number among that scenario's.
"""
    assert _unresolvable_reliances(clean) == {}


def test_an_inline_schema_id_is_not_a_module_path():
    """A schema identifier is a string a package legitimately writes; the gate
    is about module paths nobody outside this repo can import. Both directions
    are asserted, because an exemption that also lets a real module path through
    would be the worse bug."""
    assert _unresolvable_reliances(
        "The queue declares schema `evenwhen.queue.v21`.") == {}
    assert _unresolvable_reliances(
        "The labels file declares `evenwhen.labels.v6`.") == {}
    assert _unresolvable_reliances("Import `evenwhen.core.data`.") == {
        "internal module path": ["evenwhen.core.data"]}


def test_the_command_gate_catches_dead_command_names():
    known, vocabulary = _parser_tree()
    dead = _dead_commands(_DEAD_COMMANDS_SPECIMEN, known, vocabulary)
    # `window-audit`, `window-audit-queue` and `preview-authoring` are not
    # here, and the omission is the gate's own stated limit: a hyphenated name
    # is command-like only when one of its segments is a word the live CLI
    # uses, and none of `window`, `audit`, `preview`, `authoring` or `queue` is
    # one.
    # The flags of `label` and `calibrate` bring `sample` and `report` into the
    # word-stock, and the names built on them with it.
    caught = ["calibrate-judge", "calibrate-narrator", "relabel-sample", "composition-report",
              "relabel-narrator-sample"]
    for name in caught:
        assert name in dead, f"{name!r} slipped the gate; detected: {sorted(dead)}"


def test_the_command_gate_admits_the_live_spellings():
    """...and the live verbs must not fire, or the gate is refusing the fix it
    exists to force."""
    known, vocabulary = _parser_tree()
    live = """\
---
name: package-authoring
description: Write a client's duties as a package's requirements and scenarios.
---
`label --run <dir>`, `judge`, `compare`,
`evenwhen validate --package <dir>`.
"""
    assert _dead_commands(live, known, vocabulary) == set()


def test_the_sweep_reads_the_whole_library():
    """The sweep's own sentinel. `_skill_files` globbing nothing, or a subset,
    would make both rot checks pass vacuously."""
    swept = {p.parent.name for p in _skill_files()}
    on_disk = {p.name for p in SKILLS.iterdir() if (p / "SKILL.md").is_file()}
    assert swept == on_disk, f"the sweep misses {sorted(on_disk - swept)}"
    assert len(swept) >= FEWEST_SKILLS, f"only {len(swept)} skills swept — the glob broke"


def test_the_standards_reference_a_skill_names_is_written_beside_it(tmp_path):
    """A skill that sends its reader to `standards.md` relies on a file the
    reader holds only because `evenwhen skills` writes it beside the skills:
    written there, it is the standards reference, every rule of every
    standard under its name."""
    import lab_command
    from evenwhen.standards.catalog import STANDARDS

    naming = [path.parent.name for path in _skill_files()
              if "`standards.md`" in path.read_text(encoding="utf-8")]
    assert naming, "no skill names the standards reference — the pointer moved"
    assert lab_command.main(["skills", "--out-dir", str(tmp_path)]) == 0
    written = (tmp_path / "standards.md").read_text(encoding="utf-8")
    for one in STANDARDS:
        for rule in one.rules:
            assert f"`{rule.name}`\n\n**Scenario pattern**" in written, rule.name
