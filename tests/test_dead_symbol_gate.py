"""Every public symbol in the package's source is referenced by production code.

A public function or class no production caller reaches is dead, and nothing
else notices it.

Tests are not references. A symbol kept alive only by a test that imports it is the
signature fossil this gate exists to find, so the reference scan reads src/ only.

And prose is not a reference either. A docstring saying "see ``some_helper``" is
not a caller — least of all a function's own docstring naming itself. The scan
counts:

  - real code references: `Name`, attribute access, imports;
  - string constants in code, because `getattr(provider, "some_method")` is a
    genuine call and some public methods are reached no other way;
  - and not docstrings.

A barrel is not a reference. A re-export in a package `__init__` is a reference
only if someone imports through it, so the scan ignores `__init__.py` unless the
name is imported from the package root elsewhere.

A name is not a module. This repo runs a deliberate uniform per-module interface
(`render_text`, `*_from_args`, `to_dict`, `sort_key`; see
`tests/test_duplicate_implementation_gate.py`), so a shared name is by design,
and a scan counting bare names would let any one live caller keep every
same-named definition alive.

References are therefore resolved module-qualified. A definition is a
(module, name) pair, and a reference credits a specific module wherever the scan
can name one:

  - `from evenwhen.pkg import mod`, or `import evenwhen.pkg.mod as mod`,
    binds an alias to a module, so `mod.render_text` credits `pkg/mod.py` and
    nothing else;
  - `from evenwhen.pkg.mod import render_text` credits that module;
  - a bare `render_text` inside `pkg/other.py` credits `pkg/other.py`, the
    module that defines it;
  - a name in a module's own `__all__` credits nobody. A re-export is not a call —
    the same principle as the `__init__.py` rule above.

Residual blindness, stated rather than assumed, because the fix is a resolver and
not a type checker. Where the scan cannot name a module it credits every module
defining that name: the safe direction, a possible miss and never a false positive.
Three shapes land there:

  - attribute access on something that is not a known module alias — `self.render`,
    a dotted `pkg.mod.render_text` chain (the base is an Attribute, not a Name), a
    module passed around as a value;
  - string constants outside `__all__`, since `getattr(x, "render_text")` is a real
    call the scan cannot attribute;
  - `import *` and relative imports (src/ has neither; if one appears it
    degrades to credit-all, not to a false positive).

So a same-named function reached only by dynamic dispatch can still hide behind a
sibling. What cannot hide is the ordinary case — a uniform interface with callers
for some implementations and none for the rest.

The exceptions below are the whole subtlety. Each needs its caller named, because
"something might call it" is true of everything and is not the test. They are keyed
`module: name` for the same reason the scan is: a bare-name key would exempt every
same-named sibling, re-opening the loophole at the allowlist instead of the scan.
"""
from __future__ import annotations

import ast
import collections
import re
from pathlib import Path

from tree import PACKAGE, SRC

# "module: symbol" -> who reaches it, when no production source line does.
CALLED_FROM_OUTSIDE_SRC = {
    "core/price_limit.py: most_input_tokens":
        "Evenwhen's service, which holds the most each model call can cost against a run's "
        "ceiling and the account's balance before it makes the call",
    "runs/withheld.py: cost_without_money":
        "Evenwhen's service, which gives a developer's install what a run's model calls took "
        "without what they cost",
    "cli/in_process.py: entrypoint":
        "the `evenwhen` console script pyproject.toml declares, and the ./evenwhen launcher",
    "package/loader.py: package_version_files":
        "a library caller that takes a package in, to tell the files that make its version from "
        "the records kept beside it",
    "package/modules.py: get_code":
        "importlib's SourceFileLoader.exec_module calls get_code while importing authored Python",
    # The words are written in by a package's authored modules, which the
    # loader imports by file location: these are reached by authored code, not
    # by src.
    "authoring/__init__.py: __getattr__":
        "Python's import system, where a client package's module names TOOL_DESCRIPTIONS, a word "
        "the authoring module refuses in plain words",
    "authoring/words.py: changes":
        "requirements.py modules loaded from client packages — a requirement that says what "
        "a call changed, or that nothing else did",
    "authoring/reply.py: chat_endpoint":
        "agent.py modules loaded from client packages — a reply that is one JSON request to "
        "the agent's HTTP endpoint",
    "authoring/reply.py: http_error_302":
        "urllib.request's OpenerDirector, which hands a redirect's status to it, and is "
        "answered none where an endpoint has secret headers, so the redirect fails as an HTTP "
        "error",
    "authoring/voice.py: voice_endpoint":
        "agent.py modules loaded from client packages — the agent's voice endpoint, which "
        "speaks declares",
    "authoring/words.py: reference":
        "modules loaded from client packages — a document the requirements' statements name, "
        "declared at module level",
    "episodes/receiver.py: do_POST":
        "http.server's BaseHTTPRequestHandler, for each POST an exporter sends the receiver",
    "episodes/receiver.py: log_message":
        "http.server's BaseHTTPRequestHandler, for each request the receiver answers",
}

