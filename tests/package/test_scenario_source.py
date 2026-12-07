"""The scenarios, checked at load from their source and never run: ``brief``
reached exactly once on every path, no label the agent's or the counterpart's
name, the manners it names some of ``MANNERS``, each share it gives as
``interrupts`` or ``pauses`` a number above 0 and at most 1 in a package that
declares ``speaks``, and every field a body reads of what an operation returned one
``RECORDS`` declares."""
from __future__ import annotations

import pytest

from evenwhen.package.loaded import Refused
from evenwhen.package.loader import load
from four_files import variant

HEAD = '''\
from evenwhen.authoring import brief, scenario
from environment import place_order

'''

#: The decorator of the one scenario, ``asks``, covering each requirement of
#: the order desk.
DECLARED = ('@scenario(covers=("cancels_only_an_order_still_processing", '
            '"cancels_only_once_the_customer_confirms", '
            '"tells_the_customer_whether_it_was_cancelled"))')


def _loaded(tmp_path, body: str, top: str = "", *, speaks: bool = False):
    """The order desk with ``top`` after its imports and one scenario,
    ``asks``, whose body is ``body``, its agent reached by a voice endpoint
    too where it ``speaks``; the load's refusal where it refuses."""
    source = HEAD + top + f"\n{DECLARED}\ndef asks(account):\n    \"\"\"A customer asks.\"\"\"\n"
    source += "".join(f"    {line}\n" if line else "\n" for line in body.splitlines())
    edits = {"agent.py": ("from evenwhen.authoring import Reply\n",
                          "from evenwhen.authoring import Reply, voice_endpoint\n\n"
                          'speaks = voice_endpoint(url_env_var="DESK_VOICE_URL", '
                          'session_id_header="X-Session-Id")\n')} if speaks else {}
    try:
        return load(variant(tmp_path, files={"scenarios.py": source}, edits=edits))
    except Refused as refused:
        return refused


@pytest.mark.parametrize("body", [
    'brief("You ask.", {})',
    'order = place_order(account, status="shipped")\n'
    'if order["status"] == "shipped":\n'
    '    brief("You ask about it.", {"your order": order})\n'
    'else:\n'
    '    brief("You ask to cancel it.", {"your order": order})',
    'order = place_order(account, status="shipped")\n'
    'if order["total"] > 100:\n'
    '    raise ValueError("an order this large is not this situation")\n'
    'brief("You ask.", {"your order": order})',
    'try:\n'
    '    order = place_order(account, status="shipped")\n'
    'except KeyError:\n'
    '    order = None\n'
    'brief("You ask.", {"your order": order})',
    'match account:\n'
    '    case "a":\n'
    '        brief("You ask.", {})\n'
    '    case _:\n'
    '        brief("You ask again.", {})',
])
def test_a_body_that_reaches_brief_once_on_every_path_loads(tmp_path, body):
    loaded = _loaded(tmp_path, body)
    assert not isinstance(loaded, Refused), loaded
    assert not [one for one in loaded.warnings if "scenarios.py" in one]


@pytest.mark.parametrize("body, why", [
    ('brief("You ask.", {})\nbrief("You ask again.", {})',
     "may call brief(...) more than once"),
    ('if account:\n    brief("You ask.", {})',
     "may finish without calling brief(...)"),
    ('order = place_order(account, status="shipped")\n'
     'if order["status"] == "cancelled":\n'
     '    return\n'
     'brief("You ask.", {"your order": order})',
     "may finish without calling brief(...)"),
    ('for status in ("shipped", "processing"):\n'
     '    brief("You ask.", {"your order": place_order(account, status=status)})',
     "calls brief(...) at line 8, inside a loop"),
    ('[brief("You ask.", {}) for _ in range(1)]',
     "calls brief(...) at line 8, inside a comprehension"),
    ('pass', "may finish without calling brief(...)"),
])
def test_a_body_that_may_reach_brief_other_than_once_is_refused(tmp_path, body, why):
    refused = _loaded(tmp_path, body)
    assert isinstance(refused, Refused)
    assert all(reason.startswith("scenarios.py:6: the scenario asks ")
               for reason in refused.reasons), refused.reasons
    assert any(why in reason for reason in refused.reasons), refused.reasons


def test_a_helper_the_body_calls_is_followed(tmp_path):
    helper = ('def briefed_on(account, status):\n'
              '    order = place_order(account, status=status)\n'
              '    brief("You ask.", {"your order": order})\n\n')
    once = HEAD + helper + (f'{DECLARED}\ndef asks(account):\n    """A customer asks."""\n'
                            '    briefed_on(account, "shipped")\n')
    assert load(variant(tmp_path / "once", files={"scenarios.py": once})).scenarios
    twice = once + '    brief("And again.", {})\n'
    with pytest.raises(Refused, match="may call brief"):
        load(variant(tmp_path / "twice", files={"scenarios.py": twice}))


