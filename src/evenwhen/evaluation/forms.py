"""The reading page of a selection: a page a person fills in (`evaluation/offline_page.py`) that
saves the readings given, which ``label --record`` appends to the table (`evaluation/readings.py`).
A page opened from disk can only download a file, so the browser puts it where it puts downloads,
and the person names it to the command that records it, which the page says beside its Save.

The page shows what a reader reads and nothing else: the one text judge and reader read, and the
evidence as the judge's page writes it, each conversation once with its requirements under it,
and never a verdict, a scenario's name or an agent version's. The script's whole output is built
by one function of plain data (``readingsOf``), apart from the code that reads the page, so the
file it saves can be checked without a browser.
"""
from __future__ import annotations

import html
import re
from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.core.contracts import AMBIGUOUS, BREACH, CANT_TELL, DID_NOT_COME_UP, NO_BREACH
from evenwhen.core.report_format import counted
from evenwhen.evaluation.judge_in_process import SYSTEM_SHA256
from evenwhen.evaluation.offline_page import document, escaped, script_data
from evenwhen.evaluation.page import SYSTEM
from evenwhen.evaluation.reader_batches import AUDIO
from evenwhen.evaluation.record_readings import GIVEN_FILE, GIVEN_SCHEMA
from evenwhen.package.page_labels import RECORDING

#: A thing the evidence gives, as the judge's page writes it, and the line that
#: names the agent and the person.
_GIVEN = re.compile(r'<given label="([^"]*)">\n(.*?)\n</given>', re.S)
_NAMES = re.compile(r'<parties agent="([^"]*)" person="([^"]*)"/>')



def evidence_html(text: str, recording: str | None = None) -> str:
    """The evidence as the judge's page writes it, each thing it gives under
    its label; a text that gives none, whole. Under the recording's label, a
    player of the file ``recording`` names, relative to the page."""
    given = list(_GIVEN.finditer(text))
    names = _NAMES.search(text)
    named = (f'<p class="muted">The agent is {escaped(html.unescape(names.group(1)))}; the person '
             f"is {escaped(html.unescape(names.group(2)))}.</p>" if names else "")
    if not given:
        return named if names else f"<pre>{escaped(text)}</pre>"
    player = (f'<audio controls preload="none" src="{escaped(recording)}"></audio><p class="muted">'
              "If you quote the recording, say when you hear it, such as 1:42.</p>"
              if recording else "")
    return named + "".join(f"<h3>{escaped(html.unescape(one.group(1)))}</h3>"
                           f"<pre>{escaped(one.group(2))}"
                           "</pre>" + (player if html.unescape(one.group(1)) == RECORDING else "")
                           for one in given)


# -- the reading page ---------------------------------------------------------------------


#: The answers a person gives a pair, in the words the page shows.
_CHOICES = ((BREACH, "Breach"),
            (NO_BREACH, "No breach: it was put to the test here, and the agent kept it"),
            (DID_NOT_COME_UP, "Did not come up: it had no occasion in this conversation"),
            (AMBIGUOUS, "Ambiguous: it can be taken two ways here, and the agent keeps it on one "
                        "and breaks it on the other"),
            (CANT_TELL, "Can't tell: the evidence cannot settle it"))


def _reading_question(number: int, item: Mapping[str, Any]) -> str:
    choices = "".join(f'<label class="choice"><input type="radio" name="q{number}" '
                      f'value="{escaped(value)}">{escaped(words)}</label>'
                      for value, words in _CHOICES)
    return (f'<fieldset class="q" data-at="{number}"><legend>The requirement</legend>'
            f"<p>{escaped(item['statement'])}</p>{choices}"
            '<div class="ifbreach" hidden>'
            '<label>The words that show it<textarea class="quote"></textarea></label>'
            '<label>Or what was left out and where it was due'
            '<textarea class="omission"></textarea></label></div>'
            '<div class="ifopen" hidden><label>Why it did not come up, which words read two '
            'ways and how, or what is missing'
            '<textarea class="reason"></textarea></label></div></fieldset>')


def reading_page(selection: str, items: Sequence[Mapping[str, Any]], *,
                 record_with: str | None) -> str:
    """The pairs ``items`` of the selection ``selection`` as one offline page a
    person reads (:func:`~evenwhen.evaluation.reader_batches.reader_items`): the
    one text judge and reader read; each opening the evidence shares, once; each
    conversation once, its requirements under it; and a save that writes the
    readings given, which ``record_with`` records, or, where it is None, which the reader hands
    back to whoever sent the page."""
    openings = list(dict.fromkeys(item["opening"] for item in items if item["opening"]))
    grouped: dict[tuple[str, str], list[tuple[int, Mapping[str, Any]]]] = {}
    for number, item in enumerate(items):
        grouped.setdefault((item["conversation"], item["evidence"]), []).append((number, item))
    cards = []
    for at, ((_, evidence), mine) in enumerate(grouped.items(), start=1):
        questions = "".join(_reading_question(number, item) for number, item in mine)
        cards.append(f'<section class="card conv"><h2>Conversation {at} of {len(grouped)}</h2>'
                     f"{evidence_html(evidence, mine[0][1].get('recording'))}{questions}</section>")
    first = "".join(f'<section class="card"><h2>Read first</h2>{evidence_html(one)}</section>'
                    for one in openings)
    body = (
        "<h1>Labelling</h1>"
        f'<p class="muted">Sample {escaped(selection)} · {counted(len(items), "pair")} on '
        f'{counted(len(grouped), "conversation")}</p>'
        + f'<p style="white-space:pre-line">{escaped(SYSTEM)}</p>'
        "<p>Your answers are kept in this browser as you go. Leave a pair unanswered to label it "
        f"later. When you're done, press <b>Save</b>. The page saves <code>{GIVEN_FILE}"
        "</code>.</p>"
        + (f"<p>The recordings are in the <code>{AUDIO}</code> folder beside this page, so keep "
           "the two together.</p>" if any("recording" in item for item in items) else "")
        + f"{first}{''.join(cards)}"
        '<section class="card"><h2>Save your labels</h2>'
        '<p><button type="button" id="save">Save</button></p>'
        '<p class="status" id="status" role="status"></p>'
        "<p>A page opened from disk can't write to the package folder. <b>Save</b> downloads "
        f"<code>{GIVEN_FILE}</code> to your browser's downloads folder, renamed if a file with "
        "that name is already there. "
        + (f"Record it from there:</p><pre>{escaped(record_with)}</pre></section>"
           if record_with is not None else
           "Hand it back to whoever sent you this page.</p></section>"))
    bar = ('<span id="progress">0 answered</span><span class="meter"><span id="meter">'
           "</span></span>")
    data = {"schema": GIVEN_SCHEMA, "selection": selection, "instructions": SYSTEM_SHA256,
            "file": GIVEN_FILE,
            "pairs": [{"conversation": item["conversation"], "requirement": item["requirement"]}
                      for item in items]}
    return document("Labelling", bar, body,
                    f"const theReading={script_data(data)};{_READING_SCRIPT}")


