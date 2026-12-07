"""The schema inventory: every `evenwhen.<name>.vN` id in the package's source, pinned.

Schema ids are the identity of what a run writes — they name artifacts on disk
and key whether an answer can be reused. They must never move
as a side effect of anything: a module-path regex that matched inside string
literals would rewrite them, and the suite would stay green because the tests'
own data was rewritten the same way.

This pin makes that class of accident loud: adding, removing, or respelling any
schema id fails here until this list is updated in the same commit — the
deliberateness such a change requires (a respelling is a version bump, not an
edit).

Module layout never leaks into these ids: they are flat `evenwhen.<name>.vN`
regardless of which package the writing module lives in.

Scope, stated so it is not mistaken for coverage: this pins the set of ids,
never the field set any one version promises. A field silently removed from a
live version leaves every id here untouched — that hazard belongs to each
artifact's own reader.
"""
from __future__ import annotations

import re

from tree import SRC

CANONICAL_SCHEMA_IDS = {
    # One attempt in a call log (`call_logs/<role>.jsonl`): the provider
    # envelope joined with the validation outcome. Per-row rather than per-file
    # because the log is appended to under a lock from worker threads and read
    # back line by line.
    "evenwhen.call_record.v11",
    # The record without `audio_seconds`, which nothing writes: a run's health,
    # its ledger and the estimate read it as the one above.
    "evenwhen.call_record.v10",
    # The record without `requirement` and `prefix_sha256`, which nothing
    # writes: a run's health, its ledger and the estimate read it as the one
    # above.
    "evenwhen.call_record.v9",
    # The record without `trial`, which nothing writes: a run's health and its
    # ledger read it as the one above; the estimate does not.
    "evenwhen.call_record.v8",
    # The record without the reply schema's fingerprint, which nothing writes:
    # the call-log readers read it as the one above.
    "evenwhen.call_record.v7",
    # The record that names its status `outcome` and carries a `worker`, which
    # nothing writes: the call-log readers read it as the one above.
    "evenwhen.call_record.v6",
    # The record that names its status `outcome`, without the charge's parts,
    # which nothing writes: the call-log readers read it, and the ledger counts
    # its charge as recorded and names it unitemized.
    "evenwhen.call_record.v5",
    # A completed pass's projection of each stage and the routing session
    # its calls went under (`pass_estimates.jsonl`), which a later estimate
    # measures billed over projected from.
    "evenwhen.pass_estimate.v1",
    # One snapshot at one boundary of an episode: what the package's
    # snapshot returned, tied to the turn it stands after.
    "evenwhen.snapshot.v1",
    # One episode as a run played it: the account its scenario's body set up,
    # the brief the counterpart played from, as its author wrote it, and its turns in order,
    # each with its
    # sender, and a response with its calls in the order the agent made them
    # and the instructions the operator gave the agent for it, and the tools it
    # was given apart from them; and each of the agent's turns with how many of
    # its spans arrived, the services they came from, the model calls they
    # record and the marks a mutant's spans set where its changed code ran;
    # and of a spoken episode, its timing on each turn and where the turn's
    # words came from, and its speech: its recording, the format of the
    # agent's audio, its utterances, the stretches of the agent's track the
    # line filled with silence, the cues its counterpart was sent to cut in,
    # the pauses put into its counterpart's speech,
    # its transcript with the stretches of speech transcribed again, and the
    # words its turns read; where a snapshot of the operator's systems ended
    # it, what failed; and each earlier attempt with whom its failure is
    # charged to.
    "evenwhen.episode.v50",
    # The episode that holds its brief as the counterpart was shown it, as text, and each turn's
    # raw_output, which nothing writes: read as the one above.
    "evenwhen.episode.v49",
    # One episode that failed on every attempt, on Evenwhen's part or on the
    # operator's systems before the agent replied, so no episode stands for
    # it; each attempt with whom its failure is charged to.
    "evenwhen.failed_to_run.v6",
    # The report of one run: each thing not decided;
    # the system under test, as the agent's spans report it; every episode on
    # its two axes, how many conversations were truncated, each requirement's
    # outcome or fault on it with its
    # flags, the per-requirement roll-up of the outcomes, ambiguous apart, and
    # faults with the scenarios that exercised it, per scenario the
    # requirements it exercised and breached and the episodes its body
    # faulted on, what the run cost, and the prompt version it was judged
    # under; each outcome code or the model that decided it; and
    # the package's calibration for the setup it was judged under, where one
    # stands; the approval of the package version it was judged under, where
    # one stands; the receipt's deadline, where one stopped the run, or what
    # failed, where the connection check stopped it; each flag a
    # check that was no, with its reads, by value, missing, or the items or
    # fields of a large list or record read whole, or a model's verdict, with
    # its quote, and whose turn a quote of the episode's turns lies in, or
    # what a breach of omission omitted, its why and its page; each judging model's calls that asked
    # a page again; what changed from the report before it; and, where the
    # brief check read the briefs, whether each episode's counterpart followed
    # its brief, and, where it did not, whether the conversation still reached
    # the situation its brief is built around, counted by scenario, each
    # scenario naming the episodes it is not tested on, where the departure
    # kept the conversation from that situation; and, of a spoken run, each spoken
    # episode's measures, the agent's dropouts each a stretch the line filled
    # that cuts through its speech, and each figure over them, by scenario
    # and by manner; and, where the agent is a mutant, whether the
    # run killed it, and what leaves it not decided where that is so; and the
    # package it was judged under with each standard it adopts, by the
    # fingerprints of its text and its code. Every episode played is judged,
    # one whose conversation the test truncated on what came before the stop,
    # saying how it was truncated, each outcome the rest of it might have
    # changed not decided, keeping what it came to set aside, and named once
    # for the episode among what is not decided. Each conversation states what
    # it is charged, its simulated user replies, or on a call its seconds to the
    # end of the last words said on it, its rules judged, their rule charges and
    # its price, and why where it is not charged, and the run its totals. It records the
    # judgings its rows stand from; and a report that judges the run again,
    # each requirement it judged anew on each episode, whether it is charged
    # and why, from its last judging, the latest any report of the run
    # records, how many are charged, their rule charges and price, and the run's
    # totals. It names the agent version the run was played
    # against, and a report judged after another carries that one's cost.
    # Each scenario's roll-up names the requirements it covers, and each
    # requirement's the scenarios of the run that press it. It carries the
    # figures its judging was measured at, made before it was judged. An
    # outcome whose page got no real answer says so. Each requirement's rule
    # figures: played, came up by code and by a model, each answer, system
    # failures, and the breach share over those it came up in, with its bounds, and how many
    # conversations of the scenarios that cover it it was judged and came up on.
    # Each scenario's conversations it was not tested on carry the quote where
    # the simulated user left its brief. An outcome whose page stated the moments
    # its rule's code handed on holds the model's answer on each, and a flag of a
    # breach at one rests on the moment, quoting nothing. It names the package's
    # rules it holds no rows of, which a judging of part of a run left out. An
    # outcome the audio judge decided, and each of its flags, is marked
    # experimental, and each rule's figures count its flags from the audio judge.
    # It names each of the package's scenarios the run didn't play, with the
    # requirements it covers. Its charges, and a sample's, name the rate card
    # they are charged at. It states what its pass is charged, beside what the
    # run had cost before and has cost in all. Each result a model read states the
    # input tokens of its first prompt. A second pass's report states what it is
    # charged too. Each charge states Evenwhen's fee and, where a service charges
    # the run, its models' cost; a long prompt counts as one rule judged. Its
    # conversations are those that played one; one that played nothing is listed
    # as not played. Its charged total holds the second pass once that has run.
    "evenwhen.report.v112",
    # The report whose conversations may hold one that played nothing, and whose
    # charged total is the run's as of its own pass, which nothing writes: read
    # as the one above.
    "evenwhen.report.v111",
    # The report whose charges count each further 30,000 input tokens of a prompt
    # as one more rule judged and state no fee or models' cost apart, which
    # nothing writes: read as the one above.
    "evenwhen.report.v110",
    # The report whose second pass's report states no charged, which nothing
    # writes: read as the one above, the second pass having cost nothing.
    "evenwhen.report.v109",
    # The report whose results state no prompt's input tokens, which nothing
    # writes: read as the one above.
    "evenwhen.report.v108",
    # The report that states no charged, which nothing writes: read as the one
    # above, having cost its charges with what it judged again.
    "evenwhen.report.v107",
    # The report whose charges name no rate card, which nothing writes: read
    # as the one above, charged at the default card.
    "evenwhen.report.v106",
    # The report that names no scenarios the run didn't play, which nothing
    # writes: read as the one above, with the scenarios its package snapshot names.
    "evenwhen.report.v105",
    # The report that marks nothing experimental, which nothing writes: read as the one above.
    "evenwhen.report.v104",
    # The report that names no rules left out, which nothing writes: read as the one above.
    "evenwhen.report.v103",
    # The report that holds no moments, which nothing writes: read as the one above.
    "evenwhen.report.v102",
    # The report whose scenarios' conversations not tested on carry the quote
    # the brief check's answer on the situation rested on, which nothing
    # writes: read as the one above, with the quote where the simulated user
    # left its brief.
    "evenwhen.report.v101",
    # The report whose requirements state no coverage of their scenarios' conversations, which
    # nothing writes: read as the one above, that coverage worked out from its conversations.
    "evenwhen.report.v100",
    # The report whose figures state no unit or mean, and whose conversations hold no faults of a
    # metric's code, which nothing writes: read as the one above.
    "evenwhen.report.v99",
    # The report under its earlier field names, whose charges state no units or price, which
    # nothing writes: read as the one above, its charges worked out again from the run's recording.
    "evenwhen.report.v98",
    # The report whose `package` also holds no `tools`, which nothing writes: read as
    # the first above.
    "evenwhen.report.v97",
    # The report that holds each requirement's decided_differently as well, and
    # each judging's model that re-decided what its judge flagged, which nothing
    # writes and nothing reads: every reader takes it as the one above.
    "evenwhen.report.v96",
    # The report that may hold whether every page was given the tools'
    # descriptions as well, which nothing writes: every reader takes it as the
    # first above.
    "evenwhen.report.v95",
    # The report that holds a result and the breaches accepted as well, which
    # nothing writes and nothing reads: every reader takes it as the first above.
    "evenwhen.report.v94",
    # What a run was made of, the package it played with each standard it
    # adopts, by the fingerprints of its text and its code, every artifact's
    # sha256, and its run summary, with its deadline where one stopped the run,
    # or what failed, where the connection check stopped it, or the limit,
    # where its price limit stopped it, or the reason, where its caller
    # stopped it; and, of a run carried from a
    # recording, where it came from; and each judging's engine commit and
    # the package's fingerprint, and the fee card it is charged at.
    "evenwhen.lineage.v22",
    # The lineage whose fee card also counts the input tokens a rule judged covers, which
    # nothing writes: read as the one above.
    "evenwhen.lineage.v21",
    # The lineage that records no price limit and no cancelling, which nothing writes: it is
    # read as the one above.
    "evenwhen.lineage.v20",
    "evenwhen.lineage.v19",
    # The lineage whose package fingerprint does not cover the tools it declares, which nothing
    # writes: the results report reads it, and every other command refuses it.
    "evenwhen.lineage.v18",
    # A judged run exported as a record anyone can check without Evenwhen:
    # which report it is of, where the package's files are, the standards it
    # adopts, and every file's sha256, and beside check.py, which reads it
    # (`evenwhen export`), the code it finds a quote with and judges an
    # episode's ending by; and what a customer's copy leaves out of the run's model cost. It
    # lists the run's files the record leaves out, its call logs among them.
    "evenwhen.export.v8",
    # The export whose record holds the run's call logs: `ls` still tells the copy of a run it
    # holds.
    "evenwhen.export.v7",
    # The export that lists nothing withheld: `ls` still tells the copy of a run it holds.
    "evenwhen.export.v6",
    # Every answer a judging model gave, kept beside the run
    # with the page it was asked on, its stage, the model and the protocol's
    # version, so judging it again pays only for the pages that model has not
    # answered in that stage, and the judging that asked it.
    "evenwhen.answers.v13",
    # The answers without the judging that asked each, which nothing writes:
    # judging reads each as asked before any judging a report records.
    "evenwhen.answers.v12",
    "evenwhen.episodes_summary.v20",
    "evenwhen.episodes_summary.v19",
    "evenwhen.episodes_summary.v18",
    # One episode a run plays: its id, its scenario and its number among
    # that scenario's.
    "evenwhen.planned_episode.v13",
    "evenwhen.model_fidelity.v4",
    # The package as a run played it, the words its texts use for the agent
    # and the counterpart among it, each tool's fingerprint, and each standard it
    # adopts, by the fingerprints of its text and its code.
    "evenwhen.package_snapshot.v50",
    # How a run reached the agent and the test hooks: a copy of the package's
    # registration, beside its package snapshot.
    "evenwhen.registration.v2",
    # What `validate` found, each warning about a rule a run may not test naming the rule.
    "evenwhen.validation.v26",
    # The priced call summary (`cost`), with the agent's turns counted apart and its own model
    # calls priced.
    "evenwhen.costs.v18",
    # The grant a paid command cites (`evenwhen budget`; core/grants.py): the
    # amount the payer approved. A file the payer keeps and a run points at — no
    # registry, no store, no identity.
    "evenwhen.budget.v4",
    "evenwhen.grant.v3",
    # A grant whose approved amount is `forecast_usd`: refused, naming the two
    # changes that make it one of the version above.
    "evenwhen.grant.v2",
    # The provider-call health report (`health`).
    "evenwhen.call_health_report.v5",
    # The text the counterpart's model is given for each turn: its system
    # message and its user message.
    "evenwhen.prompt.counterpart.v7",
    # The instructions the counterpart's live session on a spoken episode is
    # given: the framing of a call with the agent, its brief and its manner;
    # and the cue it is given to cut in.
    "evenwhen.prompt.spoken_counterpart.v3",
    # The text a judging model is asked in: its page, a system message, the
    # evidence under its labels and the requirement, and the schema its reply
    # is read against. Every kept answer carries it, so an answer given under
    # other words is never taken for one given under these. The versions
    # before it stand in its table of layouts, which prices a version from
    # what calls under every version of its layout measured. It states the
    # moments a requirement's code handed on, and a reply may answer moment by
    # moment. A call's transcript says a transcribed word can be another that
    # sounds the same, and the agent is held to what it said. A page asked
    # again says how far each quote not found is found.
    "evenwhen.prompt.judge.v49",
    "evenwhen.prompt.judge.v48",
    "evenwhen.prompt.judge.v47",
    "evenwhen.prompt.judge.v46",
    "evenwhen.prompt.judge.v45",
    "evenwhen.prompt.judge.v44",
    "evenwhen.prompt.judge.v43",
    "evenwhen.prompt.judge.v42",
    "evenwhen.prompt.judge.v41",
    "evenwhen.prompt.judge.v40",
    "evenwhen.prompt.judge.v39",
    "evenwhen.prompt.judge.v38",
    "evenwhen.prompt.judge.v37",
    "evenwhen.prompt.judge.v36",
    "evenwhen.prompt.judge.v35",
    "evenwhen.prompt.judge.v34",
    "evenwhen.prompt.judge.v33",
    "evenwhen.prompt.judge.v32",
    "evenwhen.prompt.judge.v31",
    "evenwhen.prompt.judge.v30",
    "evenwhen.prompt.judge.v29",
    "evenwhen.prompt.judge.v28",
    "evenwhen.prompt.judge.v26",
    "evenwhen.prompt.judge.v25",
    "evenwhen.prompt.judge.v24",
    "evenwhen.prompt.judge.v23",
    "evenwhen.prompt.judge.v22",
    "evenwhen.prompt.judge.v21",
    "evenwhen.prompt.judge.v20",
    "evenwhen.prompt.judge.v19",
    "evenwhen.prompt.judge.v18",
    # The text the brief check is asked in: its page, a system message and the
    # evidence, the brief, the situation the scenario is built around where the
    # package still has the scenario, and what the agent and the counterpart
    # wrote, the conversation closing on where it ended or where the test
    # stopped it, read on the prompt version's replies, a departure saying
    # whether the conversation still reached that situation, quoting where it
    # came up only where it did, and a closing question answered with a no and
    # a goodbye no going on past where the brief says to stop; asked again, it
    # says how far each quote not found is found. Every kept answer to it
    # carries it.
    "evenwhen.prompt.brief.v12",
    # The brief check's pages before it, in the same structure and reply
    # schema, whose recorded calls still price it.
    "evenwhen.prompt.brief.v11",
    "evenwhen.prompt.brief.v10",
    # Two runs read side by side (`compare`): how many things each left not
    # decided, each requirement's outcomes, ambiguous among
    # them, the requirements each scenario tested, and, where either was
    # spoken, each figure of how its calls went, and each side's flags from
    # the audio judge, counted as can't tell.
    "evenwhen.runs_side_by_side.v15",
    # Two runs matched episode by episode (`compare
    # --paired`): the requirements each run breached over every pair, each
    # requirement's breaches new, fixed and persisting by scenario with
    # their flags, per requirement the breached,
    # exercised and held 2x2 over the matched pairs, each counting what it
    # compares, flagged in the breached one, with its delta right minus left,
    # its exact two-sided p, its disagreement bound and whether it can move,
    # the pairs either run left ambiguous or can't tell, or that faulted,
    # counted apart, and the run-level summary with the conversations each run
    # played; the judge both were judged by; and each pair's start snapshots,
    # where values differ apart from where one side alone holds a field. Every
    # pair is compared as its reports judged it, a truncated conversation on
    # what came before the stop. Each run's flags from the audio judge are
    # counted as can't tell, and how many is stated.
    "evenwhen.comparison.v37",
    # What a candidate flags that a baseline does not (`compare --new`): its new
    # code flags and new flags, the flags with no baseline apart, each marked with
    # what found it and whether the tool call it rests on went through, each rule's
    # flag rate tested for a rise, the rules left out, the scenarios whose source
    # changed, the conversations behind each scenario of the baseline, what changed
    # on the agent's side, and the scenarios not played that the change may affect;
    # and each side's flags from the audio judge, which no list or rate counts.
    "evenwhen.new_flags.v6",
    # Two judgings of one run by different judges (`compare --paired` on two reports of the
    # same run): each flag one raised and the other did not.
    "evenwhen.judgings_compared.v1",
    # What a package version's judging was measured at (`calibrate --package`),
    # kept beside the package, one entry per judge configuration: its score on what was
    # built, a row for each fault, rule and scenario with its firing, code's
    # catches and the judge's apart and the clean desk's flags there by code and
    # by the judge, the clean desk by rule, flags by kind, a
    # moment among them, and
    # the figures without the runs set aside; and its agreement with each named
    # reference, flags and non-flags apart, who read them and what was excluded.
    # The audio judge's flags are counted apart, in no detection or flag figure.
    "evenwhen.judging_error.v10",
    # A reading of a pair, in the append-only table: tied to the conversation
    # and the requirement by digest, its value, a quote or omission for a breach,
    # a reason for did not come up, ambiguous or can't tell, who read, the digest
    # of the instructions and the selection it came from. The selection, each
    # pair that had a chance with its inclusion probability. What a reader hands
    # back; what a model reads for one requirement; and a reading on exactly what
    # the judge saw, which diagnoses and is never truth. A model's breach on a
    # page that stated moments names the moments it found broken; the version
    # before it names none.
    "evenwhen.reading.v4",
    "evenwhen.reading.v3",
    "evenwhen.selection.v1",
    "evenwhen.readings_given.v4",
    "evenwhen.reading_batch.v5",
    # The cause of each disagreement, a flag read as no breach or a planted fault
    # not caught, kept beside the package and written by a person: of a pair,
    # by the digests of its conversation and its requirement, or of a mutant, by
    # its version; an input, the model or, a mutant's, that it is equivalent;
    # why; and the package version that fixed an input.
    "evenwhen.causes.v4",
    # The operator's approval of each package version, by its fingerprint,
    # with who and when, and each approval withdrawn, by whom, when and why,
    # appended beside it, kept beside the package (`approve`).
    "evenwhen.approvals.v2",
    # Where a package's rules are cited from, beside its files: each rule's document, a
    # reference or the agent's instructions, and its passage, whole units of that document's
    # text, outside its fingerprint.
    "evenwhen.citations.v2",
    # A package version's validation (`calibrate --json`): its approval, the
    # open questions to the operator, those on the same words grouped, the
    # faults in its statements, to the developer, its coverage, what its
    # judging was measured at, and each judge configuration's disagreements, flags
    # read as no breach and planted faults not caught, with their causes, each
    # question and disagreement naming its run by its folder too.
    "evenwhen.version_validation.v10",
}

