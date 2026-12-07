"""A document built once and written twice: as Markdown, and as one HTML page.

The results report (`evaluation/results.py`) says everything once, as the blocks here. Each
renderer turns a block into its own markup and adds no wording, so the two files read the same
in the same order. The HTML page carries its own style and script and reaches no network. Text
that came from a run is escaped by both renderers, and Markdown a person or a coding agent wrote
(:class:`Written`) has its raw HTML escaped and its links limited to the web, mail and the page
itself, since the page runs in a browser.
"""
from __future__ import annotations

import html
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from xml.etree import ElementTree

import markdown

from evenwhen.package.spoken import clock

# -- the words inside a block -------------------------------------------------------------------


@dataclass(frozen=True)
class Code:
    """An identifier or a command."""

    text: str


@dataclass(frozen=True)
class Strong:
    text: str


@dataclass(frozen=True)
class Muted:
    """Text set back from what is around it."""

    parts: Words


@dataclass(frozen=True)
class Opens:
    """A link to one conversation's transcript."""

    text: str
    conversation: str


@dataclass(frozen=True)
class Break:
    """A line break within a table cell."""


Word = str | Code | Strong | Muted | Opens | Break
Words = str | Sequence[Word]

# -- the blocks ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Heading:
    level: int
    words: Words


@dataclass(frozen=True)
class Para:
    words: Words


@dataclass(frozen=True)
class Caption:
    """What a table or figure shows, under its label."""

    label: str
    words: Words


@dataclass(frozen=True)
class Items:
    items: Sequence[Words]


@dataclass(frozen=True)
class Column:
    """A table's column: ``numeric`` is right-aligned, and ``name`` holds identifiers, which need
    room to break between their words."""

    label: str
    numeric: bool = False
    name: bool = False


@dataclass(frozen=True)
class Table:
    columns: Sequence[Column]
    rows: Sequence[Sequence[Words]]


@dataclass(frozen=True)
class Fields:
    """Labelled facts, a row each."""

    title: str
    rows: Sequence[tuple[str, Words]]


@dataclass(frozen=True)
class Series:
    """One side of a figure's comparison, by the name of the colour token it is drawn in."""

    label: str
    token: str


@dataclass(frozen=True)
class Point:
    """One rule's rate on one side: its flags, what they are over, and the interval's bounds."""

    flags: int
    of: int
    lower: float
    upper: float

    @property
    def rate(self) -> float:
        return self.flags / self.of

    @property
    def said(self) -> str:
        return (f"{self.flags} of {self.of} ({self.rate:.0%}, 95% CI {self.lower:.0%} to "
                f"{self.upper:.0%})")


@dataclass(frozen=True)
class Figure:
    """Rates by rule with their intervals: a chart in the page, a table in Markdown."""

    series: Sequence[Series]
    rows: Sequence[tuple[str, Sequence[Point | None]]]
    description: str
    note: str


@dataclass(frozen=True)
class Abstract:
    blocks: Sequence[object]


@dataclass(frozen=True)
class Fold:
    """A block a reader opens in the page; a heading and its content in Markdown."""

    level: int
    summary: str
    blocks: Sequence[object]
    opened: bool = False


@dataclass(frozen=True)
class Commands:
    text: str


@dataclass(frozen=True)
class Written:
    """Markdown a person or a coding agent wrote."""

    markdown: str


@dataclass(frozen=True)
class Said:
    """One message of a transcript, ``marks`` the stretches of it a note quotes, each ``(start,
    end, the note's number)``; ``at`` and ``until`` the seconds it was spoken between on a call."""

    who: str
    text: str
    marks: Sequence[tuple[int, int, int]] = ()
    at: float | None = None
    until: float | None = None


@dataclass(frozen=True)
class ToolCall:
    """One tool call: what was sent and what came back, ``at`` when on a call."""

    name: str
    sent: str
    came_back: str
    at: float | None = None


