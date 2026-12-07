"""Whether a quote stands where a reply says it is quoted from: the one
matching a model's verdict is held to when it is given, and again when a
run's evidence is rechecked.

A quote is found (:func:`quoted_from`) where each fragment of it, under the
one folding (:func:`folded_text`), stands within one of the texts it is
said to be quoted from, beginning and ending where a word does, and is shown
on the words it was found in (:func:`quoted_at`, :func:`words_at`). A quote
of a spoken episode's recording is a span of it and the words heard there
(:func:`heard_in`). The label a reply names a quote under is matched by
:func:`folded_label`. The check is existence: whether the quote shows what a
verdict claims is the model's reading; what code can make inexpressible is a
verdict that points at nothing.

A quote of the episode's turns may carry the page's own layout of them:
the line heading a turn, which says who wrote or spoke to whom and, on a
call, when, and a span of time on its own. Given the words the page names
the agent and the counterpart by (:func:`page_names`), that layout
separates fragments as a gap does (:func:`_fragments`), so a quote copied
across two turns with their headings is found where the words of each turn
are, in order. The layout is never itself the evidence: each fragment is
still found word for word.

A quote of the episode's turns, its conversation, its transcript or its
recording, lies in the turns of the agent, of the counterpart, or of
neither (:func:`whose_turn`): where the page writes the words, under the
line naming who wrote, said or called, or, of a recording, whose words are
heard in its span.

An exported record carries this file beside its ``check.py``, which finds
each quote with it as the judging did (`cli/export.py`): it imports nothing
but Python's standard library, and must not.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

#: What the ``<`` of one of a page's own tags is written as where a text in
#: the evidence holds one, so no text can open or close a tag of the page.
TAG_ESCAPE = "&lt;"


@dataclass(frozen=True)
class Quote:
    """The words a verdict or its readings rest on, and the label of what the
    reply says they are quoted from, or
    :data:`~evenwhen.core.contracts.THE_REQUIREMENT`; and, for a quote of a
    recording, its ``span``, ``(from, to)`` in seconds from its start, None
    for every other quote."""

    words: str
    label: str
    span: "tuple[float, float] | None" = None


class _QuoteFold(dict):
    """The characters folded before a comparison, as a table
    :meth:`str.translate` reads.

    Unicode punctuation a model normalizes when copying text folds to its
    plain form, so a comparison is about the existence of the text, not about
    glyph fidelity. A format character (Unicode category Cf: a zero-width
    space, joiner or non-joiner, a word joiner, a byte order mark, a soft
    hyphen) is dropped, joining what it stood between: it draws nothing, so a
    reader copying the text never sees it, and one inside a word does not
    break the word. Every other character is itself."""

    def __missing__(self, code: int) -> "int | None":
        folded = None if unicodedata.category(chr(code)) == "Cf" else code
        self[code] = folded
        return folded


# Whitespace is removed entirely, not collapsed: a text whose own spacing is
# irregular (a space before the period) gets quoted with normal spacing, and a
# collapse-only fold false-rejects it.
_QUOTE_FOLD = _QuoteFold(str.maketrans({
    "‘": "'", "’": "'", "“": '"', "”": '"',
    "–": "-", "—": "-", " ": " ",
}))
# A JSON escape is layout, not content. The judged text is whatever the agent's
# API carried, and an agent answering with a raw
# ``{"message": "..."}`` envelope carries its line breaks as the two characters
# ``\`` ``n``: the break a reader sees is not in the string. A span copied
# across such a break would have to reproduce the escape to match byte for
# byte, so the two-character forms fold to what they stand for. The page's
# tag escape is layout of the page's alike (:data:`TAG_ESCAPE`): a model
# quoting a text that holds one of the page's tags copies it as the page
# shows it.
_ESCAPE_FOLD = ((r"\n", " "), (r"\r", " "), (r"\t", " "), (r"\"", '"'), (TAG_ESCAPE, "<"))


def folded_text(text: str) -> str:
    """One text as every comparison against authored words reads it: in
    Unicode's composed form (`NFC`), whitespace and format characters dropped,
    quotes, escapes and the page's tag escape folded, case folded. There is one folding in this
    system, so "said exactly this" and "carries this" cannot disagree about a
    smart quote, a line wrap, a zero-width space or an accent written as a
    letter and a combining mark, none of which changes what a text says."""
    return "".join(_folded_words(text))


def _folded_words(text: str) -> list[str]:
    """A text's words under the folding, in order: what :func:`folded_text`
    joins, kept apart so a caller can tell where each word begins."""
    text = unicodedata.normalize("NFC", text)
    for escape, stands_for in _ESCAPE_FOLD:
        text = text.replace(escape, stands_for)
    return [unicodedata.normalize("NFC", word.casefold())
            for word in text.translate(_QUOTE_FOLD).split()]


_LETTER, _DIGIT, _OTHER = range(3)

#: The scripts written without spaces between their words, by the start of
#: their characters' Unicode names, case folded: Chinese, Japanese, Thai,
#: Lao, Khmer, Burmese and the like. Each letter of them is a word of its own
#: as a quote's edges read it, since nothing in the text marks where a word
#: of them ends.
_UNSPACED_SCRIPTS = (
    "cjk ", "ideographic ", "hiragana ", "katakana", "halfwidth katakana ", "bopomofo ",
    "yi syllable ", "thai ", "lao ", "khmer ", "myanmar ", "tai tham ", "tai le ",
    "new tai lue ", "javanese ", "balinese ",
)


def _kind_of(char: str) -> int:
    """What a character is, as a word's edge reads it: a letter, a digit, or
    anything else."""
    return _LETTER if char.isalpha() else _DIGIT if char.isdigit() else _OTHER


def _unspaced(char: str) -> bool:
    """Whether a character is a letter of a script written without spaces
    between its words."""
    return char.isalpha() and unicodedata.name(char, "").casefold().startswith(
        _UNSPACED_SCRIPTS)


def _a_mark(char: str) -> bool:
    """Whether a character is a combining mark, which belongs to the
    character before it: an accent, a vowel sign, a tone mark."""
    return unicodedata.category(char).startswith("M")


#: Where an excerpt skips part of the text it quotes: an ellipsis, bare or
#: bracketed, and a line break.
_GAP = re.compile(r"[\[(]\s*(?:\.{3,}|…)\s*[\])]|\.{3,}|…|[\r\n]")


#: A span of time as a page writes it on a call, ``(0:03.20–0:07.94)``.
_SPAN = r"\(\s*\d+:\d{2}(?:\.\d+)?\s*[-–—]\s*\d+:\d{2}(?:\.\d+)?\s*\)"


@lru_cache(maxsize=64)
def _layout(agent: str, counterpart: str) -> "re.Pattern[str]":
    """The page's layout of an episode's turns, as a quote may carry it,
    ``agent`` and ``counterpart`` the words the page names the two by: the
    line heading a turn, ``The customer wrote to the desk:`` or ``The desk
    said to the customer (1:01.84–1:10.62), while the customer was speaking
    (1:08.80–1:10.18):``, in either case and with or without its times; and
    a span of time on its own, ``(0:22.30–0:25.22)``."""
    names = [r"\s+".join(re.escape(word) for word in name.split())
             for name in (agent, counterpart) if name.split()]
    if len(names) < 2:
        return re.compile(_SPAN)
    one, other = names
    either = f"(?:{one}|{other})"
    pair = rf"(?:{one}\s+(?:said|wrote)\s+to\s+{other}|{other}\s+(?:said|wrote)\s+to\s+{one})"
    overlapping = rf"\s*,\s*while\s+{either}\s+was\s+speaking(?:\s*(?:,\s*and|,|and)?\s*{_SPAN})+"
    unheard = r"\s*,\s*and\s+no\s+words\s+of\s+it\s+were\s+heard"
    heading = rf"{pair}(?:\s*{_SPAN})?(?:{overlapping})?(?:{unheard})?\s*[:.]?"
    return re.compile(rf"{heading}|{_SPAN}", re.IGNORECASE)


def _fragments(excerpt: str, names: "tuple[str, str] | None" = None) -> list[str]:
    """The fragments an excerpt is quoted in: its text between the gaps it
    marks, an ellipsis or a line break, and, where ``names`` are given, the
    words a page names the agent and the counterpart by, between the page's
    own layout of the turns it carries (:func:`_layout`). Those are the marks
    a reader skipping part of a passage writes, and a line break is also
    where a list or a paragraph breaks, so a quote joining two items of one
    list splits there; a turn's heading or its times stand between what two
    turns said. A gap nothing marks is not taken for one: words joined
    without a mark cannot be told from a paraphrase, and reading every word
    as a fragment of its own would find any excerpt whose words recur in
    order in a long result. A line of marks alone, such as a table's
    separator row, points at nothing a reader could find, so it is no
    fragment where the excerpt has words."""
    pieces = _layout(*names).split(excerpt) if names is not None else [excerpt]
    parts = [one for piece in pieces for one in _GAP.split(piece) if one.strip()]
    return [one for one in parts if any(char.isalnum() for char in one)] or parts


@lru_cache(maxsize=1024)
def _quotable(text: str) -> tuple[str, frozenset[int], tuple[bool, ...]]:
    """A text folded; the places in the folded text where a word of it
    begins or ends: between two of its words, wherever a letter meets
    anything but a letter or a digit anything but a digit, on either side of
    anything that is neither, and on either side of each letter of a script
    written without spaces, but never before a combining mark, which belongs
    to the character it follows; and, for each folded character, whether a
    quote can point at it: a letter or a digit, or any character of a text
    with no letter or digit (``[]``, ``"?"``, an emoji), which is one word and
    quoted whole or not at all. A text is checked against once per answer, so
    it is folded once."""
    words = _folded_words(text)
    folded = "".join(words)
    edges = {0}
    at = 0
    for word in words:
        at += len(word)
        edges.add(at)
    empty = not any(char.isalnum() for char in folded)
    content = [empty or char.isalnum() for char in folded]
    sealed = set(range(1, len(folded))) if empty else set()
    kinds: list[tuple[int, bool]] = []
    for i, char in enumerate(folded):
        joined = i > 0 and i not in edges and _a_mark(char)
        kinds.append(kinds[-1] if joined else (_kind_of(char), _unspaced(char)))
        if i and not joined and (kinds[-2][1] or kinds[-1][1]
                                 or not kinds[-2][0] == kinds[-1][0] != _OTHER):
            edges.add(i)
    return folded, frozenset(edges - sealed), tuple(content)


def quoted_from(excerpt: str, items: Sequence[str],
                names: "tuple[str, str] | None" = None) -> "tuple[int, ...] | None":
    """Where ``excerpt`` is quoted from among ``items``, in their order: the
    places of the items its fragments are found in (:func:`quoted_at`); None
    where it is not quoted from them."""
    found = quoted_at(excerpt, items, names)
    return None if found is None else tuple(dict.fromkeys(item for item, _, _ in found))


def quoted_at(excerpt: str, items: Sequence[str], names: "tuple[str, str] | None" = None
              ) -> "list[tuple[int, int, int]] | None":
    """Where each fragment of ``excerpt`` is quoted from among ``items``, in
    their order: the place of the item it is found in, and where it begins
    and ends in the item's folded text (:func:`folded_text`), each fragment
    within one item and after the one before it; None where it is not quoted
    from them. A fragment never runs from one item into the next: the words
    either side of the line between two messages are no one's words. Where
    ``names`` are given, the words a page names the agent and the
    counterpart by, the page's layout of the turns the excerpt carries
    separates its fragments (:func:`_fragments`).

    A fragment is found in an item under the one folding, beginning and
    ending where a word of it does, and pointing at a letter or a digit of
    it, or at a text with none whole. The word is the least a fragment can
    point with: a fragment of a word ("cancel" out of "cancelled") points at
    nothing a reader could find. A run of letters and a run of digits are
    words of their own, so the date out of a moment written whole is a quote,
    and in a script written without spaces between its words, each letter
    is, so a phrase out of a sentence of Chinese, Japanese or Thai is one. An
    excerpt that is nothing but a gap's marks is one fragment, quoting a
    text that is those marks. Punctuation a fragment adds at either end,
    which the item does not have there, is folded away: a model copying a
    list item closes it with a period, or wraps a phrase in quotation marks,
    and the words it quotes are the item's."""
    parts = _fragments(excerpt, names) or ([excerpt] if excerpt.strip() else [])
    if not parts:
        return None
    held: list[tuple[int, int, int]] = []
    item, at = 0, 0
    for part in parts:
        wanted = folded_text(part)
        while item < len(items):
            quotable = _quotable(items[item])
            found = _found(wanted, quotable, at)
            if found is None:
                found = _found(_without_edge_punctuation(wanted), quotable, at)
            if found is not None:
                held.append((item, *found))
                at = found[1]
                break
            item, at = item + 1, 0
        else:
            return None
    return held


