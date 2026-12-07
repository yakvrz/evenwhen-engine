"""What every page a person fills in shares: one HTML file with its styles, its data and its
script inside it, so it opens from disk with no network, on a phone as on a desk, and the note
beside its Save on where the browser puts the file it saves."""
from __future__ import annotations

import html
import json
import re
import shlex
from collections.abc import Mapping
from typing import Any

#: The styles both pages share: one column, readable at phone width, every
#: tap target at least 44px high, long words broken rather than scrolled.
STYLE = """
:root{--bg:#fbfaf7;--fg:#1d1c1a;--muted:#5f5b53;--line:#dedad1;--card:#ffffff;
--soft:#f2efe8;--accent:#2f5d8a;--accent-fg:#ffffff;--warn:#9a3b1b;--call:#eef2f6}
@media (prefers-color-scheme: dark){:root{--bg:#161614;--fg:#ecebe6;--muted:#a8a49a;
--line:#34322d;--card:#1f1e1b;--soft:#262521;--accent:#8fb6dd;--accent-fg:#10202f;
--warn:#f0a07f;--call:#1d2329}}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--fg);
font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:760px;margin:0 auto;padding:0 16px 48px;overflow-wrap:anywhere}
h1{font-size:1.5rem;line-height:1.25;margin:24px 0 8px}
h2{font-size:1.2rem;margin:0 0 12px}
h3{font-size:1rem;margin:16px 0 4px}
p{margin:8px 0}
.muted{color:var(--muted)}
.bar{position:sticky;top:0;z-index:2;background:var(--bg);border-bottom:1px solid var(--line);
padding:8px 16px}
.bar div{max-width:760px;margin:0 auto;display:flex;gap:12px;align-items:center;
justify-content:space-between;font-size:.95rem}
.meter{flex:1;height:6px;background:var(--soft);border-radius:3px;overflow:hidden}
.meter span{display:block;height:100%;width:0;background:var(--accent)}
section.card{background:var(--card);border:1px solid var(--line);border-radius:8px;
padding:16px;margin:24px 0}
details{margin:8px 0;border:1px solid var(--line);border-radius:6px;background:var(--card)}
details>summary{cursor:pointer;padding:10px 12px;min-height:44px;font-weight:600}
details>div{padding:0 12px 12px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word;margin:0;
font:13px/1.45 ui-monospace,SFMono-Regular,Menlo,monospace;background:var(--soft);
padding:10px;border-radius:4px}
.turn{margin:10px 0;padding:8px 10px;border-radius:6px;overflow-wrap:anywhere;
white-space:pre-wrap}
.turn .who{display:block;font-size:.8rem;font-weight:600;color:var(--muted)}
.turn.message{background:var(--soft)}
.turn.response{border:1px solid var(--line)}
.turn.call{background:var(--call);font:12.5px/1.45 ui-monospace,SFMono-Regular,Menlo,monospace}
fieldset{border:1px solid var(--line);border-radius:8px;margin:16px 0;padding:12px;min-width:0}
legend{float:left;width:100%;padding:0;margin:0 0 4px;font-size:.85rem;font-weight:600;
color:var(--muted);overflow-wrap:anywhere}
legend+*{clear:both}
label.choice{display:flex;gap:10px;align-items:center;min-height:44px;padding:6px 8px;
border-radius:6px;cursor:pointer}
label.choice:hover{background:var(--soft)}
input[type=radio]{width:20px;height:20px;margin:0;flex:none}
textarea,input[type=text]{width:100%;font-family:inherit;font-size:16px;padding:8px;
border:1px solid var(--line);
border-radius:6px;background:var(--bg);color:var(--fg)}
textarea{min-height:72px;margin-top:6px}
audio{display:block;width:100%;margin:8px 0}
button{font:inherit;font-weight:600;min-height:44px;padding:10px 18px;border:0;
border-radius:6px;background:var(--accent);color:var(--accent-fg);cursor:pointer}
.status{min-height:1.5em;margin-top:8px}
.status.bad{color:var(--warn)}
.stopped{border-left:3px solid var(--warn);padding-left:10px}
.said{border-left:3px solid var(--line);padding-left:10px;margin:12px 0}
q{font-style:italic}
.tag{display:inline-block;font-size:.8rem;padding:1px 6px;border-radius:4px;
background:var(--soft);margin-right:4px}
"""


def escaped(text: Any) -> str:
    """``text`` as HTML."""
    return html.escape(str(text), quote=True)


def coded(text: str) -> str:
    """Markdown text with no markup but inline code, as HTML."""
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped(text))


def named(name: str) -> str:
    """A requirement's name, free to break after each underscore."""
    return "_<wbr>".join(escaped(part) for part in name.split("_"))


def script_data(value: Any) -> str:
    """``value`` as JSON a script element holds safely."""
    return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c")


def document(title: str, bar: str, body: str, script: str) -> str:
    """One page: its ``title``, the ``bar`` that stays at its top, its ``body`` and its
    ``script``."""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{escaped(title)}</title><style>{STYLE}</style></head><body>"
            f'<div class="bar"><div>{bar}</div></div><main>{body}</main>'
            f"<script>{script}</script></body></html>\n")


def conversation_html(shown: Mapping[str, Any]) -> str:
    """A conversation as :func:`~evenwhen.evaluation.run_conversations.shown` gives it: each
    message, response and tool call in order, with what the call sent and what came back, and
    the records at its start and at its end."""
    turns = []
    for turn in shown["turns"]:
        if "tool" in turn:
            returned = (f"Error: {turn['error']}" if turn.get("error") else
                        json.dumps(turn.get("result"), ensure_ascii=False, indent=1, default=str))
            sent = json.dumps(turn.get("arguments"), ensure_ascii=False, indent=1, default=str)
            turns.append(f'<div class="turn call"><span class="who">Tool call: '
                         f"{escaped(turn['tool'])}</span>{escaped(sent)}\n"
                         f"Returned: {escaped(returned)}</div>")
            continue
        message = turn["name"].startswith("message ")
        who = "Simulated user" if message else "Agent"
        turns.append(f'<div class="turn {"message" if message else "response"}">'
                     f'<span class="who">{who}</span>{escaped(turn.get("text") or "")}</div>')
    records = "".join(
        f"<h3>{when}</h3><pre>{escaped(json.dumps(one, ensure_ascii=False, indent=1))}</pre>"
        for when, one in zip(("Records at the start", "Records at the end"), shown["records"],
                             strict=False))
    return "".join(turns) + records


def save_note(file: str, destination: str) -> str:
    """What a page says beside its Save: the browser downloads ``file``
    where it puts downloads, and ``destination`` is where the engine reads
    it, with the command that moves it there."""
    moved = f"mv ~/Downloads/{file} {shlex.quote(destination)}"
    return (f"<p>A page opened from disk can't write to the run or package folder. "
            f"<b>Save</b> downloads <code>{escaped(file)}</code> to your browser's downloads "
            "folder, "
            f"renamed if a file with that name is already there. Move it to "
            f"<code>{escaped(destination)}</code>:</p><pre>{escaped(moved)}</pre>")
