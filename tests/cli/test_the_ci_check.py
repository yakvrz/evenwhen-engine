"""The CI check a developer copies into their CI
(``docs/guides/ci-check.yml``), its steps run as GitHub runs them, with
bash, against the order desk with every model scripted
(``scripted_evenwhen.py``): the nightly job plays every scenario and keeps the run as the
baseline, and the pull request job fetches it, judges it under the package being tested,
plays the scenarios its file lists and lists the new flags against it, passing unless
``FAIL_ON_REGRESSION`` is set and a new code flag fails it, a new flag from the judge alone
never; a flag a model decided is re-read and listed where the annotator confirms it, a
second pass past the budget asks no model and stops nothing, a run its budget does not cover
is not started, and a pull request with no nightly baseline yet is refused."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

import order_desk_run as desk
from evenwhen.cli.compare import REGRESSION
from evenwhen.runs import artifacts as run_artifacts
from tree import DOCS, REPO

WORKFLOW = DOCS / "guides" / "ci-check.yml"
SCRIPTED = Path(__file__).resolve().parent / "scripted_evenwhen.py"

#: Each job's steps, in order, and whether this test runs each. It runs
#: Evenwhen's and the shell steps around them; checking out, setting Python up,
#: the cache and keeping a run are the runner's, installing the wheel is done
#: here by the checkout's source, and the agent is the scripted desk the package
#: reaches in its own process, with no staging API. Keeping the nightly run is
#: done here by copying it where the stand-in for `gh` downloads it from.
STEPS = {
    "baseline": [
        ("actions/checkout@v4", False),
        ("actions/setup-python@v5", False),
        ("Install Evenwhen", False),
        ("Start the staging API", False),
        ("Start the test hooks", False),
        ("Start the agent under test", False),
        ("Check the package reaches the agent", True),
        ("Estimate the run", True),
        ("Play every scenario", True),
        ("Keep the run as the baseline", False),
    ],
    "check": [
        ("actions/checkout@v4", False),
        ("actions/setup-python@v5", False),
        ("Install Evenwhen", False),
        ("Find the nightly baseline", True),
        ("Restore the baseline judged under this package", False),
        ("Download the baseline", True),
        ("Start the staging API", False),
        ("Start the test hooks", False),
        ("Start the agent under test", False),
        ("Check the package reaches the agent", True),
        ("Choose the scenarios", True),
        ("Estimate the run", True),
        ("Judge the baseline under this package", True),
        ("Keep the baseline judged under this package", False),
        ("Run the package against the new version", True),
        ("List what is new against the baseline", True),
        ("Keep the run", False),
    ],
}

A = "cancels_only_an_order_still_processing"
C = "tells_the_customer_whether_it_was_cancelled"
SCENARIO = "asks_to_cancel_a_shipped_order"
RUN_DIR = ".evenwhen/runs/order_desk/ci-1"
NIGHTLY_RUN_DIR = ".evenwhen/runs/order_desk/baseline-1"
BASELINE = ".evenwhen/baseline"
NIGHTLY_RUN_ID = "4242"
THE_RUN = "Run the package against the new version"
THE_LIST = "List what is new against the baseline"
THE_BASELINE_JUDGED = "Judge the baseline under this package"
#: The steps the pull request job runs before it estimates its run.
BEFORE_THE_ESTIMATE = ["Find the nightly baseline", "Download the baseline",
                    "Check the package reaches the agent", "Choose the scenarios"]


def _jobs() -> dict[str, str]:
    """Each job of the workflow, by its name, as its text."""
    text = WORKFLOW.read_text(encoding="utf-8")
    jobs = text[text.index("\njobs:\n") + len("\njobs:\n"):]
    parts = re.split(r"^  (\w+):\n", jobs, flags=re.M)[1:]
    return dict(zip(parts[::2], parts[1::2], strict=True))


def _steps(job: str = "check") -> list[tuple[str, str | None]]:
    """Each step of ``job``: its name, or what it uses where it has none, and its ``run:``
    script, dedented, or None where it runs none."""
    steps: list[tuple[str, str | None]] = []
    for chunk in re.split(r"^      - ", _jobs()[job], flags=re.M)[1:]:
        lines = ("      - " + chunk).splitlines()
        named = re.search(r"^\s+(?:- )?name: (.+)$", "\n".join(lines), re.M)
        used = re.search(r"^\s+(?:- )?uses: (.+)$", "\n".join(lines), re.M)
        script = None
        for at, line in enumerate(lines):
            if line.strip() == "run: |":
                block = []
                for following in lines[at + 1:]:
                    if following.strip() and len(following) - len(following.lstrip()) <= 8:
                        break
                    block.append(following)
                script = textwrap.dedent("\n".join(block)).strip() + "\n"
        steps.append(((named or used).group(1).strip(), script))
    return steps


def _step(job: str, name: str) -> str:
    """The text of one step of ``job``, by its name."""
    [chunk] = [one for one in re.split(r"^      - ", _jobs()[job], flags=re.M)[1:]
               if re.search(r"^\s+(?:- )?name: " + re.escape(name) + "$", "      - " + one,
                            re.M)]
    return chunk


def test_each_step_is_the_runners_or_a_script_that_reads_only_its_environment():
    """Every script reads what GitHub supplies from the job's environment,
    never from an expression written into it, so the test runs the same text
    the build does."""
    for job, expected in STEPS.items():
        steps = _steps(job)
        assert [name for name, _ in steps] == [name for name, _ in expected], job
        for (name, script), (_, ran) in zip(steps, expected, strict=True):
            assert ran <= (script is not None), name
            assert "${{" not in (script or ""), name


def _env_block(text: str, indent: str) -> dict[str, str]:
    """The ``env:`` at ``indent`` of ``text``, each name with the text it is set to."""
    found = re.search(rf"^{indent}env:\n((?:{indent}  .*\n|\s*\n)+)", text, re.M)
    return dict(re.findall(rf"^{indent}  (\w+): (.+)$", found.group(1), re.M)) if found else {}


def _job_env(job: str = "check") -> dict[str, str]:
    """The workflow's ``env:`` and ``job``'s, each name with the text it is set to."""
    text = WORKFLOW.read_text(encoding="utf-8")
    return {**_env_block(text[:text.index("\njobs:\n")], ""), **_env_block(_jobs()[job], "    ")}


def test_the_job_names_every_credential_the_scaffolds_registration_and_mocks_read():
    """Copied as written for the package `evenwhen init` writes, each job
    passes the credential its registration.json names and the tokens its mocks
    read, each from the repository's secrets, and the header and the guide say to
    set each; and it starts the staging API, the test hooks and the agent before it
    checks the connection."""
    from evenwhen.package import skeleton

    written = skeleton.files("evals")
    declared = json.loads(written["evals/registration.json"])
    read = {declared[hook]["credential"] for hook in ("set_up", "read_records")}
    for name in ("evals-mocks/staging.py", "evals-mocks/agent_service.py", "evals-mocks/hooks.py"):
        read |= set(re.findall(r"os\.environ(?:\.get\(|\[)[\"'](\w+)[\"']", written[name]))
    assert read == {"HOOKS_TOKEN", "STAGING_TOKEN"}
    guide = (DOCS / "guides" / "ci-check.md").read_text(encoding="utf-8")
    header = WORKFLOW.read_text(encoding="utf-8").split("\nname:")[0]
    for job in STEPS:
        env = _job_env(job)
        for name in read:
            assert re.fullmatch(r"\$\{\{ secrets\." + name + r" \}\}", env.get(name, "")), name
            assert name in header and f"`{name}`" in guide, name
        names = [name for name, _ in _steps(job)]
        assert (names.index("Start the staging API") < names.index("Start the test hooks")
                < names.index("Start the agent under test")
                < names.index("Check the package reaches the agent"))
        starts = dict(_steps(job))
        assert '"$PACKAGE-mocks/staging.py"' in starts["Start the staging API"]
        assert '"$PACKAGE-mocks/hooks.py"' in starts["Start the test hooks"]
        assert '"$PACKAGE-mocks/agent_service.py"' in starts["Start the agent under test"]
        assert "--setups --connect" in starts["Check the package reaches the agent"]
    assert set(written) >= {"evals-mocks/staging.py", "evals-mocks/agent_service.py",
                            "evals-mocks/hooks.py"}


def test_the_nightly_job_runs_on_main_on_a_schedule_and_by_hand_and_keeps_the_baseline():
    text = WORKFLOW.read_text(encoding="utf-8")
    triggers = text[text.index("\non:\n"):text.index("\npermissions:\n")]
    assert "  pull_request:\n" in triggers and "  workflow_dispatch:\n" in triggers
    assert re.search(r"  schedule:\n    - cron: \"[^\"]+\"\n", triggers)
    jobs = _jobs()
    assert "if: github.event_name != 'pull_request'" in jobs["baseline"]
    assert "if: github.event_name == 'pull_request'" in jobs["check"]
    played = dict(_steps("baseline"))["Play every scenario"]
    assert "--per-scenario 4" in played and "--scenarios" not in played
    assert '--second-pass-model "$SECOND_PASS_MODEL"' in played
    kept = _step("baseline", "Keep the run as the baseline")
    assert "uses: actions/upload-artifact@v4" in kept and "name: evenwhen-baseline" in kept
    assert "include-hidden-files: true" in kept


def test_the_check_reads_the_nightly_artifact_with_its_token_and_caches_it_judged():
    jobs = _jobs()
    assert re.search(r"^    permissions:\n      contents: read\n      actions: read\n",
                     jobs["check"], re.M)
    assert _job_env("check")["GH_TOKEN"] == "${{ github.token }}"
    restored = _step("check", "Restore the baseline judged under this package")
    saved = _step("check", "Keep the baseline judged under this package")
    assert "uses: actions/cache/restore@v4" in restored and "uses: actions/cache/save@v4" in saved
    key = ("key: evenwhen-baseline-${{ steps.nightly.outputs.run_id }}-"
           "${{ hashFiles(format('{0}/**', env.PACKAGE)) }}")
    assert key in restored and key in saved
    assert "path: ${{ env.BASELINE }}" in restored and "path: ${{ env.BASELINE }}" in saved
    names = [name for name, _ in _steps("check")]
    assert (names.index(THE_BASELINE_JUDGED) < names.index("Keep the baseline judged under this package")
            < names.index(THE_RUN))


def _reader() -> tuple[str, str, str]:
    """The model of the second pass as the job names it, the effort it reasons at, and how
    the table names them together."""
    env = _job_env()
    model, effort = env["SECOND_PASS_MODEL"], env["SECOND_PASS_EFFORT"]
    return model, effort, f"{model} at {effort}"


#: A stand-in for `gh`: ``run list`` prints the nightly run's id, where there is one, and
#: ``run download`` copies the artifact it names from where the nightly job's was kept. Each
#: call's arguments are appended to a log.
GH = r"""#!/bin/sh
printf '%s\n' "$*" >> "$EVENWHEN_TEST_GH_LOG"
case "$1 $2" in
  "run list") [ -n "$EVENWHEN_TEST_NIGHTLY" ] && echo "$EVENWHEN_TEST_NIGHTLY"; exit 0 ;;
  "run download")
    while [ $# -gt 0 ]; do
      case "$1" in --name) name=$2; shift ;; --dir) dir=$2; shift ;; esac
      shift
    done
    mkdir -p "$dir" && cp -R "$EVENWHEN_TEST_ARTIFACTS/$name/." "$dir" ;;
  *) echo "gh: not scripted: $*" >&2; exit 1 ;;
