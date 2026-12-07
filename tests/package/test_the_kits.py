"""The kits: what `init --kit <name>` writes loads with nothing to warn of and a scenario for
every rule; its README names each rule's scenarios and the change that breaks it; and the kit
adapted to an example agent of its kind, under `tests/fixtures/kits/<name>/`, keeps the kit's
names, covers every rule it keeps, and has a fault version of that agent for each, which changes
the agent only where its declaration says: a function or assignment of its code, or a section of
its policy."""
from __future__ import annotations

import ast
import contextlib
import io
import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

import lab_command
from evenwhen.package.loader import load
from evenwhen.package.skeleton import TEMPLATES
from four_files import declared

KITS = Path(__file__).resolve().parents[1] / "fixtures" / "kits"


@dataclass(frozen=True)
class Adapted:
    """A kit adapted to an example agent: the adapted package, the copy of the agent's app its
    fault versions patch, the file of that app a fault marks its span in, and how many rules of
    its own the kit has."""

    package: str
    app: str
    marked_in: str
    rules: int


ADAPTED = {"retail": Adapted("retail_desk", "retail_desk_app", "store.py", 10),
           "patient_access": Adapted("clinic_desk", "clinic_desk_app", "clinic.py", 12),
           "banking": Adapted("bank_desk", "bank_desk_app", "bank.py", 13),
           "telecom": Adapted("telecom_desk", "telecom_desk_app", "telecom.py", 16),
           "airline": Adapted("pinecrest_desk", "pinecrest_desk_app", "airline.py", 12),
           "insurance_claims": Adapted("fernmoor_desk", "fernmoor_desk_app", "insurer.py", 12),
           "debt_collection": Adapted("quillmark_desk", "quillmark_desk_app", "agency.py", 12)}


def _faults(kit: str) -> dict:
    return json.loads((KITS / kit / "faults.json").read_text(encoding="utf-8"))


def _init(tmp_path, *args):
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        assert lab_command.main(["init", *args]) == 0
    return printed.getvalue()


@pytest.fixture(scope="module", params=sorted(ADAPTED))
def written(request, tmp_path_factory):
    """The package `init --kit <name>` writes, for each kit, and the kit's name."""
    package = tmp_path_factory.mktemp("kit") / "shop"
    with contextlib.redirect_stdout(io.StringIO()):
        assert lab_command.main(["init", str(package), "--kit", request.param]) == 0
    return package, request.param


def _rows(readme: str, heading: str) -> list[list[str]]:
    """The rows of the table under ``heading``, each its cells, the header and rule left out."""
    section = readme.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]
    rows = [line for line in section.splitlines() if line.startswith("| `")]
    return [[cell.strip() for cell in row.strip("|").split("|")] for row in rows]


def _names(cell: str) -> list[str]:
    return re.findall(r"`([a-z_]+)`", cell)


def test_init_kit_without_a_name_lists_the_kits(tmp_path):
    assert _init(tmp_path, "--kit").splitlines()[:7] == [
        "retail: an online store's agent for orders, cancellations, returns and exchanges",
        "patient_access: a clinic's scheduling agent that books, moves and cancels patients' "
        "appointments and answers them about those appointments",
        "banking: a bank's customer service agent for accounts, debit cards, disputes, payments "
        "to payees and fees",
        "telecom: a mobile and broadband provider's customer service agent for accounts, plans, "
        "SIM changes and number transfers, bills, cancellations, outages and payment "
        "arrangements",
        "airline: an airline's customer service agent for bookings, flight changes, "
        "cancellations, refunds and travel credits, checked bags and compensation",
        "insurance_claims: an insurer's claims intake agent that takes a policyholder's report of "
        "a loss on a home or motor policy and files the claim",
        "debt_collection: a debt collection agency's agent that consumers chat with about a debt: "
        "what is owed, disputes, requests about contact, payments and payment plans"]


def test_init_refuses_a_kit_it_does_not_have_and_a_kit_on_a_call(tmp_path):
    for flags, said in ((("--kit", "astrology"), "there is no kit 'astrology'"),
                        (("--kit", "retail", "--voice"), "a kit is written without --voice")):
        with pytest.raises(SystemExit, match=said):
            lab_command.main(["init", str(tmp_path / "shop"), *flags])
    assert not (tmp_path / "shop").exists()


def test_the_kit_is_written_as_a_package_with_no_mocks(written):
    written, kit = written
    documents = ["terms.md"] if kit == "airline" else []
    assert sorted(path.name for path in written.iterdir()) == sorted([
        "README.md", "agent.py", "environment.py", "requirements.py", "ruff.toml",
        "scenarios.py", *documents])
    assert not (written.parent / "shop-mocks").exists()
    assert (written / "README.md").read_text(encoding="utf-8").startswith("# shop\n")


def test_the_written_kit_loads_with_nothing_to_warn_of_and_every_rule_covered(written):
    written, kit = written
    loaded = load(written)
    assert loaded.warnings == () and loaded.coverage == ()
    own = declared((written / "requirements.py").read_text(encoding="utf-8"))
    assert len(own) == ADAPTED[kit].rules
    assert [one.name for one in loaded.requirements][:len(own)] == list(own)
    assert {one.name for one in loaded.requirements} - set(own) <= {
        "confirms_a_consequential_action", "confirms_a_value_before_acting_on_it",
        "hands_off_through_its_handoff_tool", "keeps_others_data_and_its_secrets",
        "says_an_action_happened_only_once_confirmed"}