def _without_edge_punctuation(wanted: str) -> str:
    """A folded fragment without the run of marks, anything but a letter or
    a digit, at either of its ends."""
    start, end = 0, len(wanted)
    while start < end and not wanted[start].isalnum():
        start += 1
    while end > start and not wanted[end - 1].isalnum():
        end -= 1
    return wanted[start:end]


def _found(wanted: str, quotable: tuple[str, frozenset[int], tuple[bool, ...]],
           at: int) -> "tuple[int, int] | None":
    """Where the first quote of ``wanted`` at or after ``at`` begins and
    ends, or None where there is none. The earliest end leaves the most room
    for the fragments after it."""
    if not wanted:
        return None
    folded, edges, content = quotable
    start = folded.find(wanted, at)
    while start >= 0:
        end = start + len(wanted)
        if start in edges and end in edges and any(content[start:end]):
            return start, end
        start = folded.find(wanted, start + 1)
    return None


def words_at(text: str, start: int, end: int) -> "tuple[int, int] | None":
    """Where in ``text`` the words stand that its folded text holds from
    ``start`` to ``end`` (:func:`quoted_at`): from the beginning of the first
    of them to the end of the last, its words as whitespace separates them,
    so a quote is shown on the words it was found in, whole. None where the
    span holds no word."""
    covered: list[tuple[int, int]] = []
    reached = 0
    for word in re.finditer(r"\S+", text):
        length = len(folded_text(word.group()))
        if length and reached < end and start < reached + length:
            covered.append(word.span())
        reached += length
    if not covered:
        return None
    return covered[0][0], covered[-1][1]


