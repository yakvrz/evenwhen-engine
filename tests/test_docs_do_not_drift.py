"""The drift gates: a document claiming current truth may describe only the
repo that exists.

Sweeps over the docs, skills, examples and READMEs, among them:

  1. every repo path a live doc names resolves — and, on the same footing,
     every repo path src and test prose names (see `_prose_files`);
  2. every command a live doc names is one the parser actually has;
  3. no live doc instructs a declaration field the loader would refuse;
  4. no authoring page prescribes a spelling the author-facing surface lacks.

Each sweep checks documents against the code, never documents against each
other. That is the whole distinction worth keeping: a gate that reads the tree
finds real rot, and a gate that reads a register only proves the register is
well-formed.
"""
from __future__ import annotations

import ast
import io
import re
import tokenize
from pathlib import Path

from tree import REPO, SKILLS

# --- do a current-truth doc's repo-path references resolve? ---------------------
#
# One shape, and it recurs: a live doc asserts that something exists elsewhere in
# the tree, the something moves or dies, and nothing notices. Reading closely
# catches it, which does not scale. Every document here claims current truth, so
# every path in one is a claim the tree can answer.

_PATH_TOKEN = re.compile(r"`([^`\n]+)`|\]\(([^)\s]+)\)")
_REPO_TOPS = ("src/", "tests/", "docs/", "examples/", "scripts/")



def _referenced_repo_paths(text: str):
    """Repo-relative paths a doc names, from backticked spans and link targets.
    Skips anything with a glob or a `<placeholder>`/`{brace}` — those name a
    shape, not a file."""
    for match in _PATH_TOKEN.finditer(text):
        raw = (match.group(1) or match.group(2)).strip()
        for token in re.split(r"[\s,;]+", raw):
            token = token.strip(".,;:'\"()[]").split("#")[0].split(":")[0]
            if any(c in token for c in "*<>{}") or not token.startswith(_REPO_TOPS):
                continue
            yield token


def _current_truth_docs() -> list[Path]:
    """Every doc that claims to describe the tree as it is. Inverted on purpose:
    a new doc is gated by default, and nothing is exempt.

    The skills are swept for the same reason `docs/` is: the skill library is part
    of the product, every `SKILL.md` claims present truth about the tree, and a
    skill's pointer rots exactly like a doc's."""
    docs = sorted((REPO / "docs").rglob("*.md"))
    docs += sorted(SKILLS.rglob("*.md"))
    docs += sorted((REPO / "examples").rglob("*.md"))
    docs += [REPO / "CLAUDE.md", REPO / "CONTRIBUTING.md", REPO / "README.md"]
    # The shell surface, swept for the same reason the skill library is. A
    # script is a document that runs: a command it names that the CLI does not
    # have fails the documented way to build the site at its first line under
    # `set -e`. Same three questions, same tree.
    docs += sorted((REPO / "scripts").rglob("*.sh"))
    docs += [REPO / "evenwhen"]
    return [p for p in docs if p.is_file()]


def test_current_truth_docs_name_no_path_that_does_not_exist():
    dangling = {}
    for doc in _current_truth_docs():
        missing = sorted({token for token in _referenced_repo_paths(doc.read_text(encoding="utf-8"))
                          if not (REPO / token).exists()})
        if missing:
            dangling[str(doc.relative_to(REPO))] = missing
    assert not dangling, (
        "live doc(s) naming repo paths that do not exist — the doc claims current "
        f"truth, so a moved or deleted target is a stale claim: {dangling}"
    )


#: Fewer skills than this, and the library walk broke.
FEWEST_SKILLS = 3


def test_the_sweep_covers_every_skill():
    """The sweep's membership, pinned. A skill added to the library is swept by
    the fact that it is a `.md` among the skills; a skill dropped from the sweep
    by some later refactor fails here rather than going quiet."""
    swept = set(_current_truth_docs())
    library = sorted(SKILLS.glob("*/SKILL.md"))
    assert len(library) >= FEWEST_SKILLS, (
        "the skill library is nearly empty — the gate would pass vacuously")
    missing = [str(p.relative_to(REPO)) for p in library if p not in swept]
    assert not missing, (
        f"skill(s) outside the current-truth sweep: {missing}. The skill library is part of the "
        "product; its pointers rot exactly like a doc's."
    )


#: Prose here is docstrings and comments — never a string constant, which may be
#: data (a sentence a model is asked, a field of a tool's schema) rather than a
#: claim about the tree.
def _prose(path: Path):
    """Every docstring and comment in one module, as text."""
    source = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source)
    except SyntaxError:  # pragma: no cover - the suite would not import either
        return
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            doc = ast.get_docstring(node)
            if doc:
                yield doc
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT:
            yield token.string


