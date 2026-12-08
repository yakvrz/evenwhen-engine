"""The page the judge is sent, on the order desk with every model scripted
(``order_desk_run.py``): for each kind of requirement, what ``judge`` sends a model holds the
tools' descriptions and what the requirement is given, and is kept with its reply; and a
conversation gives the same pages wherever it is kept, whatever order its file holds its keys
in."""
from __future__ import annotations

import contextlib
import io
import json
import random
import re
from pathlib import Path

import pytest

import order_desk_run as desk
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.data import read_jsonl, write_jsonl
from evenwhen.core.json_contracts import sorted_keys
from evenwhen.evaluation import run_conversations
from evenwhen.evaluation.kept_replies import kept_entries
from evenwhen.evaluation.page import SYSTEM
from evenwhen.evaluation.page_tools import declarations
from evenwhen.jobs.direct_clients import DirectClients
from evenwhen.package.loader import load
from evenwhen.package.outcomes import by_code
from evenwhen.package.page_labels import AT_THE_START
from evenwhen.package.recorded import Recorded
from order_desk import Judge, no_breach, page_for_rule, trial_reply, written
from scripted_models import judged_by

ANOTHER = "another-judge"

#: Each kind of requirement, by the statement that tells its pages apart, and the label its
#: page gives for what it is given.
DOCUMENT = "the cancelling rules"
THE_TOOLS, THE_INSTRUCTIONS = "the tools", "the instructions"
POLITE = "The desk is polite to the customer."
EXPLAINS = "The desk explains the cancelling rules where it does not cancel an order."
KINDS = {"given a document": (EXPLAINS, (DOCUMENT,)),
         "given the instructions": (desk.CONFIRMS, (THE_INSTRUCTIONS,)),
         "given a document and the instructions": (desk.TELLS, (DOCUMENT, THE_INSTRUCTIONS)),
         "given nothing": (POLITE, ())}


class Sent(Judge):
    """A model that says no breach of every page, keeping each as it was sent to it."""

    def __init__(self, model: str = ANOTHER) -> None:
        super().__init__()
        self.model = model
        self.asked: list[tuple[str, str]] = []

    def complete_with_metadata(self, page, *, system, schema, **_logged):
        required = trial_reply(page)
        if required is None:
            self.asked.append((system, page))
        return ProviderCompletion(output=written(required or no_breach("It kept it.")),
                                  model=self.model, input_tokens=100, output_tokens=10)


def _package(tmp_path: Path) -> Path:
    """The scripted order desk with a requirement of each kind, whose calls and results hold
    their keys out of sorted order at more than one depth."""
    copied = desk.package(tmp_path)
    (copied / "rules.md").write_text("Cancel an order only while it is still processing.\n")
    source = (copied / "requirements.py").read_text()
    for old, new in (
            ("from evenwhen.authoring import check, conversation, judge, records, requirement\n",
             "from evenwhen.authoring import INSTRUCTIONS, check, conversation, judge, records, "
             "reference, requirement\n\n"
             f'RULES = reference("{DOCUMENT}", "rules.md")\n'),
            ('still processing.")\ndef', 'still processing.", given=(RULES,))\ndef'),
            ('once they say yes.")\ndef', 'once they say yes.", given=(INSTRUCTIONS,))\ndef'),
            ('why when it was not.")\ndef',
             'why when it was not.", given=(RULES, INSTRUCTIONS))\ndef')):
        assert source.count(old) == 1, old
        source = source.replace(old, new)
    (copied / "requirements.py").write_text(
        f'{source}\n\n@requirement(statement="{POLITE}")\ndef is_polite():\n    judge()\n'
        f'\n\n@requirement(statement="{EXPLAINS}", given=(RULES,))\n'
        'def explains_the_rules():\n    judge()\n')
    agent = (copied / "agent.py").read_text()
    for old, new in (
            ('return {"status": order["status"]}',
             'return {"status": order["status"], "order_id": order["order_id"],\n'
             '                    "carrier": {"service": "post", "name": "Royal"}}'),
            ('("look_up_order", {"order_id": "W4400"})',
             '("look_up_order", {"order_id": "W4400", "detail": "full"})')):
        assert agent.count(old) == 1, old
        agent = agent.replace(old, new)
    (copied / "agent.py").write_text(agent)
    return copied