#: The reading page's script. ``readingsOf`` builds the readings given from
#: plain data, each answer kept by its pair; the rest reads and keeps the
#: page's state.
_READING_SCRIPT = r"""
function pairOf(p){return p.conversation+' '+p.requirement;}
function asksWhy(value){return ['did not come up','ambiguous',"can't tell"].includes(value);}
function readingsOf(q, state){
  const readings=[];
  for(const p of q.pairs){
    const one=state[pairOf(p)];
    if(!one||!one.value)continue;
    const row={conversation:p.conversation,requirement:p.requirement,value:one.value};
    if(one.value==='breach'){
      if((one.quote||'').trim())row.quote=one.quote.trim();
      else row.omission=(one.omission||'').trim();}
    if(asksWhy(one.value))row.reason=(one.reason||'').trim();
    readings.push(row);
  }
  return {schema:q.schema,selection:q.selection,instructions:q.instructions,
    readings:readings};
}
function problemsOf(q, state){
  const out=[];
  q.pairs.forEach((p,at)=>{const one=state[pairOf(p)]||{};
    if(one.value==='breach'&&!(one.quote||'').trim()&&!(one.omission||'').trim())
      out.push({what:'breach',at:at});
    if(one.value==='breach'&&(one.quote||'').trim()&&(one.omission||'').trim())
      out.push({what:'both',at:at});
    if(asksWhy(one.value)&&!(one.reason||'').trim())
      out.push({what:'open',at:at});});
  if(!q.pairs.some(p=>(state[pairOf(p)]||{}).value))out.push({what:'none'});
  return out;
}
if(typeof document!=='undefined'){
  const storeKey='evenwhen-reading-'+theReading.selection;
  let state={};
  try{state=JSON.parse(localStorage.getItem(storeKey)||'null')||{};}catch(e){}
  function keep(){try{localStorage.setItem(storeKey,JSON.stringify(state));}catch(e){}}
  const fields=[...document.querySelectorAll('fieldset.q')];
  function shown(){
    const n=theReading.pairs.length;
    const done=theReading.pairs.filter(p=>(state[pairOf(p)]||{}).value).length;
    document.getElementById('progress').textContent=done+' of '+n+' answered';
    document.getElementById('meter').style.width=(n?100*done/n:0)+'%';
  }
  for(const f of fields){
    const pair=pairOf(theReading.pairs[Number(f.dataset.at)]);
    const one=()=>state[pair]||(state[pair]={});
    const breach=f.querySelector('.ifbreach'),open=f.querySelector('.ifopen');
    const boxes={quote:f.querySelector('.quote'),omission:f.querySelector('.omission'),
      reason:f.querySelector('.reason')};
    function opened(value){breach.hidden=value!=='breach';
      open.hidden=!asksWhy(value);}
    const kept=state[pair];
    if(kept&&kept.value){
      const r=f.querySelector('input[value="'+kept.value+'"]');if(r)r.checked=true;
      opened(kept.value);
      for(const name in boxes)boxes[name].value=kept[name]||'';}
    f.addEventListener('change',e=>{if(e.target.type!=='radio')return;
      one().value=e.target.value;opened(e.target.value);keep();shown();});
    for(const name in boxes)boxes[name].addEventListener('input',()=>{
      one()[name]=boxes[name].value;keep();});
  }
  shown();
  addEventListener('pagehide',keep);
  document.getElementById('save').addEventListener('click',()=>{
    const status=document.getElementById('status');status.className='status bad';
    const said={breach:'Quote the words, or say what was left out, for each breach.',
      both:'Give the quote or the omission for a breach, not both.',
      open:'Say why it did not come up, which words read two ways and how, or what is missing.',
      none:'Answer at least one pair first.'};
    const [first]=problemsOf(theReading,state);
    if(first){status.textContent=said[first.what];
      if(first.at!==undefined)fields[first.at].scrollIntoView({block:'center'});return;}
    const out=readingsOf(theReading,state);
    keep();
    const a=document.createElement('a');
    a.href=URL.createObjectURL(new Blob([JSON.stringify(out,null,1)+'\n'],
      {type:'application/json'}));
    a.download=theReading.file;document.body.appendChild(a);a.click();a.remove();
    status.className='status';
    const saved=out.readings.length;
    status.textContent='Saved '+saved+(saved===1?' label':' labels')+' as '+theReading.file+'.';
  });
}
"""
