"""A loaded package: :class:`Package`, plain data and a handle on the host its Python runs in
(`package/host.py`); how a run reaches the account and the records its episodes are played against
through a registration (:class:`RegisteredEnvironment`); and the errors a load and those steps
raise (:class:`Refused`, :class:`StepFailed`). The load itself is `package/loader.py`."""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from evenwhen.authoring.reading import Where
from evenwhen.authoring.values import typed
from evenwhen.authoring.voice import VoiceEndpoint
from evenwhen.authoring.words import Adoption, Reference
from evenwhen.core.json_contracts import (
    canonical_json,
    sha256_text,
    strict_json_dumps,
)
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.schema_validation import validate_json_schema_value
from evenwhen.core.typed_json import as_plain, from_plain
from evenwhen.package import registration as registered
from evenwhen.package.connections import ConnectionPolicy
from evenwhen.package.dry_run import Unreached
from evenwhen.package.host import (
    PackageHost,
    Reads,
    reference_as_json,
    reference_from_json,
    value_as_json,
    value_from_json,
)
from evenwhen.package.library import TakenRule
from evenwhen.package.recorded import Recorded, as_recorded

#: The package as a run records it beside its episodes.
PACKAGE_SNAPSHOT_SCHEMA = "evenwhen.package_snapshot.v50"


class Refused(RefusedValue):
    """A package the load refuses, and every reason, each naming what it
    refuses; and what the load warns of that stands without a dry run."""

    def __init__(self, reasons: Sequence[str], warnings: Sequence[str] = ()) -> None:
        self.reasons = tuple(reasons)
        self.warnings = tuple(warnings)
        super().__init__("the package can't be loaded:\n" + "\n".join(
            f"- {one}" for one in self.reasons) + "".join(
            f"\nwarning: {one}" for one in self.warnings))


class StepFailed(RuntimeError):
    """``create_account`` or ``snapshot`` that did not give what the package
    says it gives: it raised, returned what JSON cannot carry, or returned
    records at the start ``RECORDS`` does not allow; a test hook that did not
    answer as it should; or an account a scenario's body left holding what
    JSON cannot carry. The message says what went wrong, in the error's own
    words. ``made`` is the account the step made before it failed, which is
    torn down all the same; None where it made none."""

    def __init__(self, message: str, *, made: Any = None) -> None:
        super().__init__(message)
        self.made = made


def carried(account: Any, whose: str) -> Any:
    """``account`` as JSON carries it, as an episode's row keeps it. Where
    JSON cannot carry it, as where it holds a number that is not finite,
    text holding a lone surrogate or an object of the package's own, raises
    :class:`StepFailed` naming the key that holds it, ``whose`` saying what
    gave the account."""
    try:
        strict_json_dumps(account)
    except ValueError as error:
        uncarried = error
    else:
        return json.loads(json.dumps(account, allow_nan=False))
    if isinstance(account, Mapping):
        for key, value in account.items():
            try:
                strict_json_dumps({key: value})
            except ValueError as error:
                raise StepFailed(f"{whose} an account where {key!r} has values JSON can't "
                                 f"represent: {error}") from error
    raise StepFailed(f"{whose} an account JSON can't represent: {uncarried}") from uncarried


