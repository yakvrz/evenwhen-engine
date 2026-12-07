"""What the second pass costs: the share of the judge's pages it reads
again, and those pages priced."""
from __future__ import annotations

import json
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from evenwhen.core.contracts import BREACH, JUDGE_STAGE, READABLE_REPORT_SCHEMAS, report_as_current
from evenwhen.core.json_contracts import sha256_text
from evenwhen.core.judge_protocol import PROTOCOL_VERSION
from evenwhen.core.report_format import counted
from evenwhen.estimates import token_priors
from evenwhen.estimates.judging import judging_estimate
from evenwhen.estimates.pages import Judging, prefixes, reading_pages, with_the_trial
from evenwhen.evaluation import judge_setup, report_readers
from evenwhen.evaluation.answered import kept_answers
from evenwhen.evaluation.estimate_interface import PricedModel
from evenwhen.evaluation.judge_names import judge_name
from evenwhen.evaluation.judge_reply import protocol_layouts
from evenwhen.evaluation.page import Page, requirement_prefix
from evenwhen.evaluation.quote_found import flagged_by
from evenwhen.package.loaded import Package
from evenwhen.package.outcomes import CODE
from evenwhen.runs import artifacts as run_artifacts

#: The share of the judge's prompts a second pass's estimate takes to come to a flag, before
#: judged runs of the package measure it: a prior, a little above the share judges have flagged
#: over recorded runs, agents with planted faults among them.
FLAG_SHARE_PRIOR = 0.1

#: How many times the likely share of the judge's prompts that come to a flag the second pass's
#: reserve takes: how many flags a run gives varies widely around the likely share.
RESERVED_FLAG_SHARE = 2.0


def flag_share(runs: Sequence[Path], judge: tuple[str, str]) -> tuple[float, str]:
    """The share of the judge's prompts that come to a flag, and what it stands on: the flags a
    model decided over the outcomes a prompt was asked of, in the whole reports of this package's
    recorded runs judged by ``judge``, ``(model, effort)``, on every pair, weighed against
    :data:`FLAG_SHARE_PRIOR` as ``token_priors.blended`` weighs a measurement, each prompt a call;
    the prior alone where none is recorded."""
    flags = asked = 0
    for path in (path for run in runs for path in run_artifacts.reports(run)):
        try:
            report = report_as_current(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
        if (report.get("schema") not in READABLE_REPORT_SCHEMAS or report.get("sample")
                or report_readers.pending(report)
                or judge_setup.judge_models(report) != [judge[0]]
                or judge_setup.judge_effort(report, judge[0]) != judge[1]):
            continue
        rows = [row for episode in report["conversations"]
                for row in episode.get("requirements") or () if row.get("asked")]
        asked += len(rows)
        flags += sum(row["outcome"] == BREACH and row["decided_by"] != CODE for row in rows)
    named = judge_name(*judge)
    if not asked:
        return FLAG_SHARE_PRIOR, (f"{FLAG_SHARE_PRIOR:.0%} of the judge's prompts give a flag, an "
                                  "assumption: this package has no judged run recorded under "
                                  f"{named}")
    share = token_priors.blended(flags / asked, asked, FLAG_SHARE_PRIOR)
    return share, (f"{share:.0%} of the judge's prompts give a flag: {flags} of the {asked} "
                   f"prompts this package's runs sent {named}, weighted against an assumed "
                   f"{FLAG_SHARE_PRIOR:.0%} as {token_priors.PRIOR_WEIGHT_CALLS} prompts")


def second_pass_estimate(second_pass: PricedModel, prompts: float, page: float, *,
                         package: Package, runs_root: Path | None, runs: Sequence[Path],
                         judge: tuple[str, str], flagged: int | None = None
                         ) -> dict[str, Any]:
    """What a second pass is taken to cost, under ``second_pass``, and what that assumes: its
    flags are not known until the first pass has judged, so the likely figure takes the likely
    number of them, the figures a budget reserves :data:`RESERVED_FLAG_SHARE` times as many, and
    it is priced again once they are known. ``prompts`` is how many
    prompts the judge is put and hasn't answered, each of ``page`` tokens; :func:`flag_share`
    says how many of them it takes to come to a flag, and ``usd_every_prompt_flagged`` and the
    figure at the token cap price every one of them instead. ``flagged``, for a played run, is
    how many flags the judge's answers kept beside it already give that ``second_pass`` hasn't
    re-read (:func:`flags_kept`), each re-read whatever the share. Each page re-read begins as
    every page that asks a requirement does, so where no recorded call at the second pass's model
    holds that beginning, it is priced at the cold cache."""
    share, basis = flag_share(runs, judge)
    reader = judge_name(second_pass.model, second_pass.reasoning_effort)
    if flagged is not None and not flagged and not prompts:
        basis = (f"the judge has answered every prompt and {reader} has re-read every flag "
                 "those answers give, so there's nothing to re-read")
    elif flagged:
        basis = (f"the {counted(flagged, 'flag')} the judge's answers kept beside the run give "
                 f"that {reader} hasn't re-read yet, and, of the "
                 f"{counted(math.ceil(prompts), 'prompt')} the judge hasn't answered, {basis}")
    flagged = flagged or 0
    priors = token_priors.resolve_token_priors(
        runs_root, package=package.identity(), models={JUDGE_STAGE: second_pass.model},
        layouts={JUDGE_STAGE: protocol_layouts()},
        rows=reading_pages([(second_pass.model, second_pass.reasoning_effort)]),
        prefixes=prefixes(package))

    def priced(calls: float) -> dict[str, Any]:
        begins = {requirement_prefix(package.names): float(calls)} if calls else {}
        pages = Judging(float(calls), page, f"{calls:.0f} of the judge's flags, re-read",
                        prefixes=begins)
        return judging_estimate(with_the_trial(pages, calls > 0), second_pass,
                                token_priors=priors)

    likely = priced(flagged + math.ceil(prompts * share))
    reserved = priced(flagged + math.ceil(prompts * min(1.0, share * RESERVED_FLAG_SHARE)))
    every = priced(flagged + math.ceil(prompts))
    return {"model": second_pass.model, "reasoning_effort": second_pass.reasoning_effort,
            "assumes": basis, "calls": likely["calls"], "usd": likely["usd"],
            "usd_reserved": reserved["usd_reserved"], "usd_every_prompt_flagged": every["usd"],
            "usd_at_the_token_cap": every["usd_at_the_token_cap"]}


def flags_kept(run_path: Path, pages: Sequence[Page], *, judge: str,
               second_pass: str) -> tuple[int, int]:
    """Of ``pages``, the judge's prompts on a played run, how many the judge's answers kept
    beside the run already bring to a flag that the second pass's model, ``second_pass``,
    hasn't re-read, and how many the judge hasn't answered
    (:func:`~evenwhen.evaluation.quote_found.flagged_by`): the second pass re-reads each of the
    first, and a share of the second once they're answered. A flag the second pass has re-read
    costs nothing again."""
    kept = kept_answers(run_path, judge, PROTOCOL_VERSION, JUDGE_STAGE)
    re_read = set(kept_answers(run_path, second_pass, PROTOCOL_VERSION, JUDGE_STAGE))
    flagged = unanswered = 0
    for page in {one.whole: one for one in pages}.values():
        flag = flagged_by(page, kept)
        if flag is None:
            unanswered += 1
        elif flag and sha256_text(page.whole) not in re_read:
            flagged += 1
    return flagged, unanswered
