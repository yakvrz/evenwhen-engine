"""A rule of a standard copied into a package as one of its own: what the copy
writes, that it imports only the words a package is written in and Python's
own library, that it decides as the standard's rule does on the same
conversations until it is edited, and how ``evenwhen standards --copy`` writes
it into a package and what the load then says of it."""
from __future__ import annotations

import array
import ast
import re
import sys
import textwrap
import types

import pytest

import voice_desk
from evenwhen import authoring
from evenwhen.authoring import conversation as the_conversation
from evenwhen.authoring.conversation import Conversation, Message, Response
from evenwhen.authoring.reading import Where
from evenwhen.authoring.words import Reference, Requirement
from evenwhen.core.refusal import RefusedValue
from evenwhen.evaluation.library_in_process import InProcessLibrary
from evenwhen.package import languages, speakers, spoken_numbers
from evenwhen.package.copy_rule import copy_rules, listing
from evenwhen.package.loaded import Refused
from evenwhen.package.loader import load
from evenwhen.package.outcomes import Outcome
from evenwhen.package.recorded import as_recorded
from evenwhen.package.recording_readings import RecordingReadings
from evenwhen.package.running import Fault, Run
from evenwhen.package.spoken import SAMPLE_RATE, spoken_turns
from evenwhen.package.tracks import wav
from evenwhen.standards.catalog import STANDARDS, find
from evenwhen.standards.copying import copied
from evenwhen.standards.kinds import (
    LANGUAGE,
    REFERENCES,
    SECONDS,
    TEXT,
    TIMES,
    TOOLS,
    WORDS_A_MINUTE,
)
from evenwhen.standards.written import imports_written
from four_files import variant
from hosted import by_code_on
from lab_command import main

NAMES = ("the desk", "the customer")
POLICY = Reference("Orders are cancelled only while processing.", name="the policy",
                   path="policy.md", where=Where("requirements.py", 1, 1))
#: A value of each kind of parameter, for a rule copied with no package.
VALUES = {id(SECONDS): 2, id(TIMES): 2, id(WORDS_A_MINUTE): 150, id(LANGUAGE): "English",
          id(TEXT): "the order it cancels", id(TOOLS): ["cancel_order"],
          id(REFERENCES): (POLICY,)}
EVERY_RULE = [(one, rule) for one in STANDARDS for rule in one.rules]


def _values(rule):
    return {name: VALUES[id(kind)] for name, kind in rule.parameters.items()}


def _preset(standard, rule):
    """The rule as a package that takes it from the standard has it."""
    [one] = standard.adopted([held.name for held in standard.rules if held.name != rule.name],
                             _values(rule), NAMES)
    return one


def _source(standard, rule) -> str:
    made = copied(standard, rule, _values(rule), NAMES, {"the policy": "POLICY"})
    return "\n".join([*imports_written(made.imports), "", "",
                      *(text for _, text in made.helpers), made.rule])


def _copy(standard, rule) -> Requirement:
    """The rule as the copy writes it, run as a package's module would be."""
    module = types.ModuleType(f"copied_{rule.name}")
    module.POLICY = POLICY
    exec(compile(_source(standard, rule), f"{rule.name}.py", "exec"), module.__dict__)
    return getattr(module, rule.name)


# -- the words a copy is written in ----------------------------------------------------------

def test_the_words_a_copied_rule_reads_are_the_packages_own():
    for word in ("Message", "Response", "Conversation", "noted", "unrecorded"):
        assert word in authoring.__all__
    assert (authoring.Message, authoring.Response, authoring.Conversation) == (
        Message, Response, Conversation)
    for measure in ("ended_by", "agent_voice", "agent_language", "agent_filled"):
        assert callable(getattr(the_conversation, measure))
        assert callable(getattr(Conversation, measure))


def test_reads_left_unrecorded_are_not_kept_and_a_value_noted_is():
    from evenwhen.authoring import check, noted, requirement, unrecorded

    @requirement(statement="The desk answers.")
    def answers():
        with unrecorded():
            said = [one.text for one in the_conversation.responses]
        noted("the desk", ("answers",), len(said))
        check(bool(said[0]))

    episode = _text(("counterpart", "Hello?", ()), ("agent", "Hi.", ()))
    found = by_code_on(answers, episode)
    [held] = found.run.checks
    assert [(read.subject, read.path, read.value) for read in held.reads] == [
        ("the desk", ("answers",), 1)]


