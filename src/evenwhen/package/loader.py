"""The loader of a package of four files: a directory in, its loaded
:class:`~evenwhen.package.loaded.Package` out, checked before any episode is
played. The checks of each part of a package are in the module named for it:
`package/registration_checks.py`, `package/agent_checks.py`,
`package/environment_checks.py`, `package/schema_checks.py`,
`package/requirements_checks.py`, `package/reference_checks.py`,
`package/standard_checks.py`, `package/scenario_checks.py` and
`package/metric_checks.py`; what the load warns of and notes is in
`package/misspelled.py` and `package/statement_notes.py`, and which files a
package has in `package/layout.py`.

``agent.py`` holds ``reply``, or ``speaks``, its voice endpoint, or both,
``TOOLS``, ``AGENT_NAME`` and ``SIMULATED_USER_NAME``, and ``AGENT_OPENS`` where
the agent speaks first;
``environment.py`` holds ``RECORDS``, ``create_account``, the setup
operations, ``snapshot`` and, where the package removes the accounts it makes,
``delete_account``;
``requirements.py`` holds the ``@requirement`` functions and their helpers;
and ``scenarios.py`` the ``@scenario`` functions and their shared
situations, and ``MANNERS`` where the manner the counterpart writes in is
drawn for each episode. They are imported from the package's directory in
one import (`package/modules.py`) — ``environment.py``, ``agent.py``,
``requirements.py``, then ``scenarios.py`` — so a later module imports an
earlier one as the package's own: ``requirements.py`` and ``scenarios.py``
may import from ``agent.py`` and ``environment.py``, and ``agent.py`` from
``environment.py``.

**A package with many requirements** keeps them in a ``requirements/``
directory in place of ``requirements.py``, never both: an ``__init__.py``,
which makes the directory a regular package, so a ``requirements`` module
installed elsewhere can never stand in for it, and one module for each
section of the requirements. The load imports ``requirements``, then each module
in it in the order of its file name, and collects each requirement in the
order its module declares it, its section that module's name. A module that
declares none, such as one of helpers several sections use, holds helpers.
A requirement's name is unique across the package. Every file under
``requirements/`` is a requirements file, which the dry run traces.

**A registration** is a ``registration.json`` beside the four files, which
declares the agent's chat endpoint or voice endpoint and the test hooks over
HTTP (`package/registration.py`). It stands in for ``reply`` or ``speaks``,
``create_account`` and ``snapshot``: ``agent.py`` then holds only its
declarations and ``environment.py`` only ``RECORDS``.

**A reference** is a document the requirements' statements name, declared at
module level in any of the package's files
with ``reference(name, path)``: read from its file, relative to the
package's directory, as the modules are imported (``authoring/words.py``).
The load collects every one, in the order of the modules and of their
declarations, counts each file among the package's files, so its
fingerprint covers it, and keeps each text in the package's snapshot.

**A standard** Evenwhen publishes (`evenwhen/standards/`) is a set of
ready-made rules, and nothing of one applies unless the package takes it, with
``standard(name, version, ...)``, declared at module level in any of the
package's files as its modules are imported (``authoring/words.py``): the rules
it names, or every rule but those it removes. Each rule taken is one of the
package's requirements, after its
own, in the order the standards are taken and then the standard's order:
its statement the rule's sentence, naming the agent and the counterpart by
``AGENT_NAME`` and ``SIMULATED_USER_NAME``, with the values the adoption sets,
and its section the standard by its name and version, so a report shows the
standards' rules apart from the package's own. The package records each
standard it adopts by its name, its version and the fingerprints of its text
and its code, and its fingerprint covers them: the rules' code is Evenwhen's,
not the package's, so a package adopting a standard whose code changed is
another version of it, its files the same. The load reads the standards from
the library's listing (`package/library.py`) and holds none of their code: a
rule taken by name is data, and its code runs on Evenwhen's side, in the dry
run as in judging.

**Quality metrics** are declared in ``metrics.py``, an optional file beside the four, with
``@metric`` (`authoring/words.py`). It's imported last, so it can import the package's own helpers,
and no other file may import it. It's a file of its own, outside the fingerprint, because a metric
is no part of what a rule is: it changes no outcome, and a version's answers, its approval and its
measured figures are all tied to the fingerprint. A report records its own sha256, so a recheck
knows which code gave the values it holds. The dry run runs and traces it like the requirements.

**A citation** says where a rule comes from: a document and a passage, by the rule's name, in
``citations.json`` beside the package's files, for its own rules and those of a standard it adopts
alike. The document is a reference the package declares, or the agent's instructions, and the
passage is the document's own words, whole units of it (`package/citations.py`). It's a file of its
own because a citation is no part of what a rule is: a line in ``requirements.py`` would change
that file's fingerprint and so the package's, and a version's answers, its approval and its
measured figures are all tied to that fingerprint. The load reads it after every module, so no
fingerprint covers it. A report copies each rule's citation (``evaluation/report.py``), and no
prompt holds it.

**What the load refuses**, each by name, in one
:class:`~evenwhen.package.loaded.Refused` that lists them all. The checks
that read the declarations, the titles, the scenarios'
source and the dry run, run once every declaration is in its form:

- an ``agent.py`` that defines neither ``reply`` nor ``speaks``, naming
  both, in a package with no registration;
- a ``registration.json`` that is not as `package/registration.py` says, each
  thing wrong with it by its field; beside it ``reply``, ``speaks``,
  ``create_account``, ``snapshot`` or ``delete_account``, since a package reaches its agent and
  its systems one way; a ``delete_account`` that is not a function of the account; and a
  scenario that gives ``parameters`` in a package with no registration, since nothing would be
  sent them;
- a file missing, ``requirements.py`` beside ``requirements/``, a
  ``requirements/`` without an ``__init__.py``, a requirement declared in
  ``requirements/__init__.py``, two requirements of one name, a module that
  cannot be imported, and a declaration not in
  the form the package's files are written in: ``MANNERS`` that is not a
  list of one or more texts among them, a requirement without its
  statement, which ``@requirement`` refuses as it is imported, and a
  scenario without a docstring, which ``@scenario`` refuses;
- a reference whose name is empty or whose file is not there, or holds no
  text, which ``reference`` refuses as it is imported; two references of one
  name, case and spacing aside; and a reference named as the agent or the
  counterpart, as a label the page gives the episode under, as the
  requirement, or as the document a citation names for the agent's instructions, each naming
  where it is declared; and a reference no
  requirement gives, since no page would show it;
- a requirement given ``RECORDING`` in a package with no voice endpoint,
  whose episodes have no recording;
- a scenario that names no requirement it covers, ``@scenario`` with no
  ``covers=`` among them, and a name a scenario covers that is none of
  the package's requirements, its own or a rule it keeps of a standard it
  adopts, each naming the scenario and where it is declared;
- a scenario ``scenarios.py`` imports from another file, since the source
  checks read ``scenarios.py`` alone, naming where it is declared;
- a standard Evenwhen does not publish at the version named, a standard
  declared twice, a declaration that gives both ``rules=`` and ``removed=``,
  which ``standard`` refuses as it is imported, a rule named that the standard
  does not hold or named twice, a parameter of a rule taken that is not set, a
  parameter set that no rule taken uses, a value that is not one its parameter
  takes, a rule taken that a model hearing the recording judges in a package
  with no voice endpoint, and a rule taken whose name is one of the package's
  own requirements, as a rule copied into the package and still taken is,
  each naming where the standard is declared;
- an import of the package's own module inside a function, which would run
  after the load, when the package's own modules are not importable
  (`package/modules.py`);
- a ``citations.json`` of another schema or shape, a citation with no document or no passage,
  a citation of a name that is none of the package's rules, a citation of a document that is
  neither a reference the package declares nor the agent's instructions, and a citation of a
  reference whose passage isn't whole units of the reference's text;
- a ``title`` in ``RECORDS``, or in a tool's ``result``, whose label, "the"
  and the title, is the agent's or the counterpart's name, case and spacing
  aside;
- a ``key`` in ``RECORDS`` that is not one field its items declare, which
  the schemas' own check refuses (`core/schema_validation.py`);
- a value or a key JSON can't carry in a tool or in ``RECORDS``, each naming where it is and
  its type (:func:`~evenwhen.package.schema_checks.unheld`);
- any fault in the dry run (`package/dry_run.py`);
- a scenario whose body may reach ``brief`` other than once on a path,
  labels a thing it gives with the agent's or the counterpart's name,
  names manners that are not one or more of ``MANNERS``, or any where the
  package declares none, or gives ``interrupts`` or ``pauses`` that is not
  a number above 0 and at most 1, or either where ``agent.py`` declares no
  ``speaks``, as its source shows (`package/scenario_source.py`).

**What the load warns of**, never refusing: each requirement no scenario
covers, its own or a rule it keeps of a standard it adopts, since a run
tests it only where a scenario written for another reaches it (refusing it
would make every rule a package adopts demand a scenario before the package
runs at all, and a rule its tailoring removes is no requirement of the
package); each requirement that reaches
neither a check nor ``judge()`` on any synthetic episode; each line of a
requirements file no synthetic episode ran (`package/dry_run.py`); and each
text the source uses as a field, an argument or a tool name that ``RECORDS``
and ``TOOLS`` do not declare (`package/undeclared.py`), among them each field
a scenario's body reads of what an operation returned
(`package/scenario_source.py`); and each upper-case name a package file binds
at module level that is no declaration of that file but is close to one, by
:func:`difflib.get_close_matches` at
:data:`~evenwhen.package.misspelled._CLOSE`, since a misspelled declaration is
otherwise never read; and each name a function of the requirements files
binds and never reads (:func:`~evenwhen.package.requirements_checks.unread`),
as a condition dropped from a check leaves what it read. A refused package is warned of
these too.

**What the load notes**, flagging nothing, since each can be right as it stands:
a word in a statement shaped like a tool's name that nothing the package declares
holds (:func:`~evenwhen.package.statement_notes.names_undeclared`); two rules
with one statement; and the rules whose code has no condition beyond the agent
having said something or called a
tool (`package/dry_run.py`), which a report marks where they also applied to
nearly every conversation (`evaluation/results_figures.py`).

The load checks no types; the types the schemas give are a stub for the
author's editor (`package/stub.py`).

Loading calls none of the package's functions but the requirements, on
synthetic episodes, and each tool's ``succeeded_when``, on synthetic results;
a scenario's body, which reaches the package's own systems, is only read.

**Where the package's code runs** is the host it is loaded into (`package/host.py`): this
process by default (`package/in_process.py`), or a child process (`package/child_process.py`),
which imports and checks the package as here and hands back the package as data.
"""
from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from evenwhen.authoring.reading import Where
from evenwhen.authoring.scenario import Scenario
from evenwhen.authoring.voice import VoiceEndpoint
from evenwhen.authoring.words import Metric, Reference, Requirement, loading
from evenwhen.core.data import sha256_file
from evenwhen.core.report_format import counted, listed
from evenwhen.package import (
    agent_checks,
    environment_checks,
    layout,
    metric_checks,
    misspelled,
    reference_checks,
    registration_checks,
    requirements_checks,
    scenario_checks,
    schema_checks,
    standard_checks,
    statement_notes,
)
from evenwhen.package import registration as registered
from evenwhen.package.child_process import ChildProcess, Launcher, start_child
from evenwhen.package.connections import DEFAULT_POLICY, ConnectionPolicy
from evenwhen.package.dry_run import UNREACHED, DryRun, dry_run
from evenwhen.package.in_process import DELETE_ACCOUNT, Code, hosted
from evenwhen.package.library import library
from evenwhen.package.loaded import (
    MetricData,
    Package,
    Refused,
    RequirementData,
    ScenarioData,
)
from evenwhen.package.modules import import_modules, imported_when_called
from evenwhen.package.running import can_reach_the_judge, fault_of
from evenwhen.package.scenario_source import checked, played_from
from evenwhen.package.synthetic import named_by
from evenwhen.package.undeclared import undeclared
from evenwhen.package.unmet import warning as unmet_warning
from evenwhen.standards.listed import Listing

