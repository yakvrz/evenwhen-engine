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
    # One attempt in a call log (`call_logs/<stage>.jsonl`): the provider's reply joined with
    # whether it was accepted. One row per attempt, because the log is appended to under a lock
    # from worker threads and read back line by line.
    "evenwhen.call_record.v1",
    # A completed pass's projection of each stage and the routing session its calls went under
    # (`pass_estimates.jsonl`), which a later estimate compares what was billed against.
    "evenwhen.pass_estimate.v1",
    # One snapshot of an episode's records, tied to the turn it follows.
    "evenwhen.snapshot.v1",
    # One episode as a run played it: the account its scenario set up, the brief, its turns in
    # order with each response's calls and instructions, the spans that arrived, and of a spoken
    # episode its timing, recording, transcript and speech; and each earlier failed attempt.
    "evenwhen.episode.v1",
    # One episode that failed on every attempt, with whom each attempt's failure is charged to.
    "evenwhen.failed_to_run.v1",
    # The report of one judged run: each requirement's outcome and flags on each episode, the
    # figures per rule and per scenario, what was not decided, the judgings it stands from and
    # what the run cost.
    "evenwhen.report.v1",
    # What a run was made of: the package and the standards it adopts by fingerprint, every
    # artifact's sha256, its run summary, and each judging's engine commit.
    "evenwhen.lineage.v1",
    # Every answer a judging model gave, with the page it was asked, so judging the run again
    # pays only for pages not yet answered.
    "evenwhen.answers.v1",
    # What playing a run's episodes came to (`episodes_summary.json`).
    "evenwhen.episodes_summary.v1",
    # One episode a run plans to play: its id, its scenario and its number.
    "evenwhen.planned_episode.v1",
    # The floor under what the simulated user's model said (`model_fidelity.json`).
    "evenwhen.model_fidelity.v1",
    # The package as a run played it, beside its episodes.
    "evenwhen.package_snapshot.v1",
    # How a run reached the agent and the test hooks: a copy of the package's registration.
    "evenwhen.registration.v1",
    # What `validate` found.
    "evenwhen.validation.v1",
    # A run's cost rollup (`show --cost`).
    "evenwhen.costs.v1",
    # Where a package's rules are cited from, beside its files.
    "evenwhen.citations.v1",
    # The text the simulated user's model is given for each turn.
    "evenwhen.prompt.simulated_user.v1",
    # The instructions the simulated user's live session is given on a spoken episode.
    "evenwhen.prompt.spoken_simulated_user.v1",
    # The text the judge is asked in. Every kept answer carries it, so an answer given under
    # other words is never taken for one given under these.
    "evenwhen.prompt.judge.v1",
    # The text the brief check is asked in.
    "evenwhen.prompt.brief.v1",
    # Two runs read side by side (`compare`).
    "evenwhen.runs_side_by_side.v1",
    # Two runs matched episode by episode (`compare --paired`).
    "evenwhen.comparison.v1",
    # What a candidate flags that a baseline does not (`compare --new`).
    "evenwhen.new_flags.v1",
    # Two judgings of one run by different judges (`compare --paired` on two reports of one run).
    "evenwhen.judgings_compared.v1",
    # A second pass's reading of a pair, and the sample it was drawn in, appended at the top of
    # the run's directory.
    "evenwhen.reading.v1",
    "evenwhen.selection.v1",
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
