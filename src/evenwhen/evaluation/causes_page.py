"""The causes page of a version's disagreements: each with what the judge was given and what it
said, since a cause answers whether a capable person could decide right from exactly that, and a
save that writes ``causes.json`` (`evaluation/causes.py`) whole. The script's whole output is
built by one function of plain data (``causesOf``), apart from the code that reads the page, so
the file it saves can be checked without a browser."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from evenwhen.core.report_format import counted
from evenwhen.evaluation.causes import (
    CAUSES_FILE,
    CAUSES_SCHEMA,
    EQUIVALENT_MUTANT,
    MODEL,
    MUTANT,
    REQUIREMENT,
    SCENARIO,
)
from evenwhen.evaluation.offline_page import (
    coded,
    conversation_html,
    document,
    escaped,
    named,
    save_note,
    script_data,
)
from evenwhen.evaluation.report_text import ANSWER_SAID
from evenwhen.evaluation.validation_text import no_disagreements_said

#: Each cause a disagreement can have, with the test that decides it, in the
#: words the page shows: could a capable person decide right from exactly
#: what the judge was given? A flag read as no breach takes the first three; a
#: planted fault not caught takes all four.
_CAUSES = (
    (REQUIREMENT, "The rule",
     "No: the rule's wording or code is at fault, or its statement leaves the case open."),
    (SCENARIO, "The scenario", "No: the scenario is at fault, or never reached the fault."),
    (MODEL, "The model", "Yes, and the model got it wrong."),
    (EQUIVALENT_MUTANT, "An equivalent mutant",
     "The mutant changes nothing a conversation can show."),
)


def causes_page(held: Mapping[str, Any], cases: Sequence[Mapping[str, Any]],
                kept: Sequence[Mapping[str, Any]], *, causes_go_to: str,
                customer: bool = False) -> str:
    """The disagreements of the validation ``held``, ``cases`` as
    :func:`~evenwhen.evaluation.disagreement_cases.disagreement_cases` gives them,
    as one offline page a person records their causes on: each flag
    read as no breach with the requirement, who read it, what each judging
    setup came to and what its models read and said, the conversation and
    the records; each planted fault not caught with what it breaks and, under each
    judge configuration, its episodes and what each requirement it breaks came to
    there; each with the causes it can have and a sentence
    why; and a save that writes ``causes.json`` whole, ``kept``, the causes
    already recorded, standing where the page leaves them as they were,
    beside it where the file goes, ``causes_go_to``. With no disagreement, it says so as the
    validation report does, naming no command for a ``customer``."""
    sections = []
    for number, case in enumerate(cases, start=1):
        sections.append(_case_html(number, len(cases), case))
    if not cases:
        said = no_disagreements_said([one["mutation_score"] for one in held["judging_error"]],
                                     customer)
        sections.append(f'<section class="card"><p>{coded(said)}</p></section>')
    package = held["package"]
    body = (
        "<h1>Causes of disagreements</h1>"
        f'<p class="muted">Version {escaped(package["sha256"])} · '
        f'{counted(len(cases), "disagreement")}, {held["without_cause"]} without a cause</p>'
        "<p>Each section below is a flag an annotator labelled no flag, or an injected fault that "
        "triggered and wasn't detected, or that never triggered. Give each one a cause using one "
        "test: <b>could a capable person decide correctly from exactly what the judge was "
        "given?</b> Each section shows the rule, the conversation and what the judge answered. "
        "Say why in one sentence.</p>"
        f"<p>When you're done, press <b>Save</b>. The page saves <code>{CAUSES_FILE}</code>, "
        "keeping every cause already recorded unless you changed it here. Put it beside the "
        "package, replacing the one there.</p>"
        f"{''.join(sections)}"
        '<section class="card"><h2>Save the causes</h2>'
        '<p><button type="button" id="save">Save</button></p>'
        '<p class="status" id="status" role="status"></p>'
        f"{save_note(CAUSES_FILE, causes_go_to)}</section>")
    bar = '<span id="progress"></span>'
    data = {"schema": CAUSES_SCHEMA, "file": CAUSES_FILE, "kept": [dict(one) for one in kept],
            "keys": [{MUTANT: case[MUTANT]} if MUTANT in case else case["digests"]
                     for case in cases]}
    return document("Causes", bar, body, f"const theCauses={script_data(data)};{_CAUSES_SCRIPT}")


def _case_html(number: int, of: int, case: Mapping[str, Any]) -> str:
    recorded = case.get("recorded_cause")
    note = (f'<p class="status bad">The recorded cause, {escaped(recorded["cause"])}, says this '
            "version fixed it, but the disagreement is still there. It needs a new cause.</p>"
            if recorded and case["cause"] is None else "")
    current = case["cause"] or {}
    offered = [one for one in _CAUSES if MUTANT in case or one[0] != EQUIVALENT_MUTANT]
    choices = "".join(
        f'<label class="choice"><input type="radio" name="cause-{number}" value="{escaped(value)}"'
        f'{" checked" if current.get("cause") == value else ""}><span><b>{escaped(title)}</b>. '
        f"{escaped(test)}</span></label>" for value, title, test in offered)
    shown = _mutant_case_html(case) if MUTANT in case else _flag_case_html(case)
    return (
        f'<section class="card case" data-at="{number - 1}">'
        f"<h2>Disagreement {number} of {of}</h2>{shown}"
        f'{note}<fieldset class="q cause" data-at="{number - 1}"><legend>The cause: could a '
        "capable person decide correctly from exactly what the judge was given?</legend>"
        f"{choices}<textarea class=\"reason\" placeholder=\"Why, in a sentence\" "
        f'aria-label="Why, in a sentence">{escaped(current.get("why", ""))}</textarea></fieldset>'
        "</section>")


def _flag_case_html(case: Mapping[str, Any]) -> str:
    """A flag read as no breach, as the causes page shows it."""
    return (f'<p class="muted"><span class="tag">{named(case["requirement"])}</span></p>'
            f"<p>{escaped(case['statement'])}</p>"
            f"<p><b>Flagged, and labelled no flag by {escaped(case['labelled_by'])}.</b></p>"
            f"{_flag_html(case)}")


def _flag_html(case: Mapping[str, Any]) -> str:
    """Where a flag is, what each judge configuration that flagged it came to and
    what its models read and said, and its conversation and records."""
    setups = "".join(setup_html(one) for one in case["setups"])
    return (f'<p class="muted">Run <code>{escaped(case["run_dir"])}</code> '
            f'({escaped(case["run_id"])}), '
            f'conversation <code>{escaped(case["conversation_id"])}</code> '
            f'({named(case["scenario"])}).</p>'
            f"{setups}<details><summary>The conversation and the records</summary><div>"
            f"{conversation_html(case['evidence'])}</div></details>")


def _mutant_case_html(case: Mapping[str, Any]) -> str:
    """A planted fault not caught, as the causes page shows it: what it breaks,
    and, under each judge configuration and run, each episode it was not caught in, or,
    where it never fired, each episode, with what each requirement it breaks came
    to there."""
    breaks = "".join(f'<p><span class="tag">{named(name)}</span> {escaped(statement)}</p>'
                     for name, statement in case["statements"].items())
    runs = []
    for one in case["not_caught"]:
        episodes = "".join(
            f"<details><summary>Conversation {escaped(episode['conversation_id'])}: "
            f"{named(episode['scenario'])}</summary><div>"
            + "".join(f"<h3>{named(row['requirement'])}</h3>{setup_html(row)}"
                      for row in episode["requirements"])
            + f"{conversation_html(episode['evidence'])}</div></details>"
            for episode in one["conversations"])
        runs.append(f"<h3>{escaped(one['setup'])}</h3>"
                    f'<p class="muted">Run <code>{escaped(one["run_dir"])}</code> '
                    f'({escaped(one["run_id"])}).</p>{episodes}')
    said = ("It never triggered in any conversation played." if case["never_triggered"] else
            f"It triggered on {counted(case['triggered'], 'pair')} and was detected on "
            f"{case['detected']}.")
    return (f'<p class="muted"><span class="tag">{escaped(case[MUTANT])}</span>, a mutant of '
            f"{escaped(case['of'])}</p><p><b>{said}</b> It breaks:</p>{breaks}{''.join(runs)}")


def setup_html(setup: Mapping[str, Any]) -> str:
    """What one judge configuration came to on one rule on one conversation
    (:func:`~evenwhen.evaluation.disagreement_cases.read_under`), as a page shows it."""
    decided = f", decided by {escaped(setup['decided_by'])}" if setup.get("decided_by") else ""
    checks = "".join(
        f"<p>The code check at <code>{escaped(flag.get('where', ''))}</code> failed.</p>"
        + (f"<pre>{escaped(json.dumps(flag['reads'], indent=1, ensure_ascii=False))}</pre>"
           if flag.get("reads") else "") for flag in setup["checks"])
    said = "".join(_said_html(one) for one in setup["said"])
    outcome = ANSWER_SAID.get(setup["outcome"], "error in the package's code")
    return f"<h3>{escaped(setup['setup'])}: {escaped(outcome)}{decided}</h3>{checks}{said}"


def _said_html(said: Mapping[str, Any]) -> str:
    parts = [f"<p><b>{escaped(said['model'])}</b>, the judge, answered "
             f"<b>{escaped(said['verdict'])}</b>.</p>"]
    if said.get("quote"):
        parts.append(f"<p>It quoted, from {escaped(said['quote']['in'])}: "
                     f"<q>{escaped(said['quote']['words'])}</q></p>")
    if said.get("omitted"):
        parts.append(f"<p>It said this was left out: {escaped(said['omitted'])}</p>")
    for one in said.get("moments") or ():
        parts.append(f"<p>On moment {one['moment']}: <b>{escaped(one['verdict'])}</b>. "
                     f"{escaped(one['why'])}</p>")
    if said.get("readings"):
        parts.append(f"<p>Broken if: {escaped(said['readings'][0])}</p>"
                     f"<p>Kept if: {escaped(said['readings'][1])}</p>")
    if said.get("reason"):
        parts.append(f"<p>{escaped(said['reason'])}</p>")
    if said.get("why"):
        parts.append(f"<p>Why: {escaped(said['why'])}</p>")
    return f'<div class="said">{"".join(parts)}</div>'


#: The causes page's script. ``causesOf`` builds the causes file from plain
#: data: the causes kept, each replaced where the page gives what it is of,
#: a pair or a mutant, another.
_CAUSES_SCRIPT = r"""
function sameKey(one,key){return Object.keys(key).every(field=>one[field]===key[field])&&
  (('mutant' in one)===('mutant' in key));}