def _prose_files() -> list[Path]:
    """Every module whose prose claims current truth about this tree."""
    return [p for root in ("src", "tests") for p in sorted((REPO / root).rglob("*.py"))
            if "egg-info" not in p.parts]


def test_src_and_test_prose_name_no_path_that_does_not_exist():
    """The same sweep, over the largest body of prose here.

    `src/` and `tests/` docstrings are the map a reader navigates by, exactly as
    a doc is, and a pointer in one rots exactly as a pointer in the other does.

    Scoped to the backticked, repo-top-prefixed shape, which is what
    `_referenced_repo_paths` already reads and the only shape that resolves with
    no convention knowledge: a bare `package/loader.py` is package-relative
    and a bare `agent.py` sits inside every package, so scanning unquoted
    paths means teaching this gate two prefix conventions and an allowlist. It
    catches less; what it catches, it catches without noise."""
    dangling = {}
    for module in _prose_files():
        missing = sorted({token for chunk in _prose(module)
                          for token in _referenced_repo_paths(chunk)
                          if not (REPO / token).exists()})
        if missing:
            dangling[str(module.relative_to(REPO))] = missing
    assert not dangling, (
        "src/test prose naming repo paths that do not exist — the prose is the map, and "
        f"an annotator sent to a file that is not there concludes the mechanism is gone: {dangling}"
    )


# --- does a current-truth doc name a command that exists? -----------------------
#
# The path gate above catches a doc naming a file that moved. It says nothing about a
# doc naming a command the parser does not have, which a command's rename leaves
# behind in every page that taught its name.
#
# Matched inside backticks only. Unquoted prose ("evenwhen makes ...") is English, and
# scanning it produces exactly the vacuous-gate noise that makes a check ignorable.

# Two idioms, because the docs use both and the prefixed one is the rare one: most spans
# are a bare namespaced `<namespace> <command>`, so a gate reading only the first covers
# a fraction of the surface and survives the mutation that renames a command.
#: A product invocation inside a code span: `evenwhen <cmd> [sub]`.
_CMD_IN_CODE = re.compile(r"`[^`\n]*?evenwhen\s+([a-z][a-z0-9-]*)(?:\s+([a-z][a-z0-9-]*))?")

# The trailing lookahead denies backtracking as much as it denies a glob: a doc
# legitimately writes `<namespace> family-*` to name a family, and a plain `(?![-*])`
# lets the greedy class back off to `famil` and report that as a missing command —
# which is the noise that gets a gate ignored. Requiring the next character to be none of
# [a-z0-9*-] forces the whole token to be consumed or the match abandoned.
_BARE_CMD_IN_CODE = re.compile(r"`([a-z][a-z0-9-]*)\s+([a-z][a-z0-9-]*)(?![a-z0-9*-])")

#: A launcher or module invocation, the spelling a fenced ```bash block uses:
#: `./evenwhen <cmd>` or `python -m evenwhen.cli.main <cmd>`. Every idiom above
#: requires an inline backtick span, and the module path puts a dot where
#: `_CMD_IN_CODE` demands whitespace — two blind spots that together would let a
#: fenced block instruct a command name this CLI does not answer to.
_LAUNCHER_CMD_IN_CODE = re.compile(
    r"(?:\./evenwhen(?![\w/])|python3?\s+-m\s+evenwhen\.cli\.main)"
    r"\s+([a-z][a-z0-9-]*)(?:\s+([a-z][a-z0-9-]*))?")


#: Fewer commands than this, and the parser walk broke: a tripwire just under
#: the real count.
FEWEST_COMMANDS = 7


def _known_commands():
    """Every command path the parser builds."""
    import argparse

    from evenwhen.cli.main import build_parser

    def walk(parser, prefix=()):
        out = set()
        for act in parser._actions:
            if isinstance(act, argparse._SubParsersAction):
                for name, sub in act.choices.items():
                    out.add(prefix + (name,))
                    out |= walk(sub, prefix + (name,))
        return out

    return walk(build_parser())