@dataclass(frozen=True)
class Note:
    """One thing a conversation's flags or undecided answers say, under its number; ``at`` the
    moments of the call it points to."""

    number: int | None
    words: Words
    at: Sequence[float] = ()


@dataclass(frozen=True)
class Conversation:
    """One conversation as its transcript shows it. ``audio`` is the page's one-file recording,
    relative to the page; ``tracks`` are the run's own files, relative to the Markdown."""

    key: str
    title: str
    facts: Words
    brief: str
    notes: Sequence[Note]
    entries: Sequence[Said | ToolCall]
    audio: str | None = None
    tracks: Sequence[tuple[str, str]] = ()
    metrics: Table | None = None


@dataclass(frozen=True)
class Transcripts:
    level: int
    heading: str
    conversations: Sequence[Conversation]


@dataclass
class Document:
    """A whole document; ``generator`` is what the page names as having made it."""

    title: str
    byline: str
    blocks: list[object] = field(default_factory=list)
    generator: str = "evenwhen report"


# -- Markdown -----------------------------------------------------------------------------------


def _escaped(text: str) -> str:
    """Text from a run as Markdown shows it literally."""
    text = re.sub(r"([\\`*\[\]])|<(?=[A-Za-z/!?])", lambda one: "\\" + one.group(0), text)
    return re.sub(r"(?<![A-Za-z0-9])_|_(?![A-Za-z0-9])", r"\\_", text)