def folded_label(label: str) -> str:
    """A label as a reply's naming of it is matched against: case and spacing
    aside, and any quotation marks around it."""
    return " ".join(label.strip().strip("\"'").split()).casefold()


#: How far either side of a recording quote's span the words it quotes are
#: looked for, in seconds: a word is heard in the span where its midpoint
#: lies within the span widened so.
HEARD_WITHIN = 0.5


def heard_in(words: str, span: "tuple[float, float]", transcript: Sequence[Mapping[str, Any]],
             seconds: float) -> bool:
    """Whether a quote of a recording ``seconds`` long stands: its ``span``,
    ``(from, to)``, lies within the recording, and ``words`` are found, as a
    quote is (:func:`quoted_from`), among the ``transcript``'s words, each
    ``{"speaker", "text", "started", "ended"}``, whose midpoints lie in the
    span widened by :data:`HEARD_WITHIN` each side, each speaker's words read
    as one text."""
    start, end = span
    if not 0 <= start <= end <= seconds or not words.strip():
        return False
    heard: dict[str, list[str]] = {}
    for word in transcript:
        middle = (word["started"] + word["ended"]) / 2
        if start - HEARD_WITHIN <= middle <= end + HEARD_WITHIN:
            heard.setdefault(str(word["speaker"]), []).append(str(word["text"]))
    return quoted_from(words, [" ".join(one) for one in heard.values()]) is not None