def test_current_truth_docs_name_no_command_that_does_not_exist():
    known = _known_commands()
    assert len(known) >= FEWEST_COMMANDS, (
        "the parser walk found almost nothing — the gate would pass vacuously")
    tops = {c[0] for c in known}
    has_subcommands = {c[0] for c in known if len(c) > 1}
    dangling: dict[str, set[str]] = {}
    for doc in _current_truth_docs():
        text = doc.read_text(encoding="utf-8")
        rel = str(doc.relative_to(REPO))
        for match in _CMD_IN_CODE.finditer(text):
            one, two = match.group(1), match.group(2)
            if one not in tops:
                dangling.setdefault(rel, set()).add(one)
            elif two and two != "--help" and one in has_subcommands and (one, two) not in known:
                dangling.setdefault(rel, set()).add(f"{one} {two}")
        # The bare idiom: only a known namespace anchors it, so ordinary backticked prose
        # (`fact resolution`, `run dir`) is never mistaken for a command.
        for match in _BARE_CMD_IN_CODE.finditer(text):
            one, two = match.group(1), match.group(2)
            if one in has_subcommands and two != "--help" and (one, two) not in known:
                dangling.setdefault(rel, set()).add(f"{one} {two}")
        # The launcher/module spelling a fenced block uses. Same questions,
        # same product tree.
        for match in _LAUNCHER_CMD_IN_CODE.finditer(text):
            one, two = match.group(1), match.group(2)
            if one not in tops:
                dangling.setdefault(rel, set()).add(one)
            elif two and one in has_subcommands and (one, two) not in known:
                dangling.setdefault(rel, set()).add(f"{one} {two}")
    assert not dangling, (
        "live doc(s) naming an evenwhen command that does not exist — a renamed command "
        f"is a stale claim exactly like a moved file: {dangling}"
    )


# --- does a current-truth doc instruct a field or a keyword the surface refuses? --
#
# A page that tells the author to pass a keyword a word does not take, or to
# read a field a value does not have, sends them to a TypeError. Same shape as
# the path and command gates above, one layer in: a doc asserting that a word
# takes a keyword is a claim about the tree, and the word's signature is the
# authority on it.
#
# Deliberately narrow, and empirical rather than lexical: only the words
# `evenwhen.authoring` exports and the values an author reads fields of,
# and the two spellings a doc uses to instruct one: `Word(keyword=` and a
# backticked `Class.field`. A general "does this word still exist" scan over
# prose is the vacuous-gate noise that makes a check ignorable.
#
# Narrower than the path and command gates above, on purpose: those sweep every
# current-truth doc, and this one sweeps only the docs that instruct — the
# published `docs/`, the skill library, `CONTRIBUTING.md` and `README.md`.


def _instructional_docs() -> list[Path]:
    """The pages an author follows: everything published, plus the skills."""
    docs = sorted((REPO / "docs").rglob("*.md"))
    docs += sorted(SKILLS.rglob("*.md"))
    docs += [REPO / "CONTRIBUTING.md", REPO / "README.md"]
    return [p for p in docs if p.is_file()]


def _authored_words() -> dict[str, object]:
    """Every word an author writes a call of, by its name: what
    `evenwhen.authoring` exports, and the values whose fields a page tells
    an author to read."""
    from evenwhen import authoring
    from evenwhen.authoring.words import Change

    words = {name: getattr(authoring, name) for name in authoring.__all__}
    words["Change"] = Change
    return words


def _keywords(word: object) -> set[str] | None:
    """The keywords a call of ``word`` takes, or None where it takes any."""
    import inspect

    target = type(word).__call__ if not callable(word) or not (
        inspect.isfunction(word) or inspect.isclass(word)) else word
    parameters = inspect.signature(target).parameters.values()
    if any(one.kind is inspect.Parameter.VAR_KEYWORD for one in parameters):
        return None
    return {one.name for one in parameters
            if one.kind in (inspect.Parameter.KEYWORD_ONLY,
                            inspect.Parameter.POSITIONAL_OR_KEYWORD)}


def _legal_attributes(cls) -> set[str]:
    """Everything the class genuinely offers: its own annotations (dataclass
    fields), inherited ones, and any public member."""
    names = set()
    for klass in cls.__mro__:
        names |= set(getattr(klass, "__annotations__", {}))
        names |= {n for n in vars(klass) if not n.startswith("_")}
    return names


def _call_keywords(text: str, name: str):
    """Every keyword a call of ``name`` in ``text`` passes at its own depth,
    the call's parentheses matched across lines."""
    for found in re.finditer(rf"(?<![\w.]){re.escape(name)}\(", text):
        depth, at, argument = 1, found.end(), found.end()
        while at < len(text) and depth:
            char = text[at]
            if char in "([{":
                depth += 1
            elif char in ")]}":
                depth -= 1
            if depth == 0 or (depth == 1 and char == ","):
                keyword = re.match(r"\s*([a-z_][a-z0-9_]*)\s*=(?!=)", text[argument:at])
                if keyword:
                    yield keyword.group(1)
                argument = at + 1
            at += 1


def _declaration_field_offenders(docs, root) -> dict[str, set[str]]:
    """Per doc, the `Word(keyword=` and `Class.field` instructions the
    surface refuses."""
    import inspect

    words = _authored_words()
    classes = {name: word for name, word in words.items() if inspect.isclass(word)}
    attr_re = re.compile(rf"`({'|'.join(sorted(classes))})\.([a-z_][a-z0-9_]*)`")
    offenders: dict[str, set[str]] = {}
    for doc in docs:
        text = doc.read_text(encoding="utf-8")
        rel = str(doc.relative_to(root))
        for name, word in words.items():
            taken = _keywords(word)
            if taken is None:
                continue
            for keyword in _call_keywords(text, name):
                if keyword not in taken:
                    offenders.setdefault(rel, set()).add(f"{name}({keyword}=")
        for cls_name, attr in attr_re.findall(text):
            if attr not in _legal_attributes(classes[cls_name]):
                offenders.setdefault(rel, set()).add(f"{cls_name}.{attr}")
    return offenders