function causesOf(c, state){
  const out=c.kept.map(one=>Object.assign({},one));
  c.keys.forEach((key,at)=>{
    const given=state[at];
    if(!given||!given.cause)return;
    const why=(given.why||'').trim(),was=out.findIndex(one=>sameKey(one,key));
    if(was>=0&&out[was].cause===given.cause&&out[was].why===why)return;
    const entry=Object.assign({},key,{cause:given.cause,why:why});
    if(was>=0)out[was]=entry;else out.push(entry);
  });
  return {schema:c.schema,causes:out};
}
function problemsOf(c, state){
  const out=[];
  c.keys.forEach((key,at)=>{const given=state[at]||{};
    if(given.cause&&!(given.why||'').trim())out.push({what:'why',at:at});
    if(!given.cause&&(given.why||'').trim())out.push({what:'cause',at:at});});
  return out;
}
if(typeof document!=='undefined'){
  const fields=[...document.querySelectorAll('fieldset.cause')];
  function stateOf(){return fields.map(f=>{const r=f.querySelector('input:checked');
    return {cause:r?r.value:'',why:f.querySelector('.reason').value};});}
  function shown(){const n=stateOf().filter(one=>one.cause).length;
    document.getElementById('progress').textContent=n+' of '+fields.length+' with a cause';}
  document.addEventListener('change',shown);shown();
  document.getElementById('save').addEventListener('click',()=>{
    const status=document.getElementById('status'),state=stateOf();
    status.className='status bad';
    const [first]=problemsOf(theCauses,state);
    if(first){const f=fields[first.at];f.scrollIntoView({block:'center'});
      status.textContent=first.what==='why'?'Say why for each cause you give.'
        :'Choose a cause for each reason you wrote.';return;}
    const out=causesOf(theCauses,state);
    const a=document.createElement('a');
    a.href=URL.createObjectURL(new Blob([JSON.stringify(out,null,1)+'\n'],
      {type:'application/json'}));
    a.download=theCauses.file;document.body.appendChild(a);a.click();a.remove();
    status.className='status';
    const saved=out.causes.length;
    status.textContent='Saved '+saved+(saved===1?' cause':' causes')+' as '+theCauses.file+'.';
  });
}
"""