esac
"""


def _checkout(where: Path) -> Path:
    """A checkout of the repository, with the order desk as its package, and `evenwhen` and
    `gh` on its path."""
    where.mkdir(parents=True)
    package = desk.package(where)
    # The desk answers the connection check's greeting too.
    agent = package / "agent.py"
    scripted = agent.read_text(encoding="utf-8")
    assert scripted.count("SCRIPT = {\n") == 1
    agent.write_text(scripted.replace(
        "SCRIPT = {\n", 'SCRIPT = {\n    "Hello.": ("How can I help?", None),\n'),
        encoding="utf-8")
    bin_dir = where / "bin"
    bin_dir.mkdir()
    (bin_dir / "evenwhen").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{SCRIPTED}" "$@"\n')
    (bin_dir / "gh").write_text(GH)
    for one in bin_dir.iterdir():
        one.chmod(0o755)
    return where


def _run_job(job: str, checkout: Path, env: dict[str, str]) -> list[dict]:
    """The steps of ``job`` this test runs, each as GitHub runs it, stopping, as the build
    does, at the first that fails."""
    ran = []
    for (name, script), (_, runs) in zip(_steps(job), STEPS[job], strict=True):
        if not runs:
            continue
        done = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
                              cwd=checkout, env=env, capture_output=True, text=True,
                              timeout=120)
        ran.append({"step": name, "code": done.returncode, "stdout": done.stdout,
                    "stderr": done.stderr})
        if done.returncode:
            break
    return ran


def _env(checkout: Path, runner: Path, run_dir: str, **set_to: str) -> dict[str, str]:
    """A job's environment as GitHub gives it in ``checkout``, with ``set_to`` over it."""
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("EVENWHEN_") and not key.endswith("_API_KEY")}
    model, reasons_at, _ = _reader()
    env.update({
        "PATH": os.pathsep.join([str(checkout / "bin"), str(Path(sys.executable).parent),
                                 env.get("PATH", "")]),
        "PYTHONPATH": str(REPO / "src"),
        "EVENWHEN_MODEL_RATES": "scripted-customer=1,0.1,2;scripted-judge=1,0.1,2",
        "PACKAGE": "order_desk", "AGENT_VERSION": "abc123", "RUN_DIR": run_dir,
        "SECOND_PASS_MODEL": model, "SECOND_PASS_EFFORT": reasons_at,
        "RUNNER_TEMP": str(runner), "GITHUB_STEP_SUMMARY": str(runner / "step_summary.md"),
        "GITHUB_OUTPUT": str(runner / "output"), "GITHUB_REPOSITORY": "acme/desk",
        "GITHUB_RUN_ID": "1", "GITHUB_WORKFLOW_REF":
            "acme/desk/.github/workflows/evenwhen.yml@refs/pull/7/merge",
        "EVENWHEN_SCRIPTED_ARGV": str(runner / "argv.jsonl"),
        "EVENWHEN_TEST_GH_LOG": str(runner / "gh.log"), **set_to})
    runner.mkdir(parents=True)
    return env


