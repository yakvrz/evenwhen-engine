"""The cause of each disagreement in a package version's validation: reading and recording
``CAUSES_FILE``.

A disagreement is a flag a reader finds no breach, under each judge configuration
that flagged its pair, or a planted fault, under a judge configuration whose score holds
a pair it fired on and nothing caught, or that is known never to have fired; and a
person records its cause in
``CAUSES_FILE``, beside the package's files, one of:

- an input, where a capable person could not decide right from exactly what
  the judge was given, or where a scenario never reached a mutant's fault:
  ``requirement``, its wording, a case its statement leaves open among them, or
  its code; or ``scenario``. An input is fixed in a new package version, and its
  cause names the version that fixed it, ``fixed_in``, by its fingerprint;
- ``model``, where a capable person could decide right from what the judge
  was given and the model did not: accepted, or met with a stronger model;
- ``equivalent mutant``, a planted fault's alone, where the mutant
  changes nothing a conversation can show: its run is left out of the
  score's.

A cause is the pair's, by the digests of its conversation and its requirement,
or the mutant's, by its version name: it stands on every run that holds that
conversation, under any judge configuration, whichever reader parted from the flag. A
cause that names the version measured
as the one that fixed its input, while the disagreement remains under it, is not
taken: the fix did not settle it, and the disagreement is without a cause
again.
"""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from evenwhen.core.data import write_json
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.report_format import listed
from evenwhen.evaluation.package_files import is_fingerprint, kept_entries

#: The cause of each disagreement, written by a person beside the package's
#: files.
CAUSES_SCHEMA = "evenwhen.causes.v4"
CAUSES_FILE = "causes.json"

#: The causes a disagreement can have: the inputs, then the model, and, for
#: a surviving mutant, that it is equivalent.
REQUIREMENT, SCENARIO = "requirement", "scenario"
MODEL, EQUIVALENT_MUTANT = "model", "equivalent mutant"
INPUTS = (REQUIREMENT, SCENARIO)
CAUSES = (*INPUTS, MODEL, EQUIVALENT_MUTANT)

#: What names a pair on a run; what names the pair a cause is of, by content
#: digest; and the field that names the mutant a cause is of, by its version name.
ON_A_RUN = ("run_id", "conversation_id", "requirement")
PAIR = ("conversation", "requirement")
MUTANT = "mutant"


def pair_on_a_run(entry: Mapping[str, Any]) -> tuple[str, str, str]:
    return tuple(str(entry[field]) for field in ON_A_RUN)  # type: ignore[return-value]


def key_of(entry: Mapping[str, Any]) -> tuple[str, ...]:
    """What a cause, or the disagreement it explains, is of: the mutant, by
    its version name, or the pair, by its digests, which a disagreement holds apart
    from the names it shows."""
    if MUTANT in entry:
        return (str(entry[MUTANT]),)
    held = entry.get("digests") or entry
    return tuple(str(held[field]) for field in PAIR)


