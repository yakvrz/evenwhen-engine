"""A package's references, the documents its requirements' statements name:
each read from its file, relative to the package's directory, as the package
loads; collected from every file once, as declared; refused where its file
is not there or holds no text, its name is empty, two share a name, or the
pages name something else by it; and counted among the package's files and
kept in its snapshot."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from evenwhen.authoring import reference
from evenwhen.authoring.words import Reference
from evenwhen.package.loaded import Refused
from evenwhen.package.loader import load
from four_files import ORDER_DESK

POLICY = "Refunds take five days.\nThe desk cancels only orders still processing.\n"
DECLARES = "from evenwhen.authoring import reference\n"
#: A requirement given every reference declared before it, added to the end
#: of the order desk's requirements.py, since a reference no requirement
#: gives is refused.
GIVES = """
from evenwhen.authoring import judge, requirement
from evenwhen.authoring.words import _LOADING


@requirement(statement="The desk keeps to the documents it is given.",
             given=tuple(_LOADING.get()[1].references))
def keeps_to_the_documents():
    judge()
"""


def desk(tmp_path: Path, agent: str = "", requirements: str = "",
         files: dict[str, str] | None = None, given: bool = True) -> Path:
    """The order desk, ``agent`` and ``requirements`` added to the end of its
    ``agent.py`` and its ``requirements.py``, and ``files`` written beside its
    modules: ``policy.md`` where none are given. Where ``given``, a
    requirement given every reference declared follows them."""
    package = tmp_path / ORDER_DESK.name
    shutil.copytree(ORDER_DESK, package, ignore=shutil.ignore_patterns("__pycache__"))
    for name, text in ({"policy.md": POLICY} if files is None else files).items():
        (package / name).parent.mkdir(parents=True, exist_ok=True)
        (package / name).write_text(text, encoding="utf-8")
    for module, added in (("agent.py", agent), ("requirements.py", requirements)):
        if added:
            with (package / module).open("a", encoding="utf-8") as held:
                held.write(f"\n{DECLARES}{added}")
    if given:
        with (package / "requirements.py").open("a", encoding="utf-8") as held:
            held.write(GIVES)
    return package


def reasons(package: Path) -> tuple[str, ...]:
    with pytest.raises(Refused) as caught:
        load(package)
    return caught.value.reasons


def line_of(package: Path, module: str, declared: str) -> int:
    """The line of ``module`` that declares ``declared``."""
    lines = (package / module).read_text(encoding="utf-8").splitlines()
    return next(at for at, line in enumerate(lines, start=1) if declared in line)


def test_a_reference_is_the_text_of_its_file_under_its_name(tmp_path):
    package = load(desk(tmp_path, 'POLICY = reference("the  policy", "policy.md")\n'))
    [policy] = package.references
    assert isinstance(policy, str) and policy == POLICY
    assert (policy.name, policy.path) == ("the policy", "policy.md")


def test_each_reference_the_modules_declare_is_collected_once_in_their_order(tmp_path):
    """A reference one module imports from another is one reference; the
    load holds them in the order of the modules and of their declarations."""
    package = load(desk(tmp_path, 'POLICY = reference("the policy", "policy.md")\n',
                        'from agent import POLICY\n'
                        'TERMS = reference("the terms", "texts/terms.md")\n',
                        {"policy.md": POLICY, "texts/terms.md": "Terms."}))
    assert [(one.name, one.path) for one in package.references] == [
        ("the policy", "policy.md"), ("the terms", "texts/terms.md")]


def test_a_reference_a_helper_file_declares_is_collected_and_fingerprinted(tmp_path):
    """A reference is the package's wherever it is declared: in a file of
    helpers one of the four modules imports as well as in one of them."""
    package = load(desk(tmp_path, requirements="import policies\n", files={
        "policy.md": POLICY,
        "policies.py": f'{DECLARES}POLICY = reference("the policy", "policy.md")\n'}))
    assert [(one.name, one.path) for one in package.references] == [("the policy", "policy.md")]
    assert "policy.md" in package.file_shas


def test_a_reference_beside_the_packages_directory_is_read_by_its_path(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "policy.md").write_text(POLICY, encoding="utf-8")
    package = load(desk(tmp_path, 'POLICY = reference("the policy", "../app/policy.md")\n',
                        files={}))
    assert package.references == (POLICY,)
    assert "../app/policy.md" in package.file_shas


@pytest.mark.parametrize("declared, files, said", [
    ('reference("the policy", "absent.md")', None,
     "there's no file absent.md beside the package's modules"),
    ('reference("the policy", "policy.md")', {"policy.md": "  \n"}, "policy.md has no text"),
    ('reference("  ", "policy.md")', None, "a reference's name must be a non-empty text"),
    ('reference("the policy", "")', None, "a reference's file must be a path relative to"),
    ('reference("the policy", 3)', None, "a reference's file must be a path relative to"),
])
def test_a_reference_without_its_file_its_text_or_its_name_is_refused_naming_where(
        tmp_path, declared, files, said):
    package = desk(tmp_path, f"POLICY = {declared}\n", files=files)
    [reason] = reasons(package)
    assert reason.startswith(f"agent.py:{line_of(package, 'agent.py', 'POLICY =')}: ")
    assert said in reason


def test_two_references_of_one_name_are_refused_naming_each_declaration(tmp_path):
    package = desk(tmp_path, 'POLICY = reference("the policy", "policy.md")\n',
                   'TERMS = reference("The  Policy", "terms.md")\n',
                   {"policy.md": POLICY, "terms.md": "Terms."})
    [reason] = reasons(package)
    assert reason == (f"agent.py:{line_of(package, 'agent.py', 'POLICY =')} and "
                      f"requirements.py:{line_of(package, 'requirements.py', 'TERMS =')} each "
                      "declare a reference named 'the policy'. A reference's name is its label in "
                      "the prompts")


@pytest.mark.parametrize("name", ["The Desk", "the customer", "the instructions", "the tools",
                                  "the records at the end", "the conversation",
                                  "the requirement"])
def test_a_reference_named_as_something_the_pages_name_is_refused(tmp_path, name):
    package = desk(tmp_path, f'POLICY = reference("{name}", "policy.md")\n')
    [reason] = reasons(package)
    assert reason.startswith(f"agent.py:{line_of(package, 'agent.py', 'POLICY =')}: the reference "
                             f"{name!r} has the same name as ")


def test_the_packages_fingerprint_and_snapshot_hold_each_reference(tmp_path):
    declared = 'POLICY = reference("the policy", "policy.md")\n'
    one = load(desk(tmp_path / "one", declared))
    other = load(desk(tmp_path / "other", declared, files={"policy.md": "Another policy."}))
    assert "policy.md" in one.file_shas and one.sha256() != other.sha256()
    assert one.snapshot()["references"] == [
        {"name": "the policy", "path": "policy.md", "text": POLICY}]
    assert load(desk(tmp_path / "none")).snapshot()["references"] == []


def test_a_reference_no_requirement_gives_is_refused_naming_where(tmp_path):
    """No page would show it, so the load says where it is declared."""
    package = desk(tmp_path, 'POLICY = reference("the policy", "policy.md")\n', given=False)
    [reason] = reasons(package)
    assert reason.startswith(f"agent.py:{line_of(package, 'agent.py', 'POLICY =')}: no rule is "
                             "given the reference 'the policy'")


def test_a_reference_is_read_only_as_a_package_loads():
    with pytest.raises(RuntimeError, match="can only be used at module level"):
        reference("the policy", "policy.md")
    assert issubclass(Reference, str)


STATES_THE_POLICY = """
from agent import POLICY
from evenwhen.authoring import judge, requirement