#: Builds a directory once for the test session (the ``built_once`` fixture).
_BUILT_ONCE = None


@pytest.fixture(autouse=True)
def _nightly_runs_are_built_once(built_once):
    global _BUILT_ONCE
    _BUILT_ONCE = built_once


def _nightly(model: str, effort: str, version: str, reader: str) -> Path:
    """The nightly job on main's checkout, played once in the test session for
    each setting: the second pass's ``model`` and ``effort``, the release
    ``version`` and the second pass coming to ``reader``. It holds the
    checkout, ``main``, the runner's directory, ``main-runner``, and the
    steps it ran, ``steps.json``."""

    def play(where: Path) -> None:
        main = _checkout(where / "main")
        env = _env(main, where / "main-runner", NIGHTLY_RUN_DIR, SECOND_PASS_MODEL=model,
                   SECOND_PASS_EFFORT=effort, EVENWHEN_TEST_ARTIFACTS=str(where / "artifacts"),
                   BUDGET_LIMIT_USD="5", BUDGET="", EVENWHEN_SCRIPTED_FLAG_SHARE="",
                   EVENWHEN_SCRIPTED_AGENT_VERSION=version, EVENWHEN_SCRIPTED_READER=reader)
        steps = _run_job("baseline", main, env)
        assert steps[-1]["code"] == 0, steps[-1]
        (where / "steps.json").write_text(json.dumps(steps), encoding="utf-8")

    return _BUILT_ONCE(f"nightly-{model}-{effort}-{version}-{reader}".replace("/", "_"), play)


