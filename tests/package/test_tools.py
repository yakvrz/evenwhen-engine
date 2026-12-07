"""``TOOLS`` written into agent.py from the schemas a framework or an MCP
server already holds."""
from __future__ import annotations

import contextlib
import io
import json

import pytest

from evenwhen.package.loaded import Refused
from evenwhen.package.loader import load
from evenwhen.package.tools import import_tools, imported_tools
from four_files import variant
from lab_command import main

FUNCTIONS = [
    {"type": "function", "function": {
        "name": "send_card", "description": "Sends a replacement card.",
        "parameters": {"type": "object", "properties": {"card": {"type": "string"}}}}},
    {"name": "look_up", "description": "Looks a customer up.",
     "parameters": {"type": "object", "properties": {"id": {"type": "string"}}}},
]

MCP = {"tools": [{"name": "look_up", "description": "Looks a customer up.",
                  "inputSchema": {"type": "object"},
                  "outputSchema": {"type": "object",
                                   "properties": {"name": {"type": "string"}}}}]}


def test_a_function_schema_keeps_the_result_it_gives():
    result = {"type": "object", "properties": {"name": {"type": "string"}}}
    plain = {"name": "look_up", "description": "Looks a customer up.",
             "parameters": {"type": "object"}, "result": result}
    for schemas in ([plain], [{"type": "function", "function": plain}]):
        assert imported_tools(schemas)["look_up"] == {
            "description": "Looks a customer up.", "arguments": {"type": "object"},
            "result": result}


def test_the_commands_help_says_a_function_schema_may_give_its_result(capsys):
    with pytest.raises(SystemExit):
        main(["tools", "--help"])
    shown = " ".join(capsys.readouterr().out.split())
    assert 'plain {"name", "description", "parameters", "result"}' in shown
    assert '"result", the JSON Schema of what the tool returns, is optional' in shown


def test_function_schemas_and_an_mcp_tools_list_are_read_alike():
    functions = imported_tools(FUNCTIONS)
    assert functions["send_card"] == {
        "description": "Sends a replacement card.",
        "arguments": {"type": "object", "properties": {"card": {"type": "string"}}}}
    assert sorted(functions) == ["look_up", "send_card"]
    assert imported_tools(MCP)["look_up"] == {
        "description": "Looks a customer up.", "arguments": {"type": "object"},
        "result": {"type": "object", "properties": {"name": {"type": "string"}}}}


@pytest.mark.parametrize("schemas, why", [
    ([], "a tools file must be a non-empty JSON list"),
    ({"functions": []}, "a tools file must be a non-empty JSON list"),
    ([{"description": "Does it.", "parameters": {}}], "tool 1 of the tools file has no name"),
    ([{"name": "x", "parameters": {}}], "tool 'x' has no description"),
    ([{"name": "x", "description": "Does it."}], "tool 'x' has no parameters schema"),
    ([{"name": "x", "description": "Does it.", "parameters": {}}] * 2, "has 'x' twice"),
])
def test_a_tools_file_out_of_its_form_is_refused_by_name(schemas, why):
    with pytest.raises(ValueError, match=why):
        imported_tools(schemas)


WITH_CANCEL = FUNCTIONS + [
    {"name": "cancel_order", "description": "Cancels an order before it ships.",
     "parameters": {"type": "object", "properties": {"order_id": {"type": "string"},
                                                     "reason": {"type": "string"}},
                    "required": ["order_id"]}},
]


def _import(tmp_path, schemas, agent=None):
    package = variant(tmp_path, files={"agent.py": agent} if agent else None)
    path = tmp_path / "tools.json"
    path.write_text(json.dumps(schemas), encoding="utf-8")
    return package, import_tools(package, path)


def test_the_import_writes_tools_and_keeps_what_the_file_does_not_say(tmp_path):
    """A tool already declared keeps its result, succeeded_when and read_only,
    as they are written; the file's description and arguments replace its own.
    A tool the file gives no result is left for the author, and the package
    does not load until it has one."""
    package, written = _import(tmp_path, WITH_CANCEL)
    assert written["imported"] == ["cancel_order", "look_up", "send_card"]
    assert written["without_result"] == ["look_up", "send_card"]
    with pytest.raises(Refused, match="the tool 'look_up' in TOOLS has no result"):
        load(package)
    text = (package / "agent.py").read_text()
    assert '"succeeded_when": cancel_order_succeeded,' in text
    assert text.count("TOOLS = ") == 1
    held: dict = {}
    exec(text, held)
    tools = held["TOOLS"]
    assert tools["cancel_order"]["description"] == "Cancels an order before it ships."
    assert "reason" in tools["cancel_order"]["arguments"]["properties"]
    assert tools["cancel_order"]["result"]["required"] == ["outcome"]
    assert tools["look_up_order"]["read_only"] is True


