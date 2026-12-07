"""Recheck a judged run against its evidence, without calling a model: does the report say what the
evidence says?

``verify`` proves a run's files are the ones it recorded. This proves the report written from them
says what they say, everywhere except a model's reading of a prompt:

- **The audit.** The run's files verify, the same as ``verify``. A run whose files don't is refused,
  since nothing in it can be trusted.
- **The report.** The run's report judged under the package given, by the sha256 each report
  records: of a run judged again under a later version, the report of that version. Of several, the
  latest judged; a second pass's report re-reads flags and is never the one. A run with none judged
  under that package is refused, naming each report it holds and the package version it needs.
- **The code, run again.** Each rule's code runs on each judged conversation, on the conversation,
  snapshots and recording the run recorded, the same way judging runs it before any model is called
  (:func:`~evenwhen.package.outcomes.by_code`), noting where it reaches ``judge()``.
- **The results.** Each result the report says code decided is reproduced. For each result it says a
  model decided, the code, run again, reaches ``judge()`` and doesn't decide. On a truncated
  conversation, each answer is the one from before the stop, and counts or is undecided according to
  the conversation's recorded ending (:func:`~evenwhen.core.endings.as_cut_off`).
  Where a model answered moment by moment, the code run again hands on the same moments.
- **The quotes.** Each quote of the conversation behind a model's flag is in the turns of whoever
  the report says said it, found by the same matching judging uses
  (:func:`~evenwhen.core.quotes.quoted_from`). A quote from a spoken conversation's recording is a
  time span: the span is within the recording, and its words are the words of those turns there
  (:func:`~evenwhen.core.quotes.heard_in`). A quote that isn't among the words of those turns and
  names a call of theirs quotes the call as the judge was shown it, and a quote of what a tool
  returned, of the records or of a document is the judge's to find: both are counted, not checked.
  A flag for an omission or on a moment the rule's code found has no quote.
- **The timing.** A run whose spoken conversations were recorded under an earlier schema is
  refused, since their speech record isn't the one these checks read. Each spoken conversation's
  utterances, read again from its recording with the voice endpoint's ``turn_silence`` by the
  record of the run's calls (:meth:`~evenwhen.package.call_record.CallRecord.timing`), match
  its row, and so do the words its turns read, made again from its transcript, what the simulated
  user's session said and the simulated user's track; and the turns in its
  row match what its utterances, those words and its calls produce
  (:func:`~evenwhen.package.spoken.spoken_turns`).
- **The metrics.** Each conversation's quality metrics are worked out again
  (:func:`~evenwhen.package.metrics.measured`) and match what the report holds: a call's built-in
  ones, and the package's own where its ``metrics.py`` is the file the report ran, which the
  package's fingerprint doesn't cover. A report of an earlier schema isn't compared.

It can't check the models' reading of the conversation: whether a quote that's found shows what
the answer says is the model's judgment, which the package's mutants and the flags people review
measure. On a spoken run it also can't check the transcriber's accuracy or the audio judge's answer.
A result with nothing to compare, a fault in the package's code or a prompt not answered yet, is
counted and not compared."""
from __future__ import annotations

import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import (
    AS_THIS_SCHEMA,
    NO_BREACH,
    READABLE_REPORT_SCHEMAS,
    REPORT_SCHEMA,
    WITH_METRIC_UNITS,
    report_as_current,
    run_reports,
)
from evenwhen.core.data import read_jsonl
from evenwhen.core.endings import as_cut_off
from evenwhen.core.observer import Observer
from evenwhen.core.quotes import (
    AGENT,
    COUNTERPART,
    folded_text,
    heard_from,
    heard_in,
    of_a_turn,
    quoted_from,
)
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.report_format import counted, listed
from evenwhen.core.transcript import marked
from evenwhen.episodes.planned import in_planned_order
from evenwhen.jobs.loading import load_package
from evenwhen.jobs.run_files import audited
from evenwhen.package.call_record import call_record
from evenwhen.package.loaded import Package
from evenwhen.package.loader import DEFAULT_LOADING, PackageLoading
from evenwhen.package.metrics import measured
from evenwhen.package.outcomes import CODE, Outcome, by_code
from evenwhen.package.page_labels import RECORDING
from evenwhen.package.running import Fault, Run
from evenwhen.package.speech_figures import FIGURES, refuse_stale
from evenwhen.package.spoken import spoken_turns
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs.evidence import episode_snapshots
from evenwhen.runs.withheld import CustomerCopy