def _code_span(text: str) -> str:
    """Text as a Markdown code span, its fence longer than any run of backticks in it."""
    longest = max((len(one) for one in re.findall(r"`+", text)), default=0)
    fence = "`" * (longest + 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def _flat(words: Words) -> list[Word]:
    return [words] if isinstance(words, str) else list(words)


def _md_parts(words: Words, *, cell: bool) -> str:
    out: list[str] = []
    for word in _flat(words):
        if isinstance(word, str):
            out.append(" ".join(_escaped(word).split("\n")) if cell else _escaped(word))
        elif isinstance(word, Code):
            out.append(_code_span(word.text))
        elif isinstance(word, Strong):
            out.append(f"**{_escaped(word.text)}**")
        elif isinstance(word, Muted):
            out.append(_md_parts(word.parts, cell=cell))
        elif isinstance(word, Opens):
            out.append(f"[{_escaped(word.text)}](#c-{word.conversation})")
        else:
            out.append("<br>" if cell else "  \n")
    return "".join(out)


def _md_words(words: Words, *, cell: bool = False) -> str:
    said = _md_parts(words, cell=cell)
    return said.replace("|", "\\|") if cell else said


def _md_table(columns: Sequence[Column], rows: Sequence[Sequence[Words]]) -> list[str]:
    def line(cells: Sequence[str]) -> str:
        return "| " + " | ".join(cells) + " |"

    return [line([one.label for one in columns]),
            "|" + "|".join("---:" if one.numeric else "---" for one in columns) + "|",
            *(line([_md_words(cell, cell=True) for cell in row]) for row in rows), ""]


def _md_fenced(text: str, info: str = "") -> list[str]:
    longest = max((len(one) for one in re.findall(r"`{3,}", text)), default=2)
    fence = "`" * (longest + 1)
    return [f"{fence}{info}", text, fence, ""]


def _md_marked(said: Said) -> str:
    """A message with the stretches its notes quote in bold, each followed by their numbers."""
    pieces = []
    for text, numbers in _stretches(said.text, said.marks):
        if not numbers:
            pieces.append(_escaped(text))
            continue
        tagged = "[" + ", ".join(map(str, numbers)) + "]"
        pieces.append("\n".join(f"**{_escaped(line)}**{tagged}" if line.strip() else line
                                for line in text.split("\n")))
    return "".join(pieces)


def _md_conversation(one: Conversation, level: int) -> list[str]:
    lines = [f'<a id="c-{one.key}"></a>', "", f"{'#' * level} {_code_span(one.title)}", "",
             _md_words(one.facts), ""]
    if one.brief:
        lines += ["**Simulated user's brief**", "", *_quoted(_escaped(one.brief)), ""]
    if one.tracks:
        lines += ["Recording: " + ", ".join(f"[{name}]({path})" for name, path in one.tracks), ""]
    for note in one.notes:
        tag = f"[{note.number}] " if note.number is not None else ""
        times = "".join(f"{clock(at)} " for at in note.at)
        lines += [f"{tag}{times}{_md_words(note.words)}", ""]
    for entry in one.entries:
        when = f"{clock(entry.at)} " if entry.at is not None else ""
        if isinstance(entry, Said):
            lines += [f"**{when}{entry.who}**", "", *_quoted(_md_marked(entry)), ""]
        else:
            lines += [f"{when}Tool call: {_code_span(entry.name)}", "",
                      *_md_fenced(entry.sent, "json"), *_md_fenced(entry.came_back)]
    if one.metrics is not None:
        lines += ["**Quality metrics**", "", *_md_table(one.metrics.columns, one.metrics.rows)]
    return lines


def _quoted(text: str) -> list[str]:
    """Text as a blockquote, a line that would open a heading or a quote kept as words."""
    return [re.sub(r"^(#|>)", r"\\\1", line).join(("> ", "")).rstrip()
            for line in (text or " ").split("\n")]


def _md_figure(figure: Figure) -> list[str]:
    columns = [Column("Rule"), *(Column(one.label) for one in figure.series)]
    rows = [[[Code(rule)], *((point.said if point else "–") for point in points)]
            for rule, points in figure.rows]
    return _md_table(columns, rows)


def _md_block(block: object) -> list[str]:
    if isinstance(block, Heading):
        return [f"{'#' * block.level} {_md_words(block.words)}", ""]
    if isinstance(block, Para):
        return [_md_words(block.words), ""]
    if isinstance(block, Caption):
        return [f"**{block.label}** {_md_words(block.words)}", ""]
    if isinstance(block, Items):
        return [*(f"- {_md_words(one)}" for one in block.items), ""]
    if isinstance(block, Table):
        return _md_table(block.columns, block.rows)
    if isinstance(block, Fields):
        return _md_table([Column(block.title), Column("")],
                         [[label, value] for label, value in block.rows])
    if isinstance(block, Figure):
        return _md_figure(block)
    if isinstance(block, Abstract):
        return [line for one in block.blocks for line in _md_block(one)]
    if isinstance(block, Fold):
        return [f"{'#' * block.level} {block.summary}", "",
                *(line for one in block.blocks for line in _md_block(one))]
    if isinstance(block, Commands):
        return _md_fenced(block.text, "bash")
    if isinstance(block, Written):
        return [block.markdown.strip(), ""]
    if isinstance(block, Transcripts):
        return [f"{'#' * block.level} {block.heading}", "",
                *(line for one in block.conversations
                  for line in _md_conversation(one, block.level + 1))]
    raise TypeError(f"no Markdown for {type(block).__name__}")


def to_markdown(document: Document) -> str:
    """The document as Markdown."""
    lines = [f"# {_escaped(document.title)}", "", _escaped(document.byline), ""]
    for block in document.blocks:
        lines += _md_block(block)
    return "\n".join(lines).rstrip() + "\n"


# -- HTML ---------------------------------------------------------------------------------------


def _esc(text: object) -> str:
    return html.escape(str(text), quote=True)


def _breakable(text: str) -> str:
    """An identifier that may break after each underscore or slash."""
    return re.sub(r"([_/])", r"\1<wbr>", _esc(text))


def _html_words(words: Words) -> str:
    out: list[str] = []
    for word in _flat(words):
        if isinstance(word, str):
            out.append(_esc(word))
        elif isinstance(word, Code):
            out.append(f"<code>{_breakable(word.text)}</code>")
        elif isinstance(word, Strong):
            out.append(f"<strong>{_esc(word.text)}</strong>")
        elif isinstance(word, Muted):
            out.append(f'<span class="muted">{_html_words(word.parts)}</span>')
        elif isinstance(word, Opens):
            out.append(f'<button class="link" data-c="{_esc(word.conversation)}">'
                       f"{_breakable(word.text)}</button>")
        else:
            out.append("<br>")
    return "".join(out)


def _html_table(block: Table) -> str:
    def cls(column: Column) -> str:
        return ' class="n"' if column.numeric else ' class="name"' if column.name else ""

    head = "".join(f"<th{cls(one)}>{_esc(one.label)}</th>" for one in block.columns)
    body = "".join(
        "<tr>" + "".join(f"<td{cls(column)}>{_html_words(cell)}</td>"
                         for column, cell in zip(block.columns, row, strict=False)) + "</tr>"
        for row in block.rows)
    return (f'<div class="wide"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody>'
            "</table></div>")


def _html_fields(block: Fields) -> str:
    rows = "".join(f"<tr><td>{_esc(label)}</td><td>{_html_words(value)}</td></tr>"
                   for label, value in block.rows)
    return f'<div class="wide"><table class="fields"><tbody>{rows}</tbody></table></div>'


#: The chart's frame, in the units of its viewBox: its width, where the rates' scale starts and
#: ends, the space above the first row and the height of a row.
_CHART_WIDTH, _CHART_LEFT, _CHART_RIGHT, _CHART_TOP, _CHART_ROW = 760, 416, 744, 26, 24


def _scale_end(figure: Figure) -> float:
    """Where the rates' scale ends: the next tenth above the highest bound."""
    highest = max((point.upper for _, points in figure.rows for point in points if point),
                  default=0.0)
    return min(1.0, (int(highest * 10) + 1) / 10)


def _html_figure(figure: Figure) -> str:
    end = _scale_end(figure)
    span = _CHART_RIGHT - _CHART_LEFT

    def x(value: float) -> float:
        return _CHART_LEFT + span * min(value, end) / end

    height = _CHART_TOP + _CHART_ROW * len(figure.rows) + 8
    step = 1 if end <= 0.6 else 2
    parts = [f'<svg class="plot" viewBox="0 0 {_CHART_WIDTH} {height}" role="img" '
             f'aria-label="{_esc(figure.description)}">']
    for tenth in range(0, round(end * 10) + 1, step):
        at = x(tenth / 10)
        parts.append(f'<line class="grid" x1="{at:.1f}" x2="{at:.1f}" y1="{_CHART_TOP - 6}" '
                     f'y2="{height - 6}"/><text class="tick" x="{at:.1f}" y="{_CHART_TOP - 11}" '
                     f'text-anchor="middle">{tenth * 10}%</text>')
    count = len(figure.series)
    offsets = [0.0] if count == 1 else [-5.0, 5.0]
    for index, (rule, points) in enumerate(figure.rows):
        y = _CHART_TOP + _CHART_ROW * index + _CHART_ROW / 2
        tip = ". ".join(f"{one.label}: {point.said}"
                        for one, point in zip(figure.series, points, strict=True) if point)
        parts.append(f'<g class="row" data-tip="{_esc(f"{rule}. {tip}.")}"><rect class="hit" '
                     f'x="0" y="{y - _CHART_ROW / 2:.1f}" width="{_CHART_WIDTH}" '
                     f'height="{_CHART_ROW}"/><text class="lab" x="{_CHART_LEFT - 10}" '
                     f'y="{y + 4:.1f}" text-anchor="end">{_esc(rule)}</text>')
        for series, point, offset in zip(figure.series, points, offsets, strict=True):
            if point is None:
                continue
            colour = f"var(--{series.token})"
            parts.append(f'<line class="ci" style="stroke:{colour}" x1="{x(point.lower):.1f}" '
                         f'x2="{x(point.upper):.1f}" y1="{y + offset:.1f}" '
                         f'y2="{y + offset:.1f}"/><circle class="dot" style="fill:{colour}" '
                         f'cx="{x(point.rate):.1f}" cy="{y + offset:.1f}" r="4"/>')
        parts.append("</g>")
    parts.append("</svg>")
    legend = "".join(f'<span><i style="background:var(--{one.token})"></i>{_esc(one.label)}</span>'
                     for one in figure.series)
    return (f'<div class="legend">{legend}<span>{_esc(figure.note)}</span></div>'
            f'<div class="wide">{"".join(parts)}</div>')


class _SafeLinks(markdown.treeprocessors.Treeprocessor):
    """Keeps the page's promises on Markdown it did not write: a link goes to the web, mail or
    this page, and an image, which would reach the network, is shown as its description."""

    def run(self, root: ElementTree.Element) -> None:
        for one in root.iter():
            if one.tag == "a" and not re.match(r"(https?:|mailto:|#)", one.get("href", ""),
                                               re.I):
                one.attrib.pop("href", None)
            if one.tag == "img":
                alt = one.get("alt", "")
                one.attrib.clear()
                one.tag, one.text = "span", alt


def _from_markdown(text: str) -> str:
    converter = markdown.Markdown(extensions=["tables", "fenced_code", "sane_lists"])
    converter.preprocessors.deregister("html_block")
    converter.inlinePatterns.deregister("html")
    converter.treeprocessors.register(_SafeLinks(converter), "safe_links", 0)
    return converter.convert(text)


def _stretches(text: str, marks: Sequence[tuple[int, int, int]]) -> list[tuple[str, list[int]]]:
    """``text`` cut where a mark starts or ends: each stretch and the numbers of the notes that
    quote it."""
    cuts = sorted({0, len(text), *(edge for start, end, _ in marks for edge in (start, end))})
    return [(text[start:end], sorted({number for first, last, number in marks
                                      if first <= start and end <= last}))
            for start, end in pairwise(cuts)]


def _at(seconds: float) -> str:
    return (f'<button class="at" data-at="{seconds:.3f}" aria-label="Play from '
            f'{clock(seconds)}">{clock(seconds)}</button>')


def _html_said(said: Said) -> str:
    text = "".join(
        f'<mark>{_esc(piece)}<sup>{", ".join(map(str, numbers))}</sup></mark>' if numbers
        else _esc(piece) for piece, numbers in _stretches(said.text, said.marks))
    timed = (f' data-from="{said.at}" data-to="{said.until}"' if said.at is not None else "")
    when = _at(said.at) if said.at is not None else ""
    return (f'<div class="msg"{timed}><div class="who">{when}{_esc(said.who)}</div>'
            f'<div class="text">{text}</div></div>')


def _html_call(call: ToolCall) -> str:
    when = _at(call.at) if call.at is not None else ""
    return (f'<details class="tool"><summary>{when}Tool call: <code>{_esc(call.name)}</code>'
            f"</summary><pre>{_esc(call.sent)}\n\n{_esc(call.came_back)}</pre></details>")


def _html_note(note: Note) -> str:
    tag = f"<sup>{note.number}</sup> " if note.number is not None else ""
    times = "".join(_at(at) for at in note.at)
    return f'<p class="flagnote">{tag}{times}{_html_words(note.words)}</p>'


def _html_conversation(one: Conversation) -> str:
    audio = (f'<audio controls preload="metadata" src="{_esc(one.audio)}"></audio>'
             if one.audio else "")
    brief = (f"<details class=\"tool\"><summary>Simulated user's brief</summary>"
             f'<div class="text">{_esc(one.brief)}</div></details>' if one.brief else "")
    metrics = (f"<h3>Quality metrics</h3>{_html_table(one.metrics)}"
               if one.metrics is not None else "")
    entries = "".join(_html_said(entry) if isinstance(entry, Said) else _html_call(entry)
                      for entry in one.entries)
    return (f'<template id="c-{_esc(one.key)}"><h2><code>{_esc(one.title)}</code></h2>'
            f'<p class="muted">{_html_words(one.facts)}</p>{audio}{brief}'
            f'{"".join(_html_note(note) for note in one.notes)}{entries}{metrics}</template>')


def _html_block(block: object) -> str:
    if isinstance(block, Heading):
        return f"<h{block.level}>{_html_words(block.words)}</h{block.level}>"
    if isinstance(block, Para):
        return f"<p>{_html_words(block.words)}</p>"
    if isinstance(block, Caption):
        return f'<p class="cap"><b>{_esc(block.label)}</b> {_html_words(block.words)}</p>'
    if isinstance(block, Items):
        return "<ul>" + "".join(f"<li>{_html_words(one)}</li>" for one in block.items) + "</ul>"
    if isinstance(block, Table):
        return _html_table(block)
    if isinstance(block, Fields):
        return _html_fields(block)
    if isinstance(block, Figure):
        return _html_figure(block)
    if isinstance(block, Abstract):
        return ('<section class="abstract">' + "".join(_html_block(one) for one in block.blocks)
                + "</section>")
    if isinstance(block, Fold):
        return (f"<details{' open' if block.opened else ''}><summary>{_esc(block.summary)}"
                "</summary>"
                + "".join(_html_block(one) for one in block.blocks) + "</details>")
    if isinstance(block, Commands):
        return f"<pre>{_esc(block.text)}</pre>"
    if isinstance(block, Written):
        return f'<div class="written">{_from_markdown(block.markdown)}</div>'
    if isinstance(block, Transcripts):
        return ""
    raise TypeError(f"no HTML for {type(block).__name__}")


def to_html(document: Document) -> str:
    """The document as one page, which needs nothing but a browser. Transcripts open in a dialog,
    so they stand outside the reading column."""
    body = "".join(_html_block(one) for one in document.blocks)
    templates = "".join(_html_conversation(conversation) for block in document.blocks
                        if isinstance(block, Transcripts)
                        for conversation in block.conversations)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="{_esc(document.generator)}">
<title>{_esc(document.title)}</title>
<style>{_STYLE}</style>
</head>
<body>
<main class="report">
<h1>{_esc(document.title)}</h1>
<p class="byline">{_esc(document.byline)}</p>
{body}
</main>
<div id="tip" hidden></div>
<dialog id="conv" aria-label="Conversation">
<div class="close"><button id="closeconv">Close</button></div>
<div id="convbody"></div>
</dialog>
{templates}
<script>{_SCRIPT}</script>
</body>
</html>
"""


_STYLE = """
:root {
  --bg: #ffffff; --text: #16191d; --muted: #565d66; --line: #d7dbe0; --grid: #e8eaed;
  --link: #1f64b8; --first: #eb6834; --second: #2a78d6;
  --serif: "Source Serif 4", Georgia, serif;
  --sans: "Source Sans 3", "Helvetica Neue", Arial, sans-serif;
}
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --bg: #15171a; --text: #e8eaed; --muted: #a2a9b2; --line: #363b42; --grid: #2a2e34;
  --link: #7ab2f2; --first: #d95926; --second: #3987e5; color-scheme: dark;
} }
:root[data-theme="dark"] {
  --bg: #15171a; --text: #e8eaed; --muted: #a2a9b2; --line: #363b42; --grid: #2a2e34;
  --link: #7ab2f2; --first: #d95926; --second: #3987e5; color-scheme: dark;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--text); font: 400 17px/1.55 var(--serif); }
.report { max-width: 760px; margin: 0 auto; padding-block: 40px 72px;
  padding-left: max(16px, env(safe-area-inset-left, 0px));
  padding-right: max(16px, env(safe-area-inset-right, 0px)); }
.report > * { min-width: 0; }
h1 { font: 600 30px/1.2 var(--sans); margin: 0 0 8px; text-wrap: balance; }
.byline { font: 400 15px/1.4 var(--sans); color: var(--muted); margin: 0 0 20px; }
h2 { font: 600 21px/1.3 var(--sans); margin: 36px 0 10px; }
h3 { font: 600 17px/1.3 var(--sans); margin: 24px 0 6px; }
h4 { font: 600 15px/1.3 var(--sans); margin: 22px 0 6px; overflow-wrap: anywhere; }
p { margin: 0 0 14px; }
ul, ol { margin: 0 0 14px; padding-left: 22px; }
li { margin-bottom: 6px; }
.abstract { border-top: 1px solid var(--line); border-bottom: 1px solid var(--line);
  padding-block: 16px 4px; margin: 20px 0 8px; }
.wide { overflow-x: auto; margin: 16px 0 6px; }
table { border-collapse: collapse; width: 100%; font: 400 15px/1.35 var(--sans);
  font-variant-numeric: tabular-nums; }
thead th { border-top: 1.5px solid var(--text); border-bottom: 1px solid var(--text);
  font-weight: 600; text-align: left; padding: 6px 12px 6px 0; vertical-align: bottom; }
tbody td { padding: 5px 12px 5px 0; vertical-align: top; overflow-wrap: break-word; }
td.name { min-width: 150px; }
tbody tr:last-child td { border-bottom: 1.5px solid var(--text); }
th.n, td.n { text-align: right; padding-left: 12px; padding-right: 0; }
td.n { white-space: nowrap; }
th.n + th:not(.n), td.n + td:not(.n) { padding-left: 16px; }
.fields td:first-child { font-weight: 600; white-space: nowrap; padding-right: 20px; }
.fields code { overflow-wrap: anywhere; }
.fields tbody tr:first-child td { border-top: 1.5px solid var(--text); }
.cap { font: 400 14px/1.4 var(--sans); color: var(--muted); margin: 6px 0 20px; }
.cap b { font-weight: 600; color: var(--text); }
.muted { color: var(--muted); }
.legend { display: flex; flex-wrap: wrap; gap: 6px 18px; font: 400 14px/1.3 var(--sans);
  margin: 16px 0 0; }
.legend i { display: inline-block; width: 10px; height: 10px; border-radius: 50%;
  margin-right: 6px; }
.plot { display: block; width: 100%; min-width: 700px; height: auto; font-family: var(--sans); }
.plot .grid { stroke: var(--grid); stroke-width: 1; }
.plot .tick { fill: var(--muted); font-size: 12px; }
.plot .lab { fill: var(--text); font-size: 12px; }
.plot .ci { stroke-width: 1.5; }
.plot .dot { stroke: var(--bg); stroke-width: 2; }
.plot .hit { fill: transparent; }
.plot .row:hover .hit { fill: var(--grid); }
#tip { position: fixed; z-index: 5; max-width: 340px; padding: 8px 10px; background: var(--text);
  color: var(--bg); font: 400 13px/1.35 var(--sans); border-radius: 3px; pointer-events: none; }