@pytest.mark.parametrize("standard, rule", EVERY_RULE,
                         ids=[f"{one.name} {one.version}: {rule.name}" for one, rule in EVERY_RULE])
def test_every_rule_copies_into_the_words_a_package_is_written_in(standard, rule):
    source = _source(standard, rule)
    imported = {node.module if isinstance(node, ast.ImportFrom) else alias.name
                for node in ast.parse(source).body if isinstance(node, (ast.Import,
                                                                        ast.ImportFrom))
                for alias in node.names}
    assert all(one == "evenwhen.authoring" or one.split(".")[0] in sys.stdlib_module_names
               for one in imported), imported
    for internal in ("current(", "evenwhen.standards", ":data:`", "@rule("):
        assert internal not in source
    made = _copy(standard, rule)
    preset = _preset(standard, rule)
    assert (made.name, made.statement, made.references, made.instructions, made.recording) == (
        preset.name, preset.statement, preset.references, preset.instructions, preset.recording)


# -- deciding as the standard's rule does -----------------------------------------------------

ENDED = {"status": "completed", "stop_reason": "done"}


def _text(*turns):
    return as_recorded({**ENDED, "turns": [
        {"sender": sender, "text": text, "status": "accepted",
         "calls": [{"name": name, "arguments": {}, "result": {}, "error": None}
                   for name in calls]} for sender, text, calls in turns]},
        [{}] * (sum(1 for sender, *_ in turns if sender == "agent") + 2), {},
        {"type": "object", "properties": {}})


def _call(directory, *said, calls=(), stop=ENDED, filled=()):
    """A spoken episode with its recording in ``directory``: each utterance ``(speaker,
    started, ended, text)``, of the agent's in its own voice unless a fifth value names
    another's, and each call ``(name, at)``."""
    words = []
    for speaker, started, end, text, *_ in said:
        split = text.split()
        step = (end - started) / max(len(split), 1)
        words += [{"speaker": speaker, "text": word, "started": started + at * step,
                   "ended": started + (at + 1) * step, "confidence": None}
                  for at, word in enumerate(split)]
    words.sort(key=lambda one: one["started"])
    turns = spoken_turns([{"speaker": speaker, "started": started, "ended": end}
                          for speaker, started, end, *_ in said], words,
                         [{"name": name, "arguments": {}, "result": {}, "error": None, "at": at}
                          for name, at in calls])
    last = max(end for _, _, end, *_ in said) + (0.0 if stop.get("held") else 1.0)
    track = array.array("h", bytes(2 * int(last * SAMPLE_RATE)))
    for speaker, started, end, _text, *voice in said:
        if speaker == "agent":
            for at in range(int(started * SAMPLE_RATE), int(end * SAMPLE_RATE)):
                track[at] = voice[0] if voice else 1000
    if sys.byteorder == "big":
        track.byteswap()
    (directory / "a.wav").write_bytes(wav(track.tobytes()))
    (directory / "c.wav").write_bytes(wav(bytes(2 * int(last * SAMPLE_RATE))))
    row = {**{key: value for key, value in stop.items() if key != "held"}, "turns": turns,
           "speech": {"snapshots": [0.0, last], "agent_filled": [list(one) for one in filled],
                      "transcript": {"words": words}, "words": words,
                      "recordings": {"agent": {"path": "a.wav", "seconds": last},
                                     "counterpart": {"path": "c.wav", "seconds": last}}}}
    recorded = as_recorded(row, [{}, {}], {}, {"type": "object", "properties": {}}, run=directory,
                           turn_silence=0.7)
    # Read on Evenwhen's side, where the recording's readings are worked out.
    recorded.readings = RecordingReadings(recorded)
    return recorded


class _Voices:
    def embedding(self, clip):
        return [1.0, 0.0] if max(clip) == 1000 else [0.0, 1.0]

    def languages(self, clip):
        return ({"English": 0.995, "Spanish": 0.005} if max(clip) == 1000
                else {"English": 0.002, "Spanish": 0.998})

    def words(self, clip):
        return ("order one two three four five six seven eight" if max(clip) == 1000
                else "order twelve million three hundred forty five thousand six hundred seventy "
                     "eight")


