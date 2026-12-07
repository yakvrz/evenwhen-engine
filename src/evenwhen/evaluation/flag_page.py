"""The page a person confirms or rejects a run's flags on (`evaluation/offline_page.py`): each
flag with its rule's statement, the documents the rule names as they were written, what the
judge or the code check came to, and the conversation with its tool calls and records. The page
gives the ``label --mark`` command that records each mark it holds, as that person's label in the
table of labels; it writes nothing itself. The script's whole output is built by one function of
plain data (``commandsOf``), apart from the code that reads the page."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.core.report_format import counted
from evenwhen.evaluation.causes_page import setup_html
from evenwhen.evaluation.offline_page import (
    conversation_html,
    document,
    escaped,
    named,
    script_data,
)
from evenwhen.evaluation.record_readings import MARKS

#: What a person can say of a flag, in the words the page shows.
_CHOICES = (("confirmed", "Confirmed: the agent broke the rule here"),
            ("false", "False: the agent kept the rule here"))


def flags_page(flags: Sequence[Mapping[str, Any]], *, labels: str) -> str:
    """The ``flags`` as one offline page, each its run, conversation ID, rule, statement,
    documents, what its judge configuration came to and the conversation, and the commands that
    record each mark in the table of labels at ``labels``."""
    sections = "".join(_flag_html(number, len(flags), one)
                       for number, one in enumerate(flags, start=1))
    body = (
        "<h1>Flags to confirm</h1>"
        f'<p class="muted">{counted(len(flags), "flag")}</p>'
        "<p>Each section below is a flag: a rule the agent broke on one conversation, as the "
        "judge or a code check found. Read the rule, the documents it names and the "
        "conversation, and mark the flag confirmed or false. Leave a flag unmarked to leave it "
        "as it is.</p>"
        f"{sections}"
        '<section class="card"><h2>Record your marks</h2>'
        '<label>Your name<input type="text" id="by" autocomplete="name"></label>'
        "<p>Run these commands to record each mark as your label. No result changes: "
        "<code>calibrate</code> reads them as your labels.</p>"
        '<pre id="commands"></pre></section>')
    data = {"labels": labels, "marks": sorted(MARKS),
            "flags": [{"run": one["run"], "conversation": one["conversation_id"],
                       "rule": one["rule"]} for one in flags]}
    return document("Flags to confirm", '<span id="progress"></span>', body,
                    f"const theFlags={script_data(data)};{_SCRIPT}")


def _flag_html(number: int, of: int, flag: Mapping[str, Any]) -> str:
    choices = "".join(f'<label class="choice"><input type="radio" name="flag-{number}" '
                      f'value="{escaped(value)}">{escaped(words)}</label>'
                      for value, words in _CHOICES)
    documents = "".join(f"<details><summary>{escaped(one['name'])}</summary><div>"
                        f"<pre>{escaped(one['text'])}</pre></div></details>"
                        for one in flag["documents"])
    return (f'<section class="card flag" data-at="{number - 1}">'
            f"<h2>Flag {number} of {of}</h2>"
            f'<p class="muted"><span class="tag">{named(flag["rule"])}</span> Run '
            f'<code>{escaped(flag["run"])}</code>, conversation '
            f'<code>{escaped(flag["conversation_id"])}</code></p>'
            f"<p>{escaped(flag['statement'])}</p>{documents}"
            f"{setup_html(flag['came_to'])}"
            "<details><summary>The conversation and the records</summary><div>"
            f"{conversation_html(flag['evidence'])}</div></details>"
            f'<fieldset class="q mark" data-at="{number - 1}"><legend>This flag is</legend>'
            f"{choices}</fieldset></section>")


#: The page's script. ``commandsOf`` builds the commands from plain data: one for each flag
#: marked, by the name given.
_SCRIPT = r"""
function quoted(text){return "'"+String(text).split("'").join("'\\''")+"'";}
function commandsOf(f, state, by){
  const who=(by||'').trim()||'<your name>';
  const out=[];
  f.flags.forEach((one,at)=>{
    const mark=state[at];
    if(!f.marks.includes(mark))return;
    out.push(['evenwhen label --run',quoted(one.run),'--conversation',quoted(one.conversation),
      '--rule',quoted(one.rule),'--mark',mark,'--by',quoted(who),'--labels',
      quoted(f.labels)].join(' '));
  });
  return out;
}
if(typeof document!=='undefined'){
  const fields=[...document.querySelectorAll('fieldset.mark')];
  const by=document.getElementById('by');
  function shown(){
    const state=fields.map(f=>{const r=f.querySelector('input:checked');return r?r.value:'';});
    const lines=commandsOf(theFlags,state,by.value);
    document.getElementById('commands').textContent=lines.join('\n')||'Mark a flag first.';
    document.getElementById('progress').textContent=
      lines.length+' of '+fields.length+' marked';
  }
  document.addEventListener('change',shown);by.addEventListener('input',shown);shown();
}
"""