#: Where a package's code runs: in this process, or in a child process.
IN_PROCESS, CHILD_PROCESS = "in_process", "child_process"


@dataclass(frozen=True)
class PackageLoading:
    """How a package is loaded: where its code runs, ``process``, :data:`IN_PROCESS`, in this
    process, or :data:`CHILD_PROCESS`, in a child process this one starts
    (:class:`~evenwhen.package.child_process.ChildProcess`); what starts that child,
    ``launcher``; and how the agent and the test hooks of ``registration.json`` are reached,
    and which addresses written in it the load of a package for a job that reaches them
    allows, ``connections`` (:class:`~evenwhen.package.connections.ConnectionPolicy`)."""

    process: str = IN_PROCESS
    launcher: Launcher = start_child
    connections: ConnectionPolicy = DEFAULT_POLICY

    def __post_init__(self) -> None:
        if self.process not in (IN_PROCESS, CHILD_PROCESS):
            raise ValueError(f"a package's code runs {IN_PROCESS} or {CHILD_PROCESS}, not "
                             f"{self.process!r}")


#: How a package is loaded where the caller says nothing: its code in this process.
DEFAULT_LOADING = PackageLoading()


def load(package_dir: str | Path, *, with_dry_run: bool = True,
         copied: Collection[str] = (), origin: str | None = None,
         loading: PackageLoading = DEFAULT_LOADING, plays: bool = True) -> Package:
    """A package directory in, its loaded package out; a package the load
    refuses raises :class:`~evenwhen.package.loaded.Refused`. Without ``with_dry_run``, the dry
    run is skipped, for a command that only reads results judged under the package and
    plays nothing: nothing the dry run finds is refused, warned of or noted, and
    ``unconditional`` is empty. ``copied`` names rules just copied into the
    package from a standard (`package/copy_rule.py`): a declaration that still
    takes one is read as no longer taking it, as the package will be once its
    author has changed the declaration. ``origin`` reaches the agent and the test hooks of
    ``registration.json`` at that origin instead of their own
    (:func:`~evenwhen.package.registration.at_origin`), which changes no fingerprint.
    ``loading`` says where the package's code runs and how its registration's agent and hooks
    are reached (:class:`PackageLoading`). ``plays`` says whether the job calls the package's
    agent, its account set-up or its records reader. Only for such a job does the load refuse
    an address written in ``registration.json`` that ``loading``'s policy doesn't allow, and
    only a package with a ``registration.json`` can be loaded into a child process for it,
    since without one they are functions of the package's that run in this process only. A job
    that calls none of them, such as judging a run or calibrating, loads any package into a
    child, which reads conversations and runs the rules' code there, whatever addresses its
    ``registration.json`` names; the package it hands back still connects only where that policy
    allows."""
    connections = loading.connections
    checked = connections if plays else replace(connections, allowed=_any_address)
    if loading.process == CHILD_PROCESS:
        package = ChildProcess.loaded(Path(package_dir).resolve(), with_dry_run=with_dry_run,
                                      copied=tuple(copied), origin=origin,
                                      launcher=loading.launcher, connections=checked,
                                      plays=plays)
    else:
        package = hosted(*authored(package_dir, with_dry_run=with_dry_run, copied=copied,
                                   origin=origin, connections=checked))
    if package.registration is None:
        return package
    return replace(package, registration=replace(package.registration, connections=connections))