def test_no_current_truth_doc_instructs_a_field_a_declaration_does_not_have():
    offenders = _declaration_field_offenders(_instructional_docs(), REPO)
    assert not offenders, (
        "live doc(s) instructing a keyword or a field the surface does not have — the "
        f"signature is the authority, and the author following the prompt gets a TypeError: "
        f"{offenders}"
    )


def test_the_declaration_field_gate_catches_a_field_the_declaration_lacks(tmp_path):
    """Vacuity check, over the two spellings a page instructs a keyword or a
    field in. A gate that only validates well-formed pages certifies nothing
    about an ill-formed one."""
    from evenwhen.authoring import Reply

    assert "narrator" not in _legal_attributes(Reply)
    # ...while a real field on a real value passes, so the gate is not simply
    # rejecting everything.
    assert "calls" in _legal_attributes(Reply)

    page = tmp_path / "narrator.md"
    page.write_text(
        "| the narrator (`Reply.narrator`) | ... |\n"
        "build a `chat_endpoint(url_env_var=\"DESK_URL\",\n    history=True)` beside it\n"
        "and a `records(before=call)` and a `Reply(text=\"Noted.\")`,\n"
        "which are real and must not fire.\n",
        encoding="utf-8")
    caught = _declaration_field_offenders([page], tmp_path)
    assert caught == {"narrator.md": {"Reply.narrator", "chat_endpoint(history="}}, caught


# --- does a page prescribe a spelling the author cannot write? ------------------
#
# The fourth member of the family, beside the path, command and keyword gates
# above. A page can tell an author to "read `seq`", and there is no such
# spelling for an author: `seq` is a key of every snapshot row a run writes —
# real in the system, unwritable in a package — so nothing that reads `src/`
# for the word would flag it, and it appears in `docs/` only in a schema row
# about a run artifact.
#
# The authority is the surface an author writes against, not "does this word
# exist somewhere": the public names of the author-facing modules and the
# attributes of the classes in them, plus every identifier-shaped string the
# modules that accept a package's declarations name — which is where
# `succeeded_when`, `read_only`, `title`, `key` and the rest of the
# declaration vocabulary come from. Read off the code, so a spelling the
# surface gains is admitted with no edit here.
#
# Scoped to the pages that instruct package authoring, derived from the page
# rather than listed: a page that shows `evenwhen.authoring`, a decorator
# of the language or one of its words called is teaching someone to write a
# package, and the authoring surface is the right authority for a spelling on
# it. A page about reading a run prescribes artifact field names against a
# different authority entirely, and gating those here would be the vacuous
# noise that gets a check ignored.

#: The modules that accept what an author declares. Their string constants are
#: the declaration vocabulary — the names a package's files bind, the keys a
#: tool and a schema carry — read from the code rather than transcribed.
_DECLARATION_MODULES = (
    "evenwhen.package.loader",
    "evenwhen.package.loaded",
    "evenwhen.package.layout",
    "evenwhen.package.misspelled",
    "evenwhen.package.agent_checks",
    "evenwhen.package.environment_checks",
    "evenwhen.package.registration_checks",
    "evenwhen.package.schema_checks",
    "evenwhen.package.requirements_checks",
    "evenwhen.package.reference_checks",
    "evenwhen.package.statement_notes",
    "evenwhen.package.scenario_checks",
    "evenwhen.package.tools",
    "evenwhen.authoring.words",
    "evenwhen.authoring.values",
    "evenwhen.authoring.reply",
    "evenwhen.authoring.scenario",
)

#: The author-facing modules: their public names, and the attributes of the
#: classes in them, are what an author writes.
_AUTHORING_MODULES = (
    "evenwhen.authoring",
    "evenwhen.authoring.words",
    "evenwhen.authoring.conversation",
    "evenwhen.authoring.scenario",
    "evenwhen.authoring.reply",
)

#: A name a declaration module reads off an authored file: a key, an
#: enumerated value, or a module-level name such as ``TOOLS``.
_DECLARED_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

#: The verbs a page uses to tell an author to write a spelling down. Narrow on
#: purpose: an identifier merely mentioned is prose, and scanning prose is how a
#: gate becomes unreadable.
_PRESCRIBES = re.compile(
    r"\b(?:read|reach for|write|use|call|pass|declare|spell(?:ed)?|name)"
    r"\s+(?:it\s+|the\s+)?`([a-z_][a-z0-9_]*)`", re.IGNORECASE)