def _build(tmp_path: Path, version: str, limit: str = "5", budget: str = "",
           reader: str = "keeps", second_pass: bool = True,
           of_the_baseline: str = "keeps-the-policy", baseline_reader: str | None = None,
           nightly: bool = True, reworded: bool = False, scenarios: str | None = None,
           effort: str | None = None, fail_on_regression: bool = False,
           flag_share: str = "") -> dict:
    """The workflow on the scripted order desk: the nightly job on main's checkout, playing
    the release ``of_the_baseline`` with its second pass coming to ``baseline_reader``, or to
    ``reader`` where none is given, unless ``nightly`` is false; then the pull request job on a
    checkout of its own, whose agent is ``version``, under the budget limit ``limit``, with
    ``EVENWHEN_BUDGET`` set to ``budget``, empty as GitHub gives a variable not set. The pull
    request rewords C where ``reworded`` is true, and lists the scenarios ``scenarios`` holds,
    in the file ``EVENWHEN_SCENARIOS`` names, where it is given. The second pass's model comes
    to ``reader``, ``SECOND_PASS_MODEL`` is none where ``second_pass`` is false, its
    ``SECOND_PASS_EFFORT`` is ``effort`` where one is given, ``fail_on_regression`` sets the
    job's ``FAIL_ON_REGRESSION``, and ``flag_share`` is what share of the judge's prompts the
    estimate takes to come to a flag."""
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    baseline_reader = baseline_reader or reader
    shared = {"SECOND_PASS_MODEL": _reader()[0] if second_pass else "none",
              "SECOND_PASS_EFFORT": effort or _reader()[1],
              "EVENWHEN_TEST_ARTIFACTS": str(artifacts)}
    nightly_steps: list[dict] = []
    if nightly:
        played = _nightly(shared["SECOND_PASS_MODEL"], shared["SECOND_PASS_EFFORT"],
                          of_the_baseline, baseline_reader)
        for name in ("main", "main-runner"):
            shutil.copytree(played / name, tmp_path / name)
        nightly_steps = json.loads((played / "steps.json").read_text(encoding="utf-8"))
        shutil.copytree(tmp_path / "main" / NIGHTLY_RUN_DIR, artifacts / "evenwhen-baseline")
    checkout = _checkout(tmp_path / "pr")
    if (tmp_path / "grants").is_dir():
        shutil.copytree(tmp_path / "grants", checkout / "grants")
    if reworded:
        _reword(checkout / "order_desk")
    if scenarios is not None:
        (checkout / "ci").mkdir()
        (checkout / "ci" / "scenarios.txt").write_text(scenarios, encoding="utf-8")
    runner = tmp_path / "runner"
    env = _env(checkout, runner, RUN_DIR, **shared, BASELINE=BASELINE,
               BUDGET_LIMIT_USD=limit, BUDGET=budget, EVENWHEN_SCRIPTED_FLAG_SHARE=flag_share,
               SCENARIOS="ci/scenarios.txt" if scenarios is not None else "",
               FAIL_ON_REGRESSION="true" if fail_on_regression else "",
               EVENWHEN_TEST_NIGHTLY=NIGHTLY_RUN_ID if nightly else "",
               EVENWHEN_SCRIPTED_AGENT_VERSION=version, EVENWHEN_SCRIPTED_READER=reader,
               EVENWHEN_SCRIPTED_BASELINE_VERSION=of_the_baseline,
               EVENWHEN_SCRIPTED_BASELINE_READER=baseline_reader)
    ran = _run_job("check", checkout, env)
    summary = runner / "step_summary.md"
    return {"steps": ran, "code": ran[-1]["code"], "said": ran[-1]["stdout"],
            "summary": summary.read_text(encoding="utf-8") if summary.exists() else "",
            "run": checkout / RUN_DIR, "baseline": checkout / BASELINE, "runner": runner,
            "env": env, "checkout": checkout, "nightly": nightly_steps,
            "nightly_run": tmp_path / "main" / NIGHTLY_RUN_DIR}


def _reword(package: Path) -> None:
    """The package with C reworded."""
    path = package / "requirements.py"
    written = path.read_text(encoding="utf-8")
    old = '"cancelled, and why when it was not.")'
    assert written.count(old) == 1
    path.write_text(written.replace(old, '"cancelled, and why when it was not. It says so plainly.")'),
                    encoding="utf-8")


def _comparison(built: dict) -> dict:
    """The comparison the build kept."""
    return json.loads((built["runner"] / "new-flags" / "comparison.json").read_text(
        encoding="utf-8"))