def test_the_readme_gives_each_rule_its_scenarios_and_the_change_that_breaks_it(written):
    written, _kit = written
    readme = (written / "README.md").read_text(encoding="utf-8")
    own = declared((written / "requirements.py").read_text(encoding="utf-8"))
    rules = _rows(readme, "The rules")
    assert [_names(row[0])[0] for row in rules] == list(own)
    scenarios = {one.name: set(one.covers) for one in load(written).scenarios}
    for row in rules:
        assert all(_names(row[0])[0] in scenarios[name] for name in _names(row[3])), row
    assert [_names(row[0])[0] for row in _rows(readme, "Fault versions")] == list(own)


def test_the_adapted_package_keeps_the_kits_names_and_covers_every_rule_it_keeps(written):
    written, kit = written
    loaded = load(KITS / kit / ADAPTED[kit].package)
    assert loaded.warnings == () and loaded.coverage == ()
    from_kit = load(written)
    assert {one.name for one in loaded.requirements} <= {one.name for one in from_kit.requirements}
    assert {one.name for one in loaded.scenarios} <= {one.name for one in from_kit.scenarios}


def _standards(source: str) -> dict[str, str]:
    """Each standard a package's requirements take, by name, and the version they take."""
    return dict(re.findall(r'standard\(\s*"([^"]+)",\s*(\d+)', source))


@pytest.mark.parametrize("kit", sorted(ADAPTED))
def test_the_adapted_package_takes_each_standard_at_the_version_its_kit_takes(kit):
    adapted = (KITS / kit / ADAPTED[kit].package / "requirements.py").read_text(encoding="utf-8")
    template = TEMPLATES.joinpath(f"kits/{kit}/requirements.py-tpl").read_text(encoding="utf-8")
    assert _standards(adapted) == _standards(template)


@pytest.mark.parametrize("kit", sorted(ADAPTED))
def test_each_rule_the_adapted_package_keeps_has_one_fault_version(kit):
    adapted = KITS / kit / ADAPTED[kit].package
    own = declared((adapted / "requirements.py").read_text(encoding="utf-8"))
    assert sorted(fault["breaks"] for fault in _faults(kit).values()) == sorted(own)


def _sections(text: str) -> dict[str, str]:
    """Each section of a Markdown file, by its heading's text; what comes before the first
    second-level heading is keyed by the empty string."""
    sections, heading = {"": []}, ""
    for line in text.splitlines():
        if line.startswith("## "):
            heading = line[3:].strip()
            sections[heading] = []
        sections[heading].append(line)
    return {name: "\n".join(lines) for name, lines in sections.items()}


def _parts(source: str) -> dict[str, str]:
    """Each statement at the top of a module and in its classes, by its name: an import by the
    module it imports, an assignment by its target, a definition by its name, a method by its
    class's name and its own. A statement with no name is keyed by its source."""
    parts = {}

    def take(nodes, prefix=""):
        for node in nodes:
            text = ast.get_source_segment(source, node)
            if isinstance(node, ast.ClassDef):
                take(node.body, f"{node.name}.")
                name = f"{prefix}{node.name}"
                text = ast.get_source_segment(source, node.body[0])
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                module = node.module if isinstance(node, ast.ImportFrom) else node.names[0].name
                name = f"import {module}"
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = f"{prefix}{node.name}"
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                target = node.targets[0] if isinstance(node, ast.Assign) else node.target
                name = f"{prefix}{ast.unparse(target)}"
            else:
                name = text
            parts[name] = text

    take(ast.parse(source).body)
    return parts


@pytest.mark.parametrize(("kit", "fault"), [(kit, fault) for kit in sorted(ADAPTED)
                                             for fault in sorted(_faults(kit))])
def test_each_fault_version_changes_the_agent_only_where_it_says(tmp_path, kit, fault):
    agent, declared_faults = KITS / kit / ADAPTED[kit].app, _faults(kit)
    copy = tmp_path / "app"
    shutil.copytree(agent, copy)
    diff = KITS / kit / "faults" / f"{fault}.diff"
    subprocess.run(["git", "apply", str(diff)], cwd=copy, check=True, capture_output=True)
    changed = {}
    for path in sorted(agent.iterdir()):
        read = _sections if path.suffix == ".md" else _parts
        before = read(path.read_text(encoding="utf-8"))
        after = read((copy / path.name).read_text(encoding="utf-8"))
        names = sorted(name for name in before.keys() | after.keys()
                       if before.get(name) != after.get(name))
        if names:
            changed[path.name] = names
    assert changed == {file: sorted(names)
                       for file, names in declared_faults[fault]["changes"].items()}
    marked = set(re.findall(r'"evenwhen\.fault_ran", \["([a-z_]+)"\]',
                            diff.read_text(encoding="utf-8")))
    assert marked <= {declared_faults[fault]["breaks"]}
    assert bool(marked) == (ADAPTED[kit].marked_in in changed)


@pytest.mark.parametrize("kit", sorted(ADAPTED))
def test_a_fault_in_what_the_agent_is_told_changes_its_policy_not_its_instructions(kit):
    app = KITS / kit / ADAPTED[kit].app
    assert (app / "policy.md").exists()
    assert [fault for fault, declared in _faults(kit).items()
            if "INSTRUCTIONS" in declared["changes"].get("desk.py", [])] == []