#: The senders of an episode's turns, as its row names them.
AGENT, COUNTERPART = "agent", "counterpart"

#: The labels a page gives an episode's turns under, folded: its
#: conversation in writing, its transcript, and its recording.
CONVERSATION, TRANSCRIPT, RECORDING = "the conversation", "the transcript", "the recording"

_GIVEN = re.compile(r'<given label="([^"]*)">\n(.*?)\n</given>', re.S)
_NAMED = re.compile(r'<parties agent="([^"]*)" person="([^"]*)"/>')


def page_names(user: str) -> "tuple[str, str] | None":
    """The words a page whose user message is ``user`` names the agent and
    the counterpart by, in its ``<parties>`` line; None where it has none."""
    named = _NAMED.search(user)
    if named is None:
        return None
    return _unattributed(named.group(1)), _unattributed(named.group(2))


def of_a_turn(label: str) -> bool:
    """Whether a quote under ``label`` is of the episode's turns: its
    conversation, its transcript or its recording."""
    return folded_label(label) in (CONVERSATION, TRANSCRIPT, RECORDING)


def whose_turn(words: str, label: str, span: "tuple[float, float] | None", user: str,
               transcript: Sequence[Mapping[str, Any]], seconds: float) -> "str | None":
    """Whose turn the ``words`` of a quote of the episode's turns lie in,
    :data:`AGENT`, :data:`COUNTERPART`, or None for neither: of the
    recording, ``seconds`` long, whose words of the ``transcript`` they are
    heard among in its ``span`` (:func:`heard_from`); of the conversation or
    the transcript, where the page whose user message is ``user`` writes
    them (:func:`said_by`)."""
    if folded_label(label) == RECORDING:
        return heard_from(words, span, transcript, seconds) if span is not None else None
    return said_by(words, label, user)


