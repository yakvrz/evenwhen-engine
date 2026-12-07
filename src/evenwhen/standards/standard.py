"""What a standard is: a versioned document of the duties every agent of a
kind has, whatever its business, whose sentences are its rules.

A :class:`Rule` is one sentence and the code that reads a conversation against
it, written in the words a package's requirements are written in
(`evenwhen/authoring/`). Its sentence names the agent ``{agent}`` and the
person it talks with ``{person}``, and each value it leaves open by the
parameter's name, ``{answers_within}``. Its function takes those parameters
and nothing else, each annotated with its :class:`~evenwhen.standards.kinds.Kind`, so the sentence
and the code name the same values.

A :class:`Standard` is its name, its version and its rules under its
headings, in its order. Its :attr:`~Standard.text` is the document: each
heading, then each rule's sentence, the agent and the person so named and
each parameter as ``[name]``. A standard version, once published, never
changes: a change is a new version.

**Its fingerprints.** :attr:`~Standard.text_sha256` is the sha256 of its
text, and :attr:`~Standard.code_sha256` that of its code: of
:attr:`~Standard.code`, each module its rules are written in and each module
of ``evenwhen.standards`` those import, and so on, by its name, with the
sha256 of its source file as it was imported, taken when the standard is
made. A rule function's own source leaves out the helpers it calls, and its
compiled form differs from one Python to another; a module's source file is
the same bytes on every machine, and leaves out nothing that runs: a helper
a rule calls (`occasions.py`) and how a rule is bound to its values (this
module) are its code as much as its body. What is
not its own, the words it is written in (`evenwhen/authoring/`), is the
engine's, named by the code revision a run's lineage records. A package
records both fingerprints of each standard it adopts
(:attr:`~evenwhen.standards.listed.ListedStandard.fingerprint`), and its own fingerprint covers
them, so a change to a standard's code is a change to every package version that
adopts it, whether or not its text changed.

A package takes rules from a standard by name with ``standard(...)``
(`authoring/words.py`), and the package's load checks what it takes against the standard as
plain data (`standards/listed.py`). Its code runs here, in the engine's process:
:meth:`Standard.adopted` makes the rules a package keeps requirements whose function is the
rule's code bound to the values the package sets, each statement the rule's sentence as the
package names the agent and the person, with the values set, and each section the standard's
:attr:`~Standard.label`. Each requirement is given what its rule is given, ``INSTRUCTIONS`` or
``RECORDING``, and exactly the references its rule's parameters of the kind
:data:`~evenwhen.standards.kinds.REFERENCES` name.
"""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import inspect
import string
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evenwhen.authoring.words import INSTRUCTIONS, RECORDING, Requirement
from evenwhen.core.json_contracts import canonical_json, sha256_text
from evenwhen.standards.kinds import (
    AGENT,
    PERSON,
    REFERENCES,
    Kind,
    published,
    rules_of,
    said,
    standard_text,
)


@dataclass(frozen=True)
class Rule:
    """One rule of a standard: its ``name``, which names the requirement it
    becomes; its ``sentence``; its ``function``, which reads the conversation and
    takes the rule's parameters; each parameter's :class:`Kind`, by name,
    in the order the function takes them; and whether its requirement is
    given ``INSTRUCTIONS`` and ``RECORDING``."""

    name: str
    sentence: str
    function: Callable[..., None]
    parameters: Mapping[str, Kind]
    instructions: bool
    recording: bool

    def said(self, names: Mapping[str, str], values: Mapping[str, Any]) -> str:
        """The sentence with the agent and the person named by ``names`` and
        each parameter's value written, its first letter a capital."""
        return said(self.sentence, self.parameters, names, values)


def rule(sentence: str, *, given: Sequence[Any] = ()) -> Callable[[Callable[..., None]], Rule]:
    """Declare a rule of a standard: ``@rule(sentence)`` on a ``def`` whose
    parameters are the values the sentence leaves open, each annotated with
    its :class:`Kind`. ``given`` is ``INSTRUCTIONS`` where what the operator
    told the agent is evidence the rule needs, and ``RECORDING`` where the audio
    judge judges it. A sentence naming a value the function does not take, or the reverse,
    is refused."""
    given = tuple(given)
    if any(one not in (INSTRUCTIONS, RECORDING) for one in given):
        raise TypeError(f"@rule(given={given!r}): a rule can be given INSTRUCTIONS or RECORDING")

    def declare(function: Callable[..., None]) -> Rule:
        taken = inspect.signature(function, eval_str=True).parameters
        kinds = {name: one.annotation for name, one in taken.items()}
        untyped = [name for name, kind in kinds.items() if not isinstance(kind, Kind)]
        if untyped:
            raise TypeError(f"the rule {function.__name__} takes {untyped} with no Kind: each "
                            "parameter is annotated with what its value is")
        named = {field for _, field, _, _ in string.Formatter().parse(sentence) if field}
        if named - {AGENT, PERSON} != set(kinds):
            raise ValueError(f"the rule {function.__name__}'s sentence names "
                             f"{sorted(named - {AGENT, PERSON})}, and it takes "
                             f"{sorted(kinds)}: the two name the same values")
        return Rule(function.__name__, sentence, function, kinds,
                    instructions=INSTRUCTIONS in given, recording=RECORDING in given)

    return declare


