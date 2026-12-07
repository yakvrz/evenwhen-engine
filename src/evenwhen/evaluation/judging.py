"""Judging a run whose episodes are on disk.

Each episode played is judged by running every requirement in scope on it: its code first, with
no model, and, where the code leaves it to the statement, the judge, asked through its interface
(`evaluation/judge_interface.py`), reads the statement against the conversation. The judge's
outcome then stands beside what the code met on the same run, a read that stopped it or a check
that held (:func:`~evenwhen.package.outcomes.with_the_code`). An outcome code decided is never
asked of a model (:meth:`~evenwhen.package.outcomes.Outcome.decided_by_code`). Where the judge
has a brief check, each judged episode is also read against its counterpart's brief, which a
guard stop's charge rests on (:func:`~evenwhen.core.pricing.charge`).

A rule a prompt of which is asked anew is judged anew, and the report says, on each episode,
whether judging it again is priced (`core/pricing.py`). A run may be played without a judge, and
judged after from an answers file: where the file leaves a prompt unanswered, the pass writes a
partial report, each outcome waiting on a prompt pending. A pass is whole once no prompt is
pending.
"""
from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evenwhen.core import endings
from evenwhen.core.call_log import now_iso
from evenwhen.core.command_line import spelled
from evenwhen.core.contracts import (
    BRIEF_CHECK_STAGE,
    HEARING_STAGE,
    JUDGE_STAGE,
)
from evenwhen.core.data import read_jsonl
from evenwhen.core.endings import HEARING
from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.core.observer import Observer
from evenwhen.core.price_limit import PriceLimitReached
from evenwhen.core.pricing import (
    DEFAULT_RATES,
    Rates,
    charged_before,
    charged_by_the_pass,
    judged_again_totals,
    sample_charge,
    with_model_cost,
)
from evenwhen.core.refusal import Refusal, RefusedValue
from evenwhen.core.unfinished import BY_JUDGING, REFUSED, Unfinished
from evenwhen.episodes import ATTEMPT_MARK
from evenwhen.episodes.deadline import Cancelled, Deadline
from evenwhen.episodes.planned import load_planned
from evenwhen.episodes.reported_system import system_under_test
from evenwhen.episodes.stops import JUDGING, stop_entry, stopped_while_judging
from evenwhen.evaluation import (
    judge_setup,
    judged_before,
    judged_episodes,
    readings,
    record_readings,
    report_readers,
    results,
    selections,
    undecided,
)
from evenwhen.evaluation import report as report_module
from evenwhen.evaluation.agent_turns import with_agent_turns
from evenwhen.evaluation.charged_so_far import charged_so_far
from evenwhen.evaluation.digests import conversation_digest, digest_of
from evenwhen.evaluation.fault_triggers import undeclared
from evenwhen.evaluation.judge_interface import Judging, JudgingModel, PriceCeiling, SpendLimit
from evenwhen.evaluation.judge_names import judge_name
from evenwhen.evaluation.judged_before import (
    aside_name,
    judged_anew,
    recorded_judgings,
    report_or_none,
    stage_of,
)
from evenwhen.evaluation.judged_episodes import Held, PlayedEpisodes, Put, judged
from evenwhen.evaluation.package_files import approval_of, judging_error_of
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.evaluation.report_comparison import changed_from
from evenwhen.evaluation.second_passes import second_pass_ids
from evenwhen.package.loaded import Package, RequirementData
from evenwhen.package.metrics import measured as metrics_of
from evenwhen.package.recorded import Recorded
from evenwhen.package.speech_figures import refuse_stale
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import lineage
from evenwhen.runs.evidence import episode_snapshots
from evenwhen.runs.withheld import states_no_money

#: How many calls a judging pass asks at a time, unless it is told otherwise.
JUDGED_AT_ONCE = 32


@dataclass(frozen=True)
class JudgingSettings:
    """How a judging pass judges: the judge it asks (`evaluation/judge_interface.py`), and
    where the package's records are kept, the table of readings its models' answers are appended
    to among them; the rate card the run is charged at; the most the pass may be charged, in
    dollars (:func:`~evenwhen.core.pricing.charged_by_the_pass`), None for no limit; the deadline
    it is judged under, with what its caller asks to stop it sooner, and the most its model
    calls may bill, each None for none; whether its judge model was named for it rather than
    left to its stage's default, which prices a rule it judges again
    (:func:`~evenwhen.core.pricing.judged_again`); and what the service that charges the run
    charged each of its conversations, by the run's identifier, None where none does
    (:class:`Charged`)."""

    judge: Judging
    records: PackageRecords
    rates: Rates = DEFAULT_RATES
    price_limit_usd: float | None = None
    deadline: Deadline | None = None
    spend: SpendLimit | None = None
    model_named: bool = False
    charged: Callable[[str], Sequence[Mapping[str, Any]]] | None = None

    def model(self, stage: str) -> JudgingModel | None:
        """The judge's model of ``stage``, None where it has none."""
        return next((one for one in self.judge.models if one.stage == stage), None)


