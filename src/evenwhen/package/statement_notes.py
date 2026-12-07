"""What the load notes of the rules' statements and code, flagging nothing,
since each can be right as it stands."""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.authoring.scenario import Scenario
from evenwhen.authoring.words import Requirement, folded
from evenwhen.core.report_format import counted, listed

#: A word of a statement shaped like a tool's name: letters and digits around an underscore.
_NAME_SHAPED = re.compile(r"(?<![\w-])[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+(?![\w-])")


def _words_in(held: Any) -> set[str]:
    """Every name-shaped word in what a schema declares, its fields' names and every text in it,
    whatever it's nested in."""
    if isinstance(held, str):
        return set(_NAME_SHAPED.findall(held))
    if isinstance(held, Mapping):
        return {*_NAME_SHAPED.findall(" ".join(str(key) for key in held)),
                *(word for one in held.values() for word in _words_in(one))}
    if isinstance(held, (list, tuple)):
        return {word for one in held for word in _words_in(one)}
    return set()


def names_undeclared(requirements: Sequence[Requirement], tools: Mapping[str, Mapping[str, Any]],
                     records: Mapping[str, Any], scenarios: Sequence[Scenario]) -> list[str]:
    """Each word of a statement shaped like a tool's name, holding an underscore, that nothing
    declares: no tool or anything a tool's or the records' schema holds, no rule or scenario, and
    no document the rule is given, since a statement can quote those. A name is compared whole
    with what the package declares, and nothing is read from the words around it, so a tool named
    in ordinary words, or with no underscore, isn't found."""
    known = {*_words_in(tools), *_words_in(records), *(one.name for one in requirements),
             *(one.name for one in scenarios)}
    found = []
    for one in requirements:
        given = {word for document in one.references for word in _words_in(str(document))}
        found += [f"the statement of the rule {one.name} names {name}, which looks like a tool's "
                  "name, but TOOLS in agent.py doesn't declare it"
                  for name in dict.fromkeys(_NAME_SHAPED.findall(one.statement))
                  if name not in known | given]
    return found


def same_statement(requirements: Sequence[Requirement]) -> list[str]:
    """Each statement more than one rule holds, case and spacing aside, naming the rules: the
    judge is asked one question twice, unless what they're given differs."""
    held: dict[str, list[str]] = {}
    for one in requirements:
        held.setdefault(folded(one.statement), []).append(one.name)
    return [f"the rules {listed(names)} have the same statement. If they mean different things, "
            "say how in each statement. If they don't, remove all but one"
            for names in held.values() if len(names) > 1]


def unconditional_said(names: Sequence[str]) -> list[str]:
    """The rules with no condition in their code (`package/dry_run.py`), and why that's only worth
    knowing: some of them should be that way."""
    if not names:
        return []
    return [f"{counted(len(names), 'rule')} {'has' if len(names) == 1 else 'have'} no condition in "
            "code beyond the agent saying something or calling a tool, so the LLM judge reads "
            f"{'it' if len(names) == 1 else 'each'} on every conversation: {listed(list(names))}. "
            "That's right for a rule only the conversation's words can trigger, and for one or two "
            "catch-all rules, which hold the agent to something in everything it says. If code can "
            "see when one of your own rules applies, such as a call to one tool, put that "
            "condition in its body"]
