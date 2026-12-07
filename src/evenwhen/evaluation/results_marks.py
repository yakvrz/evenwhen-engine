"""Where a flag sits in a conversation's transcript: the entries and moments it points at, and the
words it marks."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.authoring.conversation import CONVERSATION_SUBJECT
from evenwhen.core.quotes import HEARD_WITHIN
from evenwhen.package.outcomes import CODE
from evenwhen.package.page_labels import CONVERSATION, RECORDING, TRANSCRIPT
from evenwhen.package.transcript import where_quoted

#: The timing values a check reads that are moments of the conversation, by the field read.
_MOMENTS = ("started", "ended", "at")

_Place = tuple[str, Any]

Mark = tuple[int, int, int]


def _seconds(value: Any) -> bool:
    return type(value) in (int, float)


def _moment(flag: Mapping[str, Any], shown: Sequence[Mapping[str, Any]]) -> float | None:
    """The moment the first timing value a check read marks: a start or an end as read, when a
    call was made, the start of a silence or of the first overlap. None where it read none."""
    by_name = {one["name"]: one for one in shown}
    for read in flag.get("reads") or ():
        path, value, subject = read.get("path") or (), read.get("value"), read.get("subject")
        if len(path) != 1 or (subject not in by_name and subject != CONVERSATION_SUBJECT):
            continue
        field = path[0]
        if field in _MOMENTS and _seconds(value):
            return float(value)
        if field == "silence_before" and _seconds(value) and _seconds(
                by_name.get(subject, {}).get("started")):
            return round(by_name[subject]["started"] - value, 3)
        if field == "overlaps" and isinstance(value, list) and value and _seconds(value[0][0]):
            return float(value[0][0])
    return None


def sits(flag: Mapping[str, Any], shown: Sequence[Mapping[str, Any]],
         items: Sequence[tuple[int, str]]) -> tuple[list[_Place], list[Mark]]:
    """Where one flag sits in a transcript: its places, and the words it marks. A check code made
    sits at the first timing value it read. A quote of the conversation sits where its words are,
    and a quote of a recording on the words heard in its span, or at the span's start. A flag on a
    moment the rule's code found sits at each of its events, marking what each said. A quote of
    anything else, and an omission, sits nowhere."""
    if flag.get("decided_by") == CODE:
        moment = _moment(flag, shown)
        return ([("time", moment)] if moment is not None else []), []
    if "moment" in flag:
        names = [one["event"] for one in flag["moment"]["events"]]
        at = [place for place, one in enumerate(shown) if one["name"] in names]
        return ([("entry", place) for place in at],
                [(place, 0, len(str(shown[place]["text"]))) for place in at
                 if "tool" not in shown[place] and str(shown[place].get("text") or "").strip()])
    quote = flag.get("quote") or {}
    words, label = str(quote.get("words") or ""), quote.get("in")
    if label in (CONVERSATION, TRANSCRIPT):
        return where_quoted(words, shown, items)
    if label == RECORDING and "from" in quote:
        start, end = float(quote["from"]), float(quote["to"])
        heard = [(at, str(one["text"])) for at, one in enumerate(shown)
                 if "tool" not in one and one.get("started") is not None
                 and str(one.get("text") or "").strip()
                 and one["started"] <= end + HEARD_WITHIN and one["ended"] >= start - HEARD_WITHIN]
        places, marks = where_quoted(words, shown, heard, calls=False)
        return (places, marks) if places else ([("time", start)], [])
    return [], []


def note_moment(place: _Place, shown: Sequence[Mapping[str, Any]]) -> float | None:
    kind, at = place
    if kind == "time":
        return at
    entry = shown[at]
    return entry.get("started") if entry.get("started") is not None else entry.get("at")