class Charged:
    """What Evenwhen's service charged a run's conversations, as it states it: one line for each
    conversation and each judging pass, ``judged_in`` when the pass began, or None for the
    conversation's simulated user replies or call, with Evenwhen's fee, ``fee_usd``, and what the
    model calls that served them cost, ``model_usd``."""

    def __init__(self, lines: Sequence[Mapping[str, Any]]) -> None:
        self.lines = list(lines)

    def model_usd(self, conversation: str | None, passes: Collection[str]) -> float:
        """The models' cost of ``conversation``, or of every conversation where it is None: of
        its play, whose replies are charged under each attempt at it, and of the passes begun at
        ``passes``."""
        def of_it(name: str) -> bool:
            return (conversation is None or name == conversation
                    or name.startswith(f"{conversation}{ATTEMPT_MARK}"))
        return round(sum(float(one["model_usd"]) for one in self.lines
                         if of_it(str(one["conversation"]))
                         and (one["judged_in"] is None or one["judged_in"] in passes)), 6)

    def model_usd_of_pass(self, judged_in: str) -> float:
        """The models' cost of the pass begun at ``judged_in``, over every conversation."""
        return round(sum(float(one["model_usd"]) for one in self.lines
                         if one["judged_in"] == judged_in), 6)

    def in_all_usd(self) -> float:
        """What the run has been charged in all, fees and models."""
        return round(sum(float(one["fee_usd"]) + float(one["model_usd"])
                         for one in self.lines), 6)


def refuse_unheard(requirements: Sequence[RequirementData], hearing: Any) -> None:
    """Refuse judging ``requirements`` with no model that hears, ``hearing``,
    where any of them is given ``RECORDING``."""
    unheard = [one.name for one in requirements if one.recording]
    if unheard and hearing is None:
        option = spelled(["--audio-judge-model", "<model>"])[:1]
        raise RefusedValue(
            f"{', '.join(unheard)} {'is' if len(unheard) == 1 else 'are'} given RECORDING, and "
            "judging a spoken conversation on its recording needs an audio judge",
            f": pass {option[0]}" if option else "")


def _finished_by_judging(refused: Refusal) -> Refusal:
    """``refused``, a refusal that stopped the judging of a run whose conversations are
    recorded, saying that judging the run again finishes it."""
    refused.unfinished = Unfinished(REFUSED, BY_JUDGING)
    return refused