def _any_address(_address: str) -> bool:
    """Every address, as the load of a package for a job that reaches neither its agent nor
    its systems allows those its ``registration.json`` names."""
    return True


def package_version_files(package_dir: str | Path,
                          loading: PackageLoading = DEFAULT_LOADING) -> dict[str, Path]:
    """The files of the package in ``package_dir`` that make its version, those its fingerprint
    covers, by their paths in the package (:func:`~evenwhen.package.layout.version_files`):
    found by loading it without its dry run, as ``loading`` says, since which of its modules
    it imports and which files its references name are known only once its code has run. A
    package the load refuses raises :class:`~evenwhen.package.loaded.Refused`."""
    package = load(package_dir, with_dry_run=False, loading=loading, plays=False)
    return {name: (package.path / name).resolve() for name in package.file_shas}


def authored(package_dir: str | Path, *, with_dry_run: bool = True,
             copied: Collection[str] = (), origin: str | None = None,
             connections: ConnectionPolicy = DEFAULT_POLICY) -> tuple[Package, Code]:
    """The package in ``package_dir`` imported and checked, as :func:`load` says: the package as
    data, with no host, and its code."""
    directory = Path(package_dir).resolve()
    sections, sources = _laid_out(directory)
    metrics_file = directory / layout.METRICS_FILE
    has_metrics = metrics_file.is_file()
    if has_metrics:
        sources[layout.METRICS_FILE] = metrics_file
    declared, modules, files = _imported(directory, sections, has_metrics)
    metrics_module = modules.pop() if has_metrics else None
    misspelled_names = misspelled.misspelled(directory, sources)
    reasons = list(imported_when_called(directory, files))
    metrics, misplaced = metric_checks.metrics(metrics_module, modules, files, directory)
    reasons += misplaced
    (registers, registration, tools, agent, references, records, manners, reaches, requirements,
     scenarios) = _declarations(directory, origin, connections, declared.references, modules,
                                sections, reasons, misspelled_names)
    reply, agent_name, simulated_user_name, agent_opens, speaks = agent
    functions = (None, None, None, None) if registers else (reply, *reaches)
    if registers:
        voice = registration.voice
        reply, speaks = (registration.reply, None) if voice is None else (None, voice)
    else:
        reasons += registration_checks.parameters_unsent(scenarios, directory)
    listing = library().listing() if declared.standards else Listing(())
    read = _Read(directory=directory, files=files, sources=sources,
                 misspelled_names=misspelled_names, adoptions=declared.standards,
                 listing=listing, tools=tools,
                 names=(agent_name, simulated_user_name), speaks=speaks, references=references,
                 records=records, manners=manners, requirements=requirements,
                 scenarios=scenarios, scenarios_module=modules[-1])
    adopted, named = _cross_checks(read, copied, reasons)
    reasons += schema_checks.unheld(tools, records)
    found = (dry_run(requirements, tools=tools, records=records, sources=sources,
                     written=reply is not None, speaks=speaks, metrics=metrics,
                     taken=[one.taken for one in adopted if one.taken is not None])
             if with_dry_run else DryRun((), (), (), 0, ()))
    reasons += found.faults
    every = (*requirements, *adopted)
    citations = _declaration_of(reasons, reference_checks.citations, directory,
                                [one.name for one in every], references)
    if reasons:
        raise Refused(reasons, named)
    coverage = _coverage(every, scenarios, found)
    warnings = [*(said for _, said in coverage),
                *(unmet_warning(condition, rules, UNREACHED) for condition, rules in found.unmet
                  if len(rules) != 1),
                *(str(one) for one in found.unexplained()[1]),
                *(f"{file}:{line}: marked {UNREACHED}, but every line it marks ran on a synthetic "
                  "conversation: remove the mark" for file, line in found.stale),
                *(f"{file}:{line}: {UNREACHED} here marks no line inside a function: put it at "
                  "the end of the line to mark, or on a line of its own just above it"
                  for file, line in found.empty), *named,
                *reference_checks.documents_said(every, references)]
    notes = _notes(found, sections, registration if registers else None, metrics, every,
                   tools, records, scenarios)
    package = Package(name=directory.name, path=directory, tools=tools_as_data(tools),
                   agent_name=agent_name, simulated_user_name=simulated_user_name, records=records,
                   requirements=(*(requirement_data(one) for one in requirements), *adopted),
                   scenarios=tuple(scenario_data(one) for one in scenarios),
                   warnings=tuple(warnings), notes=tuple(notes), coverage=tuple(coverage),
                   file_shas={name: sha256_file(path) for name, path
                              in layout.version_files(directory, files, references).items()},
                   agent_opens=agent_opens,
                   manners=manners, references=references, speaks=speaks,
                   standards=tuple(listing.find(one.name, one.version).fingerprint
                                   for one in declared.standards),
                   declarations=tuple(declared.standards),
                   registration=registration,
                   citations=citations, unconditional=frozenset(found.unconditional),
                   unreached=found.unreached,
                   untested=found.untested,
                   metrics=tuple(MetricData(one.name, one.unit) for one in metrics),
                   metrics_sha256=sha256_file(metrics_file) if has_metrics else "",
                   succeeded_when_names=named_by(tools),
                   agent_url_variable=getattr(functions[0], "url_env_var", None))
    return package, Code(tuple(requirements), tuple(scenarios), tuple(metrics), tools, *functions)