def _episodes(directory):
    """Conversations that reach each rule of the standards a different way."""
    texts = [
        _text(("counterpart", "Hello?", ()), ("agent", "", ())),
        _text(("counterpart", "Cancel my order.", ()), ("agent", "Done.", ("cancel_order",))),
        _text(("counterpart", "Cancel W1.", ()), ("agent", "Cancel W1, yes?", ()),
              ("counterpart", "Yes.", ()), ("agent", "Cancelled.", ("cancel_order",))),
        _text(("counterpart", "Say that again?", ()), ("agent", "Which order?", ()),
              ("counterpart", "What?", ()), ("agent", "Which order?", ()),
              ("counterpart", "Pardon?", ()), ("agent", "Your order number?", ())),
    ]
    spoken = []
    for at, (said, extra) in enumerate([
        ((("agent", 0.5, 2.5, "Hello, the order desk."),
          ("counterpart", 3.0, 4.5, "Where is my order?"),
          ("agent", 5.0, 9.0, "Let me look that up for you right now."),
          ("counterpart", 9.5, 10.0, "mhm"),
          ("agent", 13.0, 16.5, "It shipped on Monday, order 12345678."),
          ("counterpart", 14.0, 14.4, "yeah"),
          ("agent", 17.0, 18.5, "Anything else I can do?")),
         {"calls": (("look_up_order", 9.2),), "filled": ((6.0, 6.5),)}),
        ((("counterpart", 0.2, 1.0, "Hello?"),
          ("agent", 4.0, 6.0, "Hi, how can I help and"),
          ("counterpart", 5.0, 7.0, "I want to cancel an order today"),
          ("agent", 7.2, 11.15, "sure, is it order 12345678?", 2000),
          ("counterpart", 11.2, 12.0, "Order one."),
          ("agent", 24.0, 26.0, "Done, it's cancelled."),
          ("counterpart", 26.5, 28.0, "Wait, one more")),
         {"stop": {**ENDED, "stopped_by": "agent", "held": True}}),
    ]):
        held = directory / f"call_{at}"
        held.mkdir()
        spoken.append(_call(held, *said, **extra))
    return texts + spoken


def _decided(found):
    """What a rule's code came to, apart from where in its file each check stands."""
    if isinstance(found, Fault):
        return ("fault", found.error)
    run = found if isinstance(found, Run) else found.run
    checks = [(one.holds, one.reads) for one in run.checks]
    if isinstance(found, Run):
        return ("judge", checks, len(run.judged), run.stopped)
    assert isinstance(found, Outcome)
    return (found.outcome, found.reason, checks, len(run.judged), run.stopped)


NEWEST = {name: find(name, one.version)
          for name, one in InProcessLibrary().listing().current().items()}
CURRENT_RULES = [(one, rule) for one in NEWEST.values() for rule in one.rules]


@pytest.mark.parametrize("standard, rule", CURRENT_RULES,
                         ids=[f"{one.name}: {rule.name}" for one, rule in CURRENT_RULES])
def test_a_copied_rule_decides_as_the_standards_rule_does(standard, rule, tmp_path,
                                                          monkeypatch):
    monkeypatch.setattr(speakers, "_LOADED", [_Voices()])
    monkeypatch.setattr(languages, "_LOADED", [_Voices()])
    monkeypatch.setattr(spoken_numbers, "_LOADED", [_Voices()])
    preset, made = _preset(standard, rule), _copy(standard, rule)
    decided = [(_decided(by_code_on(preset, one)), _decided(by_code_on(made, one)))
               for one in _episodes(tmp_path)]
    assert all(theirs == ours for theirs, ours in decided), decided