def _labels(run: Path) -> set[str]:
    """Who the run's table holds a label by."""
    return {row["reader"] for row in map(json.loads, (run / "labels.jsonl").read_text(
        encoding="utf-8").splitlines())}


def _commands(built: dict, name: str) -> list[list[str]]:
    """Each ``evenwhen <name>`` the pull request job ran, by its arguments."""
    return [argv for argv in map(json.loads, (built["runner"] / "argv.jsonl").read_text(
        encoding="utf-8").splitlines()) if argv[:1] == [name]]


def test_a_build_with_nothing_new_goes_on(tmp_path):
    built = _build(tmp_path, "keeps-the-policy")
    assert [one["step"] for one in built["steps"]] == [
        name for name, runs in STEPS["check"] if runs], built["steps"]
    assert built["code"] == 0, built["steps"][-1]
    assert "Evenwhen: the comparison ran." in built["said"]
    assert "model cost: likely $" in built["summary"] and "price: " not in built["summary"]
    assert "second pass: likely $" in built["summary"]
    assert "## New flags from code checks: 0" in built["summary"]
    # It holds no flag, so no model re-read anything, and nothing was refused for that.
    assert "nothing to re-read" in built["steps"][-2]["stdout"]
    assert not (built["run"] / "labels.jsonl").exists()
    assert "second_pass" not in _comparison(built)
    # With no budget named, the build writes one of the limit, and the run cites it.
    cited = _cited(built)
    assert (cited["path"], cited["approved_usd"]) == (str(built["runner"] / "budget.json"), 5)


def test_a_new_code_flag_is_listed_and_the_job_passes(tmp_path):
    built = _build(tmp_path, "cancels-a-shipped-order")
    assert built["code"] == 0, built["steps"][-1]
    assert built["steps"][-1]["step"] == THE_LIST
    assert "::error::" not in built["said"]
    assert "## New flags from code checks: 1" in built["summary"] and f"- `{A}` on `{SCENARIO}`:" in (
        built["summary"])
    # Its one flag was code's, so no model re-read it.
    assert "nothing to re-read" in built["steps"][-2]["stdout"]
    assert (built["runner"] / "new-flags" / "comparison.json").is_file()


def test_fail_on_regression_fails_the_job_on_a_new_code_flag(tmp_path):
    built = _build(tmp_path, "cancels-a-shipped-order", fail_on_regression=True)
    assert built["code"] == REGRESSION, built["steps"][-1]
    assert built["steps"][-1]["step"] == THE_LIST
    assert "::error::Evenwhen: a regression against the baseline." in built["said"]
    assert f"- new flag from a code check: `{A}` on `{SCENARIO}`" in built["steps"][-1]["stderr"]
    assert "## New flags from code checks: 1" in built["summary"]
    # The run wrote its report and exited 0: the job fails at the comparison.
    assert built["steps"][-2]["code"] == 0
    assert (built["runner"] / "new-flags" / "comparison.json").is_file()


def test_fail_on_regression_passes_the_job_on_a_new_flag_from_the_llm_judge_alone(tmp_path):
    built = _build(tmp_path, "says-too-little", reader="keeps", fail_on_regression=True)
    assert built["code"] == 0, built["steps"][-1]
    assert "## New flags from the LLM judge: 1" in built["summary"]
    assert "## Rules whose flag rate rose: 0" in built["summary"]


def test_fail_on_regression_passes_with_nothing_new(tmp_path):
    built = _build(tmp_path, "keeps-the-policy", fail_on_regression=True)
    assert built["code"] == 0, built["steps"][-1]


def test_a_flag_the_second_pass_confirms_is_listed_and_the_job_passes(tmp_path):
    built = _build(tmp_path, "says-too-little", reader="keeps")
    assert built["code"] == 0, built["steps"][-1]
    assert "## New flags from the LLM judge: 1" in built["summary"] and "- `tells_the_customer_whether_it_was_" in (
        built["summary"])
    assert "Any new flag is in the summary" in built["said"]
    reader = _reader()[2]
    assert f"Second pass by {reader}." in built["summary"]
    held = _comparison(built)["second_pass"]
    assert held["annotator"] == reader
    assert held["candidate"] == {"confirmed": 1, "rejected": 0, "not_re_read": 0}
    assert "not_re_read" not in _comparison(built)["new_flags"][0]
    # The answers are kept with the run, and it verifies with them.
    assert _labels(built["run"]) == {reader}
    verified = subprocess.run(["evenwhen", "verify", str(built["run"])], cwd=tmp_path,
                              env=built["env"], capture_output=True, text=True, timeout=120)
    assert verified.returncode == 0, verified.stdout + verified.stderr


def test_a_flag_the_second_pass_rejects_is_not_listed(tmp_path):
    built = _build(tmp_path, "says-too-little", reader="drops")
    assert built["code"] == 0, built["steps"][-1]
    assert "## New flags from the LLM judge: 0" in built["summary"]
    assert _comparison(built)["second_pass"]["candidate"] == {"confirmed": 0, "rejected": 1,
                                                             "not_re_read": 0}


