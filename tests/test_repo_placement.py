"""The placement doctrine — stated here, and enforced by this file.

Stated in a document and enforced here would be two homes for one rule, and
two homes drift apart. The doctrine belongs beside its gate, where it cannot
rot separately.

Four homes, each with a test that decides membership:

  `examples/`     the complete examples a reader runs, each laid out as an
                  operator's repository: `examples/<name>/app/` is the
                  operator's system, a program standing in for their own
                  service; `examples/<name>/evals/` is the package they add,
                  and the directory is the package — `--package
                  examples/<name>/evals`; and `README.md` says how to run the
                  two. The test: does a reader of the product need this to run
                  or to read an example?

  `.evenwhen/` the output dir. The test: did a command produce it? Then it
                  goes here and is not tracked. A run directory is deletable
                  the moment its stage returns. Consequence: a document citing
                  a run artifact by path cites something a fresh clone does not
                  have, so a claim worth keeping is promoted into the document
                  that makes it and the path is at most a pointer.

  `docs/`         the published site, for people using the product.

Why this file exists. Nothing else governs the layout, and ungoverned it grows
packages in a dozen shapes under a dozen names — which costs real work,
because a directory whose name does not say what it holds gets read wrong.

Every check here reads the tree, never a list of what the tree happened to
contain when this was written — a gate that pins the current layout would pass
forever and catch nothing.
"""
from __future__ import annotations

import re
import subprocess

from tree import REPO

#: The doctrine's whole allowed-list. A new top-level directory has to be added
#: here deliberately, with its test written into the docstring above.
TOP_LEVEL = frozenset({
    "examples",    # what gets authored — each example's app, its package and its README
    "docs",        # the published site
    "profiles",    # the provider profiles a run's models are read from
    "scripts",     # build and maintainers' helpers
    "src",         # the product, the skills it ships among it
    "tests",       # the suite, and the packages it stands on
})

#: The output dir: every artifact a command writes goes here, and none of it is
#: tracked.
OUTPUT_DIR = ".evenwhen"


#: Where an example keeps its package, and where its app.
PACKAGE, APP = "evals", "app"


def _examples() -> list[str]:
    """Every example under `examples/`."""
    return sorted(d.name for d in (REPO / "examples").iterdir()
                  if d.is_dir() and not d.name.startswith(".") and not d.name.startswith("__"))


def _tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True,
                         text=True, check=True).stdout
    return [line for line in out.splitlines() if line and (REPO / line).exists()]


def test_top_level_directories_are_the_doctrines_own_list():
    """A new tracked top-level directory is a placement decision, so it argues
    for itself here rather than appearing.

    Gitignored output is not a placement decision and is not read: the
    documented way to build the docs (`scripts/build-docs.sh`) drops `site/` at
    the root, and a gate that failed after the repo's own build script ran is a
    gate people learn to ignore."""
    ignored = subprocess.run(
        ["git", "check-ignore", "--stdin"], cwd=REPO, text=True, capture_output=True,
        input="\n".join(p.name for p in REPO.iterdir() if p.is_dir())).stdout.split()
    present = {p.name for p in REPO.iterdir()
               if p.is_dir() and not p.name.startswith(".") and p.name not in ignored}
    unexpected = sorted(present - TOP_LEVEL)
    assert not unexpected, (
        f"top-level director(ies) the placement doctrine does not name: {unexpected}. "
        "Either it belongs in one of the homes (see this file's docstring), "
        "or the doctrine gains it deliberately — with its own test written down."
    )


def test_an_example_is_its_app_its_package_and_its_readme():
    """An example holds its README, the operator's system under `app/` and the
    package under `evals/`, and nothing beside them. The app is the
    operator's side, so none of it imports evenwhen: a run reaches it only
    over the wire, through the package's `agent.py` and `environment.py`."""
    strays, reaching = [], []
    for path in _tracked():
        parts = path.split("/")
        if parts[0] != "examples":
            continue
        if len(parts) < 3 or not (parts[2] == "README.md" and len(parts) == 3
                                  or parts[2] in (APP, PACKAGE) and len(parts) > 3):
            strays.append(path)
        elif parts[2] == APP and path.endswith(".py") and re.search(
                r"^\s*(from|import)\s+evenwhen\b",
                (REPO / path).read_text(encoding="utf-8"), re.M):
            reaching.append(path)
    assert not strays, (
        f"example file(s) outside an example's README, app/ and evals/: {strays}. An example "
        f"is laid out as an operator's repository: `examples/<name>/{APP}/` holds their system "
        f"and `examples/<name>/{PACKAGE}/` the package.")
    assert not reaching, (
        f"app module(s) importing evenwhen: {reaching}. An example's app is the "
        "operator's system, and depends on nothing of the platform.")


def test_nothing_under_the_output_dir_is_tracked():
    """The `.evenwhen/` test. Run output is produced, not authored, so a
    tracked file under it is a claim that something a command wrote is source."""
    tracked_output = sorted(p for p in _tracked() if p.split("/")[0] == OUTPUT_DIR)
    assert not tracked_output, (
        f"tracked file(s) under {OUTPUT_DIR}/: {tracked_output}. The output dir is "
        "gitignored whole — if one of these is worth keeping, promote what it SAYS "
        "into the document that says it, never the path."
    )


