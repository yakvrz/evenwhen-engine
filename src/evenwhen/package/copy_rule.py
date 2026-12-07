"""``evenwhen standards``: the standards Evenwhen publishes, listed, and a rule
of one written into a package as one of its own rules, to change.

A standard is a set of ready-made rules, and nothing of one applies unless the
package takes it (`authoring/words.py`). To change one, the author copies it:
the rule is written into one of the package's requirements files as a ``def``
under ``@requirement``, as the library writes it out with its code
(:meth:`~evenwhen.package.library.Library.copied`), its statement the rule's
sentence with the package's names and the values given, and its code the
rule's own, so it decides as the standard's rule does until it is edited. From
then on it is the package's own rule, reported among the package's rules.

**The values** are each parameter's value: as the package's declaration of
the same standard and version sets it, where it does, and as ``--set
NAME=VALUE`` gives it, which wins. A list is given by naming its parameter
once for each item; a reference by its name, as ``reference(name, path)``
declares it. A reference reaches the copy by the name the package binds it to
at the top level of the module that declares it, imported from there.

**The file** is ``requirements.py`` in a package of one requirements file, and
otherwise ``requirements/<the standard's name>.py``, unless ``--into`` names
another file of the package's requirements. A file already there is added to:
the imports it lacks, merged into an import of the same module it holds, and
the helpers and the rule after its own code. A helper it already holds as
written is not written again; a name it already binds otherwise is refused, as
is a rule of the same name.

**The lines the dry run doesn't reach.** Once the copy is written, the package
is loaded as it will be once no declaration takes the rules copied, and each
line of the copy its synthetic conversations don't run is marked
:data:`~evenwhen.package.dry_run.UNREACHED`, so the load doesn't warn of the
standard's code line by line (:func:`_unreached_marked`).

The package must load before a rule is copied into it. A rule the package also
takes from the standard is then the package's own and the standard's at once,
which the load refuses until the declaration no longer takes it; the command
says so, naming the declaration.
"""
from __future__ import annotations

import ast
import io
import re
import tokenize
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from evenwhen.authoring.words import Adoption, Reference, folded
from evenwhen.core.contracts import EXPERIMENTAL_MEANS
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.report_format import counted, listed
from evenwhen.package.dry_run import UNREACHED, lines_code_runs_on
from evenwhen.package.host import value_as_json
from evenwhen.package.library import CopyAsked, library
from evenwhen.package.loaded import Package, Refused
from evenwhen.package.loader import DEFAULT_LOADING, PackageLoading, load
from evenwhen.standards.kinds import (
    LANGUAGE,
    REFERENCES,
    SECONDS,
    TEXT,
    TIMES,
    TOOLS,
    WORDS_A_MINUTE,
    Kind,
)
from evenwhen.standards.listed import ListedRule, ListedStandard
from evenwhen.standards.written import Copied, NotCopied, from_import, imports_written

#: The requirements of a package of one file, and the directory of a package of many.
_ONE_FILE = "requirements.py"
_MANY = "requirements"