# Symbols with no caller, kept on purpose, each naming the decision that would end
# the wait. This is deliberately not part of `CALLED_FROM_OUTSIDE_SRC`: that list
# answers "who calls it", and writing an entry there for something nothing calls
# would make the allowlist say something false. An entry here is an admission.
#
# It stays short by rule (below). A symbol that cannot name a pending decision is
# not waiting for anything — it is dead, and deleting it is the honest move.
AWAITING_A_CALLER: dict[str, str] = {
    "evaluation/service.py: Service":
        "PENDING DECISION: how Evenwhen's service is served behind its gateway; the endpoints "
        "answer each call of the simulated user, the judge and the estimate with this",
    "evaluation/service_client.py: ServiceClient":
        "same decision as Service: the customer's install reaches the service through this",
    "episodes/carried_line.py: CarriedLine":
        "same decision as Service: the service conducts a call over the developer's line "
        "through this",
    "episodes/carried_line.py: LineCarrier":
        "same decision as Service: the customer's install carries its line to the agent "
        "through this",
}

#: Floors the scans hold, so a broken scan cannot pass by finding nothing to
#: check: the (module, name) pairs defined, and the arguments the parser
#: declares. Tripwires just under the real counts.
FEWEST_SYMBOLS = 550
FEWEST_ARGUMENTS = 12


def _module_key(path: Path, root: Path) -> str:
    return str(path.relative_to(root))


def _dotted_module_names(root: Path) -> dict[str, str]:
    """Importable `evenwhen.…` module name -> module key, so the scan can tell
    `from evenwhen.runs import lineage` (a name bound to a module) from
    `from evenwhen.runs.lineage import verify_run` (a symbol import)."""
    out: dict[str, str] = {}
    for path in root.rglob("*.py"):
        parts = list(path.relative_to(root).parts)
        stem = parts[:-1] if parts[-1] == "__init__.py" else parts[:-1] + [parts[-1][:-3]]
        out[".".join([root.name] + stem)] = _module_key(path, root)
    return out


def _public_definitions(root: Path = SRC) -> dict[str, set[str]]:
    """name -> the module keys defining it. A set, because the uniform per-module
    interface means the interesting names have several definers.

    Three tiers, one rule. Public functions and classes anywhere; module-level
    private functions and classes (a dead private helper is dead code the same
    as a public one); and module-level UPPER_CASE constants. Nested and method
    names stay out: a method is reached through its class.

    The constant tier rests on the reference scan skipping Store-context names:
    a constant's own assignment is a Name node in the module that defines it,
    and would otherwise credit itself."""
    out: dict[str, set[str]] = collections.defaultdict(set)
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        key = _module_key(path, root)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) \
                    and not node.name.startswith("_"):
                out[node.name].add(key)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) \
                    and node.name.startswith("_") and node.name != "__all__":
                out[node.name].add(key)
            targets: list[ast.expr] = []
            if isinstance(node, ast.Assign):
                targets = list(node.targets)
            elif isinstance(node, ast.AnnAssign):
                targets = [node.target]
            for t in targets:
                if isinstance(t, ast.Name) and t.id.isupper() and t.id != "__all__":
                    out[t.id].add(key)
    return out


def _docstring_nodes(tree: ast.AST) -> set[int]:
    """The `id()` of every docstring constant, so the scan can skip them. A
    definition's own docstring is the commonest way a dead symbol cites itself."""
    out: set[int] = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                and isinstance(body[0].value.value, str):
            out.add(id(body[0].value))
    return out