def judge_run(*, package: Package, run_dir: str | Path, settings: JudgingSettings,
              only: Sequence[str] | None = None,
              selection: Mapping[str, Any] | None = None,
              second_pass: bool = False,
              recorded_episodes: Mapping[str, Recorded] | None = None,
              observer: Observer) -> dict[str, Any]:
    """Judge a run whose episodes are on disk, as ``settings`` say, saying to ``observer``
    what it notes and warns of: each requirement in
    scope run on each played episode, paying for the judging and never for the episodes
    again. The brief check, where given, decides on each judged episode
    whether the counterpart followed its brief, its page asked whatever
    requirements the pass names. The audio judge
    is asked in the judge's place the page of a requirement given
    ``RECORDING`` on a spoken episode, sent with its recording; a pass whose
    requirements in scope give any ``RECORDING`` refuses without a model that
    hears. With
    ``only``, just the requirements named are judged and their rows replace
    the ones on the report already there; every other requirement stays as
    the earlier judging pass left it. On a run with no report yet, the
    report holds the requirements named and no other, and names the
    package's others in ``rules_not_judged``, which a report of the whole
    package holds empty.

    ``selection``, a selection recorded beside the table, chooses the pairs
    instead: only the pairs it draws on this run are asked, whatever code
    would settle them, since none of their code runs and the model's answer on
    the page is the outcome (:func:`~evenwhen.package.outcomes.read_alone`), and
    the report holds those pairs alone. The report is then written beside the
    run's own under a name that says so, and never in its place, since a sample
    is no judging of the run as its package asks.

    With ``second_pass``, this pass is a run's second pass on that selection: what
    its model answered is recorded in the settings' table however the pass ends, so what stops
    it part way leaves the flags it answered read and the rest not re-read. The
    failure is raised as it was.

    What the report holds, where it is written and what it builds on, and what the pass does
    with the pages an answers file leaves unanswered, are said on the steps of
    :class:`_JudgingPass`.

    Each requirement on one episode is decided in order: its code, then, where the code leaves
    it to the statement, the judge (:func:`~evenwhen.evaluation.judged_episodes.judged`).

    Where the judge's deadline passes, no report is written, and
    :class:`~evenwhen.evaluation.judging_stopped.DeadlinePassed` is raised; where its spend
    stop would be passed, the same, and :class:`~evenwhen.evaluation.judging_stopped.SpendReached`
    is raised. A price limit holds
    what the pass is charged (:func:`~evenwhen.core.pricing.charged_by_the_pass`): where a
    page's charge would take that over it, counted from what the run's files can be charged so
    far beyond what its reports charged before, nothing for a sample, the same,
    the run's summary in its lineage records the stop under ``price_limit``, and
    :class:`~evenwhen.core.price_limit.PriceLimitReached` is raised; the next judging finishes
    it. Where the deadline's caller cancels the run, the same, under ``cancelled``, and
    :class:`~evenwhen.episodes.deadline.Cancelled` is raised.

    A judge that refuses the pass, as one whose model fails its smoke test does, refuses it
    before any rule is judged, and no report is written.

    A run whose spoken episodes were recorded under another episode schema
    is stale, and is refused before anything is written or any page asked
    (:func:`~evenwhen.package.speech_figures.refuse_stale`).

    ``recorded_episodes`` holds the run's episodes as the pass's estimate built them, by
    their ids (:func:`~evenwhen.estimates.pages.pages_put`), so the pass doesn't build them
    again, nor the speech models' results kept on them."""
    judging = _JudgingPass(package, Path(run_dir), settings, selection, second_pass, observer)
    judging.placed(only)
    judging.read_run()
    judging.read_judgings()
    judging.set_models()
    episodes = judging.judged(recorded_episodes)
    episodes, asked, tokens = judging.completed(episodes)
    return judging.written(judging.composed(episodes, asked, tokens))


