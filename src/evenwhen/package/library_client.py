"""The library's interface (`package/library.py`) carried as JSON text: a library reached through
calls of a name and a JSON text, whatever carries them (:class:`LibraryClient`), and each such
call answered from a library at the other end (:func:`answered`).

The calls are ``library.listing``, ``library.copied`` and ``library.dry_run``; their JSON is in
`package/library_json.py`. Evenwhen's service answers them, and so does a command for the child
process a package's code is loaded in (`package/child_process.py`).
"""
from __future__ import annotations

from collections.abc import Callable

from evenwhen.package.library import CopyAsked, DryRunAsked, Library, TakenDryRun
from evenwhen.package.library_json import (
    copied_as_json,
    copied_from_json,
    copy_asked_as_json,
    copy_asked_from_json,
    dry_run_as_json,
    dry_run_asked_as_json,
    dry_run_asked_from_json,
    dry_run_from_json,
    listing_as_json,
    listing_from_json,
)
from evenwhen.standards.listed import Listing
from evenwhen.standards.written import Copied, NotCopied

#: What carries a call: its name and its JSON text, to the JSON text of its answer.
Send = Callable[[str, str], str]


class LibraryClient:
    """The library reached through ``send``; its listing is asked once."""

    def __init__(self, send: Send) -> None:
        self._send = send
        self._listing: Listing | None = None

    def listing(self) -> Listing:
        if self._listing is None:
            self._listing = listing_from_json(self._send("library.listing", "{}"))
        return self._listing

    def copied(self, asked: CopyAsked) -> Copied:
        return copied_from_json(self._send("library.copied", copy_asked_as_json(asked)))

    def dry_run(self, asked: DryRunAsked) -> tuple[TakenDryRun, ...]:
        return dry_run_from_json(self._send("library.dry_run", dry_run_asked_as_json(asked)))


def answered(library: Library, call: str, body: str) -> str:
    """The JSON text that answers the call of the library named ``call``, of JSON text
    ``body``."""
    if call == "library.listing":
        return listing_as_json(library.listing())
    if call == "library.copied":
        try:
            return copied_as_json(library.copied(copy_asked_from_json(body)))
        except NotCopied as why:
            return copied_as_json(why)
    if call == "library.dry_run":
        return dry_run_as_json(library.dry_run(dry_run_asked_from_json(body)))
    raise ValueError(f"no such call: {call}")
