"""core.progress: the tick display names the items that finished without coming to anything."""
from __future__ import annotations

from collected import Collected
from evenwhen.core.progress import Progress


def test_progress_shows_the_items_missed_by_the_name_it_is_given():
    told = Collected()
    prog = Progress(3, "conversations", told, missed_as="not played", min_interval=0.0)
    prog.tick()
    prog.tick(missed=1)
    prog.tick()
    assert "3/3 (100%, 1 not played)" in told.statuses()
    # healthy runs stay clean: nothing beside the count
    healthy = Collected()
    prog2 = Progress(1, "x", healthy, missed_as="not played", min_interval=0.0)
    prog2.tick()
    assert "not played" not in healthy.statuses()
