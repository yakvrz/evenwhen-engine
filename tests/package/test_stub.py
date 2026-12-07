"""The stub an author's editor reads: the words, typed by the package's
schemas, written under the package's ``typings`` directory."""
from __future__ import annotations

import ast
import inspect

import evenwhen.authoring
from evenwhen.package.loader import load
from evenwhen.package.stub import STUB, write_stub
from four_files import ORDER_DESK, variant


def test_the_stub_is_written_under_the_packages_typings(tmp_path):
    package = load(variant(tmp_path))
    written = write_stub(package.path, package.tools, package.records)
    assert written == package.path / STUB
    assert written.relative_to(package.path).as_posix() == \
        "typings/evenwhen/authoring/__init__.pyi"
    assert (package.path / "typings" / "evenwhen" / "__init__.pyi").is_file()
    ast.parse(written.read_text(encoding="utf-8"))


def test_the_stub_types_the_records_fields_and_each_tools_arguments_and_result(tmp_path):
    package = load(variant(tmp_path))
    text = write_stub(package.path, package.tools, package.records).read_text(encoding="utf-8")
    assert "'orders': list[RecordsOrdersItem]" in text
    assert ("'status': Literal['processing', 'shipped', 'cancelled']" in text)
    assert "'placed': datetime.datetime" in text
    assert "'note': str | None" in text
    assert "class CancelOrderCall:\n    name: Literal['cancel_order']" in text
    assert "arguments: CancelOrderCallArguments" in text
    assert "CancelOrderCallArguments = TypedDict('CancelOrderCallArguments', " \
           "{'order_id': str})" in text
    assert "Call = LookUpOrderCall | CancelOrderCall | UndeclaredCall" in text


def test_the_stub_holds_every_word_the_package_imports():
    text = write_stub_of(ORDER_DESK)
    tree = ast.parse(text)
    defined = {node.name for node in tree.body
               if isinstance(node, (ast.FunctionDef, ast.ClassDef))}
    defined |= {target.id for node in tree.body if isinstance(node, ast.AnnAssign)
                for target in [node.target] if isinstance(target, ast.Name)}
    assert {"Reply", "chat_endpoint", "brief", "changes", "check", "conversation", "judge",
            "records", "requirement", "scenario"} <= defined


def test_each_word_in_the_stub_takes_the_arguments_the_word_takes():
    tree = ast.parse(write_stub_of(ORDER_DESK))
    overloaded = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)
                  and any(isinstance(one, ast.Name) and one.id == "overload"
                          for one in node.decorator_list)}
    differing = {}
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef) or node.name in overloaded:
            continue
        taken = inspect.signature(getattr(evenwhen.authoring, node.name)).parameters
        given = node.args
        stubbed = {one.arg for one in (*given.posonlyargs, *given.args,
                                       *([given.vararg] if given.vararg else ()),
                                       *given.kwonlyargs)}
        by_keyword = {name for name, one in taken.items()
                      if one.kind is inspect.Parameter.KEYWORD_ONLY}
        if not (by_keyword <= stubbed <= set(taken)):
            differing[node.name] = (sorted(stubbed), sorted(taken))
    assert not differing


def write_stub_of(directory):
    from evenwhen.package.stub import stub

    package = load(directory)
    return stub(package.tools, package.records)