details { margin: 12px 0; }
summary { cursor: pointer; font: 600 15px/1.4 var(--sans); }
pre { font: 400 13px/1.5 ui-monospace, Menlo, Consolas, monospace; overflow-x: auto;
  white-space: pre-wrap; overflow-wrap: anywhere; margin: 10px 0; }
code { font: 400 0.88em/1.35 ui-monospace, Menlo, Consolas, monospace; overflow-wrap: break-word; }
p code, li code { overflow-wrap: anywhere; }
button.link { background: none; border: 0; padding: 0;
  font: 400 13px/1.35 ui-monospace, Menlo, Consolas, monospace; color: var(--link);
  text-decoration: underline; cursor: pointer; overflow-wrap: break-word; text-align: left; }
button:focus-visible, summary:focus-visible { outline: 2px solid var(--link); outline-offset: 2px; }
.written { overflow-x: auto; }
dialog { width: min(760px, calc(100vw - 32px)); max-height: calc(100vh - 48px);
  background: var(--bg); color: var(--text); border: 1px solid var(--line); border-radius: 4px;
  padding: 0 18px 18px; font: 400 15px/1.45 var(--sans); }
dialog::backdrop { background: rgba(0, 0, 0, .45); }
dialog h2 { margin: 0 0 10px; font-size: 17px; overflow-wrap: anywhere; }
dialog h3 { font-size: 15px; }
dialog audio { display: block; width: 100%; margin: 0 0 12px; }
.close { position: sticky; top: 0; display: flex; justify-content: flex-end;
  background: var(--bg); padding: 10px 0; }
