"""Pairs of a conversation and a rule chosen for labelling, with what a person or a coding agent
reads for them, or, for flags, the page a person confirms or rejects each on; the labels an
annotator returned, recorded; and one flag marked confirmed or false. No model is called."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evenwhen.core import contracts
from evenwhen.core.contracts import AMBIGUOUS, BREACH, label_file
from evenwhen.core.observer import Observer
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.report_format import counted
from evenwhen.evaluation import (
    digests,
    disagreement_cases,
    flag_page,
    judged_pairs,
    record_readings,
    run_conversations,
    selections,
    versions,
)
from evenwhen.jobs.loading import say_what_the_load_said
from evenwhen.package.loader import DEFAULT_LOADING, PackageLoading, load
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs.lineage_schema import package_of_run
from evenwhen.runs.withheld import CustomerCopy

#: The flags page's file, in the folder ``label --out`` names.
FLAGS_PAGE = "flags.html"


def label_table(labels: str | None, package: str | None) -> Path:
    """The table of labels: ``labels`` where it names one, or the one beside ``package``;
    refused where neither is given."""
    if labels is not None:
        return Path(labels)
    if package is None:
        raise RefusedValue("no label table is named, and no package to find one beside",
                           "say which label table to use: pass --package <dir> for the one "
                           "beside the package, or --labels <path>", cli_statement="")
    return label_file(Path(package), contracts.READINGS_FILE)


@dataclass(frozen=True)
class PairChoice:
    """How pairs are chosen, by exactly one of: ``every`` pair; the ``flags`` a model raised;
    every flag the run raised, ``kept``; a ``sample`` of that many pairs of each rule, drawn by
    ``seed``, from each outcome where ``by_outcome``; and the pairs the run's report and those
    of the runs ``disagree`` names came to differently. A choice that rests on a run's results
    reads its report named ``report``."""

    every: bool = False
    flags: bool = False
    kept: bool = False
    sample: int | None = None
    by_outcome: bool = False
    disagree: Sequence[str] = ()
    report: str = run_artifacts.REPORT
    seed: str = "0"


@dataclass(frozen=True)
class ChooseRequest:
    """Pairs to choose over the conversations of the runs ``runs`` names and the rules of the
    package at ``package``, as it is now, loaded as ``loading`` says
    (:class:`~evenwhen.package.loader.PackageLoading`); the sample recorded beside the table at
    ``table``; with ``out``, what an annotator reads for them written there; and as a customer's
    copy, ``customer``, None for the operator's own
    (:class:`~evenwhen.runs.withheld.CustomerCopy`), whose page names no command to record what
    the annotator saves; and what writes the pages an annotator reads the pairs on, None where
    the caller writes none (:attr:`~evenwhen.jobs.services.Services.reading_pages`)."""

    package: str
    runs: Sequence[str]
    table: Path
    observer: Observer
    choice: PairChoice = field(default_factory=PairChoice)
    out: str | None = None
    loading: PackageLoading = DEFAULT_LOADING
    customer: CustomerCopy | None = None
    reading_pages: Callable[..., dict[str, Any]] | None = None


@dataclass(frozen=True)
class RecordRequest:
    """What an annotator returned, the files ``files``, recorded in the table at ``table`` as the
    labels of ``by``, an annotator of the kind ``annotator``."""

    files: Sequence[str]
    table: Path
    by: str
    annotator: str
    observer: Observer


@dataclass(frozen=True)
class MarkRequest:
    """One flag of the run ``runs`` names, by ``conversation``, the start of its ID or its whole
    digest, and ``rule``, marked ``mark`` as the label of the person ``by`` names; recorded in
    the table at ``labels``, or the one beside ``package``, by default the package the run
    records. The flag is one its report named ``report`` holds."""

    runs: Sequence[str]
    conversation: str | None
    rule: str | None
    mark: str
    by: str | None
    observer: Observer
    labels: str | None = None
    package: str | None = None
    report: str = run_artifacts.REPORT


def choose_pairs(request: ChooseRequest) -> dict[str, Any]:
    """Choose the pairs, the sample recorded beside the table, and, with ``out``, write what a
    person or a coding agent reads for them, in its two renderings. What was chosen and written,
    as the command prints it. A model in a normal run reads through ``judge --sample``, which
    takes the sample recorded here."""
    package = load(request.package, with_dry_run=True, loading=request.loading, plays=False)
    say_what_the_load_said(package, request.observer)
    runs = run_conversations.runs_at(list(request.runs))
    _refuse_mixed_label_runs(request.choice, request.package, runs)
    held: dict[str, run_conversations.Held] = {}
    for run in runs:
        for one in run_conversations.conversations_of(run).values():
            held.setdefault(digests.conversation_digest(one.row, one.snapshots), one)
    frame = [(conversation, requirement) for conversation in sorted(held)
             for requirement in digests.package_requirements(package)]
    selection = _selected(request.choice, frame, runs)
    if not selections.drawn_pairs(selection):
        raise RefusedValue("this sample has no pairs")
    selections.record_selection(request.table, selection)
    customer = request.customer
    if request.out is None:
        chosen = {"sample": selection["id"], "chosen": selection["chosen"],
                  "pairs": len(selections.drawn_pairs(selection)), "table": str(request.table)}
        return chosen if customer is None else customer.named(chosen)
    out = Path(request.out)
    out.mkdir(parents=True, exist_ok=True)
    if request.choice.flags or request.choice.kept:
        return _write_the_flags_page(request, selection, runs, out)
    if request.reading_pages is None:
        raise RefusedValue("this install writes no pages for an annotator to read pairs on",
                           ": choose flags with --flags or --all-flags, whose page marks each")
    return request.reading_pages(request, selection, package, held, out)


def _write_the_flags_page(request: ChooseRequest, selection: Mapping[str, Any],
                          runs: Sequence[Path], out: Path) -> dict[str, Any]:
    """Write the page a person confirms or rejects each flag of ``selection`` on
    (:func:`~evenwhen.evaluation.flag_page.flags_page`) into ``out``. What was chosen and
    written, as the command prints it."""
    flags = _flags_shown(selection, runs, request.choice.report)
    page = out / FLAGS_PAGE
    customer = request.customer
    text = flag_page.flags_page(flags, labels=str(request.table))
    page.write_text(text if customer is None else customer.named(text), encoding="utf-8")
    written = {"sample": selection["id"], "chosen": selection["chosen"], "pairs": len(flags),
               "page": str(page), "table": str(request.table)}
    return written if customer is None else customer.named(written)


def _flags_shown(selection: Mapping[str, Any], runs: Sequence[Path],
                 report: str) -> list[dict[str, Any]]:
    """Each flag ``selection`` draws, once, as the flags page shows it: its run, its
    conversation's ID, its rule, the rule's statement and the documents it names as the report
    holds them, what its judge configuration came to
    (:func:`~evenwhen.evaluation.disagreement_cases.read_under`), and the conversation
    (:func:`~evenwhen.evaluation.run_conversations.shown`)."""
    drawn = {(one["conversation"], one["requirement"])
             for one in selections.drawn_pairs(selection)}
    shown: dict[tuple[str, str], dict[str, Any]] = {}
    for run in runs:
        judged = judged_pairs.whole_report(run / report)
        rules = {one["requirement"]: one for one in judged["requirements"]}
        texts = {one["name"]: one["text"] for one in judged.get("references") or ()}
        held = run_conversations.conversations_of(run)
        for pair in judged_pairs.judged_pairs(run, judged):
            at = (pair.conversation, pair.requirement)
            if at not in drawn or at in shown or pair.row["outcome"] != BREACH:
                continue
            rule = rules[pair.row["requirement"]]
            episode = str(pair.episode["conversation_id"])
            shown[at] = {"run": str(run), "conversation_id": episode,
                         "rule": pair.row["requirement"], "statement": rule["statement"],
                         "documents": [{"name": name, "text": texts[name]}
                                       for name in rule.get("given") or ()],
                         "came_to": disagreement_cases.read_under(judged, pair.row),
                         "evidence": run_conversations.shown(held[episode])}
    return list(shown.values())


def record_labels(request: RecordRequest) -> dict[str, Any]:
    """Append what an annotator returned to the table: how many labels of each kind, with the
    table, as the command prints it."""
    counted_labels = record_readings.record([Path(one) for one in request.files], request.table,
                                            request.by, request.annotator)
    if counted_labels[AMBIGUOUS]:
        said = f"note: {counted(counted_labels[AMBIGUOUS], 'label')} said ambiguous"
        request.observer.status(
            f"{said}. Each is a rule to clarify by rewriting its statement", quotes=False,
            advice=". `evenwhen calibrate` lists each, to clarify by rewriting the rule's "
            "statement", cli_statement=said)
    return {"table": str(request.table), **counted_labels}


def mark_flag(request: MarkRequest) -> dict[str, Any]:
    """Record the mark on the one flag the request names
    (:func:`~evenwhen.evaluation.record_readings.record_mark`). What is named must be a flag the
    run's report holds. Nothing in the run changes. What was recorded, as the command prints
    it."""
    for flag, what, given in (("--conversation", "the conversation", request.conversation),
                              ("--rule", "the rule", request.rule),
                              ("--by", "who marks it", request.by)):
        if not (given or "").strip():
            raise RefusedValue(f"a mark is on one flag, by one person, and {what} isn't given",
                               f": pass {flag}",
                               cli_statement="--mark marks one flag, for one person")
    runs = run_conversations.runs_at(list(request.runs))
    if len(runs) != 1:
        raise RefusedValue(f"a mark is on a flag of one run, and {len(runs)} are named",
                           ": pass --run once, naming that run",
                           cli_statement="--mark marks a flag of one run")
    run = runs[0]
    package = request.package
    if request.labels is None and package is None:
        package = package_of_run(run)
        if not Path(package).is_dir():
            raise RefusedValue(f"{run} doesn't say where its package is now, so the table to "
                               "record the label in isn't known",
                               ": pass --package <dir> for the table beside the package, or "
                               "--labels <path>",
                               cli_statement=f"{run} doesn't say where its package is now, so "
                               "say where to record the label")
    table = label_table(request.labels, package)
    found = _the_flag(run, request)
    record_readings.record_mark(table, found, request.mark, str(request.by))
    by = str(request.by).strip()
    recorded = f"recorded {by}'s label in {table}. No result changes"
    request.observer.status(f"{recorded}: a calibration reads it as that person's label.",
                            quotes=False,
                            advice=": `evenwhen calibrate` reads it as that person's label.",
                            cli_statement=recorded)
    return {"table": str(table), "run": str(run),
            "conversation": str(found.episode["conversation_id"]), "rule": request.rule,
            "mark": request.mark, "by": by}


def _the_flag(run: Path, request: MarkRequest) -> judged_pairs.JudgedPair:
    """The flag of ``run`` the request names, refused where the run holds no such conversation,
    or several, or the rule isn't flagged on it."""
    pairs = judged_pairs.judged_pairs(run, judged_pairs.whole_report(run / request.report))
    wanted = str(request.conversation)
    episodes = {str(pair.episode["conversation_id"]) for pair in pairs
                if str(pair.episode["conversation_id"]).startswith(wanted)
                or pair.conversation == wanted}
    if not episodes:
        missing = f"{run} has no conversation with the ID or digest {wanted!r}"
        raise RefusedValue(f"{missing}. A conversation is named by its ID, or by the digest from "
                           "a batch of that run",
                           ". Pass the ID `evenwhen show` lists, or the digest from a batch of "
                           "that run. --mark marks one flag: to record the labels an annotator "
                           "returned for a batch, use `evenwhen label --record <file> --by <name> "
                           "--annotator <person or model>`", cli_statement=missing)
    if len(episodes) > 1:
        raise RefusedValue(f"{wanted!r} matches {len(episodes)} conversations: "
                           f"{', '.join(sorted(episodes))}. Give more of the ID")
    episode = episodes.pop()
    found = [pair for pair in pairs if str(pair.episode["conversation_id"]) == episode
             and pair.row["requirement"] == request.rule]
    if not found:
        raise RefusedValue(f"the report of {run} has no rule {request.rule} on conversation "
                           f"{episode}")
    if found[0].row["outcome"] != BREACH:
        raise RefusedValue(f"{request.rule} on conversation {episode} isn't a flag: its report "
                           f"says {found[0].row['outcome']}")
    return found[0]