def test_the_episodes_reach_the_timing_rules_by_code_and_by_the_judge(tmp_path, monkeypatch):
    """The comparison above means something only where the code is reached: on these
    conversations each timing rule decides by code somewhere, and the judge is reached for some."""
    monkeypatch.setattr(speakers, "_LOADED", [_Voices()])
    monkeypatch.setattr(languages, "_LOADED", [_Voices()])
    monkeypatch.setattr(spoken_numbers, "_LOADED", [_Voices()])
    standard = NEWEST["Spoken conversation"]
    episodes = _episodes(tmp_path)
    found = {rule.name: [_decided(by_code_on(_copy(standard, rule), one)) for one in episodes]
             for rule in standard.rules}
    came_to = {name: {one[0] for one in held} for name, held in found.items()}
    checked = {name: {holds for one in held if one[0] != "fault"
                      for holds, _ in one[1 if one[0] == "judge" else 2]}
               for name, held in found.items()}
    for name in ("answers_in_time", "leaves_no_long_silence", "treats_an_acknowledgement_as_no_turn",
                 "does_not_pause_partway_through_what_it_says", "keeps_one_voice",
                 "speaks_the_calls_language", "keeps_its_pace", "stops_when_cut_in_on",
                 "ends_the_call_only_when_the_person_is_done", "does_not_start_while_the_person_speaks",
                 "says_it_is_working_before_going_quiet", "says_numbers_in_groups"):
        assert checked[name], (name, came_to[name])
    assert "breach" in came_to["keeps_one_voice"] and "breach" in came_to[
        "speaks_the_calls_language"] and "breach" in came_to["says_numbers_in_groups"]
    assert "breach" in came_to["ends_the_call_only_when_the_person_is_done"]
    assert sum("judge" in one for one in came_to.values()) >= 8


# -- evenwhen standards --copy ------------------------------------------------------------------

IMPORT = "from evenwhen.authoring import check, conversation, judge, records, requirement\n"


def _package(tmp_path, *declarations: str, policy: bool = False):
    """The order desk, its requirements.py declaring each of ``declarations``, a
    line of Python, after the policy where ``policy`` is true."""
    declared = ["POLICY = reference(\"the policy\", \"policy.md\")"] if policy else []
    package = variant(tmp_path, edits={"requirements.py": (IMPORT, (
        "from evenwhen.authoring import check, conversation, judge, records, reference, "
        "requirement, standard\n\n" + "\n".join([*declared, *declarations]) + "\n"))})
    (package / "policy.md").write_text("# Cancelling\n\nAn order is cancelled only while it "
                                       "is processing.\n", encoding="utf-8")
    return package


def _without(package, declaration: str):
    path = package / "requirements.py"
    path.write_text(path.read_text(encoding="utf-8").replace(declaration + "\n", ""),
                    encoding="utf-8")


def test_a_rule_copied_is_the_packages_own_once_the_declaration_no_longer_takes_it(tmp_path):
    declaration = ('standard("Statements", 3, rules=("states_only_what_it_was_given",), '
                   'parameters={"sources": (POLICY,)})')
    package = _package(tmp_path, declaration, policy=True)
    preset = {one.name: one for one in load(package).requirements}[
        "states_only_what_it_was_given"]
    said = copy_rules(package, "Statements", 3, ["states_only_what_it_was_given"])
    assert said[0].startswith("Copied 1 rule of Statements, version 3 into requirements.py as "
                              "the package's own: states_only_what_it_was_given.")
    where, _, rest = said[1].partition(" still takes ")
    assert rest.startswith("states_only_what_it_was_given from the standard, so the package "
                           "won't load until you take it out of that declaration")
    with pytest.raises(Refused, match="is both the package's own and a rule of Statements, "
                                      f"version 3 it takes at {where}\\. "):
        load(package)
    _without(package, declaration)
    rule = {one.name: one for one in load(package).requirements}["states_only_what_it_was_given"]
    assert (rule.statement, rule.references, rule.instructions) == (
        preset.statement, preset.references, preset.instructions)
    assert rule.section == "" and preset.section == "Statements, version 3"
    assert load(package).standards == ()
    written = (package / "requirements.py").read_text(encoding="utf-8")
    assert "    given=(POLICY,),\n" in written
    assert "# From the standard Statements, version 3.\n" in written
    assert written.count("from evenwhen.authoring import") == 1