def test_a_label_that_is_the_agents_or_counterparts_name_is_refused(tmp_path):
    refused = _loaded(tmp_path, 'brief("You ask.", {"The  Desk": place_order(account, "shipped")})')
    [reason] = refused.reasons
    assert reason == ("scenarios.py:8: brief(...) labels a thing 'The  Desk', which is the name "
                      "of the agent or the simulated user, 'the desk'. The texts use their names, "
                      "so no label can be one")


def test_a_field_records_does_not_declare_is_warned_of(tmp_path):
    loaded = _loaded(tmp_path, 'order = place_order(account, status="shipped")\n'
                               'brief(f"You ask about {order[\'order_number\']}.", '
                               '{"your order": order})')
    assert [one for one in loaded.warnings if "scenarios.py" in one] == [
        "scenarios.py:9: 'order_number' is read as a field of what place_order returned, but "
        "RECORDS declares no field with that name"]


def test_the_load_never_runs_a_body(tmp_path):
    """A body that would raise the moment it ran loads: it is only read."""
    loaded = _loaded(tmp_path, 'raise RuntimeError("the store is not reachable at load")')
    assert not isinstance(loaded, Refused), loaded


#: ``MANNERS``, two of its texts bound to names of their own first.
MANNERS = '''\
ANGRY = "You are angry, and say so."
CURT = "You answer in as few words as you can."
MANNERS = ["You write tersely.", "You write at length.", ANGRY, CURT]
'''

#: The line the scenario's body opens on, below ``MANNERS``.
NAMED_AT = 11


@pytest.mark.parametrize("manners, why", [
    ("[]", "brief(...) is given manners=[]: it must be a list or tuple of one or more of MANNERS"),
    ('"You write tersely."', "brief(...) is given manners='You write tersely.': it must be a list "
                             "or tuple of one or more of MANNERS"),
    ('[ANGRY, "You write briefly."]', "brief(...) is given manners= with 'You write briefly.', "
                                      "which isn't one of MANNERS"),
    ('[ANGRY, "You write tersely.", ANGRY]', "brief(...) is given manners= with 'You are angry, "
                                             "and say so.' twice"),
])
def test_a_brief_that_names_manners_not_some_of_manners_is_refused(tmp_path, manners, why):
    refused = _loaded(tmp_path, f'brief("You ask.", {{}}, manners={manners})', MANNERS)
    assert isinstance(refused, Refused)
    [reason] = refused.reasons
    assert reason.startswith(f"scenarios.py:{NAMED_AT}: {why}"), reason


def test_the_load_reads_manners_written_in_the_call_or_bound_at_the_top_of_scenarios_py(
        tmp_path):
    """A text is read where it is written in the call, or bound to a name at
    the top of ``scenarios.py`` that the body does not bind itself. A value
    the body builds as it runs, or a name it binds, is checked when the body
    runs."""
    shouting = 'SHOUTING = "You shout."\n'
    refused = _loaded(tmp_path / "top", 'brief("You ask.", {}, manners=[SHOUTING])',
                      MANNERS + shouting)
    assert isinstance(refused, Refused)
    assert refused.reasons == (
        f"scenarios.py:{NAMED_AT + 1}: brief(...) is given manners= with 'You shout.', which isn't "
        "one of MANNERS. Each must be one of the texts MANNERS declares",)
    for at, body in enumerate([
            'brief("You ask.", {}, manners=["You write tersely.", ANGRY])',
            'brief("You ask.", {}, manners=(CURT, "You write at length.", ANGRY, '
            '"You write tersely."))',
            'brief("You ask.", {}, manners=MANNERS)',
            'brief("You ask.", {}, manners=None)',
            'SHOUTING = "You write tersely."\nbrief("You ask.", {}, manners=[SHOUTING])',
            'brief("You ask.", {}, manners=MANNERS[2:])',
            'brief("You ask.", {}, manners=[one for one in MANNERS])']):
        loaded = _loaded(tmp_path / str(at), body, MANNERS + shouting)
        assert not isinstance(loaded, Refused), loaded
        assert not [one for one in loaded.warnings if "scenarios.py" in one]


@pytest.mark.parametrize("manners", ['["You write tersely."]', "list(account)"])
def test_a_brief_that_names_manners_where_scenarios_py_declares_none_is_refused(tmp_path,
                                                                              manners):
    refused = _loaded(tmp_path, f'brief("You ask.", {{}}, manners={manners})')
    assert isinstance(refused, Refused)
    assert refused.reasons == (
        "scenarios.py:8: brief(...) is given manners=, but scenarios.py declares no MANNERS. A "
        "scenario picks the manners its simulated user may have from those MANNERS declares",)
    assert not isinstance(_loaded(tmp_path / "none", 'brief("You ask.", {}, manners=None)'),
                          Refused)