def listing(name: str | None = None, version: int | None = None) -> str:
    """What ``evenwhen standards`` prints: every standard, its versions and the
    rules of its newest; or, given a standard's ``name``, the rules of each of
    its versions; or, given a ``version`` too, each rule of that version with
    its sentence, its parameters and what it is given."""
    published = library().listing()
    if name is None:
        lines = ["Standards Evenwhen publishes. Nothing from one applies unless a package takes "
                 "it with standard(name, version, rules=(...)). See a version's rules with "
                 "evenwhen standards <name> <version>.", ""]
        for held in published.names():
            versions = [one for one in published.standards if one.name == held]
            lines += [f"{held}: version {', '.join(str(one.version) for one in versions)}",
                      f"  rules of version {versions[-1].version}: "
                      + ", ".join(one.name for one in versions[-1].rules), ""]
        return "\n".join(lines).rstrip() + "\n"
    name = " ".join(name.split())
    versions = [one for one in published.standards if one.name == name]
    if not versions:
        raise RefusedValue(published.unpublished(name, version))
    if version is None:
        lines = [f"{one.label}: {', '.join(rule.name for rule in one.rules)}"
                 for one in versions]
        return "\n".join(lines) + "\n"
    standard = _standard(name, version)
    lines = [f"{standard.label}. Take rules with standard({standard.name!r}, "
             f"{standard.version}, rules=(...)), or copy one into the package to change it with "
             f"--copy <rule> --package <dir>.".replace("'", '"'), ""]
    for heading, rules in standard.sections:
        if heading:
            lines += [heading, ""]
        for one in rules:
            lines += [f"{one.name}", f"  {standard.text_of(one)}"]
            lines += [f"  parameter {parameter}: {kind.described}"
                      for parameter, kind in one.parameters.items()]
            if one.instructions:
                lines.append("  given INSTRUCTIONS: the judge reads what the operator told the "
                             "agent")
            if one.recording:
                lines.append("  given RECORDING: the audio judge hears the recording, so it "
                             "needs a voice endpoint. Its answers are experimental: "
                             f"{EXPERIMENTAL_MEANS}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def copy_rules(directory: Path, name: str, version: int, rules: Sequence[str],
               settings: Sequence[str] = (), into: str | None = None, *,
               loading: PackageLoading = DEFAULT_LOADING) -> list[str]:
    """Write each of ``rules``, rules of the standard ``name`` at ``version``,
    into the package in ``directory`` as its own, with the values the package's
    declaration of that version sets and ``settings`` give, each ``NAME=VALUE``,
    into ``into``, a requirements file by its path in the package, or the file
    the module says; and say what was written and what is left to do, a line
    each: the declaration of the standard, at any version, that still takes one
    of them. The package is loaded as ``loading`` says
    (:class:`~evenwhen.package.loader.PackageLoading`)."""
    standard = _standard(name, version)
    held = {one.name: one for one in standard.rules}
    unknown = [one for one in rules if one not in held]
    if unknown:
        raise RefusedValue(f"{standard.label} has no rule {', '.join(map(repr, unknown))}. Its "
                           f"rules are {', '.join(held)}")
    taken = [held[one] for one in dict.fromkeys(rules)]
    try:
        package = load(directory, with_dry_run=False, loading=loading, plays=False)
    except Refused as refused:
        reasons = "\n".join(f"- {one}" for one in refused.reasons)
        raise RefusedValue("The package must load before a rule is copied into it, and it "
                           f"doesn't:\n{reasons}") from None
    declared = next((one for one in package.declarations
                     if one.name == standard.name and one.version == standard.version), None)
    values = _values(taken, declared, settings, package)
    if package.speaks is None:
        unheard = [one.name for one in taken if one.recording]
        if unheard:
            raise RefusedValue(f"{', '.join(unheard)} is given RECORDING, which the audio judge "
                               "hears, but the package has no voice endpoint, so no conversation "
                               "in it has a recording")
    target = _target(package.path, standard, into)
    bindings = {one.name: _bound(one, package.path) for kind_values in (
        values[parameter] for one in taken for parameter, kind in one.parameters.items()
        if kind is REFERENCES) for one in kind_values}
    written: list[Copied] = []
    for one in taken:
        try:
            written.append(library().copied(CopyAsked(
                standard.name, standard.version, one.name,
                value_as_json({parameter: values[parameter] for parameter in one.parameters}),
                package.names, {label: bound[1] for label, bound in bindings.items()})))
        except NotCopied as why:
            raise RefusedValue(f"The rule {one.name} can't be copied: {why}") from None
    module = _module_of(target, package.path)
    local = {(bound[0], bound[1]) for bound in bindings.values() if bound[0] != module}
    first = _write(target, written, local)
    where = target.relative_to(package.path).as_posix()
    said = [f"Copied {counted(len(written), 'rule')} of {standard.label} into {where} as the "
            f"package's own: {', '.join(one.name for one in written)}. Edit "
            f"{'it' if len(written) == 1 else 'them'} as you would any rule you wrote."]
    said += _unreached_marked(package.path, target, first, [one.name for one in written],
                              loading)
    declared = next((one for one in package.declarations if one.name == standard.name), None)
    if declared is not None:
        still = [one.name for one in taken if _takes(declared, one.name)]
        if still:
            them = "it" if len(still) == 1 else "them"
            said.append(f"{_at(declared, package.path)} still takes "
                        f"{', '.join(still)} from the standard, so the package won't load until "
                        f"you take {them} out of that declaration: leave {them} out of rules=, or "
                        f"add {them} to removed=.")
    return said


