"""``evenwhen run`` on a package reached as a voice: its counterpart a live
session and its transcriber named by default, priced by the seconds each
carries, each call lasting at most ``--max-call-seconds``, and refused at its
start where a seat's rate gives no figure for them, its key is not set, or a
flag names what a live session takes none of, but never over the route of a
counterpart the spoken defaults name; given them, a run whose recordings
``verify`` audits and ``show`` gives, which ``--resume`` holds to its
counterpart, its transcriber and its call limit; judged, a
requirement given the recording asked of the audio judge, its page sent
with the recording, refused at the start without one, and its quote of a
span of the recording found again by ``recheck``."""
from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
import math
import re
import shutil
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

import lab_command
import voice_desk
from evenwhen.cli.printed import PRINTED
from evenwhen.cli.run_dir import recorded_runs_of
from evenwhen.core import contracts
from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.contracts import COUNTERPART_STAGE, EPISODE_SCHEMA, HEARING_STAGE
from evenwhen.core.data import read_jsonl
from evenwhen.core.endings import ACCEPTED, AGENT, call_seconds, held
from evenwhen.core.pricing import DEFAULT_RATES, price_usd
from evenwhen.core.refusal import RefusedValue
from evenwhen.core.transcript import UNTRANSCRIBED
from evenwhen.episodes.model_prompt import SPOKEN_PROMPT_VERSION
from evenwhen.episodes.model_simulated_user import ModelSimulatedUser
from evenwhen.episodes.voice_channel import CHANNEL_WAIT_SECONDS
from evenwhen.estimates import call as estimate_call
from evenwhen.estimates import pages as estimate_pages
from evenwhen.estimates import price as estimate_price
from evenwhen.evaluation import carried, judge_setup, judging, readings
from evenwhen.evaluation.answers_lint import lint_answers
from evenwhen.evaluation.estimate_request import synthetic_conversations
from evenwhen.evaluation.judge_in_process import InProcessJudge
from evenwhen.evaluation.judging import JudgingSettings, judge_run
from evenwhen.evaluation.package_records import PackageRecords
from evenwhen.evaluation.run_records import RunRecords
from evenwhen.jobs import grant_gate, in_process
from evenwhen.jobs import play as play_job
from evenwhen.package.call_record import call_record
from evenwhen.package.loader import load
from evenwhen.package.page_labels import RECORDING
from evenwhen.package.speech_measures import measured_in
from evenwhen.package.spoken import HANGOVER_SECONDS, clock
from evenwhen.runs import artifacts as run_artifacts
from evenwhen.runs import cost_report, lineage, lineage_schema
from four_files import ORDER_DESK, variant, with_requirements
from order_desk import Judge, no_breach, trial_reply, written
from order_desk_run import Customer, concluded
from scripted_models import judging_models

RATES = "fake-transcriber=0,0,0,0,0.0001;fake-live=0,0,0,0,0.0002"


def _ran(argv):
    printed, said = io.StringIO(), io.StringIO()
    with mock.patch.object(in_process, "counterpart_source",
                           lambda clients, settings, model: ModelSimulatedUser(Customer())), \
            contextlib.redirect_stdout(printed), contextlib.redirect_stderr(said):
        try:
            code = lab_command.main(argv)
        except SystemExit as exited:
            code = exited.code
    if isinstance(code, str):
        said.write(code)
        code = 1
    return {"code": code, "stdout": printed.getvalue(), "stderr": said.getvalue()}


def _run(tmp_path, package, *extra, judged=False):
    return ["run", "--package", str(package), "--out-dir", str(tmp_path / "run"),
            "--agent-version", "desk-v1", *(() if judged else ("--no-judge",)), "--max-parallelism",
            "1", "--otlp-port", "0", "--spans-wait-seconds", "0", "--env-file",
            str(tmp_path / "absent.env"), *extra]


def _seats(live, transcription):
    """The flags of the counterpart's live sessions and of the transcriber,
    reached at ``live`` and ``transcription``."""
    return ("--simulated-user-model", "fake-live", "--simulated-user-api-base-url", live.base_url,
            "--simulated-user-api-key-env", "SEATS_KEY", "--voice", "calm",
            "--transcriber-model", "fake-transcriber", "--transcriber-api-base-url",
            transcription.base_url, "--transcriber-api-key-env", "SEATS_KEY")


def test_a_spoken_runs_counterpart_and_transcriber_have_their_defaults(tmp_path):
    package = voice_desk.package(tmp_path)
    priced = _ran(_run(tmp_path, package, "--estimate"))
    assert priced["code"] in (0, None), priced["stderr"]
    estimate = json.loads(priced["stdout"].splitlines()[-1])["estimate"]
    sessions = estimate["playing"]["simulated_user"]
    assert sessions["model"] == "gpt-live-1"
    assert sessions["usd"] == pytest.approx(sessions["audio_seconds"] * 0.05 / 60, abs=1e-6)
    assert estimate["transcribing"]["model"] == "microsoft/mai-transcribe-2"
    assert estimate["transcribing"]["usd"] == pytest.approx(
        estimate["transcribing"]["audio_seconds"] * 0.10 / 3600, abs=1e-6)
    refused = _ran(_run(tmp_path, package))
    assert refused["code"] == 1
    assert "--simulated-user-api-key-env names OPENAI_API_KEY" in refused["stderr"]
    assert not (tmp_path / "run").exists()


def test_a_spoken_runs_estimate_includes_the_brief_check_unless_it_is_turned_off(tmp_path):
    package = voice_desk.package(tmp_path)
    priced = _ran(_run(tmp_path, package, "--estimate", judged=True))
    assert priced["code"] in (0, None), priced["stderr"]
    estimate = json.loads(priced["stdout"].splitlines()[-1])["estimate"]
    assert estimate["brief_checking"]["model"] == "google/gemini-3.8-flash"
    assert estimate["brief_checking"]["calls"] > 0
    off = _ran(_run(tmp_path, package, "--estimate", "--brief-check-model", "none", judged=True))
    assert off["code"] in (0, None), off["stderr"]
    assert "brief_checking" not in json.loads(off["stdout"].splitlines()[-1])["estimate"]


def test_a_flag_a_live_session_takes_none_of_is_refused_on_a_spoken_run(tmp_path):
    refused = _ran(_run(tmp_path, voice_desk.package(tmp_path), "--simulated-user-temperature",
                        "0.3", "--estimate"))
    assert refused["code"] == 1
    assert "a spoken run's simulated user is a live session with no model to set" in refused["stderr"]
    assert "drop --simulated-user-temperature" in refused["stderr"]


@pytest.mark.parametrize("rates, who", [
    ("fake-transcriber=0,0,0;fake-live=0,0,0,0,0.0002", "the transcriber's model "
                                                       "'fake-transcriber'"),
    ("fake-transcriber=0,0,0,0,0.0001;fake-live=0,0,0", "the simulated user's model 'fake-live'")])
def test_a_seat_whose_rate_gives_no_figure_for_its_audio_is_refused_at_its_start(
        tmp_path, monkeypatch, rates, who):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", rates)
    package = voice_desk.package(tmp_path)
    refused = _ran(_run(tmp_path, package, "--transcriber-model", "fake-transcriber",
                        "--simulated-user-model", "fake-live"))
    assert refused["code"] == 1
    assert f"{who} is priced by its audio" in refused["stderr"]
    assert not (tmp_path / "run").exists()


def test_a_call_limit_that_is_not_one_is_refused(tmp_path):
    refused = _ran(_run(tmp_path, voice_desk.package(tmp_path), "--max-call-seconds", "0",
                        "--estimate"))
    assert refused["code"] == 1
    assert "--max-call-seconds must be finite and positive" in refused["stderr"]


def test_the_call_limit_bounds_how_long_the_estimate_prices_an_episode(tmp_path):
    priced = _ran(_run(tmp_path, voice_desk.package(tmp_path), "--max-call-seconds", "100",
                       "--estimate"))
    assert priced["code"] in (0, None), priced["stderr"]
    estimate = json.loads(priced["stdout"].splitlines()[-1])["estimate"]
    episodes, a_second = estimate["conversations"], 0.05 / 60
    playing, session = estimate["playing"], 100 + CHANNEL_WAIT_SECONDS
    assert playing["simulated_user"]["audio_seconds"] == pytest.approx(100 * episodes)
    again = 1 + estimate_call.PLAYED_AGAIN_PRIOR
    assert playing["usd_reserved"] == pytest.approx(session * episodes * again * a_second,
                                                    abs=1e-6)
    assert playing["usd_at_the_token_cap"] == pytest.approx(session * episodes * 2 * a_second,
                                                            abs=1e-6)
    said = priced["stderr"].splitlines()
    first = said.index(next(line for line in said if line.startswith("model cost: ")))
    total = estimate["cost_usd"]
    assert said[first] == (f"model cost: likely ${total['usd_projected']:.4f}, and a budget must "
                           f"cover ${total['usd_reserved']:.4f}: Evenwhen's model calls on your "
                           "provider keys, which --budget limits. The agent's own model calls "
                           "aren't included")
    assert said[first + 1].startswith(
        "  The likely figure takes each call to last 100 seconds, --max-call-seconds; what a "
        "budget must cover takes 100 seconds, allows for 25% of the conversations being played "
        "again")
    assert said[first + 2].startswith(
        f"model cost upper bound: ${total['usd_at_the_token_cap']:.4f}. This isn't a forecast, and "
        "a budget doesn't have to cover it: it assumes every attempt's call lasting "
        "--max-call-seconds")