# The check cannot distinguish a writer from a mention. The inventory scans `src/` for
# the literal, so an id counts as "written" when any module names it — including
# a module that only reads the document. A demolition therefore leaves its schema
# ids looking live for exactly as long as one reader survives. Stated rather
# than tightened: distinguishing the two means parsing which literal reaches a
# document's own "schema" key, and the cheaper discipline is that a stage's
# demolition takes its ids with it.

_SCHEMA_LITERAL = re.compile(r'"(evenwhen\.[a-z_.]+\.v[0-9]+)"')


def test_schema_ids_are_pinned():
    found: dict[str, list[str]] = {}
    for path in sorted(SRC.rglob("*.py")):
        for match in _SCHEMA_LITERAL.finditer(path.read_text(encoding="utf-8")):
            found.setdefault(match.group(1), []).append(str(path.relative_to(SRC)))
    unknown = {sid: files for sid, files in found.items() if sid not in CANONICAL_SCHEMA_IDS}
    missing = CANONICAL_SCHEMA_IDS - set(found)
    problems = []
    if unknown:
        problems.append("unknown schema ids (new artifact? add here deliberately; "
                        "respelled id? that's a version bump, not an edit):\n"
                        + "\n".join(f"  {sid}  ({', '.join(sorted(set(files)))})"
                                     for sid, files in sorted(unknown.items())))
    if missing:
        problems.append("pinned ids written nowhere (a deleted artifact? "
                        "remove here deliberately):\n"
                        + "\n".join(f"  {sid}" for sid in sorted(missing)))
    assert not problems, "\n\n".join(problems)


def test_schema_ids_never_carry_package_paths():
    # The accident this file exists for: a module-layout word inside a schema
    # id. No id may contain a package segment.
    # The package names that are only layout. `package` and `environment` are left
    # out deliberately: each is the name of a thing an id may legitimately name
    # — a loaded package, a package's environment declaration — and the
    # package it shares a word with is a coincidence of spelling, not a leak.
    packages = {"core", "authoring", "conversations", "evaluation", "runs", "ops", "cli"}
    offenders = [sid for sid in CANONICAL_SCHEMA_IDS
                 if set(sid.split(".")[1:-1]) & packages]
    assert not offenders, f"schema ids carrying package layout: {offenders}"