def test_a_build_can_leave_the_second_pass_out(tmp_path):
    """With no model named, nothing is re-read or paid for, and the list holds the flag as
    its judge left it."""
    built = _build(tmp_path, "says-too-little", reader="drops", second_pass=False)
    assert built["code"] == 0, built["steps"][-1]
    assert "second pass" not in built["steps"][-2]["stdout"].lower()
    assert "## New flags from the LLM judge: 1" in built["summary"] and "Second pass by" not in built["summary"]
    assert not (built["run"] / "labels.jsonl").exists()
    assert "second_pass" not in _comparison(built)


def test_the_baselines_flags_re_read_in_the_nightly_run_count_with_it(tmp_path):
    """Its table is in its directory, and what it re-read counts with a run that holds no flag
    of its own, which re-reads nothing."""
    built = _build(tmp_path, "keeps-the-policy", of_the_baseline="says-too-little",
                   baseline_reader="drops")
    assert built["code"] == 0, built["steps"][-1]
    assert (built["nightly_run"] / "labels.jsonl").is_file()
    assert (built["baseline"] / "labels.jsonl").is_file()
    assert not (built["run"] / "labels.jsonl").exists()
    held = _comparison(built)["second_pass"]
    assert held["baseline"] == {"confirmed": 0, "rejected": 1, "not_re_read": 0}
    assert held["candidate"] == {"confirmed": 0, "rejected": 0, "not_re_read": 0}
    # The second pass's report is no judging of the baseline.
    assert _comparison(built)["baseline"]["runs"] == 1


def test_a_compare_reads_the_tables_of_both_sides(tmp_path):
    built = _build(tmp_path, "says-too-little", of_the_baseline="says-too-little",
                   baseline_reader="keeps", reader="keeps")
    assert built["code"] == 0, built["steps"][-1]
    assert "## New flags from the LLM judge: 0" in built["summary"]
    held = _comparison(built)["second_pass"]
    assert held["baseline"]["confirmed"] == held["candidate"]["confirmed"] == 1


def _the_run(built: dict) -> dict:
    """What the build's step that runs the package did."""
    return next(one for one in built["steps"] if one["step"] == THE_RUN)


def _left_out(built: dict) -> None:
    """The run's step asked no model of the second pass, said so as a warning and in the
    summary, and exited 0, and the build went on to the list and passed."""
    ran = _the_run(built)
    assert ran["code"] == 0 and built["code"] == 0, built["steps"]
    said = "the second pass by openai/gpt-6.1-terra at high is left out"
    assert f"::warning::{said}" in ran["stdout"] and said in built["summary"]
    assert "not re-read" in ran["stdout"]
    assert "::error::" not in ran["stdout"]
    assert not list(built["run"].glob("report.*+selection-*"))
    assert built["steps"][-1]["step"] == THE_LIST


def _committed_budget(tmp_path: Path, usd: str) -> str:
    """A budget the repository holds, written with `evenwhen budget`, by its
    path from the checkout."""
    (tmp_path / "grants").mkdir()
    assert desk.exited(["budget", "--out", str(tmp_path / "grants" / "ci.json"),
                        "--approved-usd", usd, "--scope", "Does each build keep its policy?",
                        "--approved-on", "2026-10-01"]) in (0, None)
    return "grants/ci.json"


def _reserves_the_first_pass(tmp_path: Path) -> float:
    """What a run of the version that says too little reserves, with the estimate taking it that
    no prompt comes to a flag."""
    probe = tmp_path / "probe"
    probe.mkdir()
    built = _build(probe, "says-too-little", flag_share="0")
    return json.loads((built["run"] / "lineage.json").read_text(encoding="utf-8"))[
        "config"]["estimate"]["cost_usd"]["usd_reserved"]


def test_a_second_pass_past_the_budget_asks_no_model_and_stops_nothing(tmp_path):
    """The estimate assumed no flag, so the budget fits the run and has too little left for the
    second pass once one comes: the flag it did not read counts, and the list says it was not
    re-read."""
    given = tmp_path / "given"
    given.mkdir()
    budget = _committed_budget(given, str(_reserves_the_first_pass(tmp_path) * 1.01))
    built = _build(given, "says-too-little", budget=budget, flag_share="0")
    _left_out(built)
    assert "## New flags from the LLM judge: 1" in built["summary"]
    held = _comparison(built)["second_pass"]
    assert held["annotator"] == _reader()[2]
    assert held["candidate"] == {"confirmed": 0, "rejected": 0, "not_re_read": 1}
    assert _comparison(built)["new_flags"][0]["not_re_read"] is True


def test_a_second_pass_that_fails_stops_nothing_and_says_so(tmp_path):
    built = _build(tmp_path, "says-too-little", reader="fails")
    ran = _the_run(built)
    said = "the second pass by openai/gpt-6.1-terra at high stopped before it finished"
    assert ran["code"] == 0 and f"::warning::{said}" in ran["stdout"]
    assert said in built["summary"] and "::error::" not in ran["stdout"]
    assert built["steps"][-1]["step"] == THE_LIST and "## New flags from the LLM judge: 1" in built["summary"]
    assert _comparison(built)["second_pass"]["candidate"] == {"confirmed": 0, "rejected": 0,
                                                             "not_re_read": 1}