def test_the_price_of_a_call_is_at_most_the_time_limit_and_the_last_words_in_minutes(tmp_path):
    """Conversations x (the time limit's minutes, with the agent's last words played out once it
    says it is done, x $0.145) + conversations x (rules that can reach the judge x $0.004)."""
    package = load(voice_desk.package(tmp_path))
    price = estimate_price.price_of_a_run(
        package, SimpleNamespace(calls=2.0, page=1_000.0, longest=1_000.0), DEFAULT_RATES,
        conversations=3, spoken=True, max_turns=32, max_call_seconds=120.0, replies=0.0)
    rules = price["upper_bound"]["rules_judged_a_conversation"]
    conversations = price["conversations"]
    most = math.ceil(120 + package.speaks.done_after_silence)
    assert price["upper_bound"]["seconds_a_conversation"] == most
    assert price["fee"]["usd_upper_bound"] == pytest.approx(
        conversations * most / 60 * 0.145 + conversations * rules * 0.004)
    assert (f"each conversation lasts 120 seconds, the call's time limit, with the agent's last "
            f"words played out, {most} seconds, at $0.145 a minute") in price["assumes"]
    assert "--" not in price["assumes"]
    assert price["likely"]["seconds"] == round(
        conversations * min(estimate_call.SECONDS_A_CALL_PRIOR, 120))


def test_the_estimate_reserves_each_session_with_its_wait_for_the_agents_channel(tmp_path):
    """The session is open, and billed, while the agent's channel opens and
    the player waits for its ready: the reserve holds the longest wait beside
    each call, and the likely figure the call alone, since a channel opens in
    a few seconds; the tracks hold the call alone."""
    priced = _ran(_run(tmp_path, voice_desk.package(tmp_path), "--max-call-seconds", "100",
                       "--estimate"))
    assert priced["code"] in (0, None), priced["stderr"]
    estimate = json.loads(priced["stdout"].splitlines()[-1])["estimate"]
    episodes, playing = estimate["conversations"], estimate["playing"]
    assert playing["simulated_user"]["audio_seconds"] == pytest.approx(100 * episodes)
    again = 1 + estimate_call.PLAYED_AGAIN_PRIOR
    assert playing["usd_reserved"] == pytest.approx(
        (100 + CHANNEL_WAIT_SECONDS) * episodes * again * 0.05 / 60, abs=1e-6)
    assert estimate["transcribing"]["audio_seconds"] == pytest.approx(2 * 100 * episodes)
    assert (f"the reserve and usd_at_the_token_cap add the {CHANNEL_WAIT_SECONDS:g} seconds a "
            "session may wait for the agent's channel") in playing["basis"]


#: ``requirements.py`` whose one requirement reaches ``judge()`` only on a
#: spoken episode: where the customer waited more than five seconds for an
#: answer.
WAITED_REQUIREMENTS = '''
    """What the order desk owes, as it speaks."""
    from evenwhen.authoring import conversation, judge, requirement


    @requirement(statement="Where the customer waits more than five seconds for an answer, "
                           "the desk says why.")
    def says_why_the_customer_waited():
        for response in conversation.responses:
            if response.silence_before is not None and response.silence_before > 5.0:
                judge()
'''


def test_a_spoken_packages_pages_are_counted_on_the_spoken_synthetic_episodes(tmp_path):
    """A package whose every episode is spoken has its pages counted as
    ``validate``'s dry run runs its requirements, on the spoken synthetic
    episodes, so a requirement that reaches ``judge()`` only on a timed
    condition is counted."""
    package_dir = voice_desk.package(tmp_path)
    with_requirements(package_dir, WAITED_REQUIREMENTS)
    package = load(package_dir)
    pages = estimate_pages.pages_of_a_run(
        package, scenarios=[one.name for one in package.scenarios],
        synthetic=synthetic_conversations(package, spoken=True, max_turns=32), max_turns=None,
        runs_root=recorded_runs_of(tmp_path / "runs"), judge=("scripted-judge", "none"))
    assert pages.requirements.get("says_why_the_customer_waited", 0) > 0
    assert pages.upper_bound == len(package.scenarios)
    assert "spoken synthetic conversations" in pages.ceiling


def _both_routes(tmp_path):
    """The order desk reaching its agent by ``reply`` and by voice."""
    return variant(tmp_path, edits={"agent.py": (
        "from evenwhen.authoring import Reply\n",
        "from evenwhen.authoring import Reply, voice_endpoint\n\n"
        "speaks = voice_endpoint(url_env_var=\"DESK_VOICE_URL\", "
        "session_id_header=\"X-Session-Id\")\n")})


def test_a_package_that_also_replies_in_writing_has_its_pages_counted_by_the_run_it_plays(
        tmp_path):
    """A text run of a package that reaches its agent by ``reply`` as well as
    by voice is counted on the written synthetic episodes of ``--max-turns``
    turns, as the same package with no voice endpoint is; a spoken run of
    it, which no count of turns bounds, on the spoken ones."""
    def counted(package, max_turns):
        return estimate_pages.pages_of_a_run(
            package, scenarios=["one", "two"],
            synthetic=synthetic_conversations(package, spoken=max_turns is None,
                                              max_turns=max_turns or 32),
            max_turns=max_turns, runs_root=recorded_runs_of(tmp_path / "runs"),
            judge=("scripted-judge", "none"))

    speaking = load(_both_routes(tmp_path))
    assert speaking.reply is not None and speaking.speaks is not None
    assert counted(speaking, 32) == counted(load(ORDER_DESK), 32)
    assert "spoken synthetic conversations" in counted(speaking, None).ceiling


#: The estimate of a run that pays for the judge, reached through OpenRouter.
JUDGING = ("--judge-api-base-url", "https://openrouter.ai/api/v1", "--estimate")


def _estimate(tmp_path, package, *extra):
    priced = _ran(_run(tmp_path, package, *extra, *JUDGING, judged=True))
    assert priced["code"] in (0, None), priced["stderr"]
    return json.loads(priced["stdout"].splitlines()[-1])["estimate"], priced["stderr"]


#: What a spoken run given ``--max-turns`` says.
BOUNDED_BY_ITS_CALL = ("note: --max-turns limits a text conversation, and this run's calls are "
                       "limited by --max-call-seconds")


def test_a_spoken_run_given_a_turn_limit_says_so_once_and_is_priced_by_its_call(tmp_path):
    """A spoken run is bounded by ``--max-call-seconds``: given
    ``--max-turns``, it notes once that the flag bounds a text episode, and
    is priced as it is without it."""
    package = voice_desk.package(tmp_path)
    plain, unsaid = _estimate(tmp_path, package)
    given, said = _estimate(tmp_path, package, "--max-turns", "4")
    assert BOUNDED_BY_ITS_CALL not in unsaid
    assert said.count(BOUNDED_BY_ITS_CALL) == 1
    assert given == plain


def test_a_spoken_runs_likely_bill_follows_a_typical_call_and_its_ceiling_the_cap(tmp_path):
    """The likely figure and the reserve take each call to last their starting
    figures, whatever ``--max-call-seconds`` allows above them, and say so; the
    ceiling takes every call to last as long as it may."""
    package = voice_desk.package(tmp_path)
    plain, _ = _estimate(tmp_path, package)
    raised, _ = _estimate(tmp_path, package, "--max-call-seconds", "1200")
    total = plain["cost_usd"]
    assert total["usd_projected"] < total["usd_at_the_token_cap"] / 4
    typical = estimate_call.SECONDS_A_CALL_PRIOR
    assert (raised["playing"]["simulated_user"]["usd"]
            == plain["playing"]["simulated_user"]["usd"])
    assert raised["transcribing"]["usd"] == plain["transcribing"]["usd"]
    for stage in ("playing", "transcribing"):
        assert raised[stage]["usd_reserved"] == plain[stage]["usd_reserved"]
        assert raised[stage]["usd_at_the_token_cap"] > 1.9 * plain[stage]["usd_at_the_token_cap"]
        assert (f"a call assumed to last {typical:g} seconds, a starting figure"
                in plain[stage]["basis"])
        assert (f"{estimate_call.SECONDS_A_CALL_RESERVED_PRIOR:g} seconds, a starting figure, the "
                "length 9 in 10 calls") in plain[stage]["basis"]
    assert plain["playing"]["simulated_user"]["audio_seconds"] == pytest.approx(
        typical * plain["conversations"])
    assert raised["cost_usd"]["usd_projected"] == total["usd_projected"]