@dataclass(frozen=True)
class Standard:
    """One version of a standard: its ``name``, its ``version``, and its
    rules under its headings, in its order, ``sections`` each ``(heading,
    rules)``, the heading empty where the standard has one section."""

    name: str
    version: int
    sections: tuple[tuple[str, tuple[Rule, ...]], ...]
    #: Each module its code is, by its name, with the sha256 of its source
    #: file, as the module says.
    code: Mapping[str, str] = field(init=False, compare=False, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "code", _code_of(
            {one.function.__module__ for one in self.rules}))

    @property
    def text_sha256(self) -> str:
        """The fingerprint of its :attr:`text`."""
        return sha256_text(self.text)

    @property
    def code_sha256(self) -> str:
        """The fingerprint of its :attr:`code`."""
        return sha256_text(canonical_json(self.code))

    @property
    def label(self) -> str:
        """The standard as a report names it: its name and its version."""
        return f"{self.name}, version {self.version}"

    @property
    def rules(self) -> tuple[Rule, ...]:
        """Every rule, in the standard's order."""
        return rules_of(self.sections)

    @property
    def text(self) -> str:
        """The document (:func:`~evenwhen.standards.kinds.standard_text`)."""
        return standard_text(self.label, self.sections)

    def text_of(self, one: Rule) -> str:
        """One rule's sentence as the standard's text says it."""
        return published(one.sentence, one.parameters)

    def adopted(self, removed: Sequence[str], parameters: Mapping[str, Any],
                names: tuple[str, str]) -> tuple[Requirement, ...]:
        """The rules kept, each the package's requirement: named as the
        rule, its statement the rule's sentence with the agent and the
        person named by ``names``, the package's ``AGENT_NAME`` and
        ``SIMULATED_USER_NAME``, and the values set; its section the standard's
        label; given what the rule is given and the references its parameters
        name, :data:`~evenwhen.standards.kinds.REFERENCES`."""
        named = dict(zip((AGENT, PERSON), names, strict=True))
        return tuple(
            Requirement(one.name, one.said(named, parameters),
                        bound(one, {name: parameters[name] for name in one.parameters}),
                        section=self.label,
                        references=tuple(held for name, kind in one.parameters.items()
                                         if kind is REFERENCES for held in parameters[name]),
                        instructions=one.instructions, recording=one.recording)
            for one in self.rules if one.name not in removed)


def bound(one: Rule, values: Mapping[str, Any]) -> Callable[[], None]:
    """The rule's function with its parameters' values: a requirement's
    function, which takes nothing."""

    def run() -> None:
        one.function(**values)

    run.__name__ = run.__qualname__ = one.name
    return run


#: The package whose modules a standard's code reaches into.
_STANDARDS = __name__.rsplit(".", 1)[0]


def _code_of(modules: set[str]) -> dict[str, str]:
    """Each of ``modules``, and each module of ``evenwhen.standards`` one
    imports, and so on, by its name, with the sha256 of its source file: the
    file it was imported from, or, for one only a function imports, the
    file it would be."""
    found: dict[str, str] = {}
    left = sorted(modules)
    while left:
        name = left.pop()
        if name in found:
            continue
        held = sys.modules.get(name)
        source = Path((held.__file__ if held is not None
                       else importlib.util.find_spec(name).origin) or "").read_bytes()
        found[name] = hashlib.sha256(source).hexdigest()
        left += sorted(_imported(name, source) - set(found))
    return dict(sorted(found.items()))


def _imported(name: str, source: bytes) -> set[str]:
    """Each module of ``evenwhen.standards`` the module ``name``, whose
    source is ``source``, imports, at any depth of it."""
    named = set()
    held = sys.modules.get(name)
    package = name if held is not None and hasattr(held, "__path__") \
        else name.rpartition(".")[0]
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            named |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            module = importlib.util.resolve_name("." * node.level + (node.module or ""),
                                                 package)
            named.add(module)
            named |= {f"{module}.{alias.name}" for alias in node.names}
    ours = {one for one in named if one.startswith(f"{_STANDARDS}.")}
    return {one for one in ours if one in sys.modules or _a_module(one)}


def _a_module(name: str) -> bool:
    """Whether ``name`` is a module, not a name a module binds."""
    try:
        return importlib.util.find_spec(name) is not None
    except ModuleNotFoundError:
        return False