def _takes(declared: Adoption, rule: str) -> bool:
    """Whether the declaration ``declared`` takes the rule named ``rule``."""
    if declared.rules is not None:
        return rule in declared.rules
    return rule not in declared.removed


def _standard(name: str, version: int) -> ListedStandard:
    name = " ".join(name.split())
    published = library().listing()
    standard = published.find(name, version)
    if standard is None:
        raise RefusedValue(published.unpublished(name, version))
    return standard


def _values(rules: Sequence[ListedRule], declared: Adoption | None, settings: Sequence[str],
            package: Package) -> dict[str, Any]:
    """Each parameter of ``rules`` with its value: as ``declared``, the
    package's declaration of the standard, sets it, and as ``settings`` give
    it, which win; refused where one is missing or isn't a value its parameter
    takes, each by name."""
    kinds: dict[str, Kind] = {}
    for one in rules:
        kinds.update(one.parameters)
    values = {parameter: value for parameter, value in
              (dict(declared.parameters) if declared is not None else {}).items()
              if parameter in kinds}
    given: dict[str, list[str]] = {}
    for setting in settings:
        parameter, equals, value = setting.partition("=")
        parameter = parameter.strip()
        if not equals or not parameter:
            raise RefusedValue(f"{setting!r} doesn't give a parameter's value as NAME=VALUE, "
                               "such as answers_within=2",
                               cli_statement=f"--set {setting!r}: give a value as NAME=VALUE, "
                               "such as --set answers_within=2")
        if parameter not in kinds:
            takes = (f"no rule copied takes a parameter {parameter!r}. "
                     + (f"They take {', '.join(kinds)}" if kinds else "They take none"))
            raise RefusedValue(f"{setting!r}: {takes}",
                               cli_statement=f"--set {setting!r}: {takes}")
        given.setdefault(parameter, []).append(value)
    for parameter, said in given.items():
        values[parameter] = _parsed(parameter, kinds[parameter], said, package)
    unset = [(parameter, kind) for parameter, kind in kinds.items() if parameter not in values]
    wrong = [f"the parameter {parameter!r} is {values[parameter]!r}, and it must be "
             f"{kind.described}" for parameter, kind in kinds.items()
             if parameter in values and not kind.accepts(values[parameter], list(package.tools))]
    if unset or wrong:
        raise RefusedValue(
            "; ".join([*(f"the parameter {parameter!r} has no value: it must be given, "
                         f"{kind.described}. A parameter has no default"
                         for parameter, kind in unset), *wrong]),
            cli_statement="; ".join([*(f"the parameter {parameter!r} has no value: give it with "
                                       f"--set {parameter}=VALUE, {kind.described}. A parameter "
                                       "has no default" for parameter, kind in unset), *wrong]))
    return values