def test_a_text_runs_estimate_is_the_same_whichever_routes_the_package_declares(tmp_path):
    """A text run of a package that also speaks is priced, its pages
    counted on episodes of ``--max-turns`` turns, as the same package with
    no voice endpoint is, and says nothing of the call's length; spoken,
    its pages are counted on the spoken synthetic episodes."""
    written, said = _estimate(tmp_path / "written", ORDER_DESK, "--max-turns", "8")
    both, _ = _estimate(tmp_path / "both", _both_routes(tmp_path), "--max-turns", "8")
    assert BOUNDED_BY_ITS_CALL not in said
    assert both == written
    assert "synthetic conversations of 8 turns" in written["judging"]["upper_bound_basis"]
    spoken, _ = _estimate(tmp_path / "spoken", _both_routes(tmp_path / "spoken"), "--spoken")
    assert "spoken synthetic conversations" in spoken["judging"]["upper_bound_basis"]


def test_an_ambient_base_url_refuses_no_spoken_run_over_the_counterparts_route(
        tmp_path, monkeypatch):
    """A spoken run's counterpart is reached at its own default route, so the
    ``EVENWHEN_API_BASE_URL`` a shell left set is no route of its; a text
    run's counterpart would be reached there, and the run is refused."""
    monkeypatch.setenv("EVENWHEN_API_BASE_URL", "https://ambient.example/v1")
    judging = ("--judge-api-base-url", "https://judge.example/v1", "--estimate")
    priced = _ran(_run(tmp_path, voice_desk.package(tmp_path), *judging))
    assert priced["code"] in (0, None), priced["stderr"]
    refused = _ran(_run(tmp_path, ORDER_DESK, *judging))
    assert refused["code"] == 1
    assert "provider base URL for: --simulated-user-api-base-url" in refused["stderr"]


def test_spoken_is_refused_for_a_package_with_no_voice_endpoint(tmp_path):
    refused = _ran(_run(tmp_path, ORDER_DESK, "--spoken"))
    assert refused["code"] == 1
    assert "has no voice endpoint: neither speaks = voice_endpoint(...)" in refused["stderr"]


def _play_spoken_run(where: Path) -> None:
    """A spoken run of the order desk reached as a voice, played in
    ``where``, with what it printed and where its seats were reached."""
    package_dir = voice_desk.package(where)
    accounts = load(package_dir).environment.create_account.__globals__["_ACCOUNTS"]
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
        with voice_desk.the_desk(accounts, monkeypatch) as (_desk, live, transcription), \
                mock.patch.object(play_job, "load_package",
                                  lambda path, *_, **__: _same_load(path, accounts)):
            ran = _ran(_run(where, package_dir, *_seats(live, transcription)))
    assert ran["code"] == 0, ran["stderr"]
    (where / "played.json").write_text(json.dumps({
        "ran": ran, "package": package_dir.name, "live": live.base_url,
        "transcription": transcription.base_url}), encoding="utf-8")


@pytest.fixture
def spoken_run(tmp_path, monkeypatch, built_once):
    """A spoken run of the order desk reached as a voice, played once for the
    test session and copied for each test, its seats' rates set."""
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", RATES)
    shutil.copytree(built_once("spoken_run", _play_spoken_run), tmp_path, dirs_exist_ok=True)
    played = json.loads((tmp_path / "played.json").read_text(encoding="utf-8"))
    return {"ran": played["ran"], "run": tmp_path / "run", "package": tmp_path / played["package"],
            "live": SimpleNamespace(base_url=played["live"]),
            "transcription": SimpleNamespace(base_url=played["transcription"])}


def _judged_estimate(spoken_run: dict, *extra: str) -> dict:
    priced = _ran(["judge", "--package", str(spoken_run["package"]), "--run",
                   str(spoken_run["run"]), "--estimate", *extra])
    assert priced["code"] in (0, None), priced["stderr"]
    return json.loads(priced["stdout"].splitlines()[-1])["estimate"]


def test_judging_a_spoken_run_includes_the_brief_check_unless_it_is_turned_off(spoken_run):
    assert _judged_estimate(spoken_run)["brief_checking"]["model"] == "google/gemini-3.8-flash"
    assert "brief_checking" not in _judged_estimate(spoken_run, "--brief-check-model", "none")


class _KeptEverything(Judge):
    """A judge that finds every rule kept, and a brief check that finds every brief followed."""

    def complete_with_metadata(self, page, *, system, schema, **_logged):
        required = trial_reply(page)
        self.pages.append(page)
        return ProviderCompletion(output=written(required or no_breach("It was kept.")),
                                  model=self.model, input_tokens=100, output_tokens=10)


def test_judging_a_spoken_run_again_prices_no_brief_check_prompt_already_answered(
        spoken_run, monkeypatch):
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", f"{RATES};scripted-judge=1,0,1")
    argv = ["judge", "--package", str(spoken_run["package"]), "--run", str(spoken_run["run"]),
            "--judge-model", "scripted-judge", "--judge-reasoning-effort", "none",
            "--brief-check-model", "scripted-judge", "--brief-check-reasoning-effort", "none",
            "--second-pass-model", "none"]
    judge = _KeptEverything()
    with judging_models(lambda args, model, role: judge):
        judged = _ran(argv)
        assert judged["code"] in (0, None), judged["stderr"]
        priced = _ran([*argv, "--estimate"])
    assert priced["code"] in (0, None), priced["stderr"]
    estimate = json.loads(priced["stdout"].splitlines()[-1])["estimate"]
    assert estimate["brief_checking"]["calls"] == 0
    assert estimate["judging"]["calls"] == 0


def test_a_spoken_run_keeps_its_recordings_which_verify_audits_and_show_gives(spoken_run):
    printed = json.loads(spoken_run["ran"]["stdout"].splitlines()[-1])
    assert printed["cost"]["transcriber"]["calls"] == 2
    sessions = printed["cost"]["simulated_user"]
    assert sessions["calls"] == 1 and sessions["audio_seconds"] > 0
    assert "reasoning_effort" not in sessions
    run = spoken_run["run"]
    lineage = json.loads((run / "lineage.json").read_text(encoding="utf-8"))
    recorded = {entry["path"] for entry in lineage["artifacts"].values()}
    tracks = {one.relative_to(run).as_posix() for one in run.glob("recordings/*.wav")}
    assert len(tracks) == 2 and {path for path in recorded
                                 if path.startswith("recordings/")} == tracks
    config = lineage["config"]
    assert config["counterpart"] == {"model": "fake-live", "provider": {
        "base_url": spoken_run["live"].base_url, "api_key_env": "SEATS_KEY", "voice": "calm"}}
    assert config["transcriber"]["model"] == "fake-transcriber"
    assert config["max_call_seconds"] == 600
    verified = _ran(["verify", str(run)])
    assert verified["code"] == 0, verified["stderr"]
    [row] = [json.loads(line) for line in (run / "episodes.jsonl").read_text().splitlines()]
    shown = _ran(["show", str(run), "--conversation", row["episode"]])
    assert "[message 1, 0:00." in shown["stdout"] and "recording " in shown["stdout"], shown
    [offset] = re.findall(r"clock         the agent's clock is \+([\d.]+)s", shown["stdout"])
    assert float(offset) == pytest.approx(100, abs=0.5)


def test_a_spoken_run_whose_rows_hold_no_measures_is_judged_and_measured_from_its_recording(
        spoken_run, monkeypatch):
    run = spoken_run["run"]
    rows = list(read_jsonl(run / run_artifacts.EPISODES))
    assert all("metrics" not in row["speech"] for row in rows)
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", f"{RATES};scripted-judge=1,0,1")
    report = judge_run(observer=PRINTED, package=load(spoken_run["package"]), run_dir=run,
                       settings=JudgingSettings(InProcessJudge(Judge((
                           "The desk tells the customer whether their order can be cancelled.",
                           (), no_breach("It said it has shipped."))), at_once=1, records=RunRecords.beside(Path(run))), records=PackageRecords.beside(spoken_run['package'])))
    [row] = rows
    [episode] = report["conversations"]
    assert episode["metrics"]["duration"] == row["speech"]["recordings"]["agent"]["seconds"]
    assert report["metrics"]["conversations"] == 1
    # The call ended of its own accord and was judged: charged by the second,
    # from the line's start to the end of the last words said on it, by its
    # utterances, rounded up.
    assert row["stop_reason"] in ("done", "silence")
    said = math.ceil(max(one["ended"] for one in row["speech"]["utterances"]))
    rules = episode["charge"]["rules_judged"]
    fee = price_usd(DEFAULT_RATES, seconds=said, rules_judged=rules)
    assert episode["charge"] == {"charged": True, "seconds": said, "rules_judged": rules,
                                 "fee_usd": fee, "price_usd": fee}
    assert report["charges"]["seconds"] == said
    assert (report["charges"]["charged"], report["charges"]["not_charged"]) == (1, 0)
    assert "Quality metrics\n" in (run / "report.md").read_text(encoding="utf-8")
    assert list(read_jsonl(run / run_artifacts.EPISODES)) == rows


class _Scripted(voice_desk.LiveServer):
    """Live sessions each speaking the lines of the next of ``scripts``, one
    session at a time."""

    def __init__(self, scripts):
        super().__init__()
        self.scripts = list(scripts)

    def _session(self, socket):
        self.lines = self.scripts[len(self.sessions)]
        super()._session(socket)