.close button { font: inherit; background: var(--bg); color: var(--text);
  border: 1px solid var(--line); border-radius: 3px; padding: 1px 10px; cursor: pointer; }
.flagnote { border-left: 2px solid var(--first); padding-left: 10px; overflow-wrap: anywhere; }
.msg { padding: 8px 0; border-top: 1px solid var(--line); }
.msg.playing { background: var(--grid); }
.who { font-weight: 600; font-size: 13px; }
.text { white-space: pre-wrap; overflow-wrap: anywhere; }
.tool { margin: 4px 0; }
.tool summary { font: 400 13px/1.4 var(--sans); color: var(--muted); }
.at { font: 400 13px var(--sans); font-variant-numeric: tabular-nums; color: var(--link);
  background: none; border: 0; padding: 0; margin-right: 8px; cursor: pointer;
  text-decoration: underline; }
mark { background: transparent; color: inherit; box-shadow: inset 0 -2px 0 var(--first); }
sup { color: var(--first); font-size: 11px; font-weight: 600; }
"""

_SCRIPT = """
(() => {
  const tip = document.getElementById("tip");
  const place = (event) => {
    const x = Math.min(event.clientX + 14, innerWidth - tip.offsetWidth - 8);
    tip.style.left = Math.max(8, x) + "px";
    tip.style.top = (event.clientY + 14) + "px";
  };
  document.querySelectorAll(".row").forEach((row) => {
    row.addEventListener("pointerenter", (event) => {
      tip.textContent = row.dataset.tip; tip.hidden = false; place(event);
    });
    row.addEventListener("pointermove", place);
    row.addEventListener("pointerleave", () => { tip.hidden = true; });
  });
  const dialog = document.getElementById("conv"), body = document.getElementById("convbody");
  const audio = () => body.querySelector("audio");
  const open = (key) => {
    const template = document.getElementById("c-" + key);
    if (!template) return;
    body.replaceChildren(template.content.cloneNode(true));
    const player = audio();
    if (player) player.addEventListener("timeupdate", () => {
      body.querySelectorAll(".msg[data-from]").forEach((one) => one.classList.toggle("playing",
        Number(one.dataset.from) <= player.currentTime
        && player.currentTime <= Number(one.dataset.to)));
    });
    dialog.showModal(); dialog.scrollTop = 0;
  };
  document.addEventListener("click", (event) => {
    const link = event.target.closest("button[data-c]");
    if (link) { open(link.dataset.c); return; }
    const at = event.target.closest("button.at");
    if (at && audio()) {
      event.preventDefault();
      audio().currentTime = Math.max(0, Number(at.dataset.at) - 0.2);
      audio().play().catch(() => {});
    }
  });
  const close = () => dialog.close();
  document.getElementById("closeconv").addEventListener("click", close);
  dialog.addEventListener("click", (event) => { if (event.target === dialog) close(); });
  dialog.addEventListener("close", () => { if (audio()) audio().pause(); });
  const asked = location.hash.slice(1);
  if (asked.startsWith("c-")) open(asked.slice(2));
})();
"""