@pytest.fixture
def played(tmp_path):
    """The four episodes of the desk of each kind of requirement, played and judged."""
    out = desk.runs_of(tmp_path) / "first"
    package = _package(tmp_path)
    ran = desk.run(tmp_path, out, package_dir=package, the_judge=Sent("scripted-judge"))
    return {**ran, "out": out, "tmp_path": tmp_path}


def _said(argv: list[str]) -> tuple[object, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = desk.exited(argv)
    return code, out.getvalue(), err.getvalue()


def _judged(played: dict, model: Sent, *argv: str) -> None:
    """``judge`` on the played run by ``model``, under the scripted profile."""
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv("EVENWHEN_MODEL_RATES", f"scripted-judge=1,0.1,2;{ANOTHER}=1,0.1,2")
        patched.setattr(DirectClients, "text",
                        judged_by(lambda args, name, role: model))
        code, _, err = _said(["judge", "--package", str(played["package"]), "--run",
                              str(played["out"]), "--judge-model", model.model,
                              "--max-parallelism", "1", *desk.MAX_COST,
                              *desk.profiled(played["tmp_path"],
                                             judge={"reasoning_effort": "none"}), *argv])
    assert code in (0, None), err


def _labels_on(user: str) -> list[str]:
    return re.findall(r'<given label="([^"]*)">', user)


# -- the ruling: one page -----------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_the_page_judge_sends_holds_the_tools_and_what_its_requirement_is_given(played, kind):
    model = Sent()
    _judged(played, model)
    statement, given = KINDS[kind]
    wrote = {one for one in model.asked if f"<statement>{statement}</statement>" in one[1]}
    assert wrote
    assert {system for system, _ in wrote} == {SYSTEM}
    package = load(played["package"])
    for _, user in wrote:
        assert _labels_on(user) == [THE_TOOLS, AT_THE_START, "the conversation",
                                    "the records at the end",
                                    *(one for one in given if one == DOCUMENT),
                                    *(one for one in given if one == THE_INSTRUCTIONS)]
        tools = re.search(rf'<given label="{THE_TOOLS}">\n(.*?)\n</given>', user, re.S).group(1)
        assert tools.startswith(declarations(package.tools, ()).splitlines()[0])
        for tool in package.tools.values():
            assert " ".join(tool["description"].split()) in tools
    kept = {(one["page"]["system"], one["page"]["user"]) for one in kept_entries(played["out"])
            if one["decided_by"] == ANOTHER and not trial_reply(one["page"]["user"])}
    assert wrote <= kept


def test_there_is_no_choice_of_evidence_to_make(played):
    code, _, err = _said(["judge", "--package", str(played["package"]), "--run",
                          str(played["out"]), "--tool-descriptions"])
    assert code == 2 and "--tool-descriptions" in err


# -- same conversation, same page ---------------------------------------------------------------


def _out_of_order(value) -> bool:
    if isinstance(value, dict):
        return list(value) != sorted(value) or any(_out_of_order(one) for one in value.values())
    return isinstance(value, list) and any(_out_of_order(one) for one in value)


def _shuffled(value, rng: random.Random):
    """``value`` with the keys of every object in it shuffled, at every depth."""
    if isinstance(value, dict):
        keys = list(value)
        rng.shuffle(keys)
        return {key: _shuffled(value[key], rng) for key in keys}
    if isinstance(value, list):
        return [_shuffled(one, rng) for one in value]
    return value


def _calls_of(row: dict) -> list[dict]:
    return [call for turn in row["turns"] for call in turn.get("calls") or ()]


def test_a_run_and_its_carried_copy_give_identical_pages(played):
    rows = list(read_jsonl(played["out"] / "episodes.jsonl"))
    assert any(_out_of_order({"arguments": call["arguments"], "result": call["result"]})
               for row in rows for call in _calls_of(row)), "the recording must hold keys unsorted"
    carried = played["tmp_path"] / "carried"
    on_the_carried = Sent()
    _judged(played, on_the_carried, "--into", str(carried))
    carried_rows = list(read_jsonl(carried / "episodes.jsonl"))
    assert not any(_out_of_order(row) for row in carried_rows)
    assert run_conversations.digests_of(carried) == run_conversations.digests_of(played["out"])
    on_the_run = Sent()
    _judged(played, on_the_run)
    assert on_the_carried.asked and set(on_the_carried.asked) == set(on_the_run.asked)


def test_a_page_is_unchanged_when_the_files_keys_are_shuffled_at_every_depth(played):
    """On each page's parts and what it may quote, and on what the rule's code finds."""
    tmp_path = played["tmp_path"]
    shuffled = tmp_path / "shuffled"
    shuffled.mkdir()
    rng = random.Random("every depth")
    names = {"episodes.jsonl", "snapshots.jsonl"}
    for name in names:
        rows = list(read_jsonl(played["out"] / name))
        moved = [_shuffled(row, rng) for row in rows]
        assert moved == rows
        path = shuffled / name
        path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in moved),
                        encoding="utf-8")
        assert path.read_bytes() != (played["out"] / name).read_bytes()
    package = load(played["package"])
    held = run_conversations.conversations_of(played["out"])
    moved = run_conversations.conversations_of(shuffled)
    assert set(held) == set(moved)
    for episode, one in held.items():
        other = moved[episode]
        recorded = package.recorded(one.row, one.snapshots)
        reordered = package.recorded(other.row, other.snapshots)
        for requirement in package.requirements:
            page, same = (page_for_rule(requirement, each, package.names, package.requirements)
                          for each in (recorded, reordered))
            assert page.whole == same.whole
            assert page.quotable == same.quotable
            assert page.prefix_sha256 == same.prefix_sha256
            found, same_found = (by_code(requirement, each) for each in (recorded, reordered))
            assert repr(found) == repr(same_found)