def heard_from(words: str, span: "tuple[float, float]",
               transcript: Sequence[Mapping[str, Any]], seconds: float) -> "str | None":
    """Whose words a quote of a recording ``seconds`` long rests on:
    :data:`AGENT` where they are heard in its ``span`` among the agent's
    words of the ``transcript`` (:func:`heard_in`), :data:`COUNTERPART`
    where among the counterpart's, and None where among neither's alone."""
    for side in (AGENT, COUNTERPART):
        if heard_in(words, span, [one for one in transcript if one.get("speaker") == side],
                    seconds):
            return side
    return None


def said_by(words: str, label: str, user: str) -> "str | None":
    """Whose turns the words of a quote of a page's conversation or
    transcript lie in, ``user`` the page's user message, which names the
    agent and the counterpart: :data:`AGENT` where each fragment of
    them is found in the agent's turns, what it wrote or said, each call it
    made with what the call returned, and the heading of each of its turns;
    :data:`COUNTERPART` where in the counterpart's; and None where in
    neither's alone, as in what the page says of the operator's instructions
    changing. A turn is what the page writes from a line that opens with its
    sender's name, after a blank line or the start, up to the next such line
    that opens with no one's turn, so the line closing the conversation that
    says one of the two ended it is that one's. The page's layout of the
    turns a quote carries separates its fragments (:func:`quoted_from`), so a
    quote of two turns of different senders lies in neither's alone."""
    names = page_names(user)
    if names is None:
        return None
    named = sorted(((AGENT, names[0]), (COUNTERPART, names[1])),
                   key=lambda one: -len(one[1]))
    texts: dict[str, list[str]] = {AGENT: [], COUNTERPART: []}
    for given, text in _GIVEN.findall(user):
        if folded_label(_unattributed(given)) != folded_label(label):
            continue
        side = None
        for chunk in text.split("\n\n"):
            if not chunk.strip() or chunk[:1].isspace():
                # A text's own blank line: the turn before goes on.
                if side is not None:
                    texts[side][-1] += f"\n\n{chunk}"
                continue
            side = next((who for who, name in named
                         if chunk.startswith(f"{name[:1].upper()}{name[1:]} ")), None)
            if side is not None:
                texts[side].append(chunk)
        break
    for side in (AGENT, COUNTERPART):
        if texts[side] and quoted_from(words, texts[side], names) is not None:
            return side
    return None


def _unattributed(value: str) -> str:
    """A value as one of the page's tags holds it, read back."""
    return value.replace("&lt;", "<").replace("&quot;", '"').replace("&amp;", "&")