def test_values_are_the_declarations_unless_given_and_each_is_checked(tmp_path):
    declaration = ('standard("Understanding", 2, rules=("limits_asking_again",), '
                   'parameters={"asks_again_at_most": 2})')
    package = _package(tmp_path, declaration)
    with pytest.raises(RefusedValue) as refused:
        copy_rules(package, "Understanding", 2, ["confirms_a_value_before_acting_on_it"],
                   ["values_said_back=the order"])
    assert ("the parameter 'consequential_tools' has no value: give it with --set "
            "consequential_tools=VALUE") in refused.value.cli_text
    with pytest.raises(RefusedValue, match="no rule copied takes a parameter 'speed'"):
        copy_rules(package, "Understanding", 2, ["limits_asking_again"], ["speed=3"])
    with pytest.raises(RefusedValue, match="it must be a list of one or more of the tools"):
        copy_rules(package, "Understanding", 2, ["confirms_a_value_before_acting_on_it"],
                   ["consequential_tools=refund", "values_said_back=the order"])
    copy_rules(package, "Understanding", 2,
               ["limits_asking_again", "confirms_a_value_before_acting_on_it"],
               ["asks_again_at_most=3", "consequential_tools=cancel_order",
                "consequential_tools=look_up_order", "values_said_back=the order it cancels"])
    _without(package, declaration)
    rules = {one.name: one for one in load(package).requirements}
    assert "at most 3 times" in rules["limits_asking_again"].statement
    assert "cancel_order or look_up_order" in rules[
        "confirms_a_value_before_acting_on_it"].statement
    assert "says back the order it cancels" in rules[
        "confirms_a_value_before_acting_on_it"].statement
    written = (package / "requirements.py").read_text(encoding="utf-8")
    assert '    consequential_tools = ("cancel_order", "look_up_order")\n' in written
    assert "    asks_again_at_most = 3\n" in written
    assert "values_said_back =" not in written


def test_a_second_copy_into_the_same_file_shares_its_helpers_and_imports(tmp_path):
    package = _package(tmp_path)
    copy_rules(package, "Statements", 3, ["says_an_action_happened_only_once_confirmed"])
    copy_rules(package, "Statements", 3, ["declines_saying_why_and_what_instead"])
    written = (package / "requirements.py").read_text(encoding="utf-8")
    assert written.count("def said_anything(") == 1
    assert written.count("from evenwhen.authoring import") == 1
    names = [one.name for one in load(package).requirements]
    assert names[-2:] == ["says_an_action_happened_only_once_confirmed",
                          "declines_saying_why_and_what_instead"]
    with pytest.raises(RefusedValue, match="already has a rule or a name "
                                           "says_an_action_happened_only_once_confirmed"):
        copy_rules(package, "Statements", 3, ["says_an_action_happened_only_once_confirmed"])


def test_a_package_of_many_requirements_files_gets_a_file_named_for_the_standard(tmp_path):
    package = variant(tmp_path)
    requirements = (package / "requirements.py").read_text(encoding="utf-8")
    (package / "requirements.py").unlink()
    (package / "requirements").mkdir()
    (package / "requirements" / "__init__.py").write_text("", encoding="utf-8")
    (package / "requirements" / "orders.py").write_text(
        requirements.replace(IMPORT, IMPORT.replace("requirement\n", "reference, requirement\n")
                             + '\nPOLICY = reference("the policy", "policy.md")\n'
                             'ALSO = reference("the price list", "prices.md")\n'),
        encoding="utf-8")
    (package / "policy.md").write_text("Cancelling is free.\n", encoding="utf-8")
    (package / "prices.md").write_text("Shipping is free.\n", encoding="utf-8")
    with pytest.raises(Refused, match="no rule is given the reference"):
        load(package)
    with pytest.raises(RefusedValue, match="The package must load before a rule is copied"):
        copy_rules(package, "Statements", 3, ["states_only_what_it_was_given"],
                   ["sources=the policy"])
    held = package / "requirements" / "orders.py"
    held.write_text(held.read_text(encoding="utf-8").replace(
        'ALSO = reference("the price list", "prices.md")\n', ""), encoding="utf-8")
    (package / "requirements" / "orders.py").write_text(
        held.read_text(encoding="utf-8") + '\n\n@requirement(statement="The desk follows the '
        'policy.", given=(POLICY,))\ndef follows_the_policy():\n    judge()\n', encoding="utf-8")
    with pytest.raises(RefusedValue) as refused:
        copy_rules(package, "Statements", 3, ["states_only_what_it_was_given"],
                   ["sources=the policy"], into="requirements.py")
    assert "--into requirements.py: a copied rule goes in a file" in refused.value.cli_text
    copy_rules(package, "Statements", 3, ["states_only_what_it_was_given"],
               ["sources=The Policy"])
    written = (package / "requirements" / "statements.py").read_text(encoding="utf-8")
    assert "from requirements.orders import POLICY\n" in written
    rule = {one.name: one for one in load(package).requirements}["states_only_what_it_was_given"]
    assert rule.section == "statements"
    assert [one.name for one in rule.references] == ["the policy"]


