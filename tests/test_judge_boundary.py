"""Gate: only Evenwhen's side writes, asks and reads the judge's prompts, and reads the files the
judge and the simulated user keep beside a run.

A judging pass reaches the judge through one interface (`evaluation/judge_interface.py`): what
it sends is plain data, and what comes back holds no prompt, no prompt text and no raw reply.
The modules in :data:`JUDGE_SIDE` implement the judge in the engine's process: they write a
prompt, hold its text, ask a model, find a quote on a prompt, read a reply, and keep the
judge's own files. The modules in :data:`EVENWHENS_TOOLS` are Evenwhen's own tools, which read
those files, the call logs and the saved answers, for Evenwhen's figures and research. The scan
reads every other module's syntax tree for an import of one of either, by module or by a name in
one.

:data:`BUILDS_THE_JUDGE` names the modules that choose the judge a pass asks and build it, as
the jobs choose the model clients a run calls; they may import what builds it, the judge and its
model clients (:data:`THE_JUDGES_BUILDING`), and nothing else on the judge's side. A job asks the
estimate through its own interface (`evaluation/estimate_interface.py`), and
:data:`BUILDS_THE_ESTIMATE` names the one module that builds it and what it builds.
:data:`LAB_COMMANDS` names the lab's commands that use Evenwhen's tools, which may import them.
"""
from __future__ import annotations

import ast

from tree import PACKAGE, SRC

#: The modules of the judge in the engine's process, by their path under the source, each with
#: what it does.
JUDGE_SIDE: dict[str, str] = {
    "evaluation/judge_in_process.py": "the judge in the engine's process",
    "evaluation/asked_conversations.py": "asks a pass's prompts of its models",
    "evaluation/outcome.py": "reads a model's reply to a prompt",
    "evaluation/asking.py": "asks a model one prompt and keeps its replies",
    "evaluation/quote_found.py": "finds a reply's quotes on its prompt",
    "evaluation/judge_pages.py": "writes a conversation's prompts",
    "evaluation/trial.py": "the smoke test's prompts",
    "evaluation/page.py": "a prompt's parts and its text",
    "evaluation/page_asked_again.py": "a prompt asked again",
    "evaluation/page_brief.py": "the brief check's prompt",
    "evaluation/page_conversation.py": "a conversation as a prompt writes it",
    "evaluation/page_ending.py": "how a prompt says a conversation ended",
    "evaluation/page_moments.py": "the moments a prompt states",
    "evaluation/page_recording.py": "the recording a prompt is sent with",
    "evaluation/page_records.py": "the records as a prompt writes them",
    "evaluation/page_requirement.py": "a rule's prompt",
    "evaluation/page_text.py": "a prompt's wording helpers",
    "evaluation/page_tools.py": "the tools as a prompt declares them",
    "evaluation/kept_replies.py": "the replies kept beside a run, by the prompt each answers",
    "evaluation/answered.py": "an answers file, by the prompt each line answers",
    "evaluation/answers_lint.py": "reads an answers file against the prompts",
    "evaluation/logged_provider.py": "the judging models' call logs, each with its prompt",
}

#: Evenwhen's own tools, by their path under the source, each with what it does: they read the
#: call logs and the saved answers the judge and the simulated user keep beside a run.
EVENWHENS_TOOLS: dict[str, str] = {
    **{f"estimates/{name}.py": "the estimate of a run's price and model cost"
       for name in ("call", "call_pools", "chat", "held_units", "judging", "pages", "playing",
                    "price", "recorded_runs", "run_total", "second_pass", "spread",
                    "token_priors")},
    "estimates/in_process.py": "the estimate in the engine's process",
    "estimates/pass_estimate.py": "the estimate of a judging pass",
    "evaluation/price_so_far.py": "what a run's files can be charged so far, from the call logs",
    "evaluation/run_cost.py": "what a run's model calls cost, from the call logs",
    "evaluation/judging_cost.py": "what judging a set of reports took, from the call logs",
    "runs/call_health.py": "how a run's model calls went",
    "runs/cost_report.py": "what a run's model calls cost, by stage and model",
    "runs/cost_markdown.py": "the cost report, worded",
    "jobs/grant_gate.py": "a grant's standing, from what the run's calls billed",
    "evaluation/forms.py": "the research pages for labelling, which show the judge's whole page",
    "evaluation/reader_batches.py": "what a reader reads for a research sample: the judge's page",
}