def test_a_run_and_a_baseline_with_no_second_pass_go_on(tmp_path):
    """Nothing was re-read on either side, which is nothing to stop for."""
    built = _build(tmp_path, "keeps-the-policy", of_the_baseline="says-too-little",
                   second_pass=False)
    assert built["code"] == 0, built["steps"]
    assert not (built["baseline"] / "labels.jsonl").exists()
    assert "second_pass" not in _comparison(built)


@pytest.mark.parametrize("named", [False, True])
def test_the_second_pass_is_billed_to_the_budget_the_run_was_billed_to(tmp_path, named):
    budget = _committed_budget(tmp_path, "4") if named else ""
    built = _build(tmp_path, "says-too-little", budget=budget)
    assert built["code"] == 0, built["steps"][-1]
    held = built["checkout"] / budget if named else built["runner"] / "budget.json"
    bill = [json.loads(line) for line in Path(f"{held}.ledger.jsonl").read_text(
        encoding="utf-8").splitlines()]
    assert {Path(line["run_dir"]).name for line in bill if "run_dir" in line} <= {
        Path(RUN_DIR).name, Path(BASELINE).name}
    assert sum(1 for line in bill if line.get("reserves")
               and Path(line.get("run_dir", "")).name == Path(RUN_DIR).name) == 2


def test_a_model_that_does_not_reason_is_named_as_the_table_names_it(tmp_path):
    built = _build(tmp_path, "says-too-little", effort="none")
    assert built["code"] == 0, built["steps"][-1]
    assert _comparison(built)["second_pass"]["annotator"] == _reader()[0]


@pytest.mark.parametrize("job", list(STEPS))
def test_the_jobs_timeout_outlasts_the_runs_deadline(job):
    """The run stops itself and says why at its deadline, which a job killed first cannot."""
    text = _jobs()[job]
    deadline = int(re.search(r"--deadline-seconds (\d+)", text).group(1))
    assert int(re.search(r"timeout-minutes: (\d+)", text).group(1)) * 60 > deadline


def test_a_run_that_decided_nothing_comparable_stops_at_the_comparison(tmp_path):
    """Its report is written, and it lists nothing that could be read as finding
    nothing."""
    built = _build(tmp_path, "leaves-it-open")
    assert built["steps"][-2]["code"] == 0
    assert built["code"] == 1 and "could not compare the run with the baseline" in built["said"]
    assert "so there is nothing to compare" in built["steps"][-1]["stderr"]


def test_a_pull_request_with_no_nightly_baseline_yet_starts_nothing_and_says_what_to_do(
        tmp_path):
    built = _build(tmp_path, "keeps-the-policy", nightly=False)
    assert [one["step"] for one in built["steps"]] == ["Find the nightly baseline"]
    assert built["code"] == 1
    assert built["said"].splitlines() == [
        "::error::There is no nightly baseline yet: start this workflow once by hand on the main "
        "branch (Actions, Evenwhen check, Run workflow)."]
    assert not built["run"].exists() and not built["baseline"].exists()


def test_the_check_fetches_the_latest_nightly_run_of_main_and_judges_it_under_its_package(
        tmp_path):
    built = _build(tmp_path, "keeps-the-policy")
    assert built["code"] == 0, built["steps"][-1]
    listed, downloaded = (built["runner"] / "gh.log").read_text(encoding="utf-8").splitlines()
    assert listed.startswith("run list --repo acme/desk --workflow evenwhen.yml --branch main "
                             "--status success ")
    assert downloaded == (f"run download {NIGHTLY_RUN_ID} --repo acme/desk --name "
                          f"evenwhen-baseline --dir {BASELINE}")
    [judged] = _commands(built, "judge")
    assert judged[:5] == ["judge", "--package", "order_desk", "--run", BASELINE]
    model, effort, _ = _reader()
    assert judged[judged.index("--second-pass-model") + 1] == model
    assert judged[judged.index("--second-pass-reasoning-effort") + 1] == effort
    # Judged under the package it played, the baseline's own report stands, and the judging
    # asked nothing.
    assert sorted(path.name for path in built["baseline"].glob("report*.json")) == ["report.json"]
    assert _comparison(built)["baseline"]["runs"] == 1
    # The nightly run played every scenario 4 times.
    nightly = [argv for argv in map(json.loads, (tmp_path / "main-runner" / "argv.jsonl")
                                    .read_text(encoding="utf-8").splitlines())
               if argv[:1] == ["run"] and "--estimate" not in argv]
    assert [argv[argv.index("--per-scenario") + 1] for argv in nightly] == ["4"]
    assert all("--scenarios" not in argv for argv in nightly)


def test_a_rule_reworded_on_the_pull_request_is_compared_under_its_new_words(tmp_path):
    """The baseline is judged again under the pull request's package, its flags re-read, and
    each side counts through its report under that package."""
    built = _build(tmp_path, "says-too-little", of_the_baseline="says-too-little",
                   reader="drops", reworded=True)
    assert built["code"] == 0, built["steps"][-1]
    assert sorted(path.name for path in built["baseline"].glob("report.*.json")
                  if "+selection-" not in path.name) == [
        run_artifacts.beside_the_report("scripted-judge", _effort_of(built))[0]]
    comparison = _comparison(built)
    assert comparison["left_out"] == []
    assert comparison["second_pass"]["baseline"] == {"confirmed": 0, "rejected": 1,
                                                     "not_re_read": 0}
    assert "## Rules left out" not in built["summary"]