def _dunder_all_strings(tree: ast.AST) -> set[int]:
    """The `id()` of every string in an `__all__` assignment. A module naming its own
    symbol in `__all__` is re-exporting it, not calling it — the `__init__.py` rule
    one level down."""
    out: set[int] = set()
    for node in ast.walk(tree):
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
            targets = [node.target]
        if not any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets):
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                out.add(id(sub))
    return out


def _re_exported(tree: ast.AST) -> set[str]:
    """The names a barrel imports and names in its own `__all__`.

    A barrel re-exports; it does not call. `authoring/__init__.py` imports the
    whole language so a package can write one import line; reading that as a
    use would make every word of the language reachable for as long as the
    barrel lists it, which is the one thing the list cannot show you."""
    published: set[str] = set()
    for node in ast.walk(tree):
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
            targets = [node.target]
        if not any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets):
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                published.add(sub.value)
    return published


def _vocabulary_strings(tree: ast.AST) -> set[int]:
    """The `id()` of every string inside a module-level vocabulary — an
    UPPER_CASE name bound to a list, tuple, set or mapping of them.

    A vocabulary listing is not a use. A module that names its own words in
    `LANGUAGE_GROUPS`, `TYPES` or a set of schema keywords is saying what the
    words are, not reaching one; crediting a symbol for appearing in such a
    list makes every one of them immortal."""
    out: set[int] = set()
    for node in ast.walk(tree):
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
            targets = [node.target]
        if not any(isinstance(t, ast.Name) and t.id.isupper() for t in targets):
            continue
        for sub in ast.walk(node):
            if isinstance(sub, (ast.List, ast.Tuple, ast.Set, ast.Dict)):
                for inside in ast.walk(sub):
                    if isinstance(inside, ast.Constant) and isinstance(inside.value, str):
                        out.add(id(inside))
    return out