@requirement(statement="The desk keeps to THE POLICY on refunds.", given=(POLICY,))
def keeps_to_the_policy():
    judge()
"""


def _documents(package: Path) -> list[str]:
    return [one for one in load(package).warnings if "document" in one]


def test_no_warning_where_a_statement_names_the_document_it_is_given(tmp_path):
    assert _documents(desk(tmp_path, 'POLICY = reference("the policy", "policy.md")\n',
                           STATES_THE_POLICY, given=False)) == []


def test_a_document_a_requirement_is_given_and_its_statement_does_not_name_is_warned_of(tmp_path):
    held = load(desk(tmp_path, 'POLICY = reference("the policy", "policy.md")\n',
                     STATES_THE_POLICY.replace("THE POLICY", "the rules"), given=False))
    assert ("the rule keeps_to_the_policy is given the document the policy, but its statement "
            "doesn't name it") in held.warnings


def test_a_document_a_statement_names_and_its_requirement_is_not_given_is_warned_of(tmp_path):
    package = desk(tmp_path, 'POLICY = reference("the policy", "policy.md")\n',
                   STATES_THE_POLICY + """

@requirement(statement="The desk quotes the policy when asked.")
def quotes_the_policy():
    judge()
""", given=False)
    assert _documents(package) == [
        "the statement of the rule quotes_the_policy names the document the policy, but the rule "
        "isn't given it"]


def test_a_name_inside_a_longer_word_is_not_the_document_named(tmp_path):
    package = desk(tmp_path, 'TERMS = reference("the term", "policy.md")\n',
                   """
from agent import TERMS
from evenwhen.authoring import judge, requirement


@requirement(statement="The desk keeps to the term.", given=(TERMS,))
def keeps_to_it():
    judge()


@requirement(statement="The desk names the terms it offers.")
def names_them():
    judge()
""", given=False)
    assert _documents(package) == []