def test_an_agent_py_with_no_tools_takes_them_after_its_last_line(tmp_path):
    agent = ("from evenwhen.authoring import Reply\n\n"
             "AGENT_NAME = \"the desk\"\n"
             "SIMULATED_USER_NAME = \"the customer\"\n\n\n"
             "def reply(messages, session_id, account, traceparent):\n"
             "    return Reply(text='Noted.')\n")
    package, _ = _import(tmp_path, MCP, agent=agent)
    text = (package / "agent.py").read_text()
    assert text.startswith(agent) and "TOOLS = " in text
    held: dict = {}
    exec(text, held)
    assert list(held["TOOLS"]) == ["look_up"]


def test_tools_written_as_anything_but_a_literal_are_left_alone(tmp_path):
    agent = ("from evenwhen.authoring import Reply\n\n"
             "TOOLS = dict(look_up={})\n")
    with pytest.raises(ValueError, match="something other than a dict"):
        _import(tmp_path, FUNCTIONS, agent=agent)


def test_the_tools_command_writes_them_and_names_those_without_a_result(tmp_path):
    package = variant(tmp_path)
    path = tmp_path / "tools.json"
    path.write_text(json.dumps(FUNCTIONS), encoding="utf-8")
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        main(["tools", "--package", str(package), "--import", str(path)])
    assert json.loads(out.getvalue().splitlines()[0])["without_result"] == ["look_up",
                                                                            "send_card"]


def test_the_tools_command_says_what_a_run_takes_without_succeeded_when_and_read_only(tmp_path):
    """A file of schemas says nothing of how a call fails or whether a tool changes the records,
    so each tool it writes has neither, and the command says what a run takes without them and
    what to add, guessing neither from a tool's name."""
    package = variant(tmp_path)
    path = tmp_path / "tools.json"
    path.write_text(json.dumps(FUNCTIONS), encoding="utf-8")
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        main(["tools", "--package", str(package), "--import", str(path)])
    written = json.loads(out.getvalue().splitlines()[0])
    for field in ("succeeded_when", "read_only"):
        assert set(written[f"without_{field}"]) == {"look_up", "send_card"}
    said = " ".join(err.getvalue().split())
    assert "with no succeeded_when: " in said and "with no read_only: " in said
    assert "Without it, a call succeeds unless the agent reports an error for it" in said
    assert "Define the function above TOOLS in agent.py" in said
    assert "Without it, a call is taken to be able to change the records" in said
    held: dict = {}
    exec((package / "agent.py").read_text(), held)
    assert not any({"succeeded_when", "read_only"} & set(held["TOOLS"][name])
                   for name in ("look_up", "send_card"))


def test_the_tools_command_names_the_tools_kept_that_the_file_does_not_declare(tmp_path):
    """The variant package declares look_up_order and cancel_order, and the file neither: the
    import keeps both as they were, says so and what to do, and counts only the tools it
    imported as missing succeeded_when."""
    package = variant(tmp_path)
    path = tmp_path / "tools.json"
    path.write_text(json.dumps(FUNCTIONS), encoding="utf-8")
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        main(["tools", "--package", str(package), "--import", str(path)])
    written = json.loads(out.getvalue().splitlines()[0])
    assert written["not_in_file"] == ["cancel_order", "look_up_order"]
    assert set(written["without_succeeded_when"]) == {"look_up", "send_card"}
    said = " ".join(err.getvalue().split())
    assert (f"2 tools in TOOLS aren't in {path}: cancel_order, look_up_order. The import kept "
            "them as they were. If the agent doesn't have them, delete them from TOOLS in "
            "agent.py") in said
    held: dict = {}
    exec((package / "agent.py").read_text(), held)
    assert {"cancel_order", "look_up_order"} <= set(held["TOOLS"])


def test_the_import_writes_a_literal_laid_out_as_json_with_every_string_whole(tmp_path):
    long = ("Sends a replacement card to the address the customer's profile holds, and "
            "says when it will arrive there.")
    schemas = [{"name": "send_card", "description": long,
                "parameters": {"type": "object", "properties": {"card": {"type": "string"}}}}]
    package, _ = _import(tmp_path, schemas)
    text = (package / "agent.py").read_text()
    assert text.count("TOOLS = {\n    ") == 1
    assert f'    "send_card": {{\n        "description": "{long}",\n' in text
    held: dict = {}
    exec(text, held)
    assert held["TOOLS"]["send_card"]["description"] == long


def test_a_file_that_is_not_json_is_refused_saying_what_the_file_must_be(tmp_path):
    package = variant(tmp_path)
    tools = tmp_path / "tools.py"
    tools.write_text('TOOLS = [{"name": "look_up"}]\n', encoding="utf-8")
    with pytest.raises(ValueError) as refused:
        import_tools(package, tools)
    said = str(refused.value)
    assert f"{tools} isn't JSON" in said
    assert 'a list of function schemas, each {"name", "description", "parameters"}' in said
    assert "json.dumps(<your tools>)" in said
