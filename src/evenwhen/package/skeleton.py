"""What `evenwhen init` writes: files from templates, for a package and for mocks beside it.

With no option, that is a small working package and mocks of the systems it runs against. The
packages `--agent` and `--kit` write are in `agent_kinds.py` and `kits.py`.

`evenwhen init order_desk` writes two directories side by side:

    order_desk/               the package
      registration.json       where the agent's chat endpoint and the test hooks are
      agent.py                the agent's tools, and what prompts and reports call the
                              agent and the customer
      environment.py          RECORDS, the schema of what the read-records hook returns
      requirements.py         the agent's three rules
      scenarios.py            two customers asking to cancel an order
      ruff.toml               lint settings for the package's own files
      README.md               how to validate the package, do a first run and check it,
                              and where to go next
    order_desk-mocks/         mocks of the store's own systems
      staging.py              the staging API: customers and orders, in a SQLite file
      agent_service.py        the agent service: one chat endpoint
      hooks.py                the test hooks

The package is an order agent for logged-in customers, connected with no Python. Each
scenario's `parameters` say what the set-up hook creates for a fresh customer. The account
the hook returns carries the customer's id to the agent in a header, the way the store's app
would pass it, and the read-records hook reads the customer and all their orders.

The mocks sit next to the package, where your own systems would be. Evenwhen doesn't run them:
a run reaches them at the addresses in `registration.json`. The staging API rejects any request
without the token in `STAGING_TOKEN`, which the agent service and the hooks both send, and the
hooks reject any request without the token in `HOOKS_TOKEN`. The agent service keeps each
conversation under its session id, gets its customer from a header, calls the staging API for
its tools and sends a run each tool call as a span. A scripted policy replaces the model, so
the package runs before your own systems are connected.

`evenwhen init order_desk --voice` writes the same agent, reached on a call, and connected the
same way: its registration.json declares the agent's voice endpoint, a websocket on the store's
voice line, and the same test hooks, and its agent.py says the agent speaks first, since it
answers the call. Its requirements.py has one more rule, which code decides from the call's
timing. Next to the staging API, the test hooks and an agent service that reports its tool calls
in its replies, voice.py mocks the store's voice line: a live voice on OpenAI's Live API in front
of the agent service, whose scripted policy answers what the customer asks.

The chat package loads with no warnings. The voice package warns of one thing: no scenario
covers the rule on how soon the agent speaks, since every call tests it the same way and neither
scenario targets it. Every command in the chat README up to the run's estimate works with no key
and no mocks; the run needs the key of the provider its models are reached through. The voice
line, and the first call in the voice README, need the keys a spoken run needs.

The files are written from the templates under `templates/`: `package/` and `mocks/` hold the
files both kinds of package share, and `chat/` and `voice/` the files of each kind. Each
template is named after the file it writes, with `-tpl` added, so no tool treats it as a module
or a settings file of Evenwhen's own. The README is the one file that names the package; the
others are written as they are. A caller with a scaffold of its own, such as an install whose
package reaches its agent another way, gives its templates as a :class:`Scaffold`, which may
name some of these.

`init` is the first command someone writing a package by hand runs, so this module imports
nothing from the loader: scaffolding a package never depends on the code that later loads it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path
from string import Template

from evenwhen.core.refusal import RefusedValue

#: A package name is a directory name and a Python identifier, and it's recorded on every run
#: of the package.
_NAME = re.compile(r"[a-z][a-z0-9_]*")

#: Where the mocks go: next to the package, named after it.
MOCKS = "{name}-mocks"

#: The package's own guide.
README = "README.md"

#: The file that says how the agent and its systems are reached over HTTP. The loader reads the
#: same name, and `init` doesn't import the loader.
REGISTRATION_FILE = "registration.json"

#: The engine's templates.
TEMPLATES = resources.files(__package__).joinpath("templates")


@dataclass(frozen=True)
class Scaffold:
    """The templates a scaffold is written from, in the order they're written: those of the
    package's own files, then those of its mocks. Each writes the file it's named after, less
    `-tpl`; the README's template has ``$name`` for the package and ``$mocks`` for its mocks'
    directory."""

    package: tuple[Traversable, ...]
    mocks: tuple[Traversable, ...]


def templates(*paths: str) -> tuple[Traversable, ...]:
    """The engine's templates of the files at ``paths``, relative to `templates/`."""
    return tuple(TEMPLATES.joinpath(f"{path}-tpl") for path in paths)


#: The order agent reached by chat, through its registration.
CHAT = Scaffold(
    package=templates(f"chat/package/{REGISTRATION_FILE}", "chat/package/agent.py",
                      "package/environment.py", "chat/package/requirements.py",
                      "package/scenarios.py", "package/ruff.toml", f"chat/package/{README}"),
    mocks=templates("mocks/staging.py", "chat/mocks/agent_service.py", "mocks/hooks.py"))
#: The order agent reached on a call, through its registration, with the voice line's mock.
VOICE = Scaffold(
    package=templates(f"voice/package/{REGISTRATION_FILE}", "voice/package/agent.py",
                      "package/environment.py", "voice/package/requirements.py",
                      "package/scenarios.py", "package/ruff.toml", f"voice/package/{README}"),
    mocks=templates("mocks/staging.py", "voice/mocks/agent_service.py", "mocks/hooks.py",
                    "voice/mocks/voice.py"))


def files(name: str, scaffold: Scaffold = CHAT) -> dict[str, str]:
    """Every file `init` writes from ``scaffold``, by its path relative to the directory
    containing the package: the package under ``name`` and its mocks next to it."""
    mocks = MOCKS.format(name=name)
    written = {}
    for folder, kept in ((name, scaffold.package), (mocks, scaffold.mocks)):
        for template in kept:
            file = template.name.removesuffix("-tpl")
            text = template.read_text(encoding="utf-8")
            if file == README:
                text = Template(text).substitute(name=name, mocks=mocks)
            written[f"{folder}/{file}"] = text
    return written


def write(directory: str | Path, scaffold: Scaffold = CHAT) -> list[Path]:
    """Write the package into ``directory`` and its mocks next to it, from ``scaffold``, and
    return the paths written, in order. The package's name is the directory's. Refuses if any
    file already exists, so it never overwrites edited work."""
    target = Path(directory)
    name = target.resolve().name
    if not _NAME.fullmatch(name):
        raise RefusedValue(
            f"package name {name!r} must be snake_case (lowercase, digits and "
            "underscores, starting with a letter): it's the package directory's name, "
            "and it's recorded on every run of the package")
    written = {target.parent / rel: text
               for rel, text in files(name, scaffold).items()}
    clashes = sorted(str(path) for path in written if path.exists())
    if clashes:
        raise RefusedValue(
            f"{', '.join(clashes)} already exist, and a new package never overwrites existing "
            "files", ". `init` never overwrites existing files. Choose a new directory, or delete "
            "what's there.", cli_statement=f"{', '.join(clashes)} already exist")
    for path, text in written.items():
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        except OSError as error:
            raise RefusedValue(f"can't write {path}: {error.strerror or error}") from error
    return list(written)