PASSED = "passed"
FAILED = "failed"

#: What a recheck can't check, as its summary says, and what else it can't on a spoken run.
NOT_CHECKED = ("each model's answer on the conversation, and each quote of a call, a tool's "
               "result, the records or a document")
NOT_HEARD = "the transcriber's accuracy on each recording, and the audio judge's answer on it"
NOT_RUN = ("what the code of each rule taken from a standard by name met, which runs on "
           "Evenwhen's side")


@dataclass(frozen=True)
class RecheckRequest:
    """A judged run to recheck, by its directory, against the package at ``package``, loaded as
    ``loading`` says (:class:`~evenwhen.package.loader.PackageLoading`); as a customer's copy,
    ``customer``, None for the operator's own (:class:`~evenwhen.runs.withheld.CustomerCopy`)."""

    run: str
    package: str
    observer: Observer
    loading: PackageLoading = DEFAULT_LOADING
    customer: CustomerCopy | None = None


def recheck(request: RecheckRequest) -> dict[str, Any]:
    """Recheck the judged run against the package, as the module says: ``status`` passed where
    nothing mismatched; the ``audit``; the ``package``; for each check, ``code``, ``model`` and
    ``quotes``, how many were ``checked`` and each mismatch, in the order the run planned its
    conversations; how many outcomes held ``none`` to compare; and ``not_checked``. A run with
    spoken episodes is checked for its ``timing`` too, and one that holds quality metrics for its
    ``metrics``. A run that cannot be rechecked is refused."""
    run, package_dir = Path(request.run), request.package
    audit = audited(run)
    package = load_package(package_dir, request.observer, request.loading, quietly=True,
                           dry_run=False)
    report_at, report = _report_under(run, package, package_dir)
    played = {str(row.get("episode")): row for row in
              in_planned_order(run, read_jsonl(run / run_artifacts.EPISODES), "episode")}
    refuse_stale(list(played.values()), run / run_artifacts.EPISODES)
    snapshots = episode_snapshots(run, list(played.values()))
    names = package.names
    by_name = {one.name: one for one in package.requirements}
    checks: dict[str, dict[str, Any]] = {
        name: {"checked": 0, "mismatched": []} for name in ("code", "model", "quotes")}
    checks["quotes"]["found_by_the_judge"] = 0
    none = 0
    for episode in in_planned_order(run, report.get("conversations") or (), "conversation_id"):
        rows = episode.get("requirements") or ()
        if not rows:
            continue
        name = str(episode.get("conversation_id"))
        if name not in played:
            raise RefusedValue(f"{report_at}: judges conversation {name}, but "
                               f"{run_artifacts.EPISODES} doesn't have it")
        recorded = package.recorded(played[name], snapshots[name], run)
        recorded.reads.of(str(held.get("requirement")) for held in rows
                          if (held.get("set_aside") or held).get("outcome") is not None
                          and str(held.get("requirement")) in by_name
                          and by_name[str(held.get("requirement"))].taken is None)
        for held in rows:
            requirement = str(held.get("requirement"))
            where = {"conversation_id": name, "requirement": requirement}
            row = held.get("set_aside") or held
            if _facts(as_cut_off(row, recorded.cut_off), report) != _facts(held, report):
                checks["code"]["mismatched"].append({**where, "differs": (
                    "the report " + ("sets its answer aside as undecided" if "set_aside" in held
                                     else "keeps its answer")
                    + ", but the conversation's recorded ending says otherwise")})
            if row.get("outcome") is None:
                none += 1
                continue
            if requirement not in by_name:
                checks["code"]["mismatched"].append(
                    {**where, "differs": "the package has no rule with that name"})
                continue
            if by_name[requirement].taken is None:
                _code_checked(checks, where, row, by_code(by_name[requirement], recorded),
                              package.names)
            for flag in _verdicts(row):
                differs = _unquoted(flag, played[name], names)
                if differs is None:
                    checks["quotes"]["found_by_the_judge"] += 1
                    continue
                checks["quotes"]["checked"] += 1
                if differs:
                    checks["quotes"]["mismatched"].append({**where, "differs": differs})
    spoken = [row for row in played.values() if row.get("speech")]
    if spoken:
        checks["timing"] = _timing(run, package, spoken)
    if report.get("metrics") and report.get("schema") in WITH_METRIC_UNITS:
        checks["metrics"] = _metrics(run, package, report, played, snapshots)
    mismatched = any(check["mismatched"] for check in checks.values())
    rechecked = {"status": FAILED if mismatched else PASSED, "run": str(run.resolve()),
            "report": report_at.name,
            "audit": {"lineage": audit["lineage"], "counts": audit["counts"]},
            "package": {"name": package.name, "path": str(package.path),
                        "sha256": package.sha256()},
            **checks, "none": none,
            "not_checked": ", and ".join([NOT_CHECKED, *([NOT_HEARD] if spoken else ()),
                                          *([NOT_RUN] if any(one.taken is not None
                                                             for one in package.requirements)
                                            else ())])}
    return rechecked if request.customer is None else request.customer.named(rechecked)