#: Suffixes a command writes and a person never authors. The output-dir check
#: above cannot see one of these tracked somewhere else.
_PRODUCED_SUFFIXES = (".db", ".sqlite", ".sqlite3", ".pyc", ".pkl", ".log")


def test_no_tracked_file_is_one_a_command_produces():
    """The output-dir test, from the other side. `.evenwhen/` names where
    produced things go; this names what they are, so a produced file cannot
    escape by being written somewhere the first check does not look."""
    produced = sorted(p for p in _tracked() if p.endswith(_PRODUCED_SUFFIXES))
    assert not produced, (
        f"tracked file(s) a command writes rather than a person authors: {produced}. "
        f"Anything ending {_PRODUCED_SUFFIXES} belongs under {OUTPUT_DIR}/, which is "
        "gitignored whole — and if it is genuinely authored, it needs a different name."
    )


#: What an example's package, `examples/<name>/evals/`, may hold: the package
#: a reader loads and runs — `agent.py`, `requirements.py`, `scenarios.py` and
#: `environment.py` — a `README.md`, and a `docs/` directory of material for
#: people, which nothing depends on.
#:
#: A run summary is not kept here. A stage's submissions, provider parameters and
#: cost are disposable output: they live under `.evenwhen/`, and a run
#: artifact is never a design input.
_EXAMPLE_ALLOWED = (
    "README.md", "agent.py", "environment.py", "requirements.py", "scenarios.py")
#: `docs/` is material for people, which the loader never reads.
_EXAMPLE_ALLOWED_DIRS = ("docs/",)
def test_an_example_package_holds_inputs_and_measurements_but_no_receipts():
    # A helper imported by the authored modules is input, just like those roots.
    # Use the loader's actual import set: arbitrary extra Python files and run
    # run summaries are not admitted merely by extension or filename.
    from evenwhen.package.loader import load
    imported_by_package: dict[str, set[str]] = {}
    stray: list[str] = []
    for path in _tracked():
        parts = path.split("/", 3)
        if parts[0] != "examples" or len(parts) < 4 or parts[2] != PACKAGE:
            continue
        rest = parts[3]
        if rest in _EXAMPLE_ALLOWED or rest.startswith(_EXAMPLE_ALLOWED_DIRS):
            continue
        if rest.endswith(".py"):
            package = f"examples/{parts[1]}/{PACKAGE}"
            if package not in imported_by_package:
                imported_by_package[package] = {
                    f"{package}/{rel}" for rel in load(REPO / package).file_shas}
            if path in imported_by_package[package]:
                continue
        stray.append(path)
    assert not stray, (
        f"tracked example file(s) that are not an authoring input: {stray}. "
        f"A stage's own run summary belongs under {OUTPUT_DIR}/ — see this rule's "
        f"note above."
    )


def test_no_document_points_into_a_top_level_directory_the_tree_lacks():
    """No tracked document or module holds a path
    starting at `deliverables/`, `corpus/`, `capstone/`, `trials/` or
    `benchmark/`: the doctrine has no such directory, so the path names
    nothing a fresh clone can resolve."""
    # Anchored, because a banned name can be a legitimate segment of a longer
    # path, and a bare substring match reads it as a pointer at a root this tree
    # does not have. Only a name that starts a path is one.
    banned = re.compile(r"(?<![\w./-])(deliverables|corpus|capstone|trials|benchmark)/")
    offenders: dict[str, list[str]] = {}
    for path in _tracked():
        if not path.endswith((".md", ".py")):
            continue
        if path == "tests/test_repo_placement.py":
            continue  # this gate and its doctrine name them to forbid them
        text = (REPO / path).read_text(encoding="utf-8", errors="ignore")
        hits = sorted({m.group(1) + "/" for m in banned.finditer(text)})
        if hits:
            offenders[path] = hits
    assert not offenders, (
        "live file(s) naming a directory this tree does not have, so the pointer "
        f"resolves to nothing on a fresh clone: {offenders}"
    )


#: What makes an example's `evals/` directory a package rather than a folder of
#: files: the two modules the loader imports. The flat shape is the whole point
#: — `--package examples/<name>/evals` loads what the directory holds, with no
#: second level to guess at.
_AUTHORED_FILES = ("requirements.py", "scenarios.py")


def test_every_example_directory_is_a_package_at_its_own_root():
    """The flat shape, enforced rather than assumed.

    A nested `package/` under an example holds a second copy of the same
    declarations one level up, and a reader cannot know which of the two
    `--package` means. The directory is the package, so every authored file sits
    at its own root and nothing shadows them."""
    packages = [REPO / "examples" / name / PACKAGE for name in _examples()]
    assert packages, "no example packages found — the scan broke"
    for directory in packages:
        where = directory.relative_to(REPO).as_posix()
        for authored in _AUTHORED_FILES:
            assert (directory / authored).is_file(), (
                f"{where}/ holds no {authored} — an example's {PACKAGE}/ directory IS the "
                "package an annotator points --package at, so every authored file belongs at "
                "its own root")
        nested = directory / "package"
        assert not nested.exists(), (
            f"{where}/package/ holds a second copy of the declarations one level up — "
            "the flat shape forbids it")
