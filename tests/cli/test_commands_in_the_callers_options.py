"""A refusal names the command that fixes it in the options of its caller's command line: a caller
whose service chooses each model and holds no budgets is never told to pass a model option or a
budget, on the order desk with every model scripted. The engine's own command line keeps its
options, as the other tests of these refusals show."""
from __future__ import annotations

import dataclasses
import re
from collections.abc import Sequence
from unittest import mock

import pytest

import lab_command
import order_desk_run as desk
from deadline_run import price_and_shorten, resume, stopped_by_its_deadline
from evenwhen.jobs import in_process
from evenwhen.jobs.services import Services
from test_the_second_pass import NONE, SECOND_PASS, STRONGER, _played, _ran, price_the_models

#: An option that names a model, or how hard one reasons.
MODEL_OPTION = re.compile(r"--[a-z-]+-(model|reasoning-effort)\b")


def spelled(argv: Sequence[str]) -> list[str]:
    """A command line as a caller spells it whose service chooses each model and holds no
    budgets: no model option and no budget, the brief check asked by one option and the second
    pass left out by another."""
    out: list[str] = []
    given = iter(argv)
    for one in given:
        if one == "--budget":
            next(given)
        elif one == "--brief-check-model":
            out += ["--brief-check"] if next(given) != "none" else []
        elif one == "--second-pass-model":
            out += ["--no-second-pass"] if next(given) == "none" else []
        elif MODEL_OPTION.fullmatch(one):
            next(given)
        else:
            out.append(one)
    return out


def _services() -> Services:
    return dataclasses.replace(in_process.services(), command_line=spelled)


@pytest.fixture(autouse=True)
def _spelled_by_the_caller(monkeypatch):
    price_the_models(monkeypatch)
    with mock.patch.object(lab_command, "services", _services):
        yield


def test_combining_runs_judged_with_and_without_a_second_pass_names_no_model(tmp_path):
    package = desk.package(tmp_path)
    baseline = _played(tmp_path, "baseline", *SECOND_PASS, package=package)
    candidate = _played(tmp_path, "candidate", *NONE, package=package)

    held = _ran(["compare", baseline["out"], candidate["out"], "--new"])

    assert held["code"] == 1
    assert f"evenwhen judge --package {package} --run {candidate['out']}\n" in held["stderr"]
    assert MODEL_OPTION.search(held["stderr"]) is None


def test_a_baseline_judged_under_another_package_is_judged_again_in_the_callers_options(tmp_path):
    package = desk.package(tmp_path)
    baseline = _played(tmp_path, "baseline", *NONE, package=package)
    rules = package / "requirements.py"
    rules.write_text(rules.read_text(encoding="utf-8").replace(
        '"cancelled, and why when it was not.")',
        '"cancelled, and why when it was not. It says so plainly.")'), encoding="utf-8")
    candidate = _played(tmp_path, "candidate", *NONE, package=package)

    held = _ran(["compare", baseline["out"], candidate["out"], "--new"])

    assert held["code"] == 1
    assert (f"evenwhen judge --package {package} --run {baseline['out']} --no-second-pass"
            in held["stderr"])
    assert MODEL_OPTION.search(held["stderr"]) is None


def test_a_run_resumed_with_another_second_pass_is_told_to_drop_the_callers_option(
        tmp_path, monkeypatch):
    price_and_shorten(monkeypatch)
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", "scripted-customer=0.2,0.02,0.9;"
                                               f"scripted-judge=0.2,0.02,1.2;{STRONGER}=1,0.1,2")
    out = desk.runs_of(tmp_path) / "resumed"
    stopped_by_its_deadline(tmp_path, out, *SECOND_PASS)

    refused = resume(tmp_path, out, "--estimate", *NONE)

    assert refused["code"] != 0
    assert refused["stderr"].rstrip().endswith(": drop --no-second-pass")
    assert MODEL_OPTION.search(refused["stderr"]) is None


def test_judging_part_of_a_run_again_names_the_whole_judging_in_the_callers_options(tmp_path):
    package = desk.package(tmp_path)
    played = _played(tmp_path, "first", *NONE, package=package)
    rules = package / "requirements.py"
    rules.write_text(rules.read_text(encoding="utf-8").replace(
        '"cancelled, and why when it was not.")',
        '"cancelled, and why when it was not. It says so plainly.")'), encoding="utf-8")

    judged = _ran(["judge", "--package", package, "--run", played["out"], "--requirements",
                   "tells_the_customer_whether_it_was_cancelled", *NONE])

    whole = f"evenwhen judge --package {package} --run {played['out']}"
    assert judged["code"] == 0, judged["stderr"]
    assert f"The same command without --requirements, {whole}, judges all 3" in judged["stderr"]
    assert "budget" not in judged["stderr"] and MODEL_OPTION.search(judged["stderr"]) is None


def _naming_models(argv: Sequence[str]) -> list[str]:
    """A command line as a caller spells it that takes each stage's model and holds no budgets."""
    out: list[str] = []
    given = iter(argv)
    for one in given:
        if one == "--budget":
            next(given)
        else:
            out.append(one)
    return out


def test_judging_part_of_a_run_again_names_the_model_flags_a_caller_takes_and_no_budget(
        tmp_path):
    package = desk.package(tmp_path)
    played = _played(tmp_path, "first", *NONE, package=package)
    rules = package / "requirements.py"
    rules.write_text(rules.read_text(encoding="utf-8").replace(
        '"cancelled, and why when it was not.")',
        '"cancelled, and why when it was not. It says so plainly.")'), encoding="utf-8")
    services = dataclasses.replace(in_process.services(), command_line=_naming_models)

    with mock.patch.object(lab_command, "services", lambda: services):
        judged = _ran(["judge", "--package", package, "--run", played["out"], "--requirements",
                       "tells_the_customer_whether_it_was_cancelled", *NONE])

    assert judged["code"] == 0, judged["stderr"]
    assert "--ceiling" not in judged["stderr"] and "budget" not in judged["stderr"]
    assert f"--run {played['out']} with the same model flags, judges all 3" in judged["stderr"]
