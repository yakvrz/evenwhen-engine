"""What a command's caller supplies of Evenwhen's side and the engine reaches while the command
runs, such as the library of standards or the record of a run's calls: the one put in use last."""
from __future__ import annotations

import contextlib
from collections.abc import Iterator
from typing import Generic, TypeVar

from evenwhen.core.refusal import Refusal

T = TypeVar("T")


class Supplied(Generic[T]):
    """One thing a caller supplies, refused with ``missing`` where none is in use."""

    def __init__(self, missing: str) -> None:
        self._held: list[T] = []
        self._missing = missing

    @contextlib.contextmanager
    def used(self, held: T | None) -> Iterator[None]:
        """Reach ``held`` while the block runs; the one reached before where it is None."""
        if held is None:
            yield
            return
        self._held.append(held)
        try:
            yield
        finally:
            self._held.pop()

    def in_use(self) -> T | None:
        """The one in use; None where none is."""
        return self._held[-1] if self._held else None

    def reached(self) -> T:
        """The one in use; refused where none is."""
        if not self._held:
            raise Refusal(self._missing)
        return self._held[-1]