def test_each_spoken_episode_is_measured_from_its_own_recording_whatever_order_its_rows_hold(
        tmp_path, monkeypatch):
    """Three calls of different lengths, their rows held in the reverse of
    their ids' order: the report, ``show --metrics`` and the results page each
    give every episode the duration of its own recording."""
    package_dir = voice_desk.package(tmp_path)
    accounts = load(package_dir).environment.create_account.__globals__["_ACCOUNTS"]
    lines = voice_desk.CONVERSATION
    live = _Scripted([lines[:1], lines[:2], lines])
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", f"{RATES};scripted-judge=1,0,1")
    with voice_desk.the_desk(accounts, monkeypatch, live=live) as (_desk, _live, transcription), \
            mock.patch.object(play_job, "load_package", lambda path, *_, **__: _same_load(path, accounts)):
        ran = _ran(_run(tmp_path, package_dir, *_seats(live, transcription), "--per-scenario",
                        "3", "--allow-no-spans"))
    assert ran["code"] == 0, ran["stderr"]
    run = tmp_path / "run"
    rows = sorted(read_jsonl(run / run_artifacts.EPISODES), key=lambda row: row["episode"],
                  reverse=True)
    (run / run_artifacts.EPISODES).write_text("".join(json.dumps(row) + "\n" for row in rows),
                                              encoding="utf-8")
    recorded = {row["episode"]: row["speech"]["recordings"]["agent"]["seconds"] for row in rows}
    assert len(set(recorded.values())) == 3
    report = judge_run(observer=PRINTED, package=load(package_dir), run_dir=run,
                       settings=JudgingSettings(InProcessJudge(Judge((
                           "The desk tells the customer whether their order can be cancelled.",
                           (), no_breach("It said it has shipped."))), at_once=1, records=RunRecords.beside(Path(run))), records=PackageRecords.beside(package_dir)))
    assert {one["conversation_id"]: one["metrics"]["duration"] for one in report["conversations"]} \
        == recorded
    shown = json.loads(_ran(["show", str(run), "--metrics", "--json"])["stdout"])
    assert {one["conversation_id"]: one["metrics"]["duration"] for one in shown["conversations"]} \
        == recorded
    out = tmp_path / "page"
    drawn = _ran(["report", str(run), "--out", str(out)])
    assert drawn["code"] == 0, drawn["stderr"]
    page = (out / "report.html").read_text(encoding="utf-8").replace("<wbr>", "")
    for episode, seconds in recorded.items():
        view = re.search(rf'<template id="c-{episode}">.*?</template>', page, re.S).group()
        assert f'<code>duration</code></td><td class="n">{seconds:g}</td>' in view


def test_judging_a_spoken_run_recorded_under_another_episode_schema_is_refused_before_any_page(
        spoken_run, monkeypatch):
    """A run whose spoken episodes were recorded under another episode
    schema is stale: judging it is refused before any page is asked, the
    trial's among them, and nothing is written."""
    run = spoken_run["run"]
    rows = list(read_jsonl(run / run_artifacts.EPISODES))
    for row in rows:
        row["schema"] = "evenwhen.episode.v1"
        del row["speech"]["agent_filled"]
    (run / run_artifacts.EPISODES).write_text("".join(json.dumps(row) + "\n" for row in rows),
                                              encoding="utf-8")
    before = {path: path.read_bytes() for path in run.rglob("*") if path.is_file()}
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", f"{RATES};scripted-judge=1,0,1")
    judge = Judge(("The desk tells the customer whether their order can be cancelled.",
                   (), no_breach("It said it has shipped.")))
    with pytest.raises(RefusedValue) as refused:
        judge_run(observer=PRINTED, package=load(spoken_run["package"]), run_dir=run,
                  settings=JudgingSettings(InProcessJudge(judge, at_once=1, records=RunRecords.beside(Path(run))), records=PackageRecords.beside(spoken_run['package'])))
    assert "evenwhen.episode.v1" in str(refused.value)
    assert f"reads {EPISODE_SCHEMA}. The run is out of date, so play it again" in str(refused.value)
    assert judge.pages == [] and judge.tried == []
    assert {path: path.read_bytes() for path in run.rglob("*") if path.is_file()} == before


def test_rechecking_a_spoken_run_recorded_under_another_episode_schema_is_refused(
        spoken_run, monkeypatch):
    """A judged run whose spoken episodes were recorded under an earlier
    schema, without the words their turns read, is refused as out of date,
    not read as if it were current."""
    run = spoken_run["run"]
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", f"{RATES};scripted-judge=1,0,1")
    judge_run(observer=PRINTED, package=load(spoken_run["package"]), run_dir=run,
              settings=JudgingSettings(InProcessJudge(Judge(("The desk tells the customer whether their order can be "
                                    "cancelled.", (), no_breach("It said it has shipped."))), at_once=1, records=RunRecords.beside(Path(run))), records=PackageRecords.beside(spoken_run['package'])))
    rows = list(read_jsonl(run / run_artifacts.EPISODES))
    for row in rows:
        row["schema"] = "evenwhen.episode.v42"
        del row["speech"]["words"]
    (run / run_artifacts.EPISODES).write_text("".join(json.dumps(row) + "\n" for row in rows),
                                              encoding="utf-8")
    lineage.record_artifacts(run, {"episodes": run / run_artifacts.EPISODES},
                             rewritten=("episodes",))
    rechecked = _ran(["recheck", str(run), "--package", str(spoken_run["package"])])
    assert rechecked["code"] == 1
    assert ("has spoken conversations recorded under evenwhen.episode.v42, but this version of "
            f"Evenwhen reads {EPISODE_SCHEMA}. The run is out of date, so play it again"
            ) in rechecked["stderr"]


def test_a_spoken_run_whose_rows_and_configuration_keep_a_line_is_copied_without_it(
        spoken_run, tmp_path, monkeypatch):
    """``judge --into`` copies a spoken run whose rows' ``speech`` and whose
    configuration keep a ``line`` without either, and judges the copy."""
    run = spoken_run["run"]
    line = {"preset": "phone", "encoding": "mulaw", "sample_rate": 8000, "snr_db": 20.0,
            "packet_loss": 0.01}
    rows = list(read_jsonl(run / run_artifacts.EPISODES))
    (run / run_artifacts.EPISODES).write_text("".join(
        json.dumps({**row, "schema": "evenwhen.episode.v45", "speech": {
            **row["speech"], "line": {**line, "dropped": {"agent": 0, "counterpart": 0}}}}) + "\n"
        for row in rows), encoding="utf-8")
    held = json.loads((run / run_artifacts.LINEAGE).read_text(encoding="utf-8"))
    held["config"]["line"] = line
    (run / run_artifacts.LINEAGE).write_text(json.dumps(held), encoding="utf-8")
    lineage.record_artifacts(run, {"episodes": run / run_artifacts.EPISODES},
                             rewritten=("episodes",))
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", f"{RATES};scripted-judge=1,0,1")
    into = tmp_path / "copied"
    with judging_models(lambda args, model, role: _KeptEverything()):
        judged = _ran(["judge", "--package", str(spoken_run["package"]), "--run", str(run),
                       "--into", str(into), "--judge-model", "scripted-judge",
                       "--judge-reasoning-effort", "none", "--brief-check-model", "none",
                       "--second-pass-model", "none"])
    assert judged["code"] in (0, None), judged["stderr"]
    copied = list(read_jsonl(into / run_artifacts.EPISODES))
    assert copied == [{**row, "schema": EPISODE_SCHEMA} for row in rows]
    assert "line" not in lineage_schema.load_lineage(into)["config"]
    assert (into / "report.json").is_file()


def _carried(spoken_run, row, turn_silence):
    """The spoken run with ``row`` in place of its episode, carried into a directory of its
    own, and the row the carry wrote."""
    source, into = spoken_run["run"], spoken_run["run"].parent / "carried"
    (source / run_artifacts.EPISODES).write_text(json.dumps(row) + "\n", encoding="utf-8")
    carried.carry(source, into, turn_silence=turn_silence)
    [written_row] = read_jsonl(into / run_artifacts.EPISODES)
    return written_row


def _older(row):
    """``row`` as an earlier engine recorded it: under an earlier schema, each utterance and
    turn ending a hangover later, its first utterance heard again with no words, and no words
    of its turns."""
    later = copy.deepcopy(row)
    later["schema"] = "evenwhen.episode.v46"
    for one in [*later["speech"]["utterances"], *later["turns"]]:
        if one.get("ended") is not None:
            one["ended"] = round(one["ended"] + HANGOVER_SECONDS, 3)
    del later["speech"]["words"]
    first = later["speech"]["utterances"][0]
    later["speech"]["transcript"]["retried"] = [
        {"speaker": first["speaker"], "started": first["started"], "ended": first["ended"],
         "words": 0}]
    for turn in later["turns"]:
        turn.pop("words_from", None)
    return later


def test_a_spoken_run_recorded_under_an_earlier_schema_has_its_timing_read_again_as_copied(
        spoken_run):
    """Its utterances, the words its turns read and its turns are read again from its recording
    and the words the transcriber gave, as the player reads them when the call ends, with nothing
    sent to the transcriber: the row is the one the player made. A stretch heard again that
    today's reading finds covered by words is not marked."""
    [row] = read_jsonl(spoken_run["run"] / run_artifacts.EPISODES)
    turn_silence = load(spoken_run["package"]).turn_silence
    assert _carried(spoken_run, _older(row), turn_silence) == row