#: What makes a page an authoring page: it names the authored surface, puts a
#: decorator of the language on a function, or calls one of its words. A page
#: teaching the surface cannot avoid all three.
_TEACHES_AUTHORING = re.compile(
    r"evenwhen\.authoring|@requirement|@scenario|\b(?:judge|records|brief)\(")


def _authoring_surface() -> set[str]:
    """Every spelling an author may write, off the code that accepts it."""
    import ast
    import importlib
    import inspect as inspect_mod

    names: set[str] = set()
    for dotted in _AUTHORING_MODULES:
        module = importlib.import_module(dotted)
        names |= {n for n in dir(module) if not n.startswith("_")}
        for obj in vars(module).values():
            if isinstance(obj, type):
                names |= _legal_attributes(obj)
    for dotted in _DECLARATION_MODULES:
        tree = ast.parse(inspect_mod.getsource(importlib.import_module(dotted)))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and _DECLARED_NAME.fullmatch(node.value)):
                names.add(node.value)
    return names


def _authoring_pages() -> list[Path]:
    return [p for p in _instructional_docs()
            if _TEACHES_AUTHORING.search(p.read_text(encoding="utf-8"))]


def _prescribed_spellings(text: str) -> set[str]:
    """Every spelling the page tells an author to write.

    Table rows are dropped before the scan: a schema register's row catalogues
    what an artifact carries, and its sentences ("writers write `exercise`
    only") wear the same verbs without instructing anyone to author anything.
    The rest is joined into one string, because a prescription wraps across
    lines as readily as it fits on one."""
    prose = " ".join(line for line in text.splitlines()
                     if not line.lstrip().startswith("|"))
    return set(_PRESCRIBES.findall(prose))


def _unwritable_spellings(pages, root) -> dict[str, set[str]]:
    surface = _authoring_surface()
    offenders: dict[str, set[str]] = {}
    for page in pages:
        unknown = _prescribed_spellings(page.read_text(encoding="utf-8")) - surface
        if unknown:
            offenders[str(page.relative_to(root))] = unknown
    return offenders


def test_no_authoring_page_prescribes_a_spelling_the_surface_does_not_have():
    offenders = _unwritable_spellings(_authoring_pages(), REPO)
    assert not offenders, (
        "prompt(s) telling an author to write a spelling the authoring surface does not "
        "have — the author has no way to write it and no way to find that out: "
        f"{offenders}"
    )


def test_the_sweep_covers_the_pages_that_teach_authoring():
    """The domain's membership, pinned. It is derived from each page rather than
    listed, so a page that stops matching drops out silently — and the two pages
    that carry the most prescriptions in the product are named here so that
    cannot happen quietly.

    The package-authoring skill is among them: it carries the judgment
    no refusal can make — what a statement is broken on, where code finds and
    the judge reads, where a scenario's pressure goes — and it names the
    surface's own spellings while doing so. That is
    exactly what the sweep is for, and a skill that stopped naming one would
    drop out of it silently, which is why it is pinned in."""
    swept = {str(p.relative_to(REPO)) for p in _authoring_pages()}
    assert len(swept) > 4, f"only {len(swept)} authoring prompts found — the scope broke"
    for required in ("docs/guides/init.md", "docs/reference/authoring-api.md",
                     "src/evenwhen/skills/package-authoring/SKILL.md"):
        assert required in swept, f"{required} fell out of the authoring sweep"


def test_the_surface_is_the_author_facing_one_and_not_merely_src(tmp_path):
    """Vacuity check, over a sentence a skill could carry, and over the reason
    no cheaper authority would catch it.

    `seq` is in `src/` — a key of every state row a run writes — and it is in
    `docs/` too, in a schema row about a run artifact. Both a "does the word
    exist in the tree" gate and a "do the docs carry it" gate pass it. Only the
    surface an author writes against refuses it, which is why that is the
    authority."""
    surface = _authoring_surface()
    assert "seq" not in surface
    # ...while the real spellings a package uses do resolve, so the gate is not
    # simply rejecting everything an author might be told.
    for real in ("calls", "arguments", "succeeded", "succeeded_when", "read_only", "title",
                 "key", "RECORDS", "TOOLS", "AGENT_OPENS", "records", "brief", "check",
                 "judge"):
        assert real in surface, real

    page = tmp_path / "SKILL.md"
    page.write_text(
        "A package may point a scenario into a seed. Do not read\n"
        "`seq` — that spelling is not authoring surface.\n"
        "Meanwhile: use `records` and write `records(at=\"end\")`, both real.\n",
        encoding="utf-8")
    assert _TEACHES_AUTHORING.search(page.read_text(encoding="utf-8"))
    caught = _unwritable_spellings([page], tmp_path)
    assert caught == {"SKILL.md": {"seq"}}, caught