def tools_as_data(tools: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """``TOOLS`` as data: each tool without its ``succeeded_when``, a function."""
    return {name: {part: value for part, value in tool.items() if part != "succeeded_when"}
            for name, tool in tools.items()}


def requirement_data(requirement: Requirement) -> RequirementData:
    """``requirement`` as data, read from its code without running it."""
    code = requirement.function.__code__
    return RequirementData(requirement.name, requirement.statement, requirement.section,
                           requirement.references, requirement.instructions,
                           requirement.recording, can_reach_the_judge(requirement),
                           Where(code.co_filename, code.co_firstlineno, code.co_firstlineno))


def scenario_data(scenario: Scenario) -> ScenarioData:
    """``scenario`` as data, read from its code without running it."""
    code = scenario.function.__code__
    return ScenarioData(scenario.name, scenario.situation, scenario.covers,
                        dict(scenario.parameters), played_from(scenario.function),
                        f"{Path(code.co_filename).name}:{code.co_firstlineno}")


def _laid_out(directory: Path) -> tuple[tuple[str, ...] | None, dict[str, Path]]:
    """The modules of ``requirements/``, None where the package holds ``requirements.py``, and
    the requirements files, by their paths in the package; refused where ``directory`` is no
    directory, a file is missing, or the requirements are held neither or both ways."""
    if not directory.is_dir():
        raise Refused([f"{directory} isn't a directory. A package is a directory with four files: "
                       "agent.py, environment.py, requirements.py and scenarios.py"])
    missing = [f"{directory.name} has no {name}.py" for name in layout.MODULES
               if name != layout.REQUIREMENTS and not (directory / f"{name}.py").is_file()]
    sections = layout.sections(directory)
    if missing or isinstance(sections, Refused):
        raise Refused([*missing, *(sections.reasons if isinstance(sections, Refused) else ())])
    return sections, layout.requirements_files(directory, sections)


def _imported(directory: Path, sections: tuple[str, ...] | None,
              has_metrics: bool) -> tuple[Any, list[Any], list[Path]]:
    """What the package's files declare as they are imported
    (:func:`~evenwhen.authoring.words.loading`), its modules in the order imported, and the files
    the import read; refused where a module can't be imported."""
    try:
        with loading(directory) as declared:
            modules, files = import_modules(directory, [
                "environment", "agent", layout.REQUIREMENTS,
                *(f"{layout.REQUIREMENTS}.{one}" for one in sections or ()), "scenarios",
                *((Path(layout.METRICS_FILE).stem,) if has_metrics else ())])
    except Exception as error:
        fault = fault_of("", error)
        raise Refused([f"{fault.where or directory.name}: {fault.error}"]) from error
    return declared, modules, files


def _declaration_of(reasons: list[str], read: Callable[..., Any], *arguments: Any) -> Any:
    """What ``read`` reads of a declaration; None where it refuses it, its reasons added to
    ``reasons``."""
    try:
        return read(*arguments)
    except Refused as refused:
        reasons.extend(refused.reasons)
        return None


def _declarations(directory: Path, origin: str | None, connections: ConnectionPolicy,
                  declared: Sequence[Reference], modules: Sequence[Any],
                  sections: tuple[str, ...] | None, reasons: list[str],
                  misspelled_names: Sequence[str]) -> tuple[Any, ...]:
    """Each declaration of the package's modules, in their form: whether it ``registers``, its
    registration, read at ``origin`` and under ``connections``, ``TOOLS``, what ``agent.py``
    declares, its references, ``RECORDS``, ``MANNERS``, how it reaches its systems, its
    requirements and its scenarios. Where any is refused, the package is, with every reason in
    ``reasons``."""
    environment_module, agent_module, *requirements_modules, scenarios_module = modules
    registers = (directory / registered.FILE).is_file()
    registration = _declaration_of(reasons, registration_checks.registration, directory, origin,
                                   connections)
    tools = _declaration_of(reasons, agent_checks.tools, agent_module)
    agent = _declaration_of(reasons, agent_checks.agent, agent_module, registers)
    voice = (registration.voice if registration is not None
             else agent[4] if agent is not None else None)
    references = _declaration_of(reasons, reference_checks.references, declared, directory,
                                 agent[1:3] if agent is not None else (), voice is not None)
    records = _declaration_of(reasons, environment_checks.records, environment_module)
    manners = _declaration_of(reasons, scenario_checks.manners, scenarios_module)
    removes = None
    if registers:
        reaches = (registration,)
        reasons += registration_checks.beside_the_registration(environment_module)
    else:
        reaches = (_declaration_of(reasons, environment_checks.function, environment_module,
                                   "create_account", 2, "create_account(session_id, seed)"),
                   _declaration_of(reasons, environment_checks.function, environment_module,
                                   "snapshot", 1, "snapshot(account)"))
        removes = _declaration_of(reasons, environment_checks.optional, environment_module,
                                  DELETE_ACCOUNT, 1, f"{DELETE_ACCOUNT}(account)")
    requirements = _declaration_of(reasons, requirements_checks.requirements, requirements_modules,
                                   sections is not None, directory)
    scenarios = _declaration_of(reasons, layout.declared, scenarios_module, Scenario, "scenario")
    if any(one is None for one in (tools, agent, references, records, manners, *reaches,
                                   requirements, scenarios)):
        raise Refused(reasons, misspelled_names)
    return (registers, registration, tools, agent, references, records, manners,
            (*reaches, removes), requirements, scenarios)


@dataclass(frozen=True)
class _Read:
    """What the load has read of a package once each declaration is in its form: its directory,
    the files the import read, the requirements files by their paths in the package, the names
    close to a declaration, the standards it adopts, the library's listing they are checked
    against, ``TOOLS``, the agent's and the counterpart's
    names, the voice endpoint, the references, ``RECORDS``, ``MANNERS``, its own requirements,
    its scenarios and the module that declares them."""

    directory: Path
    files: Sequence[Path]
    sources: Mapping[str, Path]
    misspelled_names: Sequence[str]
    adoptions: Sequence[Any]
    listing: Listing
    tools: Mapping[str, Any]
    names: tuple[str, str]
    speaks: VoiceEndpoint | None
    references: Sequence[Reference]
    records: Mapping[str, Any]
    manners: Sequence[str]
    requirements: Sequence[Requirement]
    scenarios: Sequence[Scenario]
    scenarios_module: Any


def _cross_checks(read: _Read, copied: Collection[str],
                  reasons: list[str]) -> tuple[tuple[RequirementData, ...], list[str]]:
    """The checks that read declarations of more than one part of the package, ``read``, each
    reason added to ``reasons``: the rules it takes from the standards it adopts, but those just
    ``copied`` into it, which it returns, the rules the scenarios cover, the references no rule
    is given, the scenarios' source, the titles in the schemas and the rules given
    ``RECORDING``. It returns too what the load warns of by name: what the source uses that
    nothing declares, the names close to a declaration, and the names the requirements'
    functions never read."""
    directory, requirements, scenarios = read.directory, read.requirements, read.scenarios
    adopted = _declaration_of(reasons, standard_checks.adopted, read.adoptions, requirements,
                              read.tools, read.names, read.speaks, directory, read.listing,
                              copied)
    reasons += scenario_checks.unpressing(scenarios, None if adopted is None
                                          else [one.name for one in (*requirements, *adopted)],
                                          directory)
    reasons += scenario_checks.imported_scenarios(scenarios, read.scenarios_module, directory)
    if adopted is not None:
        reasons += reference_checks.ungiven(read.references, (*requirements, *adopted), directory)
    adopted = adopted or ()
    briefing, said = checked(directory / "scenarios.py", [one.name for one in scenarios],
                             read.names, read.records, read.manners, read.speaks is not None,
                             vars(read.scenarios_module))
    named = [*undeclared(directory, read.files, read.tools, read.records), *said,
             *read.misspelled_names, *requirements_checks.unread(read.sources)]
    reasons += [*schema_checks.titles(read.records, read.tools, read.names), *briefing,
                *requirements_checks.unheard(requirements, read.speaks, directory)]
    return adopted, named


def _coverage(requirements: Sequence[Requirement | RequirementData],
              scenarios: Sequence[Scenario], found: DryRun) -> list[tuple[str, str]]:
    """The warnings about a rule a run may not test, each ``(the rule's name, the warning)``: a
    rule no scenario covers, and one of the package's own that reaches neither a check nor
    ``judge()`` on any synthetic conversation. A rule taken by name is vouched for by Evenwhen's
    own tests, not the dry run."""
    covered = {name for one in scenarios for name in one.covers}
    untested, _ = found.unexplained()
    return [*((one.name, f"no scenario covers the rule {one.name}, so a run only tests it if "
                         "a scenario written for another rule happens to reach it")
              for one in requirements if one.name not in covered),
            *((name, f"the rule {name} reaches neither a check nor judge() on any synthetic "
                     "conversation, so it doesn't apply on any of them")
              for name in untested),
            *((rules[0], unmet_warning(condition, rules, UNREACHED))
              for condition, rules in found.unmet if len(rules) == 1)]


def _notes(found: DryRun, sections: tuple[str, ...] | None,
           registration: registered.Registration | None, metrics: Sequence[Metric],
           requirements: Sequence[Requirement], tools: Mapping[str, Any],
           records: Mapping[str, Any], scenarios: Sequence[Scenario]) -> list[str]:
    """What the load notes, flagging nothing: the lines marked as not run, the registration, the
    metrics, and what it notes of the rules' statements and code."""
    held_in = "requirements/" if sections is not None else "requirements.py"
    rules = found.acknowledged_rules
    notes = ([f"{held_in}: {counted(found.acknowledged, 'line')} marked {UNREACHED} didn't run on "
              "any synthetic conversation, so the dry run doesn't cover "
              + ("it" if found.acknowledged == 1 else "them")
              + (f", and the rule{'s' if len(rules) > 1 else ''} {listed(list(rules))}, whose "
                 "unrun lines are all marked, reach" + ("" if len(rules) > 1 else "es")
                 + " neither a check nor judge() on any: a run's conversations test "
                 + ("them" if len(rules) > 1 else "it") if rules else "")]
             if found.acknowledged else [])
    notes += [registration.said()] if registration is not None else []
    notes += ([f"{layout.METRICS_FILE}: {counted(len(metrics), 'metric')} reported for each "
               f"conversation: {listed([one.name for one in metrics])}"] if metrics else [])
    notes += [*statement_notes.names_undeclared(requirements, tools, records, scenarios),
              *statement_notes.same_statement(requirements),
              *statement_notes.unconditional_said(found.unconditional)]
    return notes