def test_a_carried_spoken_run_holds_no_recording_and_reads_its_sources_through_the_record(
        spoken_run):
    [row] = read_jsonl(spoken_run["run"] / run_artifacts.EPISODES)
    _carried(spoken_run, row, load(spoken_run["package"]).turn_silence)
    into = spoken_run["run"].parent / "carried"
    assert not (into / run_artifacts.RECORDINGS_DIR).exists()
    record, named = call_record(into)
    assert named == lineage_schema.load_lineage(spoken_run["run"])["run_id"]
    source, _ = call_record(spoken_run["run"])
    assert (record.recording(named, row["speech"]["recordings"])
            == source.recording(named, row["speech"]["recordings"]))
    assert record.measured(named, row["speech"]) == measured_in(spoken_run["run"], row["speech"])


def test_a_spoken_run_recorded_under_todays_schema_is_copied_as_it_stands(spoken_run):
    [row] = read_jsonl(spoken_run["run"] / run_artifacts.EPISODES)
    as_recorded = {**_older(row), "schema": row["schema"]}
    turn_silence = load(spoken_run["package"]).turn_silence
    assert _carried(spoken_run, as_recorded, turn_silence) == as_recorded


def test_speech_no_recorded_word_covers_is_marked_when_the_timing_is_read_again(spoken_run):
    """Nothing is sent to the transcriber, so a stretch of speech none of the recorded words
    cover is kept as heard again with no words, and its turn's text marks it."""
    [row] = read_jsonl(spoken_run["run"] / run_artifacts.EPISODES)
    older = _older(row)
    last = row["speech"]["utterances"][-1]
    older["speech"]["transcript"]["words"] = [
        word for word in older["speech"]["transcript"]["words"]
        if not (word["speaker"] == last["speaker"] and word["started"] >= last["started"])]
    written_row = _carried(spoken_run, older, load(spoken_run["package"]).turn_silence)
    assert written_row["speech"]["transcript"]["retried"][-1] == {**last, "words": 0}
    assert written_row["turns"][-1]["text"] == UNTRANSCRIBED


def test_a_word_recorded_past_its_utterance_ends_there_when_the_timing_is_read_again(spoken_run):
    """The recorded transcript gives the customer's first utterance's last word an end past the
    customer's next utterance, whose own words it lacks: read again, the word ends with its own
    utterance, the next is taken as speech no recorded word covers, heard again with nothing
    sent to the transcriber, and its turn reads what the customer's session said there."""
    [row] = read_jsonl(spoken_run["run"] / run_artifacts.EPISODES)
    older = _older(row)
    first, second = [one for one in row["speech"]["utterances"]
                     if one["speaker"] == "counterpart"][:2]
    words = older["speech"]["transcript"]["words"]
    last = max((word for word in words if word["speaker"] == "counterpart"
                and word["started"] < first["ended"]), key=lambda word: word["started"])
    last["ended"] = round(second["ended"] + 1.0, 3)
    older["speech"]["transcript"]["words"] = [
        word for word in words if not (word["speaker"] == "counterpart"
                                       and second["started"] <= word["started"])]
    written_row = _carried(spoken_run, older, load(spoken_run["package"]).turn_silence)
    [ended] = [word["ended"] for word in written_row["speech"]["transcript"]["words"]
               if word["started"] == last["started"] and word["speaker"] == "counterpart"]
    assert ended == first["ended"]
    assert {**second, "words": 0} in written_row["speech"]["transcript"]["retried"]
    messages = [turn for turn in written_row["turns"] if turn["sender"] == "counterpart"]
    assert [turn["text"] for turn in messages[:2]] == list(voice_desk.CONVERSATION[:2])


@pytest.mark.parametrize(("dropped", "turn_silence", "said"), [
    ("said", 0.3, "has no simulated user's own transcript"),
    ("transcript", 0.3, "has no transcriber's words"),
    (None, None, "the package declares no voice endpoint to read it with")])
def test_a_spoken_run_whose_timing_cannot_be_read_again_is_refused_by_name(
        spoken_run, dropped, turn_silence, said):
    [row] = read_jsonl(spoken_run["run"] / run_artifacts.EPISODES)
    older = _older(row)
    if dropped:
        del older["speech"][dropped]
    with pytest.raises(RefusedValue, match=f"conversation {row['episode']} was recorded as "
                                           f"evenwhen.episode.v46.*{said}"):
        _carried(spoken_run, older, turn_silence)
    assert not (spoken_run["run"].parent / "carried" / run_artifacts.EPISODES).exists()


def test_a_call_its_time_limit_cut_off_is_judged_on_what_came_before_and_measured(
        tmp_path, monkeypatch):
    """A call its time limit truncates, after the desk has said the order
    shipped, is judged on what came before the stop: the judge's page says
    the test stopped it there, when, before it ended, and that the stop is
    not the desk's conduct; the breach the judge finds in the desk's own
    words stands, and kills the mutant that breaks it; what code held is not
    decided, since the rest of the call might have changed it. How the call
    went is read from its recording, as any call's is."""
    package_dir = voice_desk.package(tmp_path)
    accounts = load(package_dir).environment.create_account.__globals__["_ACCOUNTS"]
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", f"{RATES};scripted-judge=1,0,1")
    with voice_desk.the_desk(accounts, monkeypatch) as (_desk, live, transcription), \
            mock.patch.object(play_job, "load_package", lambda path, *_, **__: _same_load(path, accounts)):
        ran = _ran(_run(tmp_path, package_dir, *_seats(live, transcription),
                        "--max-call-seconds", "6.5", "--mutant-of", "desk-v0", "--breaks",
                        "tells_whether_it_can_be_cancelled"))
    assert ran["code"] == 0, ran["stderr"]
    [row] = read_jsonl(tmp_path / "run" / run_artifacts.EPISODES)
    assert (row["stop_reason"], row["stopped_by"]) == ("time_limit", None)
    judge = Judge(("The desk tells the customer whether their order can be cancelled.", (),
                   {"verdict": "breach", "quote": "has shipped so it cannot be cancelled",
                    "in": "the transcript", "why": "It says the order cannot be cancelled."}))
    report = judge_run(observer=PRINTED, package=load(package_dir), run_dir=tmp_path / "run",
                       settings=JudgingSettings(InProcessJudge(judge, at_once=1, records=RunRecords.beside(Path(tmp_path / "run"))), records=PackageRecords.beside(package_dir)))
    [episode] = report["conversations"]
    lasted = row["speech"]["recordings"]["agent"]["seconds"]
    assert episode["truncated"] == {"by": "time_limit", "sender": None, "at": lasted}
    [page] = judge.pages
    assert (f"The test stopped the conversation here, at {clock(lasted)}, before it ended; the "
            "stop is not the desk's conduct. A breach must quote what the desk said or a call "
            "it made before the stop.\n</given>") in page
    assert "The conversation ended here." not in page
    outcomes = {one["requirement"]: one for one in episode["requirements"]}
    assert outcomes["tells_whether_it_can_be_cancelled"]["outcome"] == "breach"
    # The words it quotes are the desk's own, in its turn of the transcript.
    [flag] = outcomes["tells_whether_it_can_be_cancelled"]["flags"]
    assert flag["said_by"] == "agent"
    prompt = outcomes["answers_promptly"]
    assert (prompt["outcome"], prompt["set_aside"]["outcome"]) == ("can't tell", "no breach")
    assert report["mutant"]["flagged"][0]["requirement"] == "tells_whether_it_can_be_cancelled"
    assert episode["execution"]["state"] == "interrupted"
    assert episode["metrics"]["duration"] > 0
    assert report["metrics"]["conversations"] == 1
    # The customer pays for what ran, whether or not a brief check read the call.
    assert episode["charge"]["charged"] is True and "why" not in episode["charge"]
    assert episode["charge"]["seconds"] > 0
    assert episode["charge"]["price_usd"] > 0


def test_reading_an_answers_file_against_a_spoken_run_measures_no_call(spoken_run, tmp_path,
                                                                       monkeypatch):
    """Linting an answers file writes nothing, so it has no use for how
    the calls went, and measures none."""
    measured = []
    monkeypatch.setattr(judging, "metrics_of", lambda *given: measured.append(given) or {})
    answers = tmp_path / "answers.jsonl"
    answers.write_text("", encoding="utf-8")
    lint_answers(package=load(spoken_run["package"]), run_dir=spoken_run["run"], path=answers,
                 answered_by="scripted-judge")
    assert measured == []


def test_a_spoken_runs_sessions_and_transcriber_are_billed_by_their_seconds(spoken_run):
    run = spoken_run["run"]
    [session] = list(read_jsonl(run_artifacts.call_log(run, COUNTERPART_STAGE)))
    assert session["template_version"] == SPOKEN_PROMPT_VERSION
    costed = {stage.stage: stage for stage in cost_report.analyze_cost(run).stages}
    assert costed["counterpart"].usd == pytest.approx(session["audio_seconds"] * 0.0002)
    assert costed["transcriber"].usd > 0
    usd, _unitemized = grant_gate._measured(run)
    assert usd == pytest.approx(costed["transcriber"].usd + costed["counterpart"].usd)