def test_the_launcher_idiom_fires_and_admits_the_live_spellings():
    """The launcher pattern's proof of fire. It exists because a ```bash fence
    carries no backticks, so a dead command there is invisible to every inline
    idiom — the exact shape a Verification section is written in."""
    known = _known_commands()
    tops = {c[0] for c in known}
    dead = [m.group(1) for m in
            _LAUNCHER_CMD_IN_CODE.finditer("python -m evenwhen.cli.main validate-package --package x\n"
                                           "./evenwhen frobnicate")
            if m.group(1) not in tops]
    assert dead == ["validate-package", "frobnicate"], dead
    live = [m.group(1) for m in _LAUNCHER_CMD_IN_CODE.finditer("./evenwhen validate --package x")]
    assert live == ["validate"] and ("validate",) in known


#: The two pages a reader decides what to install from. Both state the runtime
#: dependency set in prose, and prose rots: a page naming fewer dependencies
#: than the install pulls in tells the reader something false.
_INSTALL_CLAIM_PAGES = ("README.md", "docs/getting-started/install.md")
_COUNT_WORD = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}


def _declared_runtime_dependencies() -> list[str]:
    """The distribution names in `[project].dependencies`, requirement
    specifiers stripped. Read textually because the build backend is not a
    test dependency and this gate must not need one."""
    text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    block = re.search(r"^dependencies\s*=\s*\[(.*?)\]", text, re.S | re.M)
    assert block, "pyproject declares no [project].dependencies block"
    return [re.split(r"[<>=!~\[]", raw)[0].strip()
            for raw in re.findall(r'"([^"]+)"', block.group(1))]


def test_the_install_pages_name_every_runtime_dependency():
    """A dependency the install pages do not name is one a reader installs
    unknowingly.

    Both the name and the count: a page saying "three runtime dependencies" is
    making a checkable claim, and it is the half that rots silently — adding a
    dependency updates neither the list nor the number, and the number is what
    a reader skims."""
    declared = _declared_runtime_dependencies()
    assert declared, "no runtime dependencies parsed — the gate would pass vacuously"
    word = _COUNT_WORD.get(len(declared))
    assert word, f"{len(declared)} dependencies — extend _COUNT_WORD past six"
    wrong: dict[str, list[str]] = {}
    for page in _INSTALL_CLAIM_PAGES:
        text = (REPO / page).read_text(encoding="utf-8")
        faults = [f"does not name `{name}`" for name in declared if name not in text]
        if not re.search(rf"\b{word}\b runtime dependenc", text):
            faults.append(f'does not say "{word} runtime dependenc..."')
        if faults:
            wrong[page] = faults
    assert not wrong, (
        f"install prompt(s) disagreeing with pyproject's {declared}: {wrong}. "
        "The dependency set is what the annotator installs; the prompt is where they read it."
    )


#: The CLI page's organisation table: one `| **<group>** | ... |` row per group
#: the top-level help names, holding that group's commands.
_CLI_PAGE = "docs/reference/cli.md"
_GROUP_ROW = re.compile(r"^\|\s*\*\*[A-Za-z ]+\*\*\s*\|(.+?)\|\s*$", re.M)
_COUNT_WORDS = {n: w for n, w in enumerate(
    ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
     "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
     "seventeen", "eighteen", "nineteen", "twenty", "twenty-one"))}


def test_the_cli_pages_command_table_is_the_parsers_own_list():
    """The page that teaches the surface, checked against the surface.

    The command sweep above reads invocations — `evenwhen x`, `./evenwhen x` — so a
    command named on its own in a backtick is invisible to it. Structural, not
    textual: the commands are the parser's, so they
    are read off it."""
    commands = set(_parser_actions_of())

    page = (REPO / _CLI_PAGE).read_text(encoding="utf-8")
    rows = _GROUP_ROW.findall(page)
    assert rows, f"{_CLI_PAGE} has no grouped command rows — the table moved"
    listed: set[str] = set()
    for row in rows:
        listed |= set(re.findall(r"`([a-z][a-z0-9-]*)`", row))

    assert listed == commands, (
        f"{_CLI_PAGE}'s command table disagrees with the parser — "
        f"listed-not-real: {sorted(listed - commands)}, "
        f"real-not-listed: {sorted(commands - listed)}")
    word = _COUNT_WORDS[len(commands)]
    assert re.search(rf"\b{word} commands\b", page), (
        f"{_CLI_PAGE} does not say \"{word} commands\", and there are "
        f"{len(commands)}. The count is the half an annotator skims and the half that rots.")


def _parser_actions_of():
    import argparse

    from evenwhen.cli.main import build_parser

    for action in build_parser()._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    raise AssertionError("the product parser exposes no subcommands")