def _import_bindings(tree: ast.AST,
                     modules: dict[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    """Two maps for one file: names bound to an evenwhen module (so `alias.attr`
    resolves to that module), and names imported from one (so a bare `name` does)."""
    alias_to_module: dict[str, str] = {}
    imported_from: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                # Only `import x.y.z as name` binds a usable single name. Plain
                # `import x.y.z` binds `x`, and `x.y.z.attr` is a dotted chain the
                # attribute pass leaves unresolved (credit-all).
                if a.asname and a.name in modules:
                    alias_to_module[a.asname] = modules[a.name]
        elif isinstance(node, ast.ImportFrom):
            if node.level or not node.module:
                continue
            for a in node.names:
                if a.name == "*":
                    continue
                dotted = f"{node.module}.{a.name}"
                if dotted in modules:
                    alias_to_module[a.asname or a.name] = modules[dotted]
                elif node.module in modules:
                    imported_from[a.asname or a.name] = modules[node.module]
    return alias_to_module, imported_from


def _referenced_pairs(root: Path = SRC) -> set[tuple[str, str]]:
    """Every (module, name) a production source line references and a reader could
    follow. Where the module cannot be named the reference credits every definer of
    that name — the safe direction, and the residual blindness the docstring states.

    What that blindness costs: a word of the authoring language spelled like an
    ordinary local — `calls`, `count`, `switch`, `contains`, `total` — is
    credited by any unresolvable name of that spelling anywhere in src/, so its
    `CALLED_FROM_OUTSIDE_SRC` row cannot fail even when the packages stop writing
    it. The row states who writes it; the scan does not check it."""
    modules = _dotted_module_names(root)
    definitions = _public_definitions(root)
    hits: set[tuple[str, str]] = set()

    def credit_all(name: str) -> None:
        for key in definitions.get(name, ()):
            hits.add((key, name))

    # A package `__init__` re-exporting a name is not a caller of it. Count it
    # only when something actually imports through the barrel — measured, so the
    # exemption cannot hide a barrel that is load-bearing.
    barrel_used = any(
        f"from {PACKAGE} import" in p.read_text(encoding="utf-8")
        for p in root.rglob("*.py") if p.name != "__init__.py")

    for path in root.rglob("*.py"):
        if path.name == "__init__.py" and not barrel_used:
            continue
        key = _module_key(path, root)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        skip = (_docstring_nodes(tree) | _dunder_all_strings(tree)
                | _vocabulary_strings(tree))
        re_exported = _re_exported(tree) if path.name == "__init__.py" else set()
        alias_to_module, imported_from = _import_bindings(tree, modules)

        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                base = node.value
                if isinstance(base, ast.Name) and base.id in alias_to_module:
                    hits.add((alias_to_module[base.id], node.attr))
                else:
                    credit_all(node.attr)
            elif isinstance(node, ast.Name):
                if isinstance(node.ctx, (ast.Store, ast.Del)):
                    # A binding is not a reference. `SOME_CONSTANT = {...}` walks
                    # as a Name in Store context inside the module that defines
                    # it, and counting it would let every module-level constant
                    # credit itself.
                    continue
                if node.id in imported_from:
                    hits.add((imported_from[node.id], node.id))
                elif key in definitions.get(node.id, ()):
                    hits.add((key, node.id))  # this module's own definition
                else:
                    credit_all(node.id)
            elif isinstance(node, ast.ImportFrom):
                if node.level or not node.module or node.module not in modules:
                    for a in node.names:
                        credit_all(a.name)
                    continue
                for a in node.names:
                    if f"{node.module}.{a.name}" in modules:
                        continue  # importing a submodule, not a symbol
                    if a.name in re_exported:
                        # A barrel re-exports; it does not call. `authoring/__init__.py`
                        # imports the language so a package can write one import line,
                        # and crediting that as a use makes every word of the language
                        # immortal even when nothing writes it.
                        continue
                    hits.add((modules[node.module], a.name))
            elif isinstance(node, ast.Import):
                for a in node.names:
                    credit_all(a.name.split(".")[-1])
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) \
                    and id(node) not in skip:
                credit_all(node.value)
    return hits


def _unreferenced(root: Path = SRC) -> list[str]:
    """`module: name` for every public definition with no production reference."""
    definitions = _public_definitions(root)
    hits = _referenced_pairs(root)
    return sorted(
        f"{module}: {name}"
        for name, modules in definitions.items()
        for module in modules
        if (module, name) not in hits
    )


def _declared(entry: str) -> tuple[str, str]:
    module, _, name = entry.partition(": ")
    return module, name


def test_no_public_symbol_is_unreachable_from_production():
    definitions = _public_definitions()
    total = sum(len(modules) for modules in definitions.values())

    # The denominator is measured, not declared — hold a floor so a broken scan
    # cannot pass by finding nothing to check. It counts (module, name) pairs.
    assert total >= FEWEST_SYMBOLS, f"only {total} public symbols found — the scan broke"

    unreferenced = [entry for entry in _unreferenced()
                    if entry not in CALLED_FROM_OUTSIDE_SRC and entry not in AWAITING_A_CALLER]
    assert not unreferenced, (
        "public symbols with no production reference — dead, or a caller was deleted "
        "out from under them:\n  "
        + "\n  ".join(unreferenced)
        + "\n\nIf something outside src/ genuinely reaches it, add it to "
          "CALLED_FROM_OUTSIDE_SRC with the caller named."
    )


def test_every_exception_still_names_a_symbol_that_exists():
    """An exception outliving its symbol is how an allowlist rots into a wishlist.
    Module-qualified, so an entry also rots when its symbol moves — which is the
    point: the module is half of what the entry claims."""
    definitions = _public_definitions()
    stale = sorted(
        entry for entry in CALLED_FROM_OUTSIDE_SRC
        if _declared(entry)[0] not in definitions.get(_declared(entry)[1], set()))
    assert not stale, (
        f"CALLED_FROM_OUTSIDE_SRC names symbols that do not exist there: {stale}")


def test_every_declared_cli_argument_is_read():
    """A flag the parser accepts and no code reads is the fossil a user hits: it is
    documented, it is tab-completable, it type-checks, and it does nothing."""
    argument_dests: list[tuple[str, str, str]] = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        module = str(path.relative_to(SRC))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "add_argument"):
                continue
            names = [a.value for a in node.args
                     if isinstance(a, ast.Constant) and isinstance(a.value, str)]
            if not names:
                continue
            dest = next((kw.value.value for kw in node.keywords
                         if kw.arg == "dest" and isinstance(kw.value, ast.Constant)), None)
            if dest is None:
                long_form = [n for n in names if n.startswith("--")]
                dest = (long_form[0] if long_form else names[0]).lstrip("-").replace("-", "_")
            argument_dests.append((module, names[0], dest))

    assert len(argument_dests) >= FEWEST_ARGUMENTS, (
        f"only {len(argument_dests)} CLI arguments found — the scan broke")

    source = "\n".join(p.read_text(encoding="utf-8") for p in SRC.rglob("*.py"))
    unread = [
        f"{module}: {flag} (dest={dest})"
        for module, flag, dest in argument_dests
        # `args.<dest>`, or the dest named as a string (getattr / a config dict key).
        if not re.search(r"\.\b" + re.escape(dest) + r"\b", source)
        and f'"{dest}"' not in source and f"'{dest}'" not in source
    ]
    assert not unread, (
        "CLI arguments parsed but never read — the flag does nothing:\n  "
        + "\n  ".join(unread))