@dataclass(frozen=True)
class RegisteredEnvironment:
    """The account and its records reached through the test hooks of
    ``registration``, as ``environment.py``'s functions reach them in a package
    with no registration (`package/in_process.py`). A hook that does not answer as it should raises
    :class:`StepFailed`, the operator's systems' failure, with what
    :class:`~evenwhen.package.registration.EndpointFailed` says."""

    registration: registered.Registration
    records: Mapping[str, Any]

    def account(self, session_id: str, seed: int, scenario: ScenarioData) -> Any:
        """A fresh account, which the set-up hook makes from ``scenario``'s
        parameters, with the episode's seed where they hold none. One the
        registration refuses fails with the account it made, to be torn
        down."""
        try:
            return self._reached(self.registration.set_up, session_id, scenario.name,
                                 {"seed": seed, **scenario.parameters})
        except StepFailed as failed:
            refused = failed.__cause__
            if isinstance(refused, registered.AccountRefused):
                raise StepFailed(str(failed), made=refused.account) from refused
            raise

    def snapshot(self, account: Any, session_id: str) -> dict[str, Any]:
        """The records at the start, checked against ``RECORDS``."""
        return allowed_at_the_start(self.read(account, session_id), self.records,
                                    "the read_records hook answered with")

    def read(self, account: Any, session_id: str) -> dict[str, Any]:
        """The records as the read-records hook answers with them, whatever
        ``RECORDS`` allows."""
        return self._reached(self.registration.read_records, session_id, account)

    @property
    def removed_by(self) -> str | None:
        """What removes an account, as a message names it; None where nothing does."""
        return "the tear_down hook" if self.registration.tears_down else None

    def tear_down(self, account: Any, session_id: str) -> None:
        """Remove the account through the tear-down hook, where there is one."""
        if self.registration.tears_down:
            self._reached(self.registration.tear_down, session_id, account)

    @staticmethod
    def _reached(hook: Callable[..., Any], *given: Any) -> Any:
        try:
            return hook(*given)
        except registered.EndpointFailed as failed:
            raise StepFailed(str(failed)) from failed


def allowed_at_the_start(state: dict[str, Any], records: Mapping[str, Any],
                         whose: str) -> dict[str, Any]:
    """``state``, the records at the start, where ``RECORDS`` allows them;
    otherwise :class:`StepFailed`, ``whose`` saying what gave them."""
    try:
        validate_json_schema_value(state, records, "the records")
        typed(state, records)
    except ValueError as error:
        raise StepFailed(f"{whose} records that `RECORDS` doesn't allow: {error}") from error
    return state


@dataclass(frozen=True)
class RequirementData:
    """One of the package's rules as data: its ``name``, ``statement`` and ``section``, the
    ``references`` it is given, whether it is given the agent's ``instructions`` and a spoken
    conversation's ``recording`` (:class:`~evenwhen.authoring.words.Requirement`);
    ``reaches_judge``, whether its code can reach ``judge()`` on some conversation
    (:func:`~evenwhen.package.running.can_reach_the_judge`); ``where`` its function is
    defined, its file and its first line; and, for a rule the package takes from a standard by
    name, ``taken``, which names it and the values it is set, None for a rule of its own. A
    rule taken by name has no code on the developer's side: it runs on Evenwhen's side."""

    name: str
    statement: str
    section: str
    references: tuple[Reference, ...]
    instructions: bool
    recording: bool
    reaches_judge: bool
    where: Where
    taken: TakenRule | None = None


@dataclass(frozen=True)
class ScenarioData:
    """One of the package's scenarios as data: its ``name``, ``situation``, the rules it
    ``covers`` and the ``parameters`` the set-up hook is sent
    (:class:`~evenwhen.authoring.scenario.Scenario`); the ``source`` its episodes are played from
    in its file (:func:`~evenwhen.package.scenario_source.played_from`), None where no file holds
    it; and ``defined_at``, its file's name and its function's first line."""

    name: str
    situation: str
    covers: tuple[str, ...]
    parameters: Mapping[str, Any]
    source: str | None
    defined_at: str


@dataclass(frozen=True)
class MetricData:
    """One of the package's quality metrics as data: its ``name`` and the ``unit`` a report
    gives it in."""

    name: str
    unit: str


