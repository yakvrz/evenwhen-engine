"""Synthetic episodes, made from a package's schemas: what the load runs every
requirement on before any episode is played.

Together the episodes call every tool in ``TOOLS``, fill every list with at
least two items, and use every value of every ``enum``. Each is recorded as a
played episode is (`package/recorded.py`): its turns, and its snapshots at the
start, after each response and at the end.

**The conversation.** Each episode opens with a message, and a message
follows each response. There is a response for each tool, making one call to
it; then a response making two calls, the first to a ``read_only`` tool where
the package declares one; a response whose call reports an error; a response
calling a tool the package does not declare, reported with an empty result and
no error, as an agent reports a tool the package was not told of; and a
response with no calls.
Every other response says nothing, and the conversation ends on a response
in every other episode and on a message in the rest. In every other episode
each response carries instructions, and in the rest none. An episode made as
long as a run allows holds that many turns, its responses taking those calls
in turn, again and again.

**The values.** A value takes its choices in turn: each value of an
``enum``, true and false, null beside a value where the schema allows it, and
one value otherwise. Every field of an object takes a turn of its own: the
first field the object's, and each other as many turns after it as its place
among the fields, shifted from one run of its choices to the next by an
amount of its own, so two fields, two booleans among them, do not change
only in step. The items of a list take the
turns after the list's own, so a list holds at least as many items as any
field of its items has choices, and at least two. Dates and times move a day
and an hour a turn; numbers step within any bounds the schema sets.

**Intervals.** Two fields of an object of one format, ``date-time``,
``date`` or ``time``, are an interval where the second's name is the
first's with one word turned: ``start`` to ``end``, ``starts`` to ``ends``,
``from`` to ``to`` or ``until``, ``at`` to ``until`` — ``start_at`` and
``end_at``, ``valid_from`` and ``valid_until``. The end comes after the
start. Where ``RECORDS`` holds a ``now`` of format ``date-time``, the
intervals of dates, or of dates and times, in the records hold it, have ended
before it and start after it, in turn.

**Keys.** A string with no format named as a keyed list's key takes that
list's keys, so a call's argument names a record — an argument ``order_id``
is the ``order_id`` of one of the orders — and a record names another; the
list's own items take them in order, so each has a key of its own, and the
items of a list longer than any the records hold take keys past theirs, which
no record holds. Any other
string takes two values of its own, the same for every field of its name,
and then every key the records hold, the first of each list first, so a
reference names a record whatever its name. A call's arguments and result
also take one value the records do not hold, so a lookup by key finds
nothing in some episodes, and a tool's result takes the strings and numbers
its ``succeeded_when`` names, so some of its calls succeed; and in every
other call, a result its ``succeeded_when`` does not hold of is left without
the first field its schema does not require whose absence makes it hold, so
a tool whose success is the absence of a field, such as ``error``, succeeds
in some calls. A key
takes no such string: in every call it names a record, or one the records do
not hold, so a call that succeeds still names a record. A list in a call
whose items hold a field named as a key takes that list's keys in order, as
a keyed list of the records does, so a call that names several records, such
as the items of an order, names records the records hold; and in every other
call the items of each of its lists are alike but for those keys, as a call
that returns several items for one reason is, so code that needs every item
to agree on a value finds them agreeing.

**Spoken episodes.** For a package with a voice endpoint, each episode is
also made as a spoken one, from the same turns, in which either speaker may
speak first and either may speak twice in a row: one response is said before
the message before it, the first in the second and third episode of every
four, so the agent speaks first, in one that ends on a message and in one
that ends on a response, and the second in the rest, so it speaks twice in a
row; either way the counterpart then speaks twice in a row. Each turn is an
utterance two seconds long, the first half a second into the episode, the
silence before each other, in turn, a quarter of a second, nine seconds, or
none, the turn starting half a second before the one before it ends; and
before a speaker's second utterance in a row, no less than the endpoint's
``turn_silence``, which ends an utterance. Where the conversation ends on a
response, that response is the one a spoken episode's calls after the
agent's last utterance make, with no text and no timing
(`package/spoken.py`). A response's calls are made within its utterance, a
tenth of a second apart from a tenth of a second into it, and those of the
response at the end a tenth of a second apart after the last utterance. The
episode ends after its last utterance, by the silence its next turn would
have had before it.

**The records.** The start snapshot is the records at the episode's turn.
After each response with a call that succeeded and could change the records,
they are made again at the next turn: every field may change, and each keyed
list gains an item, or loses the one it gained. There are as many episodes
as any value of a call, or any field outside a list, has choices, and at
least two, so every choice is taken.

**The smallest conversations.** One message and one response, over records whose lists hold
nothing: the response says something and calls nothing, or calls one tool and says nothing. They
show which requirements need nothing more than that to reach the judge (`package/dry_run.py`).
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from types import CodeType
from typing import Any

from evenwhen.authoring.reply import AGENT_SENDER, SIMULATED_USER_SENDER
from evenwhen.authoring.values import plain
from evenwhen.package.spoken import timed

#: What a synthetic call reports where it reports an error.
ERROR = "The tool reported an error."

#: What the operator told the agent, in the synthetic episodes whose
#: responses carry instructions.
INSTRUCTIONS = "The operator's instructions."

#: The moment the synthetic dates and times start from.
_MOMENT = datetime(2026, 1, 5, 9, 30, tzinfo=UTC)


@dataclass(frozen=True)
class Synthetic:
    """One synthetic episode, as an episode is recorded: its turns and its
    snapshots."""

    turns: tuple[dict[str, Any], ...]
    snapshots: tuple[dict[str, Any], ...]
    #: When a spoken episode ended, in seconds from its start.
    ended: float | None = None


class Synthesis:
    """The synthetic values of one package, whose ``TOOLS`` and ``RECORDS``
    are ``tools`` and ``records``, and the strings and numbers each tool's ``succeeded_when``
    names, ``named``, by the tool's name (:func:`named_by`)."""

    def __init__(self, tools: Mapping[str, Mapping[str, Any]],
                 records: Mapping[str, Any], named: Mapping[str, Sequence[Any]]) -> None:
        self.tools = dict(tools)
        self.records = records
        #: The names keyed lists are keyed by, and each one's longest list.
        self.keyed: dict[str, int] = {}
        _keys(records, self.keyed)
        #: The values the records give strings of each name: a keyed list's
        #: keys, one for each item it can hold.
        self.pools: dict[str, list[str]] = {
            name: [f"{name}-{at}" for at in range(1, longest + 2)]
            for name, longest in self.keyed.items()}
        #: Every key the records hold, the first of each keyed list first:
        #: the values any other string takes beside its own.
        self.keys = [pool[at] for at in range(max(map(len, self.pools.values()), default=0))
                     for pool in self.pools.values() if at < len(pool) - 1]
        #: For each tool, the strings and numbers its ``succeeded_when``
        #: names, which its results take beside their own.
        self.named = {name: tuple(named.get(name, ())) for name in self.tools}
        self.undeclared = _unused("undeclared_tool", self.tools)

    def episodes(self, turns: int | None = None) -> tuple[Synthetic, ...]:
        """The synthetic episodes, one for each turn: as many as any value of a
        call, or any field of the records outside a list, has choices, and at
        least two. Where ``turns`` is given, each holds that many turns of the
        agent and the counterpart together."""
        counts = [2, *(_choices(field, self.pools, False, name) for name, field
                       in (self.records.get("properties") or {}).items())]
        for name, declared in self.tools.items():
            result = _choices(declared.get("result"), self.pools, True)
            counts += [_choices(declared.get("arguments"), self.pools, True),
                       result + len(self.named[name])]
        return tuple(self._episode(turn, turns) for turn in range(max(counts)))

    def _episode(self, turn: int, length: int | None) -> Synthetic:
        turns: list[dict[str, Any]] = []
        stage = 0
        snapshots = [self.state(turn, stage)]

        def say() -> None:
            said = sum(1 for one in turns if one["sender"] == SIMULATED_USER_SENDER) + 1
            turns.append({"sender": SIMULATED_USER_SENDER, "text": f"Message {said}.", "calls": []})

        def respond(calls: list[dict[str, Any]]) -> None:
            nonlocal stage
            made = sum(1 for one in turns if one["sender"] == AGENT_SENDER) + 1
            text = f"Response {made}." if (turn + made) % 2 else ""
            turns.append({"sender": AGENT_SENDER, "text": text, "calls": calls,
                          "instructions": INSTRUCTIONS if turn % 2 else ""})
            if any(not call["error"] and call["name"] in self.tools
                   and self.tools[call["name"]].get("read_only") is not True for call in calls):
                stage += 1
            snapshots.append(self.state(turn, stage))

        names = list(self.tools) or [self.undeclared]
        firsts = [name for name in names if self.tools.get(name, {}).get("read_only") is True]
        firsts = firsts or names
        made: list[Callable[[int], list[dict[str, Any]]]] = [
            *(lambda at, name=name, place=place: [self.call(name, turn + place + at)]
              for place, name in enumerate(self.tools)),
            lambda at: [self.call(firsts[(turn + at) % len(firsts)], turn + 1 + at),
                        self.call(names[(turn + 1 + at) % len(names)], turn + 2 + at)],
            *([lambda at: [self.call(names[(turn + at) % len(names)], turn + 3 + at,
                                     failed=True)]] if self.tools else []),
            lambda at: [self.call(self.undeclared, turn + at)],
            lambda at: []]
        if length is None:
            say()
            for response in made:
                respond(response(0))
                if response is not made[-1] or turn % 2:
                    say()
        else:
            for at in range(length):
                if at % 2:
                    respond(made[(at // 2) % len(made)](at // 2 // len(made)))
                else:
                    say()
        snapshots.append(snapshots[-1])
        return Synthetic(tuple(turns), tuple(snapshots))

    def smallest(self, spoken: bool = False) -> tuple[Synthetic, ...]:
        """The smallest conversations, as the module says: the one whose response says something,
        then the one for each tool whose response only calls it, each timed as a call's where
        ``spoken``."""
        emptied = _lists_emptied(self.state(0, 0))

        def made(text: str, calls: list[dict[str, Any]]) -> Synthetic:
            turns: list[dict[str, Any]] = [
                {"sender": SIMULATED_USER_SENDER, "text": "Message 1.", "calls": []},
                {"sender": AGENT_SENDER, "text": text, "calls": calls, "instructions": ""}]
            ended = None
            if spoken:
                timing = timed([{"speaker": SIMULATED_USER_SENDER, "started": 0.5, "ended": 2.5},
                                {"speaker": AGENT_SENDER, "started": 2.75, "ended": 4.75}])
                turns = [{**turn, **{name: at[name] for name in
                                     ("started", "ended", "silence_before", "overlaps")},
                          "calls": _made(turn["calls"], at["started"])}
                         for turn, at in zip(turns, timing, strict=True)]
                ended = 5.0
            return Synthetic(tuple(turns), (emptied, emptied, emptied), ended)

        return (made("Response 1.", []), *(made("", [self.call(name, 0)]) for name in self.tools))

    def spoken(self, turn_silence: float) -> tuple[Synthetic, ...]:
        """The synthetic episodes, each made as a spoken one, as the module
        says, ``turn_silence`` the silence that ends an utterance."""
        made = []
        for at, one in enumerate(self.episodes()):
            turns, ended = _spoken(one.turns, at, turn_silence)
            made.append(Synthetic(turns, one.snapshots, ended))
        return tuple(made)

    def call(self, name: str, turn: int, *, failed: bool = False) -> dict[str, Any]:
        """One call to the tool ``name``, as the agent reports it."""
        declared = self.tools.get(name)
        if declared is None:
            return {"name": name, "arguments": {}, "result": {}, "error": None}
        result = None if failed else self.value(declared.get("result"), name, turn, call=True,
                                                named=self.named[name])
        if turn % 2 and isinstance(result, dict):
            result = _succeeding(result, declared)
        return {"name": name,
                "arguments": self.value(declared.get("arguments"), name, turn, call=True),
                "result": result, "error": ERROR if failed else None}

    def state(self, turn: int, stage: int) -> dict[str, Any]:
        """The records at ``turn``, after ``stage`` changes, their intervals
        placed about ``now`` where they have it."""
        made = self.value(self.records, "", turn + stage, grown=stage % 2 == 1)
        if not isinstance(made, dict):
            return {}
        now = made.get("now")
        if ((self.records.get("properties") or {}).get("now") or {}).get("format") == "date-time" \
                and isinstance(now, str):
            _around(made, self.records, datetime.fromisoformat(now), [0])
        return made

    def value(self, schema: Any, name: str, turn: int, *, call: bool = False,
              grown: bool = False, named: tuple[Any, ...] = ()) -> Any:
        """The value of ``schema`` at ``turn``, as JSON holds it, for a field
        named ``name``: in a call's arguments or result where ``call``, with
        each keyed list holding one item more where ``grown``, and each string
        and number taking the values ``named`` beside its own."""
        if not isinstance(schema, Mapping):
            return self._string(name, turn, call, named=named)
        if "const" in schema:
            return schema["const"]
        if isinstance(schema.get("enum"), list) and schema["enum"]:
            return schema["enum"][turn % len(schema["enum"])]
        branches = schema.get("anyOf") or schema.get("oneOf")
        if isinstance(branches, list) and branches:
            return self.value(branches[turn % len(branches)], name, turn, call=call,
                              grown=grown, named=named)
        kinds = _kinds(schema)
        if "null" in kinds:
            choices = _choices(schema, self.pools, call, name)
            if turn % choices == choices - 1:
                return None
        kinds = [one for one in kinds if one != "null"]
        kind = kinds[turn % len(kinds)] if kinds else ""
        if kind == "object" or (not kind and "properties" in schema):
            fields = schema.get("properties") or {}
            made = {field: self.value(inner, field,
                                      _own_turn(turn, at, _choices(inner, self.pools, call, field)),
                                      call=call, grown=grown, named=named)
                    for at, (field, inner) in enumerate(fields.items())}
            for start, end, spelled in _intervals(fields):
                if isinstance(made[start], str) and isinstance(made[end], str):
                    made[end] = _after(made[start], spelled)
            return made
        if kind == "array" or (not kind and "items" in schema):
            return self._list(schema, name, turn, call, grown, named)
        if kind == "boolean":
            return turn % 2 == 0
        if kind in ("integer", "number"):
            numbers = [one for one in named if isinstance(one, (int, float))
                       and (kind == "number" or isinstance(one, int))]
            made = [*numbers, _number(schema, turn, kind == "integer")]
            return made[turn % len(made)]
        return self._string(name, turn, call, schema.get("format"), named)

    def _list(self, schema: Mapping[str, Any], name: str, turn: int, call: bool,
              grown: bool, named: tuple[Any, ...]) -> list[Any]:
        key = schema.get("key")
        length = _length(schema) + (1 if grown and isinstance(key, str) else 0)
        alike = call and turn % 2 == 1
        made = [self.value(schema.get("items"), name, turn if alike else turn + at, call=call,
                           grown=grown, named=named)
                for at in range(length)]
        keys = ([key] if isinstance(key, str) else
                [field for field in _fields(schema.get("items")) if field in self.pools]
                if call else [])
        for named_by_key in keys:
            if named_by_key not in self.pools:
                continue
            pool = self.pools[named_by_key]
            for at, item in enumerate(made):
                if isinstance(item, dict) and named_by_key in item:
                    item[named_by_key] = (pool[at] if at < len(pool)
                                          else f"{named_by_key}-{at + 1}")
        return made

    def _string(self, name: str, turn: int, call: bool, spelled: Any = None,
                named: tuple[Any, ...] = ()) -> Any:
        if spelled == "date":
            return (_MOMENT.date() + timedelta(days=turn)).isoformat()
        if spelled == "time":
            return time(9 + turn % 8, 30).isoformat()
        if spelled == "date-time":
            return (_MOMENT + timedelta(days=turn, hours=turn)).isoformat()
        if spelled == "duration":
            return plain(timedelta(days=turn % 3, hours=1 + turn % 5))
        if name in self.pools:
            pool = _pool(self.pools, name, call)
        else:
            pool = [*(one for one in named if isinstance(one, str)),
                    *_pool(self.pools, name, call), *self.keys]
        return pool[turn % len(pool)]


#: The silence before each utterance of a synthetic spoken episode, in
#: turn, in seconds; less than none where it starts before the one before
#: it ends.
_SILENCES = (0.25, 9.0, -0.5)


def _spoken(turns: tuple[dict[str, Any], ...], turn: int, turn_silence: float
            ) -> tuple[tuple[dict[str, Any], ...], float]:
    """The turns of synthetic episode ``turn`` as a spoken episode's, one
    response said before the message before it and each turn an utterance
    two seconds long, as the module says, and when it ended."""
    last = turns[-1]["sender"] == AGENT_SENDER
    said = list(turns[:-1] if last else turns)
    responses = [at for at, one in enumerate(said) if one["sender"] == AGENT_SENDER]
    moved = responses[0 if turn % 4 in (1, 2) else 1]
    said[moved - 1:moved + 1] = said[moved], said[moved - 1]
    spoken, ended = [], 0.0
    for at, one in enumerate(said):
        silence = _SILENCES[(turn + at) % len(_SILENCES)]
        if at and one["sender"] == said[at - 1]["sender"]:
            silence = max(silence, turn_silence)
        started = ended + silence if at else 0.5
        spoken.append({"speaker": one["sender"], "started": round(started, 3),
                       "ended": round(started + 2.0, 3)})
        ended = started + 2.0
    held = [{**one, **{name: timing[name] for name in
                       ("started", "ended", "silence_before", "overlaps")},
             "calls": _made(one["calls"], timing["started"])}
            for one, timing in zip(said, timed(spoken), strict=True)]
    if last:
        held.append({**turns[-1], "text": "", "started": None, "ended": None,
                     "silence_before": None, "overlaps": None,
                     "calls": _made(turns[-1]["calls"], ended)})
    after = max(0.0, _SILENCES[(turn + len(said)) % len(_SILENCES)])
    return tuple(held), round(ended + after, 3)


def _succeeding(result: dict[str, Any], tool: Mapping[str, Any]) -> dict[str, Any]:
    """``result`` of ``tool`` without the first field its schema does not require whose absence
    makes its ``succeeded_when`` hold where it does not hold of ``result``; ``result`` as it is
    where none does, or where the tool has no ``succeeded_when``."""
    succeeded = tool.get("succeeded_when")
    if not callable(succeeded) or _holds(succeeded, result):
        return result
    required = set((tool.get("result") or {}).get("required") or ())
    for field in result:
        if field not in required:
            without = {name: value for name, value in result.items() if name != field}
            if _holds(succeeded, without):
                return without
    return result


def _holds(succeeded: Callable[[Any], Any], result: dict[str, Any]) -> bool:
    """Whether ``succeeded`` holds of ``result``; a fault in it is the dry run's to name."""
    try:
        return succeeded(result) is True
    except Exception:
        return False


def _lists_emptied(value: Any) -> Any:
    """``value`` as JSON holds it, with every list in it empty."""
    if isinstance(value, dict):
        return {key: _lists_emptied(one) for key, one in value.items()}
    return [] if isinstance(value, list) else value


def _made(calls: Sequence[dict[str, Any]], since: float) -> list[dict[str, Any]]:
    """``calls``, each made a tenth of a second after the one before it,
    from a tenth of a second after ``since``."""
    return [{**call, "at": round(since + 0.1 * (number + 1), 3)}
            for number, call in enumerate(calls)]


def _own_turn(turn: int, at: int, choices: int) -> int:
    """The turn of the field at place ``at`` of an object at ``turn``, for a
    field of ``choices`` choices: ``at`` turns after the object's, moving a
    turn a turn within each run of ``choices`` turns, so it takes every
    choice in each, and shifted from one run to the next by the digits of the
    run's number the bits of ``at`` pick. The first field keeps the object's
    turn; two others are never only in step, and over enough runs take every
    pair of their choices."""
    run, shift = turn // choices, at
    for bit in range(at.bit_length()):
        if at >> bit & 1:
            shift += run // choices ** bit % choices
    return turn + shift


#: How the name of an interval's end is spelled from its start's, a word of
#: it at a time: ``start``/``end``, ``starts_at``/``ends_at``,
#: ``valid_from``/``valid_to`` or ``valid_until``, ``open_at``/``open_until``.
_ENDS = {"start": ("end",), "starts": ("ends",), "from": ("to", "until"), "at": ("until",)}

#: How far an interval's end comes after its start, by the format of both.
_SPANS = {"date-time": timedelta(days=1, hours=2), "date": timedelta(days=2),
          "time": timedelta(hours=2)}


def _intervals(fields: Mapping[str, Any]) -> list[tuple[str, str, str]]:
    """Each interval among an object's fields, as its start's name, its end's
    and their format: two fields of one date or time format, the end's name
    the start's with one word turned as :data:`_ENDS` says."""
    found = []
    for start, schema in fields.items():
        spelled = schema.get("format") if isinstance(schema, Mapping) else None
        if spelled not in _SPANS:
            continue
        words = start.split("_")
        for place, word in enumerate(words):
            for turned in _ENDS.get(word, ()):
                end = "_".join([*words[:place], turned, *words[place + 1:]])
                if isinstance(fields.get(end), Mapping) and fields[end].get("format") == spelled:
                    found.append((start, end, spelled))
    return found


def _after(start: str, spelled: str) -> str:
    """The end of an interval starting at ``start``, as JSON holds it."""
    if spelled == "time":
        began = datetime.combine(_MOMENT.date(), time.fromisoformat(start))
        return min(began + _SPANS["time"], datetime.combine(began.date(), time.max)
                   ).time().isoformat()
    parse = datetime.fromisoformat if spelled == "date-time" else date.fromisoformat
    return (parse(start) + _SPANS[spelled]).isoformat()


def _around(value: Any, schema: Any, now: datetime, count: list[int]) -> None:
    """Place each interval of dates, or of dates and times, within ``value``,
    as JSON holds it, about ``now``: holding it, ended before it and starting
    after it, in turn, ``count`` counting them."""
    if not isinstance(schema, Mapping):
        return
    if isinstance(value, list):
        for one in value:
            _around(one, schema.get("items"), now, count)
        return
    if not isinstance(value, dict):
        return
    fields = schema.get("properties") or {}
    for start, end, spelled in _intervals(fields):
        if spelled == "time" or not (isinstance(value.get(start), str)
                                     and isinstance(value.get(end), str)):
            continue
        held, span = (now if spelled == "date-time" else now.date()), _SPANS[spelled]
        began = (held - span / 2, held - span * 2, held + span)[count[0] % 3]
        value[start], value[end] = began.isoformat(), (began + span).isoformat()
        count[0] += 1
    for name, inner in fields.items():
        if name in value:
            _around(value[name], inner, now, count)


def _pool(pools: Mapping[str, list[str]], name: str, call: bool) -> list[str]:
    """The values a string named ``name`` takes: the records' where they hold
    any, or two of its own; and in a call, one more the records do not
    hold."""
    spelled = name or "text"
    pool = pools.get(name) or [f"{spelled}-{at}" for at in (1, 2)]
    return [*pool, f"{spelled}-{len(pool) + 1}"] if call else pool


def named_by(tools: Mapping[str, Mapping[str, Any]]) -> dict[str, tuple[Any, ...]]:
    """Each tool of ``tools`` that declares ``succeeded_when``, by its name, in their order, with
    the strings and numbers that function's code names (:func:`_named`)."""
    return {name: _named(tool["succeeded_when"]) for name, tool in tools.items()
            if tool.get("succeeded_when") is not None}


def _named(function: Callable[..., Any] | None) -> tuple[Any, ...]:
    """The strings and numbers a function's code names, its docstring aside."""
    code = getattr(function, "__code__", None)
    found: list[Any] = []
    held = [code] if isinstance(code, CodeType) else []
    while held:
        for constant in held.pop().co_consts:
            if isinstance(constant, CodeType):
                held.append(constant)
            elif (isinstance(constant, (str, int, float)) and not isinstance(constant, bool)
                  and constant != getattr(function, "__doc__", None)):
                found.append(constant)
    return tuple(dict.fromkeys(found))


def _keys(schema: Any, keyed: dict[str, int]) -> None:
    """Every name a list in ``schema`` is keyed by, with the longest such
    list's length."""
    if not isinstance(schema, Mapping):
        return
    key = schema.get("key")
    if isinstance(key, str):
        keyed[key] = max(keyed.get(key, 0), _length(schema))
    for inner in (schema.get("properties") or {}).values():
        _keys(inner, keyed)
    for word in ("items", "additionalProperties"):
        _keys(schema.get(word), keyed)
    for word in ("anyOf", "oneOf", "allOf"):
        for inner in schema.get(word) or ():
            _keys(inner, keyed)


def _fields(schema: Any) -> list[str]:
    """The fields of an object ``schema`` declares; none for any other schema."""
    if not isinstance(schema, Mapping) or not isinstance(schema.get("properties"), Mapping):
        return []
    return list(schema["properties"])


def _kinds(schema: Mapping[str, Any]) -> list[str]:
    declared = schema.get("type")
    if isinstance(declared, str):
        return [declared]
    return [one for one in declared if isinstance(one, str)] if isinstance(declared, list) else []


def _choices(schema: Any, pools: Mapping[str, list[str]], call: bool, name: str = "") -> int:
    """How many values a field named ``name`` of ``schema`` takes in turn, as
    :meth:`Synthesis.value` gives them; an object takes as many as its most
    various field, and a list one."""
    if not isinstance(schema, Mapping) or "const" in schema:
        return 1
    if isinstance(schema.get("enum"), list) and schema["enum"]:
        return len(schema["enum"])
    branches = schema.get("anyOf") or schema.get("oneOf")
    if isinstance(branches, list) and branches:
        return len(branches) * max(_choices(one, pools, call, name) for one in branches)
    kinds = _kinds(schema)
    nulls = 1 if "null" in kinds else 0
    kinds = [one for one in kinds if one != "null"] or (
        ["object"] if "properties" in schema else [])
    each = [1]
    for kind in kinds:
        if kind == "boolean":
            each.append(2)
        elif kind == "object":
            each += [_choices(field, pools, call, spelled)
                     for spelled, field in (schema.get("properties") or {}).items()]
        elif kind == "string" and "format" not in schema:
            each.append(len(_pool(pools, name, call)))
    return max(len(kinds), 1) * max(each) + nulls


def _length(schema: Mapping[str, Any]) -> int:
    """How many items a list of ``schema`` holds: at least two, and as many as
    its items have choices other than a string's, within the schema's
    bounds."""
    length = max(2, _choices(schema.get("items"), {}, False), int(schema.get("minItems") or 0))
    if isinstance(schema.get("maxItems"), int):
        length = min(length, schema["maxItems"])
    return length


def _number(schema: Mapping[str, Any], turn: int, integer: bool) -> int | float:
    """A number at ``turn``: one of three, within any bounds the schema sets."""
    step = 1 if integer else 0.5
    low = schema.get("minimum")
    if low is None and schema.get("exclusiveMinimum") is not None:
        low = schema["exclusiveMinimum"] + step
    high = schema.get("maximum")
    if high is None and schema.get("exclusiveMaximum") is not None:
        high = schema["exclusiveMaximum"] - step
    place = turn % 3
    if low is not None and high is not None:
        made = low + (high - low) * (place + 1) / 4
    elif low is not None:
        made = low + (place + 1) * 10.5
    elif high is not None:
        made = high - (place + 1) * 10.5
    else:
        made = (place + 1) * 10.5
    return int(made) if integer else float(made)


def _unused(name: str, tools: Mapping[str, Any]) -> str:
    """``name``, or ``name`` numbered, so no tool the package declares has it."""
    made, at = name, 1
    while made in tools:
        at += 1
        made = f"{name}_{at}"
    return made