def test_the_waiting_list_stays_short_and_every_entry_names_its_decision():
    """`AWAITING_A_CALLER` is an admission, not a parking lot. Two rules keep it from
    becoming a loophole:

    a cap, because unconsumed code that nobody is deciding about is just dead code
    with a note attached; and a stated decision per entry, because "we might hook this
    up" is true of anything and commits no one to anything."""
    assert len(AWAITING_A_CALLER) <= 4, (
        f"{len(AWAITING_A_CALLER)} symbols are waiting for a caller. Past a handful "
        "this list is not tracking pending decisions, it is storing dead code — "
        "resolve some or delete them.")
    for entry, reason in AWAITING_A_CALLER.items():
        assert "PENDING DECISION" in reason or "same decision" in reason, (
            f"{entry}: name the decision that would give it a caller, or delete it")


def test_the_waiting_list_names_symbols_that_exist_and_really_have_no_caller():
    """The inverse: an entry that has quietly gained a caller is a stale admission,
    and one whose symbol is gone is the wishlist rot the sibling test guards against."""
    definitions, unreferenced = _public_definitions(), set(_unreferenced())
    for entry in AWAITING_A_CALLER:
        module, name = _declared(entry)
        assert module in definitions.get(name, set()), (
            f"AWAITING_A_CALLER names a symbol that does not exist there: {entry}")
        assert entry in unreferenced, (
            f"{entry} now has a production caller — delete its AWAITING_A_CALLER entry")


def _write_tree(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def test_a_shared_name_resolves_per_module_not_per_name(tmp_path):
    """Run the scan over a three-module tree in the shape a bare-name scan is
    blind to: two modules define `render_text`, a CLI calls one of them by module
    alias, and both list the name in their own `__all__`. A bare-name scan would
    credit the caller to both and report nothing; this must report the other."""
    root = tmp_path / "evenwhen"
    _write_tree(root, {
        # `_main`, so the planted tree's own entry point is not a finding in its own
        # right — the real tree reaches `main` through the console script.
        "cli/main.py": (
            "from evenwhen.analysis import live\n"
            "def _main():\n"
            "    print(live.render_text({}))\n"
            "if __name__ == '__main__':\n"
            "    _main()\n"
        ),
        "analysis/live.py": (
            "def render_text(report):\n"
            "    return 'live'\n"
            "__all__ = ['render_text']\n"
        ),
        "analysis/orphan.py": (
            "def render_text(report):\n"
            "    '''See ``render_text`` — its own docstring, which is not a caller.'''\n"
            "    return 'orphan'\n"
            "__all__ = ['render_text']\n"
        ),
    })
    assert _unreferenced(root) == ["analysis/orphan.py: render_text"]

    hits = _referenced_pairs(root)
    assert ("analysis/live.py", "render_text") in hits
    assert ("analysis/orphan.py", "render_text") not in hits


def test_an_unnameable_module_credits_every_definer_rather_than_accusing_one(tmp_path):
    """The stated residual, asserted rather than hoped for. A `getattr` by string
    cannot be attributed, so it must credit both definers — a miss, never a false
    positive. If this ever flips to naming one, the gate has started guessing."""
    root = tmp_path / "evenwhen"
    _write_tree(root, {
        "cli/main.py": (
            "def _main(mod):\n"
            "    return getattr(mod, 'render_text')({})\n"
            "if __name__ == '__main__':\n"
            "    _main(None)\n"
        ),
        "analysis/one.py": "def render_text(report):\n    return '1'\n",
        "analysis/two.py": "def render_text(report):\n    return '2'\n",
    })
    assert _unreferenced(root) == []