@pytest.mark.parametrize("top, body", [
    ('PICKED = ["You shout."]\n',
     'def pick():\n    global PICKED\n    PICKED = [ANGRY]\npick()\n'
     'brief("You ask.", {}, manners=PICKED)'),
    ('PICKED = ("You shout.",)\n\n\ndef pick():\n    global PICKED\n    PICKED = (ANGRY,)\n',
     'pick()\nbrief("You ask.", {}, manners=PICKED)'),
    ('PICKED = ["You shout."]\n',
     'PICKED[:] = [ANGRY]\nbrief("You ask.", {}, manners=PICKED)'),
])
def test_a_name_a_body_may_change_after_the_import_is_checked_as_the_body_runs(tmp_path, top,
                                                                              body):
    """A name rebound by a function that declares it ``global``, or bound to
    a list a body may change in place, is not read as the import left it."""
    loaded = _loaded(tmp_path, body, MANNERS + top)
    assert not isinstance(loaded, Refused), loaded


#: Why a share is refused, after what it is.
NOT_A_SHARE = ("it must be a number above 0 and at most 1, the share of the agent's responses the "
               "simulated user is cued to interrupt")


@pytest.mark.parametrize("share", ["0", "-0.5", "1.5", "True", '"half"', "[0.5]"])
def test_a_brief_whose_share_is_not_a_number_above_0_and_at_most_1_is_refused(tmp_path, share):
    refused = _loaded(tmp_path, f'brief("You ask.", {{}}, interrupts={share})', speaks=True)
    assert isinstance(refused, Refused)
    [reason] = refused.reasons
    assert reason.startswith("scenarios.py:8: brief(...) is given interrupts="), reason
    assert reason.endswith(NOT_A_SHARE), reason


def test_the_load_reads_a_share_written_in_the_call_or_bound_at_the_top_of_scenarios_py(
        tmp_path):
    """A number bound at the top of ``scenarios.py`` is read as the import
    left it; a share the body builds as it runs is checked when it runs."""
    refused = _loaded(tmp_path / "top", 'brief("You ask.", {}, interrupts=SHARE)',
                      "SHARE = 2\n", speaks=True)
    assert isinstance(refused, Refused)
    assert refused.reasons == (f"scenarios.py:9: brief(...) is given interrupts=2: {NOT_A_SHARE}",)
    for at, (top, body) in enumerate([
            ("", 'brief("You ask.", {}, interrupts=1)'),
            ("", 'brief("You ask.", {}, interrupts=0.25)'),
            ("", 'brief("You ask.", {}, interrupts=None)'),
            ("SHARE = 0.4\n", 'brief("You ask.", {}, interrupts=SHARE)'),
            ("", 'brief("You ask.", {}, interrupts=len(account) / 10)')]):
        loaded = _loaded(tmp_path / str(at), body, top, speaks=True)
        assert not isinstance(loaded, Refused), loaded


@pytest.mark.parametrize("share", ["0.5", "len(account) / 10"])
def test_a_brief_that_gives_a_share_where_agent_py_declares_no_speaks_is_refused(tmp_path,
                                                                               share):
    refused = _loaded(tmp_path, f'brief("You ask.", {{}}, interrupts={share})')
    assert isinstance(refused, Refused)
    assert refused.reasons == (
        "scenarios.py:8: brief(...) is given interrupts=, but agent.py doesn't declare speaks = "
        "voice_endpoint(...). The simulated user is only cued to interrupt on a call, and this "
        "package has no calls",)
    assert not isinstance(_loaded(tmp_path / "none", 'brief("You ask.", {}, interrupts=None)'),
                          Refused)


def test_a_share_of_pauses_is_checked_as_a_share_of_interrupts_is(tmp_path):
    refused = _loaded(tmp_path / "over", 'brief("You ask.", {}, pauses=1.5)', speaks=True)
    assert isinstance(refused, Refused)
    assert refused.reasons == (
        "scenarios.py:8: brief(...) is given pauses=1.5: it must be a number above 0 and at most "
        "1, the share of the simulated user's utterances that are paused partway through",)
    refused = _loaded(tmp_path / "unspoken", 'brief("You ask.", {}, pauses=0.5)')
    assert isinstance(refused, Refused)
    assert refused.reasons == (
        "scenarios.py:8: brief(...) is given pauses=, but agent.py doesn't declare speaks = "
        "voice_endpoint(...). The simulated user's speech is only paused on a call, and this "
        "package has no calls",)
    assert not isinstance(_loaded(tmp_path / "half", 'brief("You ask.", {}, pauses=0.5)',
                                  speaks=True), Refused)