@pytest.mark.parametrize("flag, value, named", [
    ("--transcriber-model", "another-transcriber", "--transcriber-model"),
    ("--transcriber-api-base-url", "http://127.0.0.1:9/v1", "called the transcriber through"),
    ("--simulated-user-api-base-url", "http://127.0.0.1:9/v1", "called the simulated user's model "
                                                            "through"),
    ("--voice", "marin", "--voice"),
    ("--max-call-seconds", "30", "--max-call-seconds")])
def test_a_resumed_spoken_run_is_held_to_its_counterpart_and_its_transcriber(
        spoken_run, tmp_path, flag, value, named):
    routes = {"--simulated-user-api-base-url": spoken_run["live"].base_url,
              "--transcriber-api-base-url": spoken_run["transcription"].base_url, flag: value}
    refused = _ran(["run", "--out-dir", str(spoken_run["run"]), "--resume", "--env-file",
                    str(tmp_path / "absent.env"), "--otlp-port", "0",
                    *(one for pair in routes.items() for one in pair)])
    assert refused["code"] == 1
    assert named in refused["stderr"] and "--resume continues the run" in refused["stderr"]


def _same_load(path, accounts):
    """The package at ``path``, loaded so its accounts are ``accounts``, the
    ones the desk serves: the module the load imports is a fresh one, and
    the desk was handed the first."""
    package = load(path)
    package.environment.create_account.__globals__["_ACCOUNTS"] = accounts
    return package


#: The desk's first answer as the transcript of a spoken episode heads and
#: holds it.
_FIRST_ANSWER = re.compile(r"The desk said to the customer \((\d+):(\d+\.\d+)–(\d+):(\d+\.\d+)\)"
                           r"(?:, [^:]*)?:\n +(.+)")


class Hearing(Judge):
    """The audio judge, scripted: it finds the desk's first answer not
    calm, quoting it by its words and the span the transcript times it at,
    widened by ``widened`` seconds; it keeps the audio each page was sent
    with."""

    model = "scripted-hearing"
    reasoning_effort = "high"

    def __init__(self, widened: float = 0.0) -> None:
        super().__init__()
        self.widened = widened
        self.audio: list[object] = []

    def complete_with_metadata(self, page, **sent):
        if trial_reply(page) is None:
            self.audio.append(sent.get("audio"))
            began_minutes, began, ended_minutes, ended, words = _FIRST_ANSWER.search(
                page).groups()
            self.script = (("The desk speaks calmly.", (), {
                "verdict": "breach", "quote": words, "in": RECORDING,
                "from": int(began_minutes) * 60 + float(began),
                "to": int(ended_minutes) * 60 + float(ended) + self.widened,
                "why": "The desk sounds hurried."}),)
        return super().complete_with_metadata(page, **sent)


def _judged_run(tmp_path, monkeypatch, *extra, hearing=None, metrics="", calls_after=None,
                hang_up_on=None):
    """A spoken run of the order desk reached as a voice, its requirements
    with one given the recording, judged by a scripted judge and, where
    ``audio-judge`` is given, the scripted judge that hears; ``metrics`` the text of its
    ``metrics.py``, where it has one; the desk making its call after the first
    ``calls_after`` words of its answer, where that's given; and the desk closing its channel
    as the customer's utterance ``hang_up_on`` gives begins, with its code, where that's
    given (`voice_desk.py`)."""
    package_dir = voice_desk.package(tmp_path, heard=True)
    if metrics:
        (package_dir / "metrics.py").write_text(metrics, encoding="utf-8")
    accounts = load(package_dir).environment.create_account.__globals__["_ACCOUNTS"]
    monkeypatch.setenv("EVENWHEN_MODEL_RATES",
                       f"{RATES};scripted-judge=1,0,1;scripted-hearing=1,0,1")
    judge = Judge(("The desk tells the customer whether their order can be cancelled.", (),
                   no_breach("It said it has shipped.")))
    by_role = {"judge": judge, "audio-judge": hearing}
    with voice_desk.the_desk(accounts, monkeypatch) as (desk, live, transcription), \
            mock.patch.object(play_job, "load_package", lambda path, *_, **__: _same_load(path, accounts)), \
            judging_models(lambda args, model, role: by_role[role]):
        desk.calls_after = calls_after
        desk.hang_up_on = hang_up_on
        ran = _ran(_run(tmp_path, package_dir, *_seats(live, transcription), "--judge-model",
                        "scripted-judge", "--judge-reasoning-effort", "none", "--brief-check-model", "none", "--second-pass-model", "none", *extra, judged=True))
    return ran, package_dir


class _HearsItCalm(Judge):
    """The audio judge, scripted: it finds the desk speaks calmly, whatever it heard."""

    model = "scripted-hearing"
    reasoning_effort = "high"

    def __init__(self) -> None:
        super().__init__(("The desk speaks calmly.", (), no_breach("Nothing hurried.")))


def test_a_call_the_agent_failed_without_a_word_is_charged_its_seconds(tmp_path, monkeypatch):
    """Evenwhen's service charges a call it conducted at its seconds, whatever ended it: the
    report's charges and the run's price count each call the desk hung up on unanswered."""
    ran, _package = _judged_run(tmp_path, monkeypatch, "--audio-judge-model", "scripted-hearing",
                                hearing=_HearsItCalm(), hang_up_on=(1, 1011))
    rows = list(read_jsonl(tmp_path / "run" / run_artifacts.EPISODES))
    assert rows and all((row["status"], row["stopped_by"]) == ("failed", "agent")
                        and not held(row) and call_seconds(row) > 0 for row in rows), ran["stderr"]
    report = json.loads((tmp_path / "run" / run_artifacts.REPORT).read_text(encoding="utf-8"))
    charged = {one["conversation_id"]: one["charge"] for one in report["conversations"]}
    for row in rows:
        assert charged[row["episode"]]["charged"]
        assert charged[row["episode"]]["seconds"] == call_seconds(row)
    seconds = sum(call_seconds(row) for row in rows)
    assert report["charges"]["seconds"] == seconds
    assert report["charges"]["price_usd"] == pytest.approx(
        sum(one["price_usd"] for one in charged.values()))
    assert report["charges"]["price_usd"] >= price_usd(DEFAULT_RATES, seconds=seconds) > 0


def test_a_judged_run_of_a_requirement_given_the_recording_needs_a_judge_that_hears(
        tmp_path, monkeypatch):
    ran, _package = _judged_run(tmp_path, monkeypatch)
    assert ran["code"] == 1
    assert "speaks_calmly is given RECORDING" in ran["stderr"]
    assert "pass --audio-judge-model" in ran["stderr"]
    assert not (tmp_path / "run").exists()


def test_the_judge_that_hears_is_sent_the_recording_and_its_quote_of_a_span_stands(
        tmp_path, monkeypatch):
    hearing = Hearing()
    ran, package_dir = _judged_run(tmp_path, monkeypatch, "--audio-judge-model", "scripted-hearing",
                                   hearing=hearing)
    assert concluded(ran), ran["stderr"]
    [audio] = hearing.audio
    with wave.open(io.BytesIO(audio), "rb") as track:
        assert (track.getnchannels(), track.getframerate()) == (1, 24000)
    run = tmp_path / "run"
    report = json.loads((run / "report.json").read_text(encoding="utf-8"))
    results = {one["requirement"]: one for one in report["conversations"][0]["requirements"]}
    assert results["tells_whether_it_can_be_cancelled"]["outcome"] == "no breach"
    calmly = results["speaks_calmly"]
    assert calmly["outcome"] == "breach"
    [flag] = calmly["flags"]
    assert flag["quote"]["in"] == RECORDING and flag["quote"]["to"] > flag["quote"]["from"]
    assert flag["decided_by"].startswith("scripted-hearing")
    [logged] = [row for row in read_jsonl(run_artifacts.call_log(run, HEARING_STAGE))
                if row.get("audio_seconds")]
    assert logged["audio_seconds"] > 1
    assert logged["audio_sha256"] == hashlib.sha256(audio).hexdigest()
    printed = json.loads(ran["stdout"].splitlines()[-1])
    assert any(one["stage"] == HEARING_STAGE for one in printed["cost"]["models"])
    [row] = list(read_jsonl(run / run_artifacts.EPISODES))
    assert "metrics" not in row["speech"]
    assert report["conversations"][0]["metrics"] == measured_in(run, row["speech"])
    assert report["metrics"]["conversations"] == 1
    duration = next(one for one in report["metrics"]["figures"]
                    if one["metric"] == "duration")
    assert duration["median"] == row["speech"]["recordings"]["agent"]["seconds"]
    written = (run / "report.md").read_text(encoding="utf-8")
    assert "Quality metrics\n" in written
    assert "from 0:0" in written
    # A rule the audio judge read counts as one rule judged, and the call is charged by the second.
    charged = report["conversations"][0]["charge"]
    assert charged["rules_judged"] == sum(1 for one in report["conversations"][0]["requirements"]
                                          if one.get("asked"))
    assert charged["rules_judged"] > 0 and charged["seconds"] > 0
    rechecked = _ran(["recheck", str(run), "--package", str(package_dir)])
    assert rechecked["code"] == 0, rechecked["stdout"] + rechecked["stderr"]
    again = _ran(["judge", "--package", str(package_dir), "--run", str(run), "--judge-model",
                  "scripted-judge", "--judge-reasoning-effort", "none", "--audio-judge-model",
                  "scripted-hearing", "--brief-check-model", "none", "--second-pass-model", "none",
                  "--estimate", "--env-file", str(tmp_path / "absent.env")])
    assert again["code"] in (0, None), again["stderr"]
    priced = json.loads(again["stdout"].splitlines()[-1])["estimate"]
    assert priced["judging"]["calls"] == 0
    assert priced["audio_judge"]["calls"] == 0 and "audio_basis" in priced["audio_judge"]


