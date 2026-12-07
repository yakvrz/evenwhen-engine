"""An episode's transcript: its messages, responses and calls in order, each
under the name a check's record gives it, and where a quote of the
conversation sits in it."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER
from evenwhen.authoring.values import NOTHING, written
from evenwhen.core.quotes import quoted_at, quoted_from, words_at


def transcript(turns: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """An episode's messages, responses and calls in order, each under the
    name a check's record gives it — ``message 2``, ``call 3``, ``response
    1`` — a response's calls before its text, and on a spoken episode each
    message and response with when it was spoken, and each call with when it
    was made, ``at``. The counterpart's stop is no message, and is not
    shown."""
    counted = {"message": 0, "response": 0, "call": 0}
    shown: list[dict[str, Any]] = []
    for turn in turns:
        if turn.get("status") != "accepted":
            continue
        if turn.get("sender") != AGENT_SENDER:
            if isinstance(turn.get("text"), str):
                counted["message"] += 1
                shown.append({"name": f"message {counted['message']}", "text": turn["text"],
                              **_spoken_at(turn)})
            continue
        counted["response"] += 1
        for call in turn.get("calls") or ():
            counted["call"] += 1
            shown.append({"name": f"call {counted['call']}", "tool": call.get("name"),
                          "arguments": call.get("arguments"), "result": call.get("result"),
                          "error": call.get("error"),
                          **({"at": call["at"]} if call.get("at") is not None else {})})
        shown.append({"name": f"response {counted['response']}",
                      "text": turn.get("text") or "", **_spoken_at(turn)})
    return shown


def quotable_texts(shown: Sequence[Mapping[str, Any]]) -> list[tuple[int, str]]:
    """The texts of a transcript a quote of the conversation can be found in, each by its place:
    what each message and response said, and each line of what a tool returned, as a prompt writes
    it, and the error it reported."""
    items: list[tuple[int, str]] = []
    for at, one in enumerate(shown):
        if "tool" not in one:
            if str(one.get("text") or "").strip():
                items.append((at, str(one["text"])))
            continue
        returned = written(one.get("result")) if one.get("result") is not None else NOTHING
        if returned != NOTHING:
            items += [(at, line) for line in returned.splitlines() if line.strip()]
        if one.get("error"):
            items.append((at, str(one["error"])))
    return items


def _values(arguments: Any) -> list[str]:
    """Each value of a call's arguments that's no record or list, as a prompt writes it."""
    if not isinstance(arguments, Mapping):
        return []
    return [" ".join(value.split()) if isinstance(value, str) else json.dumps(value)
            for value in arguments.values()
            if not isinstance(value, (Mapping, list)) and str(value).strip()]


def _named_call(words: str, shown: Sequence[Mapping[str, Any]]) -> int | None:
    """The call a quote of a call's own line names: the first whose tool's name it has, of those
    the first whose every argument value it has too. A prompt writes that line, and the run
    keeps no text of it, so this is how such a quote is placed."""
    named = [at for at, one in enumerate(shown)
             if one.get("tool") and quoted_from(str(one["tool"]), [words]) is not None]
    whole = [at for at in named
             if all(quoted_from(value, [words]) is not None
                    for value in _values(shown[at].get("arguments")))]
    return (whole or named or [None])[0]


def where_quoted(words: str, shown: Sequence[Mapping[str, Any]], items: Sequence[tuple[int, str]],
                 *, calls: bool = True
                 ) -> tuple[list[tuple[str, int]], list[tuple[int, int, int]]]:
    """Where a quote sits: at the entry its first fragment is found in, each fragment of what was
    said marked; or, where ``calls`` and it's found in none, at the call it names."""
    found = quoted_at(words, [text for _, text in items])
    if found is None:
        named = _named_call(words, shown) if calls else None
        return ([("entry", named)] if named is not None else []), []
    marks = []
    for item, start, end in found:
        at, text = items[item]
        span = words_at(text, start, end) if "tool" not in shown[at] else None
        if span is not None:
            marks.append((at, *span))
    return [("entry", items[found[0][0]][0])], marks


def _spoken_at(turn: Mapping[str, Any]) -> dict[str, Any]:
    """When a turn of a spoken episode was spoken, where it is an
    utterance; nothing otherwise."""
    if turn.get("started") is None:
        return {}
    return {"started": turn["started"], "ended": turn["ended"]}