class _JudgingPass:
    """One judging pass over a run on disk (:func:`judge_run`): what it judges under, where
    its report goes and what it builds on, the run's played episodes, the price ceiling it is
    held to, and what the judge answered. Its steps run in the order
    :func:`judge_run` calls them, each reading what the steps before it set."""

    def __init__(self, package: Package, out_path: Path, settings: JudgingSettings,
                 selection: Mapping[str, Any] | None, second_pass: bool,
                 observer: Observer) -> None:
        self.package, self.out_path, self.settings = package, out_path, settings
        self.observer = observer
        self.selection, self.second_pass = selection, second_pass
        # When this pass began: what names it in the report's judgings and in
        # each reply it is given.
        self.judged_at = now_iso()
        self.identity = package.identity()
        self.table = settings.records.readings
        readings.read_table(self.table)
        judge, brief_check = settings.model(JUDGE_STAGE), settings.model(BRIEF_CHECK_STAGE)
        self.model, self.effort = judge.model, judge.reasoning_effort
        self.brief_check = (judge_name(brief_check.model, brief_check.reasoning_effort)
                            if brief_check is not None else "")
        self.chosen = selection["id"] if selection is not None else None

    def placed(self, only: Sequence[str] | None) -> None:
        """Where the report goes, the report already there and what the pass keeps of it,
        and the requirements it judges and reports.

        A different judge — another model, or the same model at another reasoning effort — or a
        changed package writes a report named by its judge beside the original. A partial judging
        pass keeps earlier rows only from a report at that same destination judged under this same
        version of Evenwhen: the same commit, prompt version and package, and the same models
        (:func:`~evenwhen.evaluation.judged_before.set_aside`). Where the destination holds any
        other report, it builds on none of its rows and judges every requirement in full
        (:func:`~evenwhen.evaluation.judged_before.judged_in_full` says so beforehand). The report
        it set aside is kept, with its rendering, under ``set_aside/`` in the run, never written
        over (:func:`~evenwhen.evaluation.judged_before.kept_aside`), and the report it returns says
        which report it set aside, why, and where it is kept, ``{"set_aside": {"report", "why",
        "kept"}}``."""
        out_path, identity, settings = self.out_path, self.identity, self.settings
        self.report_name, self.beside, self.runs_report = judged_before.destination(
            out_path, identity["sha256"], self.model, self.effort, self.chosen)
        self.separate = self.beside is not None
        destination = report_or_none(out_path / self.report_name)
        self.before = judged_before.before(destination, self.report_name,
                                           self.runs_report if self.separate else None)
        partial = only is not None
        self.set_aside = (judged_before.set_aside(
            destination, out_path, identity["sha256"], judge=(self.model, self.effort),
            brief_check=stage_of(settings.model(BRIEF_CHECK_STAGE)),
            audio_judge=stage_of(settings.model(HEARING_STAGE)))
            if destination and partial else None)
        self.aside = destination
        if self.set_aside:
            destination, only = None, None
        self.destination, self.only = destination, only
        self.drawn = (selections.drawn_in_run(self.selection, self.package, out_path)
                      if self.selection is not None else None)
        self.in_scope = judged_episodes.in_scope(self.package, only, self.drawn)
        self.reported = [one.name for one in self.in_scope]
        if only is not None and not self.in_scope:
            raise RefusedValue("judging part of a run needs at least one rule")
        refuse_unheard(self.in_scope, settings.model(HEARING_STAGE))
        if only is not None and destination is not None:
            report_readers.refuse_partial(destination, f"{out_path / self.report_name}")
            held = set((destination.get("run_summary") or {}).get("requirements_in_scope") or ())
            self.reported = [one.name for one in self.package.requirements
                             if one.name in held or one.name in set(only)]

    def read_run(self) -> None:
        """The run's lineage, the agent it was played against, its played episodes and their
        snapshots, and what the pass judges under."""
        out_path = self.out_path
        self.run_lineage = lineage.load_lineage(out_path)
        if (self.run_lineage is None or not self.run_lineage.get("package")
                or self.run_lineage.get("receipt") is None):
            raise RefusedValue(f"{out_path} has no lineage.json with a package and run summary")
        self.agent, self.mutant = _mutant(self.run_lineage, self.package, self.observer)
        self.recorded_rows, self.played_rows, self.receipt = _played_rows(
            out_path, self.run_lineage, self.reported)
        self.snapshots = episode_snapshots(out_path, self.recorded_rows)
        self.judged_under = judge_setup.setup(self.model, self.effort, PROTOCOL_VERSION,
                                              selection=self.chosen)
        self.judging_error = _judging_error(self.settings.records.judging_error, self.identity,
                                            self.judged_under, self.observer)

    def read_judgings(self) -> None:
        """What this pass judges under, and each requirement's last judging on
        each episode as the run's reports record it, read before any page is
        asked; and the approval of the package version."""
        self.hears = _hearing_setup(self.settings.model(HEARING_STAGE))
        self.now = {**self.judged_under, **self.hears, "package_sha256": self.identity["sha256"]}
        recorded = recorded_judgings(self.out_path, str(self.run_lineage["run_id"]))
        if self.set_aside and self.aside is not None:
            # The report set aside is named where it is kept, as each requirement's last judging
            # in it is recorded.
            kept_as = aside_name(self.report_name, self.aside, self.judged_at)
            recorded = [(kept_as if name == self.report_name else name, held)
                        for name, held in recorded]
        self.recorded = recorded
        self.charged_before = charged_before(held for _, held in recorded)
        # A judging again is set against the run's last judging, a second pass against its
        # last second pass, and a labelling sample's pass against that sample's last pass.
        second_passes = second_pass_ids(self.out_path)
        self.last_judged = judged_before.last_judged(
            [(name, held) for name, held in recorded
             if (held.get("sample") in second_passes if self.second_pass
                 else held.get("sample") == self.chosen)])
        self.approval = _approval(self.settings.records.approvals, self.identity, self.observer)

    def set_models(self) -> None:
        """The price ceiling the pass is held to, and the rows of the earlier report a partial
        pass keeps."""
        settings = self.settings
        self.ceiling = (PriceCeiling(settings.price_limit_usd, settings.rates,
                                     None if self.selection is not None
                                     else charged_so_far(self.out_path, settings.rates,
                                                         self.charged_before["in_all_usd"]))
                        if settings.price_limit_usd is not None
                        and not settings.judge.from_answers_file else None)
        self.earlier = ({one["conversation_id"]: one
                         for one in (self.destination or {}).get("conversations") or ()}
                        if self.only is not None else {})

    def judged(self, recorded_episodes: Mapping[str, Recorded] | None) -> list[dict[str, Any]]:
        """The played episodes judged (:func:`~evenwhen.evaluation.judged_episodes.judged`).

        Judged from an answers file, a pass that meets a page the file does not answer leaves the
        pages the requirements need beside the run, whichever way those still unanswered are
        answered, and writes a partial report, each outcome still waiting on a page pending; the
        report it returns names the file and how many pages it holds, ``{"pages": {"file",
        "pending"}}``. A partial report is never read as the run's report: a later pass judges as
        though it were not there, and judging part of the run refuses it."""
        self.answered: list[Put] = []
        self.built = dict(recorded_episodes or {})
        try:
            try:
                played = PlayedEpisodes(self.played_rows, self.snapshots, self.out_path,
                                        str(self.run_lineage["run_id"]), self.built)
                found = judged(self.package, played, self.in_scope, self.settings.judge,
                               asked_in=self.judged_at,
                               held=Held(self.ceiling, self.settings.deadline,
                                         self.settings.spend),
                               drawn=self.drawn, answered=self.answered,
                               sample=None if self.second_pass else self.chosen)
            except Refusal as refused:
                _finished_by_judging(refused)
                raise
            except (PriceLimitReached, Cancelled) as reached:
                key, entry = stop_entry(reached, not_played=0, during=JUDGING)
                lineage.record_receipt(self.out_path, {
                    **stopped_while_judging(dict(self.run_lineage["receipt"])),
                    "played": len(self.played_rows), key: entry})
                raise
        except BaseException:
            if self.second_pass:
                record_readings.record_pass(self.table, str(self.run_lineage["run_id"]),
                                            self.selection, self.as_answered(),
                                            self.settings.judge.version)
            raise
        self.asked, self.tokens = found.asked, found.tokens
        self.prompts_pending = found.prompts_pending
        return found.episodes

    def as_answered(self) -> list[record_readings.Answered]:
        """What the pass's models answered, as the table of readings takes it."""
        return _as_answered(self.answered, self.played_rows, self.snapshots, self.judged_under,
                            self.hears)

    def completed(self, episodes: list[dict[str, Any]]
                  ) -> tuple[list[dict[str, Any]], dict[str, str | None], dict[str, int]]:
        """The episodes judged with their metrics, beside the earlier report's rows where the
        pass is partial, and each with its charge and what was judged anew on it; with when
        each page a result rests on was asked, by its fingerprint, and each such page's input
        tokens, as the judge gave them back."""
        out_path, only = self.out_path, self.only
        # By episode id: the episodes are in the order of their ids, the rows in
        # the order they were played.
        rows_of = {str(row["episode"]): row for row in self.played_rows}
        for episode in episodes:
            name = episode["conversation_id"]
            episode.update(metrics_of(rows_of[name], self.snapshots[name], self.package,
                                      out_path, self.built.get(name)))
        if only is not None:
            episodes = [_beside_earlier(one, self.earlier.get(one["conversation_id"]))
                        for one in episodes]
        # Each episode's charge, by how the run recorded it ending, the brief
        # check's reading of it, whether its judging is finished and the size of
        # each prompt the judge read on it, unless this is a sample's or a second
        # pass's; and, judged again, each requirement this pass judged anew on it.
        asked, names = self.asked, {one.name for one in self.in_scope}
        charged = self.charged()
        passes = {one["judged_at"] for one in self.judgings()}
        for episode in episodes:
            if self.selection is None:
                episode["charge"] = report_readers.charge_of(
                    episode, rows_of[episode["conversation_id"]], self.settings.rates,
                    carried=bool(self.run_lineage.get("carried")))
                if charged is not None:
                    episode["charge"] = with_model_cost(episode["charge"], charged.model_usd(
                        str(episode["conversation_id"]), passes))
            if self.recorded:
                episode["re_judged"] = judged_anew(
                    episode, names, asked, self.last_judged, self.now, self.settings.rates,
                    named=self.settings.model_named, second_pass=self.second_pass)
        return episodes, asked, self.tokens

    def composed(self, episodes: list[dict[str, Any]], asked: Mapping[str, str | None],
                 tokens: Mapping[str, int]) -> dict[str, Any]:
        """The report of the pass, not yet written.

        The report states everything the run left not decided, each planned episode the run holds no
        row of among them (:func:`~evenwhen.evaluation.undecided.not_played`); and each episode's
        charge, by how the run recorded it ending, the brief check's reading of it and whether its
        judging is finished and the prompts its call logs record
        (:func:`~evenwhen.evaluation.report_readers.charge_of`), with the run's totals, unless it is
        of a sample, which states what the prompts it asked come to, or a second pass. The report
        records each judging its rows stand from, ``judgings``: this pass, when it began, the judge
        configuration and the package it judged under and the requirements it judged, after those of
        the rows a partial pass keeps. A pass over a run whose reports record a judging already
        judges it again, partial or whole: each episode states each requirement it judged anew, a
        page of it met in this pass asked anew or answered by a reply asked since the requirement's
        last recorded judging (:meth:`~evenwhen.evaluation.kept_replies.Kept.asked`); and whether it
        is charged and why (:func:`~evenwhen.core.pricing.judged_again`), from that last judging,
        the latest any report of the run records, a second pass's from the latest any report of
        the run's second passes records (:func:`~evenwhen.evaluation.judged_before.last_judged`).
        The report states the run's totals, as ``re_judged``, with what the service charged for
        the pass's model calls where it states it, and what the pass is charged beside
        what the run had cost before and has cost in all, ``charged``
        (:func:`~evenwhen.core.pricing.charged_by_the_pass`). Its ``run`` names the run, the
        agent version the run was played against, and what it was played under. Its cost is the
        run's whole on the run's first report; a pass over a run already reported counts its own
        calls, beside the earlier figures of the report it judged after (:func:`_earlier`)."""
        only, out_path = self.only, self.out_path
        cost = _cost_of_pass(with_agent_turns(
            self.settings.judge.cost(str(self.run_lineage["run_id"]),
                                     whole_run=self.runs_report is None), out_path),
                             self.before, only)
        failed = (list(read_jsonl(out_path / run_artifacts.FAILED_TO_RUN))
                  if (out_path / run_artifacts.FAILED_TO_RUN).is_file() else [])
        unplayed = undecided.not_played(load_planned(out_path / run_artifacts.PLANNED_EPISODES),
                                        self.recorded_rows, self.receipt, failed)
        result = report_module.compose_report(package=self.package, episodes=episodes,
                                              receipt=self.receipt, cost=cost,
                                              system=system_under_test(self.played_rows),
                                              judging_error=self.judging_error,
                                              brief_check=self.brief_check, unplayed=unplayed,
                                              mutant=self.mutant, approval=self.approval)
        if self.selection is None:
            # A pass judging part of a run with no report under this version to build on holds
            # only the rules it judged, and says which of the package's it left out.
            holds = set(self.reported)
            result["rules_not_judged"] = [one.name for one in self.package.requirements
                                          if one.name not in holds]
            if "charges" in result:
                result["charges"]["rates"] = self.settings.rates.recorded()
        else:
            result["sample"] = self.chosen
            charged = self.charged()
            sampled = sample_charge(
                (size for page, size in tokens.items()
                 if asked.get(page) == self.judged_at and not self.second_pass),
                self.settings.rates)
            if charged is not None:
                sampled = with_model_cost(sampled, charged.model_usd_of_pass(self.judged_at))
            if not self.second_pass or charged is not None:
                result["sample_charge"] = sampled
        if self.before is not None:
            result["changed"] = changed_from(
                self.before[0], self.before[1], episodes,
                set(only) if only is not None else set(self.reported))
        result["judgings"] = self.judgings()
        if self.recorded:
            result["re_judged"] = judged_again_totals((one["re_judged"] for one in episodes),
                                                      self.settings.rates)
            if self.charged() is not None:
                result["re_judged"] = with_model_cost(
                    result["re_judged"], self.charged().model_usd_of_pass(self.judged_at))
        result["charged"] = self.charged_by_the_pass(result)
        return result

    def charged_by_the_pass(self, result: Mapping[str, Any]) -> dict[str, float]:
        """What the pass whose report is ``result`` is charged, beside what the run had cost
        before it and has cost in all (:func:`~evenwhen.core.pricing.charged_by_the_pass`). Where
        a service charges the run, it states what the run has been charged in all, and the pass
        adds what was charged since the latest report, whatever stopped part way before it."""
        charged = self.charged()
        if charged is None:
            return charged_by_the_pass(
                self.charged_before,
                charges_usd=(result.get("charges") or {}).get("price_usd"),
                judged_again_usd=(result.get("re_judged") or {}).get("price_usd", 0.0),
                sample_usd=(result.get("sample_charge") or {}).get("price_usd", 0.0))
        earlier, in_all = self.charged_before["in_all_usd"], charged.in_all_usd()
        return {"earlier_usd": earlier, "this_pass_usd": round(in_all - earlier, 6),
                "in_all_usd": in_all}

    def judgings(self) -> list[dict[str, Any]]:
        """Each judging the report's rows stand from: those of the rows a partial pass keeps,
        and this one."""
        return [
            *(((self.destination or {}).get("judgings") or ()) if self.only is not None else ()),
            {"judged_at": self.judged_at, **self.now,
             "requirements": [one.name for one in self.in_scope]}]

    def charged(self) -> Charged | None:
        """What the service that charges the run charged its conversations once the pass
        judged them, asked once; None where no service charges the run."""
        if self.settings.charged is None:
            return None
        if getattr(self, "_charged", None) is None:
            self._charged = Charged(self.settings.charged(str(self.run_lineage["run_id"])))
        return self._charged

    def written(self, result: dict[str, Any]) -> dict[str, Any]:
        """Record the judging in the run's lineage, write the report and the pages still
        unanswered, keep the report set aside, and record what the models answered;
        ``result`` with where each went.

        What the pass's models answered is appended to ``table``, the table of
        readings, beside the package unless it is given
        (:func:`~evenwhen.evaluation.readings.record_pass`), each pair's row what
        the model said on its page. What code decided is no model's answer, so it
        has no row; the report stays the run's evidence and the source of its
        figures."""
        out_path, run_lineage = self.out_path, self.run_lineage
        lineage.record_judging(out_path, self.judged_at, self.identity["sha256"])
        result["run"] = {"run_id": run_lineage["run_id"],
                         "agent_version": self.agent.get("agent_version"),
                         "package_sha256": run_lineage["package"]["sha256"],
                         "evidence_sha256": run_artifacts.evidence_sha256(out_path)}
        # The report a partial pass set aside is kept, never written over: the
        # judgings it records of the requirements this pass does not name are in
        # no other report.
        kept_aside = (judged_before.kept_aside(out_path, self.report_name, self.aside,
                                               self.judged_at)
                      if self.set_aside and self.aside is not None else None)
        result["artifacts"] = results.write_report(
            result, out_path, judge=self.model if self.separate else "",
            reasoning_effort=self.effort, selection=self.chosen)
        result["recorded"] = {"table": str(self.table), "by_reader": record_readings.record_pass(
            self.table, str(run_lineage["run_id"]), self.selection, self.as_answered(),
            self.settings.judge.version)}
        if self.prompts_pending:
            result["prompts"] = {"file": run_artifacts.PAGES, "pending": self.prompts_pending}
        if kept_aside is not None:
            result["set_aside"] = {"report": self.report_name, "why": self.set_aside,
                                   "kept": kept_aside}
        if self.beside is not None:
            result["beside"] = self.beside
        return result