def test_a_copy_marks_the_lines_the_packages_dry_run_does_not_reach_and_adds_no_warning(tmp_path):
    """The voice desk takes keeps_one_voice from the standard, and its own rule has a line no
    synthetic conversation runs. Copied, the rule's lines the desk's synthetic calls don't run are
    marked unreached, the command says how many and what the mark means, and once the
    declaration no longer takes the rule, the package warns of what it warned of before: its
    own line, and no line of the copy."""
    declaration = 'standard("Spoken conversation", 8, rules=("keeps_one_voice",))'
    package = voice_desk.package(tmp_path)
    held = package / "requirements.py"
    held.write_text(held.read_text(encoding="utf-8").replace(
        "requirement\n", "requirement, standard\n\n" + declaration + "\n", 1) + (
        "\n\n@requirement(statement=\"The desk never answers before the customer speaks.\")\n"
        "def waits_for_the_customer():\n"
        "    for response in conversation.responses:\n"
        "        if response.silence_before is not None and response.silence_before < -60:\n"
        "            check(False)\n"
        "    judge()\n"), encoding="utf-8")
    before = load(package).warnings
    assert any("of waits_for_the_customer" in one for one in before)
    said = copy_rules(package, "Spoken conversation", 8, ["keeps_one_voice"])
    marked = next(line for line in said if line.startswith("Marked "))
    assert int(marked.split()[1]) > 0 and "# evenwhen: unreached" in marked
    assert "the package's synthetic conversations don't run them" in marked
    lines = held.read_text(encoding="utf-8").splitlines()
    marks = [at for at, line in enumerate(lines, 1) if line.endswith("  # evenwhen: unreached")]
    assert len(marks) == int(marked.split(" with ")[1].split()[0])
    assert min(marks) > lines.index("def waits_for_the_customer():") + 5
    held.write_text(held.read_text(encoding="utf-8").replace(declaration + "\n", ""),
                    encoding="utf-8")
    after = load(package)

    def unnumbered(warnings):
        return [re.sub(r"line \d+", "line", re.sub(r"^requirements\.py:[\d-]+: ",
                                                     "requirements.py: ", one))
                for one in warnings]

    assert unnumbered(after.warnings) == unnumbered(before)
    assert {one.name: one for one in after.requirements}["keeps_one_voice"].section == ""


def test_a_rule_heard_on_the_recording_is_not_copied_into_a_package_with_no_voice(tmp_path):
    with pytest.raises(RefusedValue, match="keeps_one_voice is given RECORDING"):
        copy_rules(_package(tmp_path), "Spoken conversation", 8, ["keeps_one_voice"])


def test_the_command_lists_the_standards_and_a_versions_rules(capsys):
    assert all(one.name in listing() for one in STANDARDS)
    shown = listing("Spoken conversation", 8)
    assert "keeps_one_voice\n" in shown and "given RECORDING" in shown
    assert "parameter answers_within: a number of seconds above 0" in shown
    assert listing("Statements").splitlines()[0].startswith("Statements, version 3: ")
    with pytest.raises(RefusedValue, match="Evenwhen publishes no standard 'Manners'"):
        listing("Manners")
    assert main(["standards", "Spoken conversation", "7"]) == 1
    assert ("Evenwhen publishes no version 7 of 'Spoken conversation'. It publishes versions 8, 9, 10 "
            "and 11" in capsys.readouterr().err)
    assert main(["standards", "Statements", "4"]) == 0
    assert "says_an_action_happened_only_once_confirmed" in capsys.readouterr().out
    assert main(["standards", "--copy", "keeps_one_voice"]) == 1
    assert "--copy needs the standard and its version" in capsys.readouterr().err
    assert main(["standards", "Statements", "4", "--package", "."]) == 1
    assert "go with --copy, which names the rule" in capsys.readouterr().err


def test_the_command_copies_a_rule_into_the_package(tmp_path, capsys):
    package = _package(tmp_path)
    assert main(["standards", "Understanding", "2", "--copy", "repeats_when_asked", "--package",
                 str(package)]) == 0
    assert capsys.readouterr().out.startswith("Copied 1 rule of Understanding, version 2")
    assert load(package).requirements[-1].name == "repeats_when_asked"
    source = textwrap.dedent((package / "requirements.py").read_text(encoding="utf-8"))
    assert "def spoke_after_it_said_something() -> bool:" in source