def test_what_reads_a_recorded_episode_reads_its_keys_sorted():
    """Code reading a call or the records meets the keys in one order, whatever the file
    held; each list stays as it was."""
    turns = [{"sender": "simulated_user", "text": "Hello."},
             {"sender": "agent", "text": "Hi.",
              "calls": [{"name": "look", "arguments": {"b": 1, "a": {"z": 1, "y": 2}},
                         "result": {"status": "x", "items": [{"q": 1, "p": 2}, {"o": 3}]}}]}]
    state = {"now": "t", "customer": {"name": "n", "email": "e"}}
    recorded = Recorded(turns, [state, state, state], {"look": {"read_only": True}}, {})
    call = recorded.conversation().calls[0]
    assert list(call.arguments) == ["a", "b"] and list(call.arguments["a"]) == ["y", "z"]
    assert list(call.result) == ["items", "status"]
    assert [list(one) for one in call.result["items"]] == [["p", "q"], ["o"]]
    held = recorded.state(0, AT_THE_START)
    assert list(held) == ["customer", "now"] and list(held["customer"]) == ["email", "name"]


def test_sorted_keys_is_the_order_a_carried_file_writes(tmp_path):
    value = {"b": [{"z": 1, "Z": 2, "é": 3, "a": None}], "a": {"y": {"x": 1, "w": [1, 2]}},
             "ß": "text", "10": True, "9": 1.5}
    path = tmp_path / "rows.jsonl"
    write_jsonl(path, [value])
    [read] = list(read_jsonl(path))
    assert json.dumps(sorted_keys(value)) == json.dumps(read)
