"""The files that make a package version: those its fingerprint covers, and none of the records
kept beside it, nor the files that change no fingerprint."""
from __future__ import annotations

import ast
import json
import os
import sys

from evenwhen.core.data import sha256_file
from evenwhen.core.json_contracts import canonical_json, sha256_text
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.jobs.validate import ValidateRequest, validate
from evenwhen.package import layout
from evenwhen.package.loader import CHILD_PROCESS, PackageLoading, load, package_version_files
from four_files import variant
from test_a_registered_agent import _package, _registration
from tree import REPO, SRC

#: A helper module the rules import, and a document a rule names, each part of the version.
HELPER = "def shipped(order):\n    return order['status'] == 'shipped'\n"
REFERENCE = ('from evenwhen.authoring import reference\nimport helpers\n\n'
             'POLICY = reference("the cancellation policy", "docs/policy.md")\n')
#: The rule given the reference.
GIVEN = ('@requirement(statement="The desk cancels an order only while it is still processing.")',
         '@requirement(statement="The desk cancels an order only while it is still processing, '
         'as the cancellation policy says.", given=(POLICY,))')


def _with_records(tmp_path):
    """The order desk with a helper module and a reference, and every kind of record kept beside
    it: its labels, approvals, causes and judging error, the editor's stub, a cache, a file of
    metrics, citations, notes and a script nothing imports."""
    package = variant(tmp_path, files={"helpers.py": HELPER})
    (package / "docs").mkdir()
    (package / "docs" / "policy.md").write_text("Orders that shipped can't be cancelled.\n")
    requirements = package / "requirements.py"
    text = requirements.read_text().replace(*GIVEN)
    first = text.index("\n\n") + 1
    requirements.write_text(text[:first] + REFERENCE + text[first:])
    records = PackageRecords.beside(package)
    for one in (records.readings, records.approvals, records.causes, records.judging_error):
        one.write_text("{}\n")
    validate(ValidateRequest(package=str(package), variables={}.get, write_stub=True))
    (package / "__pycache__").mkdir(exist_ok=True)
    (package / "__pycache__" / "agent.cpython-313.pyc").write_bytes(b"cache")
    (package / "metrics.py").write_text("")
    (package / "citations.json").write_text(json.dumps({"schema": "x"}))
    (package / "NOTES.md").write_text("notes\n")
    (package / "scratch.py").write_text("print('never imported')\n")
    return package


def test_the_version_files_are_those_the_fingerprint_covers_and_no_record(tmp_path):
    package = _with_records(tmp_path / "desk")
    (package / "metrics.py").unlink()
    (package / "citations.json").unlink()
    files = package_version_files(package)
    assert sorted(files) == ["agent.py", "docs/policy.md", "environment.py", "helpers.py",
                             "requirements.py", "scenarios.py"]
    loaded = load(package, with_dry_run=False)
    assert {name: sha256_file(path) for name, path in files.items()} == loaded.file_shas
    assert sha256_text(canonical_json({
        "name": package.name, "files": {name: sha256_file(path) for name, path in files.items()},
        "tools": loaded.tool_shas()})) == loaded.sha256()
    records = {path.relative_to(package).as_posix() for path in package.rglob("*")
               if path.is_file()} - set(files)
    assert {"labels.jsonl", "approvals.json", "causes.json", "NOTES.md", "scratch.py",
            "__pycache__/agent.cpython-313.pyc"} <= records
    assert any(one.startswith("typings/") for one in records)


def test_a_child_process_finds_the_same_files(tmp_path):
    package = _package(tmp_path, _registration("http://127.0.0.1:1"))
    assert package_version_files(package, PackageLoading(CHILD_PROCESS)) == \
        package_version_files(package)


def test_the_files_of_a_version_are_told_by_a_module_the_authoring_wheel_ships():
    sys.path.insert(0, os.fspath(REPO / "scripts"))
    try:
        listed = set(ast.literal_eval(next(
            node.value for node in ast.parse(
                (REPO / "scripts" / "build-authoring-wheel.py").read_text()).body
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "MODULES")))
    finally:
        sys.path.pop(0)
    for module in ("evenwhen.package.layout", "evenwhen.package.loader"):
        assert module in listed
        path = SRC / (module.removeprefix("evenwhen.").replace(".", "/") + ".py")
        imported = {node.module for node in ast.walk(ast.parse(path.read_text()))
                    if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
                        "evenwhen")}
        assert imported <= listed, imported - listed
    assert layout.version_files.__module__ == "evenwhen.package.layout"