def _parsed(parameter: str, kind: Kind, said: Sequence[str], package: Package) -> Any:
    """The value ``--set`` gives ``parameter``, of ``kind``: each text of ``said``
    an item of a list, or the one value."""
    if kind is TOOLS:
        return [one.strip() for one in said]
    if kind is REFERENCES:
        named = {folded(one.name): one for one in package.references}
        unknown = [one for one in said if folded(one) not in named]
        if unknown:
            declares = (f"the package declares no reference {', '.join(map(repr, unknown))}. "
                        "Its references are "
                        + (", ".join(repr(one.name) for one in package.references) or "none"))
            raise RefusedValue(f"{parameter}: {declares}",
                               cli_statement=f"--set {parameter}=...: {declares}")
        return tuple(named[folded(one)] for one in said)
    if len(said) > 1:
        raise RefusedValue(f"{parameter} is given {len(said)} values, and it takes one",
                           cli_statement=f"--set gives {parameter} {len(said)} values, and it "
                           "takes one")
    text = said[0].strip()
    if kind in (SECONDS, WORDS_A_MINUTE, TIMES):
        try:
            number = float(text)
        except ValueError:
            raise RefusedValue(f"{parameter}={text}: it must be {kind.described}",
                               cli_statement=f"--set {parameter}={text}: it must be "
                               f"{kind.described}") from None
        return int(number) if number.is_integer() and (kind is TIMES or "." not in text) \
            else number
    if kind in (TEXT, LANGUAGE):
        return text
    raise RefusedValue(f"{parameter}: a value of this kind can't be given as text",
                       cli_statement=f"--set {parameter}: a value of this kind can't be given on "
                       "the command line")


def _bound(reference: Reference, directory: Path) -> tuple[str, str]:
    """The module that declares ``reference``, by its import name, and the name
    it is bound to at the module's top level."""
    file = Path(reference.where.file)
    tree = ast.parse(file.read_text(encoding="utf-8"))
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.lineno <= reference.where.line <= (node.end_lineno or node.lineno)):
            return _module_of(file, directory), node.targets[0].id
    raise RefusedValue(f"{file.relative_to(directory).as_posix()}:{reference.where.line}: the "
                       f"reference {reference.name!r} isn't bound to a name at the top level of "
                       "its module, so a copied rule can't be given it. Assign it to a name "
                       "there, as in policy = reference(...)")