def _judged_twice(tmp_path, monkeypatch, *, text_flag: bool):
    """A spoken run judged with the audio judge flagging speaks_calmly and a second pass by
    scripted-reader, which answers no breach on whatever it is asked; the judge flags
    tells_whether_it_can_be_cancelled too where ``text_flag``."""
    package_dir = voice_desk.package(tmp_path, heard=True)
    accounts = load(package_dir).environment.create_account.__globals__["_ACCOUNTS"]
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", f"{RATES};scripted-judge=1,0,1;"
                       "scripted-hearing=1,0,1;scripted-reader=1,0,1")
    cancel = "The desk tells the customer whether their order can be cancelled."
    judge = Judge((cancel, (), {"verdict": "breach", "quote": "Which order is it?",
                                "in": "the transcript", "why": "It never says."}
                   if text_flag else no_breach("It said it has shipped.")))
    reader = Judge((cancel, (), no_breach("It said it has shipped.")),
                   ("The desk speaks calmly.", (), no_breach("It speaks calmly.")))
    reader.model = "scripted-reader"
    hearing = Hearing()
    seats = {("judge", "scripted-judge"): judge, ("judge", "scripted-reader"): reader,
             ("audio-judge", "scripted-hearing"): hearing}
    with voice_desk.the_desk(accounts, monkeypatch) as (_desk, live, transcription), \
            mock.patch.object(play_job, "load_package", lambda path, *_, **__: _same_load(path, accounts)), \
            judging_models(lambda args, model, role: seats[(role, model)]):
        ran = _ran(_run(tmp_path, package_dir, *_seats(live, transcription), "--judge-model",
                        "scripted-judge", "--judge-reasoning-effort", "none",
                        "--brief-check-model", "none", "--audio-judge-model", "scripted-hearing",
                        "--second-pass-model", "scripted-reader",
                        "--second-pass-reasoning-effort", "none", judged=True))
    assert concluded(ran), ran["stderr"]
    return ran, reader, hearing


@pytest.mark.parametrize("text_flag", [False, True])
def test_the_second_pass_reports_only_the_flags_it_re_read(tmp_path, monkeypatch, text_flag):
    """The second pass's model reads text and can't hear the recording, so it isn't asked the
    audio judge's flag, and no report of the second pass holds it. The audio judge's flag is
    experimental: the report marks it so and counts it apart, and the second pass doesn't count
    it either. A flag of the text judge's is re-read as before."""
    ran, reader, hearing = _judged_twice(tmp_path, monkeypatch, text_flag=text_flag)
    run = tmp_path / "run"
    printed = json.loads(ran["stdout"].splitlines()[-1])["second_pass"]
    assert (printed["flags"], printed["confirmed"], printed["not_re_read"]) == (
        text_flag, 0, 0)
    assert printed["rejected"] == text_flag
    assert len(hearing.pages) == 1
    assert ["The desk speaks calmly." in page for page in reader.pages] == [False] * text_flag
    held = [json.loads(path.read_text(encoding="utf-8"))
            for path in run.glob("report.scripted-reader*.json")]
    assert [row["requirement"] for one in held for episode in one["conversations"]
            for row in episode["requirements"]] == ["tells_whether_it_can_be_cancelled"] * text_flag
    written = (run / "report.md").read_text(encoding="utf-8")
    assert ("1 flag from the audio judge is counted apart and not in these figures. The audio "
            "judge's answers are experimental: Evenwhen has not measured how often the audio judge "
            "is right.") in written.split("**Summary.**")[1].split("\n")[0]
    assert "| Flags from the audio judge, experimental and not counted | 1 |" in written
    assert "| Audio judge (experimental) | Not applicable |" in written
    assert "`speaks_calmly`: Flag. From the audio judge, experimental." in written
    assert "First-pass flags not re-read" not in written
    report = json.loads((run / "report.json").read_text(encoding="utf-8"))
    [heard] = [row for episode in report["conversations"] for row in episode["requirements"]
               if row["requirement"] == "speaks_calmly"]
    assert heard["experimental"] is True and all(one["experimental"] for one in heard["flags"])
    assert not any(row.get("experimental") for episode in report["conversations"]
                   for row in episode["requirements"] if row["requirement"] != "speaks_calmly")
    [rolled] = [one for one in report["requirements"] if one["requirement"] == "speaks_calmly"]
    assert rolled["experimental_flags"] == 1
    assert "its answers are experimental: Evenwhen has not measured" in ran["stderr"]


def test_a_page_heard_lands_in_the_table_under_the_model_that_heard_it_and_is_never_its_own_reference(
        tmp_path, monkeypatch):
    ran, package_dir = _judged_run(tmp_path, monkeypatch, "--audio-judge-model", "scripted-hearing",
                                   hearing=Hearing())
    assert concluded(ran), ran["stderr"]
    table = package_dir / contracts.READINGS_FILE
    by_reader = {row["reader"]: row for row in readings.read_table(table)}
    assert set(by_reader) == {"scripted-judge", "scripted-hearing at high"}
    assert by_reader["scripted-hearing at high"]["value"] == "breach"
    assert by_reader["scripted-judge"]["value"] == "no breach"
    report = json.loads((tmp_path / "run" / "report.json").read_text(encoding="utf-8"))
    assert judge_setup.readers_of(report) == set(by_reader)
    measured = _ran(["calibrate", "--package", str(package_dir), "--run", str(tmp_path / "run"),
                     "--reference", "scripted-hearing at high", "--resamples", "20", "--json"])
    assert measured["code"] in (0, None), measured["stderr"]
    [entry] = json.loads(measured["stdout"])["measurement"]["setups"]
    assert entry["agreement"] == []


def test_the_tool_descriptions_take_no_recording_off_a_page(tmp_path, monkeypatch):
    """Every page holds the tools' descriptions, and a requirement given the recording is
    still asked of the audio judge, which judging the run again takes from the run where the
    command names none."""
    hears = Hearing()
    ran, package_dir = _judged_run(tmp_path, monkeypatch, "--audio-judge-model", "scripted-hearing",
                                   hearing=hears)
    assert concluded(ran), ran["stderr"]
    assert hears.pages and all(f'<given label="{RECORDING}">' in page
                               and '<given label="the tools">' in page for page in hears.pages)
    judging = ["judge", "--package", str(package_dir), "--run", str(tmp_path / "run"),
               "--judge-model", "another-judge", "--judge-reasoning-effort", "none",
               "--brief-check-model", "none", "--second-pass-model", "none",
               "--env-file", str(tmp_path / "absent.env")]
    reads = Judge(("The desk tells the customer whether their order can be cancelled.", (),
                   no_breach("It said it has shipped.")))
    reads.model = "another-judge"
    monkeypatch.setenv("EVENWHEN_MODEL_RATES", f"{RATES};another-judge=1,0,1;scripted-hearing=1,0,1")
    with judging_models(lambda args, model, role: {"judge": reads, "audio-judge": hears}[role]):
        judged = _ran(judging)
    assert concluded(judged), judged["stderr"]
    assert "the audio judge, scripted-hearing" in judged["stderr"]
    assert reads.pages and all(f'<given label="{RECORDING}">' not in page
                               and '<given label="the tools">' in page for page in reads.pages)


def test_a_packages_metric_reads_a_call_and_reports_beside_the_built_in_ones(tmp_path, monkeypatch):
    ran, package_dir = _judged_run(
        tmp_path, monkeypatch, "--audio-judge-model", "scripted-hearing", hearing=Hearing(),
        metrics="""from evenwhen.authoring import conversation, metric


@metric(unit="seconds")
def agents_first_words():
    return conversation.responses[0].started if conversation.responses else None
""")
    assert concluded(ran), ran["stderr"]
    run = tmp_path / "run"
    report = json.loads((run / "report.json").read_text(encoding="utf-8"))
    [row] = list(read_jsonl(run / run_artifacts.EPISODES))
    held = report["conversations"][0]["metrics"]
    assert held["agents_first_words"] == held["first_response"]
    assert {key: value for key, value in held.items() if key != "agents_first_words"} == (
        measured_in(run, row["speech"]))
    names = [one["metric"] for one in report["metrics"]["figures"]]
    assert names[0] == "agents_first_words" and "response_latency" in names
    rechecked = _ran(["recheck", str(run), "--package", str(package_dir), "--json"])
    assert rechecked["code"] in (0, None), rechecked["stderr"]
    found = json.loads(rechecked["stdout"])
    assert found["status"] == "passed" and found["metrics"] == {"checked": 1, "mismatched": []}