def read_causes(path: Path) -> dict[tuple[str, ...], dict[str, Any]]:
    """Each cause in the causes file at ``path``, none where there is no file, by what it is of
    (:func:`key_of`). A cause with a field missing or not its own, one not of
    :data:`CAUSES`, one with no sentence why, a pair's that says an
    equivalent mutant, a fix named
    for a cause that is no input or not by a fingerprint, and two causes of
    one pair or one mutant are refused, naming each, the file by its absolute path."""
    path = path.resolve()
    causes: dict[tuple[str, ...], dict[str, Any]] = {}
    for n, entry in enumerate(kept_entries(path, CAUSES_SCHEMA, "causes"), 1):
        at = f"{path}: cause {n}"
        named = (MUTANT,) if MUTANT in entry else PAIR
        fields = {*named, "cause", "why", "fixed_in"}
        if set(entry) - fields or not all(isinstance(entry.get(one), str) and entry[one]
                                          for one in (*named, "cause", "why")):
            raise RefusedValue(f"{at} must give {' and '.join(PAIR)}, each as its digest, or "
                               f"{MUTANT}, as its version name, with cause and why, each a string. "
                               "It can also give fixed_in if its input was fixed, and nothing else")
        if entry["cause"] not in CAUSES:
            raise RefusedValue(f"{at} has cause {entry['cause']!r}, and a cause is one of "
                               f"{', '.join(CAUSES)}")
        if entry["cause"] == EQUIVALENT_MUTANT and MUTANT not in entry:
            raise RefusedValue(f"{at} gives a pair the cause {EQUIVALENT_MUTANT!r}, which only "
                               "applies to a mutant")
        fixed_in = entry.get("fixed_in")
        if fixed_in is not None and entry["cause"] not in INPUTS:
            raise RefusedValue(f"{at} has fixed_in on a cause that can't be fixed in a package "
                               f"version: only {' and '.join(INPUTS)} can")
        if fixed_in is not None and not is_fingerprint(fixed_in):
            raise RefusedValue(f"{at} has fixed_in {fixed_in!r}: give the package version's full "
                               "fingerprint")
        key = key_of(entry)
        if key in causes:
            raise RefusedValue(f"{at} is a second cause for "
                               + (f"the mutant {key[0]}" if len(key) == 1 else
                                  f"conversation {key[0]}, rule {key[1]}") + ": keep one")
        causes[key] = dict(entry)
    return causes


def record_cause(path: Path, held: Mapping[str, Any], of: str, cause: str,
                 why: str, fixed_in: str | None = None) -> dict[str, Any]:
    """Write the cause of one disagreement of the validation ``held`` into the causes file at
    ``path``, as the causes page's Save does: ``of`` names it, a mutant by its version
    name, or a flag labelled no flag by ``<conversation id>/<rule>``, or
    ``<run id>/<conversation id>/<rule>`` where that conversation is in several runs. A cause
    already recorded for it is replaced, and every other kept. The file is then read as
    :func:`read_causes` reads it, and left as it was where that refuses; the cause written."""
    found = {key_of(one): one for entry in held["disagreements"]
             for one in (*entry["flags"], *entry["mutants"]) if _names(one, of)}
    if not found:
        raise RefusedValue(f"no disagreement of this version is {of!r}: name a mutant by its "
                           "version, or a flag labelled no flag as <conversation id>/<rule>, as "
                           "the validation report lists them under Disagreements and their causes")
    if len(found) > 1:
        raise RefusedValue(f"{of!r} names a disagreement in each of the runs "
                           + listed(sorted({str(one['run_id']) for one in found.values()}))
                           + ": give it as <run id>/<conversation id>/<rule>")
    [(key, one)] = found.items()
    entry = ({MUTANT: one[MUTANT]} if MUTANT in one
             else {field: str(one["digests"][field]) for field in PAIR})
    entry.update({"cause": cause, "why": why.strip()})
    if fixed_in is not None:
        entry["fixed_in"] = fixed_in
    before = path.read_bytes() if path.is_file() else None
    kept = [dict(other) for other in kept_entries(path, CAUSES_SCHEMA, "causes")
            if key_of(other) != key]
    write_json(path, {"schema": CAUSES_SCHEMA, "causes": [*kept, entry]})
    try:
        read_causes(path)
    except RefusedValue:
        if before is None:
            path.unlink()
        else:
            path.write_bytes(before)
        raise
    return entry


def _names(one: Mapping[str, Any], of: str) -> bool:
    """Whether ``of`` names the disagreement ``one``: a mutant by its version name, or a flag by
    ``<conversation id>/<rule>`` or ``<run id>/<conversation id>/<rule>``."""
    if MUTANT in one:
        return of == str(one[MUTANT])
    parts = of.split("/")
    named = (str(one["conversation_id"]), str(one["requirement"]))
    return (tuple(parts) == named
            or tuple(parts) == (str(one["run_id"]), *named))