#: The module that builds the estimate a job asks (`evaluation/estimate_interface.py`), and the
#: estimate in the engine's process, the one it may import of Evenwhen's tools for that.
BUILDS_THE_ESTIMATE = ("jobs/in_process.py", "estimates/in_process.py")

#: What the module that builds the estimate may import of Evenwhen's tools beside it, each with
#: what for: what the model calls cost Evenwhen and how long they took, as a run played without
#: a judge and a calibration state them.
THE_MODELS_COST = {"evaluation/run_cost.py": "what a run's model calls cost",
                   "evaluation/judging_cost.py": "what judging a set of reports took"}

#: The lab's commands that use Evenwhen's tools, each with what for.
LAB_COMMANDS: dict[str, str] = {
    "cli/cost.py": "`cost`: what a run's model calls cost",
    "cli/health.py": "`health`: how a run's model calls went",
    "jobs/reading_pages.py": "`label --out`: the research pages for labelling a sample",
    "jobs/in_process.py": "every command's grants: what a run is held to, from what it billed",
}

#: The modules that build the judge a pass asks, each with what it builds it for.
BUILDS_THE_JUDGE: dict[str, str] = {
    "jobs/in_process.py": "the judge of each pass in the engine's process, each model's client "
                          "with its calls logged",
    "jobs/judge_from_answers.py": "a pass from an answers file",
}

#: What the modules that build the judge may import of the judge's side: the judge in the
#: engine's process, and its model clients, a model's with its call log or an answers file, and
#: the reading of an answers file against the prompts it answers, which only the lab's judging
#: from an answers file does.
THE_JUDGES_BUILDING = frozenset({"evaluation/judge_in_process.py",
                                 "evaluation/logged_provider.py", "evaluation/answered.py",
                                 "evaluation/answers_lint.py"})

def _module_path(name: str) -> str | None:
    """The path under the source of the module named ``name``, by its import name."""
    parts = name.split(".")
    if parts[0] != PACKAGE:
        return None
    relative = "/".join(parts[1:])
    for candidate in (f"{relative}.py", f"{relative}/__init__.py"):
        if (SRC / candidate).is_file():
            return candidate
    return None


def imported(source: str) -> set[str]:
    """Each module of the source tree ``source`` imports, by its path under the source, a name
    imported from a package counted as the module it names where it is one."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {path for one in node.names if (path := _module_path(one.name))}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            for one in node.names:
                path = _module_path(f"{node.module}.{one.name}") or _module_path(node.module)
                if path:
                    found.add(path)
    return found


def _modules() -> dict[str, str]:
    return {path.relative_to(SRC).as_posix(): path.read_text(encoding="utf-8")
            for path in sorted(SRC.rglob("*.py"))}


def crossings() -> dict[tuple[str, str], int]:
    """Each import of a module on Evenwhen's side by a module that is not, by the two, beside
    nothing that allows it."""
    side = set(JUDGE_SIDE) | set(EVENWHENS_TOOLS)
    found = {}
    for relative, source in _modules().items():
        if relative in side:
            continue
        for path in imported(source):
            if path not in side:
                continue
            if relative in BUILDS_THE_JUDGE and path in THE_JUDGES_BUILDING:
                continue
            if (relative, path) == BUILDS_THE_ESTIMATE or (
                    relative == BUILDS_THE_ESTIMATE[0] and path in THE_MODELS_COST):
                continue
            if relative in LAB_COMMANDS and path in EVENWHENS_TOOLS:
                continue
            found[relative, path] = 1
    return found


def test_only_evenwhens_side_imports_evenwhens_side():
    unexplained = sorted(crossings())
    assert not unexplained, ("these modules import Evenwhen's side, which only Evenwhen's side, "
                             "the modules that build the judge and the lab's commands may: "
                             f"{unexplained}")


def test_every_entry_names_a_module_that_is_there():
    held = set(_modules())
    assert set(JUDGE_SIDE) <= held and set(BUILDS_THE_JUDGE) <= held
    assert set(EVENWHENS_TOOLS) <= held and set(LAB_COMMANDS) <= held
    assert set(BUILDS_THE_ESTIMATE) <= held
    assert THE_JUDGES_BUILDING <= set(JUDGE_SIDE)


def test_the_scan_finds_each_way_of_importing_a_module():
    source = '''
import evenwhen.evaluation.page
from evenwhen.evaluation import trial
from evenwhen.evaluation.outcome import brief_followed
from evenwhen.evaluation.judge_interface import Judging
'''
    assert imported(source) == {"evaluation/page.py", "evaluation/trial.py",
                                "evaluation/outcome.py", "evaluation/judge_interface.py"}