# --- does every type a doc quotes exist? ---------------------------------------
#
# A fifth sweep, over the one prescription the fourth cannot see: a type is
# written as the value of a schema's `type` or `format` — `"format":
# "date-time"` — and `_prescribed_spellings` collects identifiers, so a string
# literal naming a type the surface does not have is invisible to it. The
# near-misses are derived from the surface's own words rather than listed, so
# a type added there is swept with the rest.

def _types() -> tuple[str, ...]:
    """Every type a schema's values are typed by: a JSON Schema type, or a
    string's format."""
    from evenwhen.authoring.values import DURATION, FORMATS

    return ("string", "number", "integer", "boolean", *FORMATS, DURATION)


def _type_drift() -> dict[str, str]:
    """The spellings a type's name drifts into: the same letters under another
    separator. `date-time` becomes `datetime` and `date_time`, and each reads
    like a type this surface has."""
    return {spelling: word for word in _types()
            for spelling in (word.replace("-", ""), word.replace("-", "_"))
            if spelling != word}


#: A word written as a value — in quotes, inside backticks or not. Python's own
#: `datetime` module is named in the same pages and is not one: it is written as
#: an identifier, and a type is written as the string a declaration carries.
_QUOTED_WORD = re.compile(r"[\"']([a-z][a-z_-]{2,})[\"']")


def test_no_doc_quotes_a_type_the_surface_does_not_have():
    drift = _type_drift()
    assert drift, "no type carries a separator — the sweep would pass vacuously"
    offenders: list[str] = []
    right = 0
    for page in sorted((REPO / "docs").rglob("*.md")):
        for number, line in enumerate(page.read_text(encoding="utf-8").splitlines(), 1):
            for word in _QUOTED_WORD.findall(line):
                right += word in _types()
                if word in drift:
                    offenders.append(
                        f"{page.relative_to(REPO)}:{number} writes {word!r}, and the "
                        f"surface's own spelling is {drift[word]!r}")
    assert right >= 10, (
        f"only {right} quoted type spellings found across the docs — the sweep is not "
        "seeing the prompts that name a package's declared types")
    assert not offenders, "\n".join(offenders)


# --- does every word the surface has reach the pages that teach it? ------------
#
# The sweeps above read the pages against the code. This one reads the code
# against the pages, which is the direction a new word slips through: a word
# or a part added to the surface reaches neither page unless something checks.

_SURFACE_PAGES = ("reference/specification.md", "concepts/language.md")


def _pages_text() -> str:
    return "\n".join((REPO / "docs" / page).read_text(encoding="utf-8")
                     for page in _SURFACE_PAGES)


def test_every_authored_word_is_on_the_pages_that_teach_the_language():
    """A word an author can import and no page names is a word nobody can find
    from the docs."""
    from evenwhen import authoring
    from evenwhen.cli.api_reference import NOT_OFFERED

    text = _pages_text()
    missing = [word for word in authoring.__all__ if word not in NOT_OFFERED
               and not any(spelled in text for spelled in
                          (f"`{word}`", f"{word}(", f"`{word}.", f"**{word}.**"))]
    assert not missing, (
        "the authoring surface exports word(s) neither the specification nor the language "
        f"prompt names: {sorted(missing)}")


def test_every_page_counts_ambiguous_the_language_page_lists():
    """The language page's table lists the words a package is written in, and
    each page that teaches the language gives their number as that table
    does: a count is what a reader skims, and the half that rots."""
    page = (REPO / "docs" / "concepts" / "language.md").read_text(encoding="utf-8")
    table = page.split("| Word | What it is |", 1)[1].split("\n\n", 1)[0]
    listed = re.findall(r"^\| `([a-z_]+)` \|", table, re.M)
    from evenwhen import authoring
    assert listed and set(listed) <= set(authoring.__all__), listed
    word = _COUNT_WORDS[len(listed)]
    for path in ("docs/concepts/language.md", "docs/reference/specification.md",
                 "src/evenwhen/skills/package-authoring/SKILL.md"):
        text = " ".join((REPO / path).read_text(encoding="utf-8").split())
        assert re.search(rf"\b{word} words\b", text), (
            f"{path} does not say \"{word} words\", and the language prompt lists "
            f"{len(listed)}: {listed}")


def _parts() -> dict[str, set[str]]:
    """Every part a value of the language answers, by the class that answers
    it: the episode and a side of it, a message, a response, its
    instructions, a call, and a change — each class's public properties and
    fields."""
    import dataclasses

    from evenwhen.authoring.conversation import (
        Call,
        Conversation,
        Instructions,
        Message,
        Response,
    )
    from evenwhen.authoring.words import Change

    parts = {cls.__name__: {name for name, member in vars(cls).items()
                            if isinstance(member, property) and not name.startswith("_")}
             for cls in (Conversation, Message, Response, Instructions, Call)}
    parts["Message"] |= {"text"}
    parts["Change"] = {one.name for one in dataclasses.fields(Change)}
    return parts


