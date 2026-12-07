"""The checks of the documents a package declares with ``reference`` and the
citations of its rules in ``citations.json``, and what the load warns of where
a statement and the documents its rule is given part."""
from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path

from evenwhen.authoring.words import Reference, Requirement, folded
from evenwhen.core.contracts import CITATIONS_FILE, CITATIONS_SCHEMA, THE_REQUIREMENT
from evenwhen.core.report_format import listed
from evenwhen.package.citations import AGENTS_INSTRUCTIONS, found_in
from evenwhen.package.layout import declared_at
from evenwhen.package.loaded import Refused
from evenwhen.package.page_labels import EPISODE_LABELS, MOMENTS, SPOKEN_LABELS


def citations(directory: Path, rules: Sequence[str],
              references: Sequence[Reference]) -> dict[str, dict[str, str]]:
    """Where the package's ``rules`` are cited from, as ``citations.json`` in ``directory`` says,
    each ``{document, passage}`` by its rule's name; none where there is no such file. A document
    is one of ``references``, by its name, case and spacing aside, or the agent's instructions,
    and a reference's passage must be whole units of its text (`package/citations.py`)."""
    path = directory / CITATIONS_FILE
    if not path.is_file():
        return {}
    try:
        held = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise Refused([f"{path} isn't JSON: {error}"]) from None
    if not isinstance(held, dict) or held.get("schema") != CITATIONS_SCHEMA \
            or set(held) != {"schema", "citations"} or not isinstance(held["citations"], dict):
        raise Refused([f"{path} must be "
                       f"{{\"schema\": \"{CITATIONS_SCHEMA}\", \"citations\": {{...}}}}, with "
                       "citations by rule name"])
    declared = {folded(one.name): one for one in references}
    names = listed([repr(one.name) for one in references])
    documents = (f"a reference the package declares ({names})" if references
                 else "a reference the package declares, and it declares none")
    wrong, cited_as = [], {}
    for rule, cited in held["citations"].items():
        if rule not in rules:
            wrong.append(f"{path} cites {rule}, which isn't one of the package's rules")
            continue
        if not isinstance(cited, dict) or set(cited) != {"document", "passage"} or not all(
                isinstance(one, str) and one.strip() for one in cited.values()):
            wrong.append(f"{path}: the citation of {rule} must be a document and a passage, each a "
                         "non-empty text, and nothing else")
            continue
        document, passage = cited["document"].strip(), cited["passage"].strip()
        reference = declared.get(folded(document))
        if reference is None and folded(document) != folded(AGENTS_INSTRUCTIONS):
            wrong.append(f"{path}: the citation of {rule} names the document {document!r}, which "
                         f"the package doesn't declare. A citation's document is {documents}, or "
                         f"{AGENTS_INSTRUCTIONS!r}")
        elif reference is not None and not found_in(passage, reference):
            wrong.append(f"{path}: the citation of {rule} quotes {passage!r}, which isn't in "
                         f"{reference.name!r} as whole sentences, list items, headings or table "
                         "rows. Copy the passage from the document as it's written")
        else:
            cited_as[rule] = {"document": AGENTS_INSTRUCTIONS if reference is None
                              else reference.name, "passage": passage}
    if wrong:
        raise Refused(wrong)
    return cited_as


def documents_said(requirements: Sequence[Requirement],
                   references: Sequence[Reference]) -> list[str]:
    """What the load warns of where a statement and what its requirement is given
    part: a document it is given whose name its statement does not hold, which the
    statement cannot be read against for anything; and a declared document its
    statement names and it is not given, which its page will not show. A name is
    held whole, whatever its case."""
    def named(document: Reference, statement: str) -> bool:
        return re.search(rf"(?<!\w){re.escape(document.name)}(?!\w)", statement,
                         re.IGNORECASE) is not None

    said = []
    for one in requirements:
        said += [f"the rule {one.name} is given the document {held.name}, but its statement "
                 "doesn't name it" for held in one.references
                 if not named(held, one.statement)]
        said += [f"the statement of the rule {one.name} names the document {held.name}, but the "
                 "rule isn't given it" for held in references
                 if named(held, one.statement)
                 and not any(held is given for given in one.references)]
    return said


def references(declared: Sequence[Reference], directory: Path,
               names: Sequence[str], spoken: bool) -> tuple[Reference, ...]:
    """Every reference the package's files declare as they load, in the order
    declared (:func:`~evenwhen.authoring.words.loading`). Two of one name, case
    and spacing aside, and one whose name is a word the page names something
    else by — ``names``, the agent's and the counterpart's, a label the page
    gives the episode under, and where the package is ``spoken`` one it gives
    a spoken episode under, or the requirement — are refused, each naming
    where it is declared."""
    found = list(declared)
    named: dict[str, list[Reference]] = {}
    for one in found:
        named.setdefault(folded(one.name), []).append(one)
    reasons = [f"{' and '.join(declared_at(one, directory) for one in held)} each declare a "
               f"reference named {held[0].name!r}. A reference's name is its label in the prompts"
               for held in named.values() if len(held) > 1]
    taken = {folded(label): "a label the prompt uses for the conversation"
             for label in (*EPISODE_LABELS, MOMENTS, *(SPOKEN_LABELS if spoken else ()))}
    taken[folded(THE_REQUIREMENT)] = "the words the prompt uses for the rule"
    taken[folded(AGENTS_INSTRUCTIONS)] = ("the document a citation names for the agent's "
                                          "instructions")
    taken.update({folded(name): "the name of the agent or the simulated user" for name in names})
    reasons += [f"{declared_at(one, directory)}: the reference {one.name!r} has the same name as "
                f"{taken[folded(one.name)]}. A reference's name is its label in the prompts, such "
                "as \"the returns rules\"" for one in found if folded(one.name) in taken]
    if reasons:
        raise Refused(reasons)
    return tuple(found)


def ungiven(references: Sequence[Reference], requirements: Sequence[Requirement],
            directory: Path) -> list[str]:
    """Each reference no requirement is given, by ``given=`` or by a parameter
    of a standard's rule, naming where it is declared: no page would show
    it."""
    given = {id(one) for held in requirements for one in held.references}
    return [f"{declared_at(one, directory)}: no rule is given the reference {one.name!r}, so no "
            "prompt shows it. Give it to each rule whose statement names it, "
            "@requirement(statement=..., given=(...)), or to a standard's rule that takes "
            "references, standard(..., parameters={...}), or remove it"
            for one in references if id(one) not in given]