@dataclass(frozen=True)
class Package:
    """One package of four files, loaded and checked, as plain data, and ``host``, where its
    Python runs (`package/host.py`).

    ``tools`` is ``TOOLS`` and ``records`` is ``RECORDS``, as the package
    declares them, each tool without its ``succeeded_when``, a function;
    ``succeeded_when_names`` names each tool that declares one, with the strings and numbers that
    function's code names, which synthetic results take (`package/synthetic.py`).
    ``file_shas`` are the fingerprints of the package's own modules the import read, each by its
    path in the package. ``warnings`` are what the load warns of, and ``notes`` what
    it says beside them, flagging nothing. ``coverage`` holds the warnings about a rule a run may
    not test, each ``(the rule's name, the warning)``: a rule no scenario covers, and one of its
    own that reaches neither a check nor ``judge()``. ``agent_opens`` is
    ``AGENT_OPENS``: whether the agent speaks first, on chat and, unless its voice endpoint says
    otherwise, on a call (:attr:`opens_a_call`). ``manners`` is ``MANNERS``: the manners the
    counterpart writes in, one drawn for each episode; none where the
    package declares none. ``references`` are the documents its
    requirements' statements name, each declared with ``reference``.
    ``speaks`` is its voice endpoint, as ``agent.py`` or the registration
    declares it, None where neither declares one, and ``agent_url_variable`` the environment
    variable holding the address of ``agent.py``'s ``reply``, where that is a ``chat_endpoint``.
    ``standards`` are the standards it adopts, each by its name, its
    version and the fingerprints of its text and its code, in the order
    adopted, and ``declarations`` its ``standard(...)`` declarations, as
    declared. ``registration`` is its ``registration.json``, None where it has
    none, which no fingerprint covers: where the agent is reached is not what
    the package tests. ``citations`` are where its rules are cited from, each
    ``{document, passage}`` by the rule's name, the document a reference's name or
    :data:`~evenwhen.package.citations.AGENTS_INSTRUCTIONS`; none where it cites none.
    ``unconditional`` names the rules whose code has no condition beyond the
    agent having said something or called a tool (`package/dry_run.py`), ``unreached`` the
    lines of its requirements files no synthetic conversation ran that no mark acknowledges, and
    ``untested`` its own rules that reach neither a check nor ``judge()`` on any, both of which
    ``warnings`` names. ``metrics`` are its quality metrics, as ``metrics.py`` holds them, and
    ``metrics_sha256`` that file's fingerprint, which the package's doesn't cover; empty where
    it has no such file."""

    name: str
    path: Path
    tools: Mapping[str, Mapping[str, Any]]
    agent_name: str
    simulated_user_name: str
    records: Mapping[str, Any]
    requirements: tuple[RequirementData, ...]
    scenarios: tuple[ScenarioData, ...]
    warnings: tuple[str, ...]
    notes: tuple[str, ...]
    coverage: tuple[tuple[str, str], ...] = ()
    file_shas: Mapping[str, str] = field(default_factory=dict)
    agent_opens: bool = False
    manners: tuple[str, ...] = ()
    references: tuple[Reference, ...] = ()
    speaks: VoiceEndpoint | None = None
    standards: tuple[Mapping[str, Any], ...] = ()
    declarations: tuple[Adoption, ...] = ()
    registration: registered.Registration | None = None
    citations: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    unconditional: frozenset[str] = frozenset()
    unreached: tuple[Unreached, ...] = ()
    untested: tuple[str, ...] = ()
    metrics: tuple[MetricData, ...] = ()
    metrics_sha256: str = ""
    succeeded_when_names: Mapping[str, tuple[Any, ...]] = field(default_factory=dict)
    agent_url_variable: str | None = None
    host: PackageHost | None = field(default=None, compare=False, repr=False)

    @property
    def opens_a_call(self) -> bool:
        """Whether the agent speaks first on a call: as its voice endpoint says, else as
        ``AGENT_OPENS`` says for every channel."""
        said = self.speaks.agent_opens if self.speaks is not None else None
        return self.agent_opens if said is None else said

    @property
    def names(self) -> tuple[str, str]:
        """``AGENT_NAME`` and ``SIMULATED_USER_NAME``."""
        return self.agent_name, self.simulated_user_name

    @property
    def turn_silence(self) -> float | None:
        """The silence, in seconds, that ends an utterance of a spoken
        episode: its voice endpoint's; None where it declares none."""
        return None if self.speaks is None else self.speaks.turn_silence

    @property
    def reply(self) -> Callable[..., Any] | None:
        """How the agent is reached in writing: the registration's chat agent, or
        ``agent.py``'s ``reply``, through the host; None where it is reached by voice alone."""
        if self.registration is not None:
            return self.registration.reply if self.registration.voice is None else None
        return None if self.host is None else self.host.reply

    @property
    def connections(self) -> ConnectionPolicy | None:
        """How a connection to what the registration names is opened; None where the package
        has no registration, and its own code and variables say where the agent is."""
        return None if self.registration is None else self.registration.connections

    @property
    def environment(self) -> Any:
        """How a run reaches the account and the records its episodes are played against: the
        registration's test hooks (:class:`RegisteredEnvironment`), or ``environment.py``'s
        functions, through the host."""
        if self.registration is not None:
            return RegisteredEnvironment(registration=self.registration, records=self.records)
        return None if self.host is None else self.host.environment

    def recorded(self, row: Mapping[str, Any], snapshots: Sequence[Any],
                 run: Path | None = None) -> Recorded:
        """One episode a run played, ``row`` its row and ``snapshots`` its snapshots, read by the
        package's declarations (:func:`~evenwhen.package.recorded.as_recorded`), its recording's
        tracks found under ``run``, the run's directory; what the package's code reads of it is
        asked of the host when first needed."""
        recorded = as_recorded(row, snapshots, self.tools, self.records, run=run,
                               turn_silence=self.turn_silence)
        recorded.reads = Reads(self._host(), {"row": dict(row), "snapshots": list(snapshots),
                                              "run": None if run is None else str(run)})
        return recorded

    def synthetic(self, turns: Sequence[Mapping[str, Any]], snapshots: Sequence[Any],
                  ended: float | None = None) -> Recorded:
        """A synthetic episode, its ``turns``, ``snapshots`` and when it ``ended``
        (`package/synthetic.py`), read by the package's declarations; what the package's code
        reads of it is asked of the host when first needed."""
        recorded = Recorded(turns, snapshots, self.tools, self.records, ended=ended)
        recorded.reads = Reads(self._host(), {"turns": [dict(one) for one in turns],
                                              "snapshots": list(snapshots), "ended": ended})
        return recorded

    def _host(self) -> PackageHost:
        if self.host is None:
            raise RuntimeError(f"the package {self.name} has no host to run its code in")
        return self.host

    def tool_shas(self) -> dict[str, str]:
        """Each tool's fingerprint, by its name: of what ``TOOLS`` declares of
        it, ``succeeded_when`` aside. The prompts show
        these declarations, and ``agent.py`` may read them from a file outside
        the package, which no file's fingerprint covers."""
        return {name: sha256_text(canonical_json(dict(tool))) for name, tool in self.tools.items()}

    def sha256(self) -> str:
        """The package's fingerprint: its name, every file's, each tool's
        where it declares any, and each standard's where it adopts any."""
        return sha256_text(canonical_json({
            "name": self.name, "files": dict(self.file_shas),
            **({"tools": self.tool_shas()} if self.tools else {}),
            **({"standards": [dict(one) for one in self.standards]} if self.standards
               else {})}))

    def identity(self) -> dict[str, Any]:
        """What a run's lineage and report record of the package: where it
        was, its fingerprint, each file's, each tool's and each standard it
        adopts; and, where it has ``metrics.py``, that file's."""
        return {"path": str(self.path), "sha256": self.sha256(), "files": dict(self.file_shas),
                "tools": self.tool_shas(), "standards": [dict(one) for one in self.standards],
                **({"metrics_sha256": self.metrics_sha256} if self.metrics_sha256 else {})}

    def snapshot(self) -> dict[str, Any]:
        """What a run records of the package it played, beside its episodes:
        its fingerprint, each file's, each tool's and each standard it adopts,
        the words its texts use for the agent and the counterpart, each requirement by
        its name, its
        statement and its section, each scenario by its name,
        its situation and the source it is played from in its file
        (`package/scenario_source.py`), the manners, and each
        reference by its name, its file and its text, as the package was
        loaded."""
        return {"schema": PACKAGE_SNAPSHOT_SCHEMA, "sha256": self.sha256(),
                "files": dict(self.file_shas), "tools": self.tool_shas(),
                "standards": [dict(one) for one in self.standards],
                "names": {"agent": self.agent_name, "counterpart": self.simulated_user_name},
                "manners": list(self.manners),
                "references": [{"name": one.name, "path": one.path, "text": str(one)}
                               for one in self.references],
                "requirements": [{"name": one.name, "statement": one.statement,
                                  "section": one.section}
                                 for one in self.requirements],
                "scenarios": [{"name": one.name, "situation": one.situation,
                               "source": one.source}
                              for one in self.scenarios]}

    def select_requirements(self, names: Sequence[str] | None) -> tuple[RequirementData, ...]:
        """The requirements named, in the order the package holds them; every
        one where ``names`` is None. A name the package does not hold is
        refused."""
        return _selected(self.requirements, names, "requirement")

    def select_scenarios(self, names: Sequence[str] | None) -> tuple[ScenarioData, ...]:
        """The scenarios named, in the order the package holds them; every one
        where ``names`` is None. A name the package does not hold is
        refused."""
        return _selected(self.scenarios, names, "scenario")

    def as_json(self) -> dict[str, Any]:
        """The package as JSON holds it, its host aside (:func:`package_from_json`)."""
        return {
            "name": self.name, "path": str(self.path), "tools": value_as_json(self.tools),
            "agent_name": self.agent_name, "simulated_user_name": self.simulated_user_name,
            "records": value_as_json(self.records),
            "requirements": [{"name": one.name, "statement": one.statement,
                              "section": one.section,
                              "references": [reference_as_json(held) for held in one.references],
                              "instructions": one.instructions, "recording": one.recording,
                              "reaches_judge": one.reaches_judge, "where": list(one.where),
                              "taken": None if one.taken is None else as_plain(one.taken)}
                             for one in self.requirements],
            "scenarios": [{**asdict(one), "parameters": value_as_json(one.parameters)}
                          for one in self.scenarios],
            "warnings": list(self.warnings), "notes": list(self.notes),
            "coverage": [list(one) for one in self.coverage], "file_shas": dict(self.file_shas),
            "agent_opens": self.agent_opens, "manners": list(self.manners),
            "references": [reference_as_json(one) for one in self.references],
            "speaks": None if self.speaks is None else value_as_json(asdict(self.speaks)),
            "standards": [value_as_json(one) for one in self.standards],
            "declarations": [{**value_as_json({"name": one.name, "version": one.version,
                                               "rules": one.rules, "removed": one.removed,
                                               "parameters": one.parameters}),
                              "where": list(one.where)} for one in self.declarations],
            "registration": None if self.registration is None else {
                "document": value_as_json(self.registration.document),
                "origin": self.registration.origin},
            "citations": value_as_json(self.citations),
            "unconditional": sorted(self.unconditional),
            "unreached": [asdict(one) for one in self.unreached],
            "untested": list(self.untested), "metrics": [asdict(one) for one in self.metrics],
            "metrics_sha256": self.metrics_sha256,
            "succeeded_when_names": value_as_json(self.succeeded_when_names),
            "agent_url_variable": self.agent_url_variable}