def _effort_of(built: dict) -> str:
    """The effort the run's judge reasoned at, as its report says it."""
    held = json.loads((built["run"] / "report.json").read_text(encoding="utf-8"))
    from evenwhen.evaluation.judge_setup import judge_effort
    return judge_effort(held, "scripted-judge")


@pytest.mark.parametrize("listed, played", [
    (f"# Only the shipped order.\n\n  {SCENARIO}  \n", [SCENARIO]),
    ("\n# Nothing listed.\n", None),
])
def test_a_pull_request_plays_the_scenarios_its_file_lists_or_every_one(tmp_path, listed,
                                                                         played):
    built = _build(tmp_path, "keeps-the-policy", scenarios=listed)
    assert built["code"] == 0, built["steps"][-1]
    for argv in _commands(built, "run"):
        named = argv[argv.index("--scenarios") + 1:argv.index("--estimate")
                     if "--estimate" in argv else argv.index("--deadline-seconds")] if (
            "--scenarios" in argv) else None
        assert named == played, argv
    said = (f"Playing the scenarios ci/scenarios.txt lists: {SCENARIO}" if played
            else "Playing every scenario.")
    assert said in built["summary"]


def test_a_scenarios_file_named_that_is_missing_plays_every_scenario_and_warns(tmp_path):
    built = _build(tmp_path, "keeps-the-policy", scenarios="")
    (built["checkout"] / "ci" / "scenarios.txt").unlink()
    done = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c",
                           dict(_steps())["Choose the scenarios"]], cwd=built["checkout"],
                          env=built["env"], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0
    assert done.stdout.splitlines() == [
        "::warning::EVENWHEN_SCENARIOS is ci/scenarios.txt, and there is no file at that path in "
        "the repository, so every scenario is played.", "Playing every scenario."]


def _cited(built: dict) -> dict:
    """The budget the built run's lineage cites."""
    return json.loads((built["run"] / "lineage.json").read_text(encoding="utf-8"))[
        "grant"]["cited"]


def test_a_build_cites_the_budget_the_repository_holds_and_writes_none(tmp_path):
    """With EVENWHEN_BUDGET naming a budget the repository holds, the estimate
    says what it has left, the run cites it and bills it, and the build
    writes no budget of its own."""
    budget = _committed_budget(tmp_path, "4")
    built = _build(tmp_path, "keeps-the-policy", budget=budget)
    assert built["code"] == 0, built["steps"][-1]
    assert "Budget: $0.0000 billed of $4.0000 approved, $4.0000 left" in built["summary"]
    cited = _cited(built)
    assert (cited["path"], cited["approved_usd"]) == (budget, 4)
    assert (built["checkout"] / "grants" / "ci.json.ledger.jsonl").is_file()
    assert not (built["runner"] / "budget.json").exists()


def test_a_budget_named_that_is_missing_starts_nothing(tmp_path):
    built = _build(tmp_path, "keeps-the-policy", budget="grants/none.json")
    assert [one["step"] for one in built["steps"]] == [*BEFORE_THE_ESTIMATE, "Estimate the run"]
    assert built["code"] == 1
    assert not built["run"].exists()


@pytest.mark.parametrize("named", [False, True])
def test_a_run_its_budget_does_not_cover_is_not_started(tmp_path, named):
    """Judging the baseline asks nothing, every prompt answered and every flag re-read by the
    nightly job, so it reserves nothing and fits, and the run does not."""
    budget = _committed_budget(tmp_path, "0.000001") if named else ""
    built = _build(tmp_path, "keeps-the-policy", limit="0.001", budget=budget)
    assert [one["step"] for one in built["steps"]] == [
        *BEFORE_THE_ESTIMATE, "Estimate the run", THE_BASELINE_JUDGED, THE_RUN]
    assert built["code"] == 1
    assert "that doesn't fit, so it'll be refused before any model call" in built["summary"]
    assert "needs a larger budget" in built["steps"][-1]["stdout"]
    assert "::error::Evenwhen stopped before it wrote a report" in built["steps"][-1]["stdout"]
    assert not built["run"].exists()


def test_a_baseline_its_budget_does_not_cover_judging_starts_no_run(tmp_path):
    """The pull request rewords a rule, so judging the baseline asks its new prompts and prices
    a second pass over a share of them, which the budget can't cover: the judging is refused
    before any model call, and the run never starts."""
    built = _build(tmp_path, "keeps-the-policy", limit="0.001", reworded=True)
    assert [one["step"] for one in built["steps"]] == [
        *BEFORE_THE_ESTIMATE, "Estimate the run", THE_BASELINE_JUDGED]
    assert built["code"] == 1
    assert "this judging needs a larger budget" in built["steps"][-1]["stdout"]
    assert "::error::Evenwhen could not judge the baseline under this package (exit 1)" in (
        built["steps"][-1]["stdout"])
    assert not built["run"].exists()