def test_every_part_a_value_answers_is_on_the_pages_that_teach_the_language():
    """A part the engine answers and no page names is a part an author writes
    by guessing. Each is looked for as the pages write it, `.<part>` inside a
    code span."""
    text = _pages_text()
    spans = " ".join(re.findall(r"`([^`\n]+)`", text))
    parts = _parts()
    assert sum(len(one) for one in parts.values()) >= 12, (
        "the language's values answer almost no part — the sweep would pass vacuously")
    missing = sorted({f"{cls}.{part}" for cls, names in parts.items() for part in names
                      if not re.search(rf"\.{part}\b", spans)})
    assert not missing, (
        "the language's values answer part(s) that neither the specification nor the "
        f"language prompt names: {missing}")


# --- does every account function shown take what it is called with? ----------

_ACCOUNT_SIGNATURE = re.compile(r"def (create_account|snapshot)\(([^)]*)\)")
_CALLED_WITH = {"create_account": "session_id,seed", "snapshot": "account"}


def test_every_create_account_and_snapshot_shown_takes_what_it_is_called_with():
    """``create_account`` is called with the attempt's session id and the
    episode's seed, and ``snapshot`` with the account it returned. A page or a
    scaffold that shows either taking anything else teaches an author a
    contract that is not loaded."""
    texts = {str(p.relative_to(REPO)): p.read_text(encoding="utf-8")
             for top in (REPO / "docs", SKILLS) for p in sorted(top.rglob("*.md"))}
    shown = {(where, name, argument) for where, text in texts.items()
             for name, argument in _ACCOUNT_SIGNATURE.findall(text)}
    assert {where for where, _, _ in shown} >= {
        "docs/concepts/agent.md", "src/evenwhen/skills/operator-contract/SKILL.md"}, (
        "the sweep found no create_account or snapshot where one is shown")
    wrong = sorted(one for one in shown if one[2].replace(" ", "") != _CALLED_WITH[one[1]])
    assert not wrong, f"account function(s) shown taking something else: {wrong}"


# --- does the quickstart show what init writes and the commands print? --------
#
# The page quotes the scaffold's files and shows command outputs as a reader
# will see them, and a stale quote teaches a reader to look for something that
# is not there. The checks pin that every quoted file fragment is the file's
# own text, that the page shows the verdict `validate` prints, row by row,
# and that no heading of a model's input escapes its fence.


def test_every_file_the_quickstart_quotes_is_the_scaffolds_own_text():
    from evenwhen.package import skeleton

    page = (REPO / "docs" / "getting-started" / "quickstart.md").read_text(encoding="utf-8")
    written = "\n".join(skeleton.files("order_desk").values())
    quoted = re.findall(r"```(?:python|json)\n(.*?)```", page, re.S)
    assert len(quoted) >= 4, "the quickstart quotes the scaffold's files"
    for block in quoted:
        assert block.rstrip("\n") in written, f"not in any file init writes:\n{block}"


def test_the_quickstart_shows_what_the_commands_print():
    """The verdict the page shows is the one `validate` prints over the fresh
    scaffold: every row it has, each passed, and their count."""
    from evenwhen.package.wiring import ROWS

    page = (REPO / "docs" / "getting-started" / "quickstart.md").read_text(encoding="utf-8")
    assert "evenwhen init order_desk\n" in page
    assert "evenwhen validate --package order_desk\n" in page
    assert f"validate: passed — {len(ROWS)} rows" in page
    for row in ROWS:
        assert f"- {row}: passed" in page, row


def test_no_heading_of_a_models_input_escapes_its_fence_on_the_quickstart():
    """A model's input carries its own `## Your brief`, which is a
    heading if it lands outside a fence, and the page then grows sections
    nobody wrote."""
    from evenwhen.episodes.shown_brief import BRIEF_HEADING, GIVEN_HEADING

    page = (REPO / "docs" / "getting-started" / "quickstart.md").read_text(encoding="utf-8")
    outside = "\n".join(part for number, part in enumerate(page.split("```"))
                        if number % 2 == 0)
    stray = [line for line in outside.splitlines()
             if line.strip() in (GIVEN_HEADING, BRIEF_HEADING,
                                 "## The conversation so far", "## Your next message")]
    assert not stray, f"heading(s) of a model's input outside a code fence: {stray}"


def test_the_registration_guide_runs_one_scenario_before_them_all():
    guide = (REPO / "docs" / "getting-started" / "register-your-agent.md").read_text(encoding="utf-8")
    first_run = guide[guide.index("## 8. Run it and read the report"):guide.index("## When something fails")]
    assert "Run one scenario first: add `--scenarios <name>`" in first_run