def package_from_json(held: Mapping[str, Any]) -> Package:
    """The package :meth:`Package.as_json` wrote, with no host."""
    registration = held["registration"]
    return Package(
        name=held["name"], path=Path(held["path"]), tools=value_from_json(held["tools"]),
        agent_name=held["agent_name"], simulated_user_name=held["simulated_user_name"],
        records=value_from_json(held["records"]),
        requirements=tuple(RequirementData(**{
            **one, "references": tuple(reference_from_json(held) for held in one["references"]),
            "where": Where(*one["where"]),
            "taken": None if one["taken"] is None
            else from_plain(TakenRule, one["taken"], "a rule taken by name")})
            for one in held["requirements"]),
        scenarios=tuple(ScenarioData(**{**one, "covers": tuple(one["covers"]),
                                        "parameters": value_from_json(one["parameters"])})
                        for one in held["scenarios"]),
        warnings=tuple(held["warnings"]), notes=tuple(held["notes"]),
        coverage=tuple((rule, said) for rule, said in held["coverage"]),
        file_shas=dict(held["file_shas"]), agent_opens=held["agent_opens"],
        manners=tuple(held["manners"]),
        references=tuple(reference_from_json(one) for one in held["references"]),
        speaks=None if held["speaks"] is None else VoiceEndpoint(
            **value_from_json(held["speaks"])),
        standards=tuple(value_from_json(one) for one in held["standards"]),
        declarations=tuple(Adoption(**value_from_json({key: value for key, value in one.items()
                                                       if key != "where"}),
                                    where=Where(*one["where"]))
                           for one in held["declarations"]),
        registration=None if registration is None else registered.Registration(
            value_from_json(registration["document"]), registration["origin"]),
        citations=value_from_json(held["citations"]),
        unconditional=frozenset(held["unconditional"]),
        unreached=tuple(Unreached(**one) for one in held["unreached"]),
        untested=tuple(held["untested"]),
        metrics=tuple(MetricData(**one) for one in held["metrics"]),
        metrics_sha256=held["metrics_sha256"],
        succeeded_when_names=value_from_json(held["succeeded_when_names"]),
        agent_url_variable=held["agent_url_variable"])