def _code_checked(checks: dict[str, dict[str, Any]], where: Mapping[str, str],
                  row: Mapping[str, Any], found: Outcome | Fault | Run,
                  names: tuple[str, str]) -> None:
    """Count the outcome ``row`` holds as checked against ``found``, the rule's code run again,
    under the code's check or the model's, as it was decided, with what differs where anything
    does."""
    decided = str(row.get("decided_by"))
    check = checks["code" if decided == CODE else "model"]
    check["checked"] += 1
    differs = _differs(row, decided, found, names)
    if differs:
        check["mismatched"].append({**where, "differs": differs})


def _facts(row: Mapping[str, Any], report: Mapping[str, Any]) -> Mapping[str, Any]:
    """``row`` as the recheck compares it with what the code gives now. Its ``reason`` is worded by
    the code that wrote the report, so it's only compared on a report with the current schema."""
    if report.get("schema") in AS_THIS_SCHEMA:
        return row
    return {key: one for key, one in row.items() if key != "reason"}


def _timing(run: Path, package: Package, rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The timing of each spoken episode of ``rows``, read again from its
    recording: how many were ``checked``, and each whose utterances, or the
    turns they make, are not those its row holds."""
    if package.speaks is None:
        raise RefusedValue(f"{run} has spoken conversations, but the package {package.name} "
                           "declares no voice endpoint to read their timing with")
    found: dict[str, Any] = {"checked": 0, "mismatched": []}
    for row in rows:
        speech = row["speech"]
        found["checked"] += 1
        where = {"conversation_id": str(row.get("episode"))}
        record, run_id = call_record(run)
        timing = record.timing(run_id, speech, package.speaks.turn_silence)
        again = timing.utterances
        if again != speech["utterances"]:
            found["mismatched"].append({**where, "differs": (
                f"its recording, re-read with a turn_silence of {package.speaks.turn_silence:g}s, "
                f"has {counted(len(again), 'utterance')}, and its row has "
                f"{len(speech['utterances'])}, or the times differ")})
            continue
        words = timing.words
        if words != speech["words"]:
            found["mismatched"].append({**where, "differs": (
                "the words its turns read, made again from its transcript, what the simulated "
                "user said and its recording, aren't those its row holds")})
            continue
        turns = [turn for turn in row.get("turns") or () if turn.get("status") == "accepted"]
        calls = [call for turn in turns for call in turn.get("calls") or ()]
        made = spoken_turns(again, marked(words, speech["transcript"]["retried"]), calls)
        if [_timed(turn) for turn in made] != [_timed(turn) for turn in turns]:
            found["mismatched"].append({**where, "differs": (
                "the turns in its row don't match what its utterances, transcript and calls "
                "produce")})
    return found


def _metrics(run: Path, package: Package, report: Mapping[str, Any],
             played: Mapping[str, Mapping[str, Any]],
             snapshots: Mapping[str, Sequence[Any]]) -> dict[str, Any]:
    """Each conversation's quality metrics worked out again: how many were ``checked``, each whose
    values or faults aren't those the report holds, and, where the package's ``metrics.py`` isn't
    the file the report ran, ``not_compared``, saying its own metrics weren't compared."""
    same_file = (report.get("package") or {}).get("metrics_sha256", "") == package.metrics_sha256
    built_in = {name.split(".")[0] for name, _unit in FIGURES}

    def compared(values: Mapping[str, Any]) -> dict[str, Any]:
        return {name: one for name, one in values.items() if same_file or name in built_in}

    found: dict[str, Any] = {"checked": 0, "mismatched": [], **({} if same_file else {
        "not_compared": "the package's metrics.py isn't the file this report ran, so its own "
                        "metrics weren't compared"})}
    for episode in in_planned_order(run, report.get("conversations") or (), "conversation_id"):
        if "metrics" not in episode:
            continue
        name = str(episode.get("conversation_id"))
        again = measured(played[name], snapshots[name], package, run)
        found["checked"] += 1
        if compared(again.get("metrics") or {}) != compared(episode["metrics"]) or (
                same_file and again.get("metric_faults") != episode.get("metric_faults")):
            found["mismatched"].append({"conversation_id": name, "differs": (
                "working out its metrics again gives other values than the report holds")})
    return found


def _timed(turn: Mapping[str, Any]) -> tuple[Any, ...]:
    """What a spoken episode's timing decides of a turn: whose it is, its
    text and where its words came from, its timing and the calls placed in
    it."""
    return (turn.get("sender"), turn.get("text"), turn.get("words_from"), turn.get("started"),
            turn.get("ended"), turn.get("silence_before"), turn.get("overlaps"),
            [(call.get("name"), call.get("at")) for call in turn.get("calls") or ()])


def _report_under(run: Path, package: Package, package_dir: str | Path
                  ) -> tuple[Path, dict[str, Any]]:
    """The run's report judged under ``package``, by the sha256 each records, with its path: of
    several, the latest judged, leaving out a second pass's, which re-reads a sample of flags.
    Refused where the run holds no report, or none judged under ``package``, naming each it holds
    and the package version it was judged under. It is of a schema this reads."""
    held = []
    for path in run_reports(run):
        report = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(report, dict) and not report.get("sample") and not report.get("pending"):
            held.append((path, report))
    if not held:
        raise RefusedValue(f"no {run_artifacts.REPORT} at {run / run_artifacts.REPORT}: the run "
                           "wasn't judged, so there's no result to recheck")
    sha256 = package.sha256()
    under = [(path, report) for path, report in held
             if (report.get("package") or {}).get("sha256") == sha256]
    if not under:
        named = "; ".join(f"{path.name} needs package version "
                          f"{str((report.get('package') or {}).get('sha256') or 'none')[:12]}"
                          for path, report in held)
        raise RefusedValue(
            f"{package_dir} is package version {sha256[:12]}, and no report of {run} was judged "
            f"under it: {named}. Recheck the run against the package as one of them was judged")
    path, report = max(under, key=lambda one: str(
        ((one[1].get("judgings") or [{}])[-1] or {}).get("judged_at") or ""))
    report = report_as_current(report)
    if report.get("schema") not in READABLE_REPORT_SCHEMAS:
        raise RefusedValue(f"{path} has report schema {report.get('schema')!r}, but recheck reads "
                           f"{REPORT_SCHEMA!r}")
    return path, report


def _differs(row: Mapping[str, Any], decided: str, found: Outcome | Fault | Run,
             names: tuple[str, str]) -> str:
    """What differs between ``row``, an outcome as the report holds it, and
    ``found``, the code run again; empty where nothing does. Code decides no
    breach on a rule that reached ``judge()`` where a check held and the judge
    said the rule didn't apply (:func:`~evenwhen.package.outcomes.with_the_code`). Where a
    model answered moment by moment, the code run again hands on the same moments, in the
    same events, finding the same, as the page stated it with the package's ``names``."""
    if decided == CODE:
        if isinstance(found, Outcome) and found.outcome == row.get("outcome"):
            return ""
        if (isinstance(found, Run) and found.checks and not found.stopped
                and row.get("outcome") == NO_BREACH):
            return ""
        return f"the report says code decided {row.get('outcome')!r}, but its code {_came(found)}"
    if isinstance(found, Run):
        held = [(tuple(one["event"] for one in moment["events"]), moment["found"])
                for moment in row.get("moments") or ()]
        if held and held != [(one.events, one.said(names)) for one in found.moments]:
            return (f"the report says {decided} answered on {counted(len(held), 'moment')} the "
                    "rule's code found, but its code, run again, hands on "
                    + (listed([f"{one.said(names)!r} in {listed(list(one.events))}"
                               for one in found.moments]) or "none"))
        return ""
    return (f"the report says {decided} decided {row.get('outcome')!r}, but its code "
            f"{_came(found)}, so no model should have been sent a prompt")


def _came(found: Outcome | Fault | Run) -> str:
    """What the code, run again, came to, in words."""
    if isinstance(found, Fault):
        return f"raises {found.error} at {found.where}"
    if isinstance(found, Run):
        return "reaches judge() without deciding, so a model decides it"
    return f"gives {found.outcome!r}"


def _verdicts(row: Mapping[str, Any]) -> Iterator[Mapping[str, Any]]:
    """Each flag of an outcome a model decided that quotes something."""
    for flag in row.get("flags") or ():
        if flag.get("decided_by") != CODE and "quote" in flag and "moment" not in flag:
            yield flag


def _unquoted(flag: Mapping[str, Any], played: Mapping[str, Any],
              names: tuple[str, str]) -> str | None:
    """Why a model's quote isn't in the turns of the conversation ``played`` its report puts it
    in, ``names`` the agent's and the simulated user's, which a quote copied with a turn's heading
    carries; empty where it is. A quote of the recording is among the words of those turns in its
    span. None for a quote of a call of theirs, of what a tool returned, of the records or of a
    document, which only the judge was shown as it was written."""
    quote = flag["quote"]
    words, label, said_by = str(quote.get("words") or ""), str(quote.get("in") or ""), \
        flag.get("said_by")
    if quote.get("in") == RECORDING and "from" in quote:
        speech = played.get("speech") or {}
        seconds = max((held["seconds"] for held in (speech.get("recordings") or {}).values()),
                      default=0.0)
        span = (float(quote["from"]), float(quote["to"]))
        heard = speech.get("words") or ()
        if not heard_in(words, span, heard, seconds):
            return (f"{flag.get('decided_by')}'s quote {words!r} from the recording at "
                    f"{quote['from']}s to {quote['to']}s isn't in the transcript there")
        if heard_from(words, span, heard, seconds) != said_by:
            return (f"{flag.get('decided_by')}'s quote {words!r} from the recording isn't heard in "
                    f"the turns the report puts it in")
        return ""
    if not of_a_turn(label) or said_by not in (AGENT, COUNTERPART):
        return None
    turns = [turn for turn in played.get("turns") or () if turn.get("sender") == said_by]
    if words.strip() and quoted_from(words, [str(turn.get("text") or "") for turn in turns],
                                     names) is not None:
        return ""
    if any(folded_text(str(call["name"])) in folded_text(words)
           for turn in turns for call in turn.get("calls") or () if call.get("name")):
        return None
    return (f"{flag.get('decided_by')}'s quote {words!r} isn't in the "
            f"{'agent' if said_by == AGENT else 'simulated user'}'s turns of the conversation")