def _selected(choice: PairChoice, frame: Sequence[tuple[str, str]],
              runs: Sequence[Path]) -> dict[str, Any]:
    """The selection the choice asks for, over the pairs of ``frame``: exactly
    one of every pair, the flags a model decided, every flag a run came to, a
    sample per requirement, or the pairs two runs came to differently."""
    asked = [flag for flag, given in (("--all", choice.every), ("--flags", choice.flags),
                                      ("--all-flags", choice.kept),
                                      ("--sample", choice.sample is not None),
                                      ("--disagree", bool(choice.disagree))) if given]
    if len(asked) != 1:
        raise RefusedValue("pairs to label are chosen in exactly one way: every pair, the flags a "
                           "model decided, every flag, a sample, or where two runs disagree; "
                           f"{len(asked)} ways were asked for",
                           cli_statement="label chooses its pairs with exactly one of --all, "
                           "--flags, --all-flags, --sample and --disagree: "
                           f"got {', '.join(asked) or 'none'}")
    if choice.every:
        return selections.every_pair(frame)

    def came_to(paths: Sequence[Path]) -> list[judged_pairs.JudgedPair]:
        return [pair for run in paths
                for pair in judged_pairs.judged_pairs(
                    run, judged_pairs.whole_report(run / choice.report))]

    if choice.sample is not None:
        stratum = ({(one.conversation, one.requirement): judged_pairs.verdict_of(one.row)
                    for one in came_to(runs)} if choice.by_outcome else {})
        return selections.sampled_pairs(frame, choice.sample, choice.seed, stratum,
                                        by_outcome=choice.by_outcome)
    if choice.flags:
        return selections.chosen_pairs(selections.FLAGS, frame,
                                       judged_pairs.flags_by_a_model(came_to(runs)))
    if choice.kept:
        return selections.chosen_pairs(selections.KEPT, frame,
                                       [(one.conversation, one.requirement)
                                        for one in came_to(runs)
                                        if one.row["outcome"] == BREACH])
    first = {(one.conversation, one.requirement): judged_pairs.verdict_of(one.row)
             for one in came_to(runs)}
    second = {(one.conversation, one.requirement): judged_pairs.verdict_of(one.row)
              for one in came_to(run_conversations.runs_at(list(choice.disagree)))}
    return selections.chosen_pairs(selections.DISAGREEMENT, frame,
                                   [at for at, said in first.items()
                                    if at in second and second[at] != said])


def _refuse_mixed_label_runs(choice: PairChoice, package: str, runs: Sequence[Path]) -> None:
    """Refuse the runs pooled into one sample, ``runs`` and those the choice's ``disagree``
    names, unless one version of Evenwhen played them all and, where the sample rests on what
    their reports came to, judged each report the choice names
    (:func:`~evenwhen.evaluation.versions.refuse_mixed`). The two sides of ``disagree`` are
    two judgings compared, so the models of each are compared only within its side."""
    reports = bool(choice.flags or choice.kept or choice.disagree
                   or (choice.sample is not None and choice.by_outcome))
    sides = {run: "run" for run in runs}
    if choice.disagree:
        sides.update({run: "disagree" for run in run_conversations.runs_at(list(choice.disagree))
                      if run not in sides})

    def version(run: Path) -> versions.Version:
        if not reports:
            return versions.played(run)
        path = run / choice.report
        return versions.judged(run, judged_pairs.whole_report(path),
                               name=versions.report_named(run, path), second_pass=False)

    found = {str(run): (version(run), side) for run, side in sides.items()}
    versions.refuse_mixed([one for one, _ in found.values()], package=package,
                          within=lambda one: found[str(one.run)][1])