def refuse_stale_snapshot(snapshot: Mapping[str, Any], where: str | Path) -> None:
    """Refuse a run's package snapshot, ``snapshot``, read from ``where``,
    where it was recorded under another schema than
    :data:`PACKAGE_SNAPSHOT_SCHEMA`: it is not the record of the package a
    reader reads, so the run is stale and is played again."""
    found = snapshot.get("schema")
    if found != PACKAGE_SNAPSHOT_SCHEMA:
        raise RefusedValue(f"{where} records the package as {found}, but this version of Evenwhen "
                           f"reads {PACKAGE_SNAPSHOT_SCHEMA}. The run is out of date, so play it "
                           "again")


def differences(mine: Mapping[str, Any], theirs: Mapping[str, Any]) -> list[str]:
    """What two records of a package, each its identity or its snapshot,
    differ in: each file, by its path in the package, each tool, by its name,
    and each standard adopted, by its name and version, saying whether its
    version, its text or its code differs, or that one of them alone adopts
    it."""
    files = (mine.get("files") or {}, theirs.get("files") or {})
    found = sorted(name for name in {*files[0], *files[1]}
                   if files[0].get(name) != files[1].get(name))
    tools = (mine.get("tools") or {}, theirs.get("tools") or {})
    found += [f"the tool {name}" for name in sorted({*tools[0], *tools[1]})
              if tools[0].get(name) != tools[1].get(name)]
    standards = [{one["name"]: one for one in side.get("standards") or ()}
                 for side in (mine, theirs)]
    for name in sorted({*standards[0], *standards[1]}):
        one, other = standards[0].get(name), standards[1].get(name)
        if one == other:
            continue
        if one is None or other is None:
            held = one or other
            found.append(f"the standard {name}, version {held['version']}, which only one of them "
                         "adopts")
            continue
        parts = [part for part, key in (("version", "version"), ("text", "text_sha256"),
                                        ("code", "code_sha256"))
                 if one.get(key) != other.get(key)]
        found.append(f"the standard {name}, version {one['version']}: its "
                     + " and its ".join(parts))
    return found


def _selected(held: Sequence[Any], names: Sequence[str] | None, kind: str) -> tuple[Any, ...]:
    """Of ``held``, the ones ``names`` names, each a ``kind``; refused where one names none, and,
    where it holds a space, as several names that reached the command as one argument."""
    if names is None:
        return tuple(held)
    known = {one.name for one in held}
    unknown = sorted(set(names) - known)
    joined = [name for name in unknown if len(name.split()) > 1]
    if joined:
        parts = joined[0].split()
        found = [part for part in parts if part in known]
        raise RefusedValue(
            f"no {kind} is named {joined[0]!r}: that is {len(parts)} names that reached the "
            f"command as one argument, of which {len(found)} "
            f"{'is a ' + kind + ' name' if len(found) == 1 else 'are ' + kind + ' names'}. "
            "Give each name as an "
            "argument of its own: zsh passes a variable that holds several names whole, and "
            "$=NAMES splits it into words")
    if unknown:
        raise RefusedValue(f"no {kind} is named {unknown}")
    return tuple(one for one in held if one.name in set(names))