def _module_of(file: Path, directory: Path) -> str:
    """The import name of the package's module in ``file``."""
    parts = list(file.resolve().relative_to(directory.resolve()).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _target(directory: Path, standard: ListedStandard, into: str | None) -> Path:
    """The requirements file a copy is written into."""
    many = (directory / _MANY).is_dir()
    if into is None:
        if not many:
            return directory / _ONE_FILE
        return directory / _MANY / f"{re.sub(r'[^a-z0-9]+', '_', standard.name.lower())}.py"
    target = (directory / into).resolve()
    inside = target.relative_to(directory.resolve()).as_posix() \
        if target.is_relative_to(directory.resolve()) else None
    allowed = (inside is not None and inside.endswith(".py")
               and (inside == _ONE_FILE if not many else
                    inside.startswith(f"{_MANY}/") and inside.count("/") == 1
                    and inside != f"{_MANY}/__init__.py"))
    if not allowed:
        held = (f"{_MANY}/<name>.py, other than {_MANY}/__init__.py" if many else _ONE_FILE)
        goes = f"a copied rule goes in a file of the package's requirements, {held}"
        raise RefusedValue(f"{into}: {goes}", cli_statement=f"--into {into}: {goes}")
    return target


def _write(target: Path, written: Sequence[Copied], local: set[tuple[str, str]]) -> int:
    """Add ``written`` to ``target``, the imports the copies need, and ``local``,
    each ``(module, name)`` of the package's own, that it lacks, as the module
    says; the line the copies start on, which runs to the end of the file."""
    source = target.read_text(encoding="utf-8") if target.is_file() else ""
    tree = ast.parse(source)
    bound: dict[str, ast.stmt] = {}
    imported: dict[str, tuple[str, str | None]] = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                imported[alias.asname or alias.name] = ("." * node.level + (node.module or ""),
                                                        alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imported[alias.asname or alias.name.split(".")[0]] = (alias.name, None)
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            bound[node.name] = node
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target_node in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                if isinstance(target_node, ast.Name):
                    bound[target_node.id] = node
    where = target.name
    reasons = [f"{where} already has a rule or a name {one.name}" for one in written
               if one.name in bound or one.name in imported]
    helpers: dict[str, str] = {}
    for one in written:
        for name, text in one.helpers:
            if name in helpers:
                continue
            if name in imported or (name in bound and ast.dump(bound[name]) != ast.dump(
                    ast.parse(text).body[-1])):
                reasons.append(f"{where} already binds {name}, which the copy writes as a helper "
                               "of its own. Rename one of them")
            elif name not in bound:
                helpers[name] = text
    needed = {pair for one in written for pair in one.imports} | set(local)
    for module, name in sorted(needed, key=str):
        key = name or module.split(".")[0]
        if key in imported and imported[key] != (module, name):
            reasons.append(f"{where} already imports {key} from elsewhere, and the copy needs it "
                           f"from {module}")
        elif key in bound:
            reasons.append(f"{where} already binds {key}, and the copy imports it from {module}")
    if reasons:
        raise RefusedValue("; ".join(reasons))
    missing = {pair for pair in needed if (pair[1] or pair[0].split(".")[0]) not in imported}
    source = _with_imports(source, tree, missing, {pair for pair in missing if pair in local})
    blocks = [*helpers.values(), *(one.rule for one in written)]
    body = "\n\n".join(block.rstrip("\n") + "\n" for block in blocks)
    joined = source.rstrip("\n") + "\n\n\n" + body if source.strip() else body
    target.write_text(joined, encoding="utf-8")
    return len(joined.splitlines()) - len(body.splitlines()) + 1


def _unreached_marked(directory: Path, target: Path, first: int, rules: Sequence[str],
                      loading: PackageLoading) -> list[str]:
    """Mark :data:`~evenwhen.package.dry_run.UNREACHED` the lines of the copy written into
    ``target`` from the line ``first`` on that the package's dry run doesn't reach, the package
    read as it will be once no declaration takes ``rules``, and say how many lines that covers
    and what the mark means. The copy is the standard's code, which Evenwhen's own tests cover,
    and the package's synthetic conversations may not reach all of it; without the mark, each such
    line is a warning about code the author didn't write. Each statement whose lines all went
    unreached is marked once, on its first line, which covers it whole, and any other such line
    on its own. A line no comment can end, inside a string or before a backslash, is left as it
    is. A copied rule that reaches neither a check nor ``judge()`` on any synthetic conversation is
    named, since only a run's conversations test it."""
    try:
        package = load(directory, copied=rules, loading=loading, plays=False)
    except Refused as refused:
        return [f"The package doesn't load with the copy, so the lines its dry run doesn't reach "
                f"aren't marked: {'; '.join(refused.reasons)}"]
    where = target.relative_to(directory).as_posix()
    code = lines_code_runs_on(target)
    missed = {line for one in package.unreached if one.file == where
              for line in range(one.first, one.last + 1) if line >= first and line in code}
    text = target.read_text(encoding="utf-8")
    ends = {token.start[0] for token in tokenize.generate_tokens(io.StringIO(text).readline)
            if token.type in (tokenize.NEWLINE, tokenize.NL)}
    marks: set[int] = set()
    covered: set[int] = set()
    statements = sorted((node for node in ast.walk(ast.parse(text)) if isinstance(node, ast.stmt)),
                        key=lambda node: (node.lineno, -(node.end_lineno or node.lineno)))
    for node in statements:
        spans = {line for line in code if node.lineno <= line <= (node.end_lineno or node.lineno)}
        if (node.lineno in missed and node.lineno not in covered and node.lineno in ends
                and spans <= missed):
            marks.add(node.lineno)
            covered |= spans
    marks |= {line for line in missed - covered if line in ends}
    covered |= marks
    lines = text.splitlines(keepends=True)
    for at in marks:
        body = lines[at - 1].rstrip("\r\n")
        lines[at - 1] = f"{body}  {UNREACHED}" + lines[at - 1][len(body):]
    if marks:
        target.write_text("".join(lines), encoding="utf-8")
    said = ([f"Marked {counted(len(covered & missed), 'line')} of the copy as unreached, with "
             f"{counted(len(marks), 'comment')} {UNREACHED}: the package's synthetic "
             "conversations don't run them, so the dry run can't check them, and the mark "
             "acknowledges that in place of a warning about each. They're the standard's code as "
             "written, which decides real conversations as the standard's rule does."]
            if marks else [])
    nothing = [name for name in rules if name in package.untested]
    if nothing:
        them = "it" if len(nothing) == 1 else "them"
        said.append(f"{listed(nothing)} {'reaches' if len(nothing) == 1 else 'reach'} neither a "
                    "check nor judge() on any of the package's synthetic conversations, so only a "
                    f"run's conversations test {them}. Once every line of {them} they don't run "
                    f"is marked, validate notes {them} in place of a warning.")
    return said


def _with_imports(source: str, tree: ast.Module, missing: set[tuple[str, str | None]],
                  local: set[tuple[str, str | None]]) -> str:
    """``source`` with the imports ``missing`` added: each name from a module it
    already imports names from merged into that import, and the rest as lines of
    their own after its last import, ``local``, the package's own, in a group
    after the others."""
    if not missing:
        return source
    lines = source.splitlines(keepends=True)
    merged: dict[int, tuple[ast.ImportFrom, set[str]]] = {}
    left = set(missing)
    for node in tree.body:
        if (isinstance(node, ast.ImportFrom) and node.level == 0
                and not any(alias.asname for alias in node.names)):
            names = {name for module, name in left if module == node.module and name}
            if names:
                merged[node.lineno] = (node, {alias.name for alias in node.names} | names)
                left -= {(node.module, name) for name in names}
    for at in sorted(merged, reverse=True):
        node, names = merged[at]
        lines[node.lineno - 1:node.end_lineno] = [from_import(node.module or "", names) + "\n"]
    new = imports_written({pair for pair in left if pair not in local})
    own = [from_import(module, {name for held, name in local if held == module and name})
           for module in sorted({module for module, _ in local & left})]
    added = [*new, *([""] if new and own else []), *own]
    if not added:
        return "".join(lines)
    text = "".join(lines)
    after = [node for node in ast.parse(text).body if isinstance(node, (ast.Import,
                                                                      ast.ImportFrom))]
    block = "\n".join(added) + "\n"
    if after:
        held = text.splitlines(keepends=True)
        end = after[-1].end_lineno or after[-1].lineno
        return "".join(held[:end]) + ("\n" if own and not new else "") + block + "".join(
            held[end:])
    docstring = ast.parse(text).body[:1]
    if docstring and isinstance(docstring[0], ast.Expr) and isinstance(
            getattr(docstring[0], "value", None), ast.Constant):
        held = text.splitlines(keepends=True)
        end = docstring[0].end_lineno or docstring[0].lineno
        return "".join(held[:end]) + block + "".join(held[end:])
    return block + ("\n\n" if text.strip() else "") + text


def _at(declared: Adoption, directory: Path) -> str:
    """Where the declaration ``declared`` is, by its file in the package and its
    line, as the file now reads, a copy written into it having moved its lines."""
    file = Path(declared.where.file).resolve()
    shown = file.relative_to(directory.resolve()).as_posix() \
        if file.is_relative_to(directory.resolve()) else str(file)
    calls = [node for node in ast.walk(ast.parse(file.read_text(encoding="utf-8")))
             if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "standard"
             and [getattr(one, "value", None) for one in node.args[:2]]
             == [declared.name, declared.version]]
    return f"{shown}:{calls[0].lineno if len(calls) == 1 else declared.where.line}"