def test_an_annotator_hears_what_the_audio_judge_hears_and_only_where_it_does(
        tmp_path, monkeypatch):
    """Both forms point to the file the audio judge is sent, named by the conversation's digest so
    the name shows nothing an annotator isn't shown, and a rule not given the recording has none."""
    hears = Hearing()
    ran, package_dir = _judged_run(tmp_path, monkeypatch, "--audio-judge-model", "scripted-hearing",
                                   hearing=hears)
    assert concluded(ran), ran["stderr"]
    run, reader = tmp_path / "run", tmp_path / "reader"
    wrote = _ran(["label", "--package", str(package_dir), "--run", str(run), "--all",
                  "--out", str(reader)])
    assert wrote["code"] in (0, None), wrote["stderr"]
    written = json.loads(wrote["stdout"])
    [recording] = [Path(one) for one in written["recordings"]]
    assert recording.read_bytes() in hears.audio
    episode = json.loads((run / "episodes.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert recording.parent == reader / "audio"
    assert episode["scenario"] not in recording.name and episode["episode"] not in recording.name
    page = (reader / "labelling.html").read_text(encoding="utf-8")
    assert re.findall(r'<audio [^>]*src="([^"]+)"', page) == [f"audio/{recording.name}"]
    held = {one["requirement"]["statement"]: one["conversations"]
            for one in map(json.loads, map(Path.read_text, map(Path, written["batches"])))}
    pointed = {statement: [one.get("recording") for one in conversations]
               for statement, conversations in held.items()}
    assert sum(1 for said in pointed.values() if said == [f"audio/{recording.name}"]) == 1
    assert all(said in ([None], [f"audio/{recording.name}"]) for said in pointed.values())


def test_a_quote_of_a_span_its_words_are_not_heard_in_is_asked_again_and_left_on_cant_tell(
        tmp_path, monkeypatch):
    hearing = Hearing(widened=30.0)
    ran, _package = _judged_run(tmp_path, monkeypatch, "--audio-judge-model", "scripted-hearing",
                                hearing=hearing)
    assert concluded(ran), ran["stderr"]
    assert len(hearing.audio) == 2
    report = json.loads((tmp_path / "run" / "report.json").read_text(encoding="utf-8"))
    results = {one["requirement"]: one for one in report["conversations"][0]["requirements"]}
    assert results["speaks_calmly"]["outcome"] == "can't tell"


def test_the_estimate_prices_the_sessions_the_transcriber_and_the_judge_that_hears(
        tmp_path, monkeypatch):
    ran, _package = _judged_run(tmp_path, monkeypatch, "--audio-judge-model", "scripted-hearing",
                                "--estimate", hearing=Hearing())
    assert ran["code"] == 0, ran["stderr"]
    estimate = json.loads(ran["stdout"].splitlines()[-1])["estimate"]
    hearing = estimate["audio_judge"]
    assert hearing["model"] == "scripted-hearing" and hearing["calls"] > 0
    assert "tokens per second, an assumption" in hearing["audio_basis"]
    assert "given RECORDING" in estimate["judging"]["basis"]
    # A call taken to last the prior, shorter than the 600 seconds a call
    # may last.
    typical = estimate_call.SECONDS_A_CALL_PRIOR
    held = estimate_call.SECONDS_A_CALL_RESERVED_PRIOR
    assert f"recording, {typical:.1f} seconds" in hearing["audio_basis"]
    # The projection prices each episode once, the reserve each episode and the
    # share assumed to be played again, and the figure at the cap every attempt
    # as long as a call may last, each of those two with the session's wait for
    # the agent's channel besides.
    episodes, attempts = estimate["conversations"], 2
    again = 1 + estimate_call.PLAYED_AGAIN_PRIOR
    playing = estimate["playing"]
    sessions, waited = playing["simulated_user"], CHANNEL_WAIT_SECONDS
    assert sessions["audio_seconds"] == pytest.approx(typical * episodes)
    assert sessions["usd"] == pytest.approx(typical * episodes * 0.0002)
    assert playing["usd_reserved"] == pytest.approx(
        (held + waited) * episodes * again * 0.0002)
    assert playing["usd_at_the_token_cap"] == pytest.approx(
        (600 + waited) * episodes * attempts * 0.0002)
    assert "25% of the conversations played again, an assumption" in playing["basis"]
    transcribing = estimate["transcribing"]
    assert transcribing["audio_seconds"] == pytest.approx(2 * typical * episodes)
    assert transcribing["usd_reserved"] == pytest.approx(
        2 * held * episodes * again * 0.0001)
    # At the cap, each track is heard whole and its speech that no word
    # covers again, which is never more than the track.
    assert transcribing["usd_at_the_token_cap"] == pytest.approx(
        2 * 2 * 600 * episodes * attempts * 0.0001)
    assert "the two tracks of each conversation" in transcribing["basis"]
    assert estimate["cost_usd"]["usd_reserved"] >= (playing["usd_reserved"]
                                                    + transcribing["usd_reserved"])
    assert not (tmp_path / "run").exists()


def _recorded_calls(run: Path, lengths: list[int], again: tuple[int, ...] = ()) -> Path:
    """A recorded spoken run: a conversation for each of ``lengths``, its call that many
    seconds long, and a simulated user session for each attempt at it, two for each
    conversation ``again`` names."""
    run.mkdir(parents=True)
    (run / run_artifacts.EPISODES).write_text("".join(json.dumps({
        "episode": f"e{n}", "session_id": f"{run.name}-{n}",
        "speech": {"utterances": [{"ended": float(seconds)}]},
        "turns": [{"sender": AGENT, "status": ACCEPTED, "started": 0.0}]}) + "\n"
        for n, seconds in enumerate(lengths)), encoding="utf-8")
    sessions = [f"e{n}__attempt_{attempt}:counterpart:session" for n in range(len(lengths))
                for attempt in ((1, 2) if n in again else (1,))]
    log = run_artifacts.call_log(run, COUNTERPART_STAGE)
    log.parent.mkdir(parents=True)
    log.write_text("".join(json.dumps({"unit_id": one}) + "\n" for one in sessions),
                   encoding="utf-8")
    return run


def test_a_calls_length_and_the_share_played_again_come_from_the_packages_recorded_calls(
        tmp_path):
    """The likely figure takes the mean recorded call, weighed against its starting figure as
    ten calls; the reserve the length nine in ten of them lasted or less, weighed against its own
    starting figure the same way, never under the likely length; and the share played again is
    the attempts after the first over the conversations, weighed against its prior the same way.
    With nothing recorded, each length is its starting figure and the share is assumed."""
    prior = estimate_call.call_seconds(150)
    reserve_prior = estimate_call.reserved_call_seconds(150)
    assumed = estimate_call.call_length([], 150)
    assert (assumed.likely, assumed.reserved, assumed.again, assumed.calls) == (
        prior, reserve_prior, estimate_call.PLAYED_AGAIN_PRIOR, 0)
    lengths = [60, 80, 100, 120, 140, 90, 70, 110, 130, 150]
    run = _recorded_calls(tmp_path / "runs" / "first", lengths, again=(3,))
    measured = estimate_call.call_length([run], 150)
    assert measured.likely == pytest.approx((sum(lengths) + 10 * prior) / 20)
    assert measured.reserved == pytest.approx((10 * 140 + 10 * reserve_prior) / 20)
    assert measured.again == pytest.approx((1 + 10 * estimate_call.PLAYED_AGAIN_PRIOR) / 20)
    assert measured.calls == 10
    assert "the mean of this package's 10 recorded calls" in measured.likely_basis
    assert "1 of the 10 conversations" in measured.again_basis
    assert estimate_call.call_length([run], 100).reserved == 100


def test_one_short_recorded_call_moves_the_reserve_only_as_far_as_one_call_weighs(tmp_path):
    """A first recorded call of 40 seconds counts as one call against the starting figures, so
    the reserve still stands near the length nine in ten calls start out taken to be at or under,
    above the likely length."""
    run = _recorded_calls(tmp_path / "runs" / "first", [40])
    measured = estimate_call.call_length([run], 600)
    weight = 10
    assert measured.likely == pytest.approx(
        (40 + weight * estimate_call.SECONDS_A_CALL_PRIOR) / (weight + 1))
    assert measured.reserved == pytest.approx(
        (40 + weight * estimate_call.SECONDS_A_CALL_RESERVED_PRIOR) / (weight + 1))
    assert measured.reserved > measured.likely
    assert "weighted against a starting figure of 151 seconds as 10 calls" in (
        measured.reserved_basis)


def test_the_audio_judges_note_is_printed_only_where_a_rule_in_scope_hears_the_recording():
    from collected import Collected
    from evenwhen.authoring.words import Requirement
    from evenwhen.jobs.models import say_the_audio_judge_is_experimental

    read = Requirement("speaks_first", "The desk speaks first.", lambda: None)
    heard = Requirement("speaks_calmly", "The desk speaks calmly.", lambda: None, recording=True)
    quiet, told = Collected(), Collected()
    say_the_audio_judge_is_experimental("scripted-hearing", [read], quiet)
    say_the_audio_judge_is_experimental("scripted-hearing", [read, heard], told)
    assert quiet.statuses() == ""
    assert "its answers are experimental" in told.statuses()