def _mutant(run_lineage: Mapping[str, Any], package: Package, observer: Observer
            ) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """The agent the run's lineage records it was played against, and the mutant it was,
    None where it was none; noting each requirement the mutant is declared to break
    that ``package`` doesn't declare."""
    agent = (run_lineage.get("config") or {}).get("agent") or {}
    mutant = ({"agent_version": agent.get("agent_version"),
               **agent["mutant"]} if agent.get("mutant")
              else None)
    # A run refused a requirement its mutant breaks that the package does
    # not declare; judged again under a package that has since lost one, the
    # run is judged, and the report names it as not judged.
    for name in undeclared(mutant["breaks"], package) if mutant is not None else ():
        observer.status(f"note: the mutant is declared to break {name}, which {package.name} "
                        "doesn't declare, so this report lists it as not judged", quotes=True)
    return agent, mutant


def _played_rows(out_path: Path, run_lineage: Mapping[str, Any], reported: Sequence[str]
                 ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """The run's recorded episodes, refused where they are stale; those of them that played a
    conversation (``endings.played``), which alone are judged; and the run summary the report
    states, with how many were played and the requirements ``reported``. The count of episodes
    recorded is recorded in the lineage first."""
    rows = (list(read_jsonl(out_path / run_artifacts.EPISODES))
            if (out_path / run_artifacts.EPISODES).exists() else [])
    refuse_stale(rows, out_path / run_artifacts.EPISODES)
    played_rows = [row for row in rows if endings.played(row)]
    recorded = stopped_while_judging(dict(run_lineage["receipt"]))
    receipt = {**recorded, "played": len(played_rows), "requirements_in_scope": reported}
    # Execution is known before the judging: the row count is recorded now, so a judge failure
    # and a later recovery read the same fact. A stop of an earlier judging is no part of it,
    # since this one finishes it.
    lineage.record_receipt(out_path, {**recorded, "played": len(rows)})
    return rows, played_rows, receipt


def _cost_of_pass(spent: Mapping[str, Any], before: tuple[Mapping[str, Any], str] | None,
                  only: Sequence[str] | None) -> dict[str, Any]:
    """What the report says the run cost, ``spent`` as the judge states it: the run's whole on
    its first report, and otherwise this pass's own calls beside the earlier figures of the
    report it judged after. The models' turns are the run's cost once, so a run whose report is
    already there counts only this pass's calls."""
    cost = dict(spent)
    if before is not None:
        cost = {**cost, **_earlier(before[0]["cost"])}
    if only is not None:
        cost = {**cost, "partial": list(only)}
    return cost


def _as_answered(put: Sequence[Put], rows: Sequence[Mapping[str, Any]],
                 snapshots: Mapping[str, Sequence[Any]], judged_under: Mapping[str, Any],
                 hears: Mapping[str, Any]) -> list[record_readings.Answered]:
    """Each pair of ``put``, a pair once however many episodes hold its conversation, as
    the table takes it: by its digests, and by who it was put to, ``judged_under``, or
    where an audio judge was in the judge's seat, ``hears``."""
    reader = {JUDGE_STAGE: judge_setup.reader_name(judged_under)}
    heard = judge_setup.heard_setup(judged_under, hears)
    if heard is not None:
        reader[HEARING_STAGE] = judge_setup.reader_name(heard)
    digests = {str(row["episode"]): conversation_digest(
        row, snapshots[str(row["episode"])]) for row in rows}
    return list({(digests[one.episode], digest_of(one.requirement)): record_readings.Answered(
        digests[one.episode], digest_of(one.requirement), reader[one.stage], one.found)
        for one in put}.values())


def _hearing_setup(hearing: JudgingModel | None) -> dict[str, Any]:
    """The model of this pass that hears, in the judge's place, by its model
    and the effort it reasons at, null where the pass names none
    (:data:`~evenwhen.core.endings.HEARING`)."""
    model, effort = HEARING
    return {model: hearing.model if hearing is not None else None,
            effort: hearing.reasoning_effort if hearing is not None else None}


def _earlier(held: Mapping[str, Any]) -> dict[str, Any]:
    """What the report a pass judges after says the run had cost: its own
    figures and the earlier ones it carried, where it was itself judged
    after another. Money that is not known on either is not known in all, and a report whose
    cost was given without money (:func:`~evenwhen.runs.withheld.states_no_money`) carries none."""
    calls = {"earlier_calls": int(held.get("calls") or 0) + int(held.get("earlier_calls") or 0)}
    if states_no_money(held):
        return calls
    usd = [held.get("usd"), *([held["earlier_usd"]] if "earlier_usd" in held else [])]
    return {"earlier_usd": None if None in usd else round(sum(usd), 6), **calls}


def _judging_error(path: Path, package: Mapping[str, Any], setup: Mapping[str, Any],
                   observer: Observer) -> dict[str, Any] | None:
    """The figures of what the judging was measured at the report will show,
    read before the judging pays for anything, so a report carries those
    made before it was judged and never later ones: figures that cannot be
    read never cost the report the calls already paid for, so it is said
    once and the judging is left unmeasured."""
    try:
        return judging_error_of(path, package, setup)
    except ValueError as unreadable:
        observer.status(f"warning: {unreadable}; how often this report's judging is wrong isn't "
                        "measured", quotes=True)
        return None


def _approval(approvals: Path, package: Mapping[str, Any],
              observer: Observer) -> dict[str, Any] | None:
    """The approval of the package version the report will say, read before
    the judging pays for anything: an approvals file that cannot be read
    never costs the report the calls already paid for, so it is said once
    and the version is not approved."""
    try:
        return approval_of(approvals, package)
    except ValueError as unreadable:
        observer.status(f"warning: {unreadable}; this report's package version isn't approved",
                        quotes=True)
        return None


def _beside_earlier(fresh: Mapping[str, Any],
                    earlier: Mapping[str, Any] | None) -> dict[str, Any]:
    """One episode's requirement rows judged by a pass over some
    requirements, in place of the earlier report's rows for them; every other
    row stays as the earlier pass left it."""
    if earlier is None:
        return dict(fresh)
    by_requirement = {row["requirement"]: row for row in fresh["requirements"]}
    already = {row["requirement"] for row in earlier["requirements"]}
    return {**fresh, "requirements": [
        *(by_requirement.get(row["requirement"], row) for row in earlier["requirements"]),
        *(row for name, row in by_requirement.items() if name not in already)]}
