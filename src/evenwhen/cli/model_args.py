"""The flags of the commands that play and judge: the provider blocks of the simulated user and
of each judging model, the second pass, the speaking flags of a spoken run, and the force,
profile and budget flags; with the epilog of ``run`` and ``judge``.

The env-driven default values (and the judge-provider constructor the flags feed) live in
``cli.provider_defaults``. Provider flags are prefixed by what they configure:
``--simulated-user-*`` for the model that plays the counterpart, ``--judge-*`` for the judge, and
``--audio-judge-*``, which takes every flag the judge does, for the model that hears a
requirement given ``RECORDING``.
Where nothing names a model, the counterpart's is ``DEFAULT_MODEL``, the
judge's ``DEFAULT_JUDGE_MODEL`` and the second pass's ``DEFAULT_SECOND_PASS_MODEL``.
A spoken run's brief check is ``DEFAULT_BRIEF_CHECK_MODEL``, and a written run has
none; a spoken run's counterpart is
``DEFAULT_SPOKEN_COUNTERPART_MODEL`` on its own route. ``--transcriber-*``
configure the transcriber a spoken run is heard by, ``DEFAULT_TRANSCRIBER_MODEL``
where nothing names one, and ``--voice`` the voice its counterpart speaks in.
"""
from __future__ import annotations

import argparse

from evenwhen.cli.provider_defaults import default_api_base_url, default_api_key_env
from evenwhen.core.contracts import (
    DEFAULT_JUDGE_MAX_TOKENS,
    DEFAULT_JUDGE_MODEL,
    DEFAULT_JUDGE_REASONING_EFFORT,
    DEFAULT_JUDGE_TEMPERATURE,
)
from evenwhen.core.model_clients import DEFAULT_VOICE
from evenwhen.core.reasoning_effort import REASONING_EFFORTS
from evenwhen.episodes.settings import DEFAULT_MAX_CALL_SECONDS
from evenwhen.jobs.models import (
    AUDIO_JUDGE,
    BRIEF_CHECK,
    DEFAULT_AUDIO_JUDGE_TIMEOUT_SECONDS,
    DEFAULT_BRIEF_CHECK_MODEL,
    DEFAULT_BRIEF_CHECK_REASONING_EFFORT,
    DEFAULT_COUNTERPART_REASONING_EFFORT,
    DEFAULT_COUNTERPART_TEMPERATURE,
    DEFAULT_JUDGING_TIMEOUT_SECONDS,
    DEFAULT_MODEL,
    DEFAULT_SECOND_PASS_MODEL,
    DEFAULT_SECOND_PASS_REASONING_EFFORT,
    DEFAULT_SPOKEN_COUNTERPART_BASE_URL,
    DEFAULT_SPOKEN_COUNTERPART_KEY_ENV,
    DEFAULT_SPOKEN_COUNTERPART_MODEL,
    DEFAULT_TRANSCRIBER_MODEL,
    JUDGE,
    NO_BRIEF_CHECK,
    NO_SECOND_PASS,
)

#: Who each judging model is, as its flags' help names it.
_WHO = {JUDGE: "the judge", BRIEF_CHECK: "the brief check", AUDIO_JUDGE: "the audio judge"}
_REASONING_BY_DEFAULT = {JUDGE: DEFAULT_JUDGE_REASONING_EFFORT,
                         BRIEF_CHECK: DEFAULT_BRIEF_CHECK_REASONING_EFFORT,
                         AUDIO_JUDGE: DEFAULT_JUDGE_REASONING_EFFORT}
_TIMEOUT_BY_DEFAULT = {JUDGE: DEFAULT_JUDGING_TIMEOUT_SECONDS,
                       BRIEF_CHECK: DEFAULT_JUDGING_TIMEOUT_SECONDS,
                       AUDIO_JUDGE: DEFAULT_AUDIO_JUDGE_TIMEOUT_SECONDS}


def add_judging_provider_args(parser: argparse.ArgumentParser, role: str) -> None:
    """The provider flags of the judge (``role`` ``judge``), of the brief
    check (``brief-check``) or of the audio judge (``audio-judge``), shared
    by ``run`` and ``judge``, the same flags for each. The command adds each
    model's own ``--<role>-model`` (its help differs); these are the
    identical remainder."""
    who = _WHO[role]
    parser.add_argument(f"--{role}-api-key-env", default=default_api_key_env(),
                        help=f"Environment variable holding {who}'s API key")
    parser.add_argument(f"--{role}-api-base-url", default=default_api_base_url(),
                        help=f"The provider base URL of {who}")
    parser.add_argument(
        f"--{role}-temperature", type=float, default=DEFAULT_JUDGE_TEMPERATURE,
        help=(
            f"Sampling temperature for {who} (default 0.0; a provider can still answer an "
            "identical prompt differently, which repeats and calibration measure). A model that "
            "reasons gets no temperature"
        ),
    )
    parser.add_argument(f"--{role}-max-tokens", type=int, default=DEFAULT_JUDGE_MAX_TOKENS,
                        help=f"The reply token limit of {who} per call. A reasoning effort adds "
                             "its own allowance on top")
    parser.add_argument(
        f"--{role}-reasoning-effort", choices=REASONING_EFFORTS,
        default=_REASONING_BY_DEFAULT[role],
        help=(
            f"How hard {who} reasons before it answers (default {_REASONING_BY_DEFAULT[role]}; "
            "none answers without reasoning, which some models refuse). Reasoning is billed as "
            "output. Until runs have measured it, the estimate uses a stated assumption"
        ),
    )
    parser.add_argument(f"--{role}-timeout-seconds", type=int, default=_TIMEOUT_BY_DEFAULT[role],
                        help=f"Per-call timeout for {who}, in seconds (default "
                             f"{_TIMEOUT_BY_DEFAULT[role]})")


def add_judging_models_args(parser: argparse.ArgumentParser) -> None:
    """The flags of every judging model, shared by ``run`` and ``judge``: the
    judge's, the brief check's and the audio judge's, each its model and its
    provider flags, then the second pass's."""
    parser.add_argument("--judge-model", default=None,
                        help="The LLM judge: the model that reads a rule's statement against the "
                             "whole conversation wherever its code calls judge() (default: "
                             f"EVENWHEN_JUDGE_MODEL, then {DEFAULT_JUDGE_MODEL})")
    add_judging_provider_args(parser, JUDGE)
    parser.add_argument("--brief-check-model", default=None,
                        help="The brief check: the model that says, for each judged conversation, "
                             "whether the simulated user followed its brief and, if not, whether "
                             "the conversation still reached the situation the scenario tests "
                             "(default: EVENWHEN_BRIEF_CHECK_MODEL, then, on spoken conversations, "
                             f"{DEFAULT_BRIEF_CHECK_MODEL}, and on text conversations, "
                             f"{NO_BRIEF_CHECK}, which skips the check)")
    add_judging_provider_args(parser, BRIEF_CHECK)
    add_audio_judge_args(parser)
    add_second_pass_args(parser)


def add_simulated_user_args(parser: argparse.ArgumentParser) -> None:
    """The flags of the model that plays the simulated user, which ``run``
    takes: its model and provider, and how it is sampled, where a spoken run
    has a route of its own."""
    parser.add_argument("--simulated-user-model", dest="counterpart_model",
                        metavar="SIMULATED_USER_MODEL", default=None,
                        help="The model that plays the simulated user from its brief (default: "
                             f"EVENWHEN_SIMULATED_USER_MODEL, then {DEFAULT_MODEL}; on a spoken "
                             f"run, {DEFAULT_SPOKEN_COUNTERPART_MODEL}, a separate live session "
                             "for each conversation)")
    parser.add_argument("--simulated-user-api-key-env", dest="counterpart_api_key_env",
                        metavar="SIMULATED_USER_API_KEY_ENV", default=default_api_key_env(),
                        help="Environment variable holding the API key of the simulated user's "
                             "model (on a spoken run, default "
                             f"{DEFAULT_SPOKEN_COUNTERPART_KEY_ENV})")
    parser.add_argument("--simulated-user-api-base-url", dest="counterpart_api_base_url",
                        metavar="SIMULATED_USER_API_BASE_URL", default=default_api_base_url(),
                        help="The provider base URL of the simulated user's model (on a spoken "
                             f"run, default {DEFAULT_SPOKEN_COUNTERPART_BASE_URL})")
    parser.add_argument("--simulated-user-temperature", dest="counterpart_temperature",
                        metavar="SIMULATED_USER_TEMPERATURE", type=float, default=None,
                        help="Sampling temperature for the simulated user's model when it doesn't "
                             "reason, at --simulated-user-reasoning-effort none (default "
                             f"{DEFAULT_COUNTERPART_TEMPERATURE}). A model that reasons gets no "
                             "temperature, and giving one with a reasoning effort is refused. "
                             "Doesn't apply to a spoken run")
    parser.add_argument("--simulated-user-max-tokens", dest="counterpart_max_tokens",
                        metavar="SIMULATED_USER_MAX_TOKENS", type=int, default=700,
                        help="Token limit per simulated user turn. A reasoning effort adds its own "
                             "allowance on top. Doesn't apply to a spoken run")
    parser.add_argument("--simulated-user-reasoning-effort", dest="counterpart_reasoning_effort",
                        choices=REASONING_EFFORTS, default=DEFAULT_COUNTERPART_REASONING_EFFORT,
                        help="How hard the simulated user's model reasons before it answers "
                             f"(default {DEFAULT_COUNTERPART_REASONING_EFFORT}; none answers "
                             "without reasoning, which some models refuse). Reasoning is billed as "
                             "output. "
                             "Doesn't apply to a spoken run")
    parser.add_argument("--simulated-user-timeout-seconds", dest="counterpart_timeout_seconds",
                        metavar="SIMULATED_USER_TIMEOUT_SECONDS", type=int, default=120,
                        help="Per-call timeout for the simulated user's model. Doesn't apply to a "
                             "spoken run")


def add_second_pass_args(parser: argparse.ArgumentParser) -> None:
    """The flags of a run's second pass, shared by ``run`` and ``judge``: its model and how hard
    it reasons. It reaches its model by the judge's provider flags, since an annotator on the
    judge's prompts is asked as the judge is."""
    parser.add_argument(
        "--second-pass-model", default=None, metavar="MODEL",
        help="After the judge, re-read every flag from the LLM judge with this model, on the same "
             "prompt and without showing it the judge's answer, using the --judge-* provider "
             f"flags (default: {DEFAULT_SECOND_PASS_MODEL}). Its answers and report stay in the "
             "run's directory, and `show`, `compare --new` and `calibrate` then count such a flag "
             "only if this model flags it too. The estimate includes it, assuming a share of "
             "prompts give a flag, and it's priced again once the flags are known, under the "
             "same budget. If it wouldn't fit it's left out, and if it stops part way the flags "
             "it didn't read are marked not re-read: each warns, and neither fails the command. "
             f"Pass {NO_SECOND_PASS} to leave it out")
    parser.add_argument(
        "--second-pass-reasoning-effort", choices=REASONING_EFFORTS, default=None,
        help="How hard the second pass's model reasons before it answers (default "
             f"{DEFAULT_SECOND_PASS_REASONING_EFFORT}; none answers without reasoning, which some "
             "models refuse)")


def add_audio_judge_args(parser: argparse.ArgumentParser) -> None:
    """The flags of the audio judge, asked of a requirement given ``RECORDING``
    on a spoken episode in the judge's place: ``--audio-judge-model``, with the
    flags the judge takes."""
    parser.add_argument("--audio-judge-model", default=None,
                        help="The audio judge: the model used instead of the LLM judge for a rule "
                             "given RECORDING on a spoken conversation, sent the prompt with the "
                             "recording. A package that gives any rule RECORDING needs one")
    add_judging_provider_args(parser, AUDIO_JUDGE)


def add_speaking_args(parser: argparse.ArgumentParser) -> None:
    """The flags a spoken run is played with beside the counterpart's: the
    transcriber, which hears each track once its episode has ended, the
    voice the counterpart speaks in, and how long a call may last."""
    parser.add_argument("--transcriber-model", default=DEFAULT_TRANSCRIBER_MODEL,
                        help="The model that transcribes each track of a spoken conversation once "
                             "it ends: an OpenAI-compatible /audio/transcriptions model whose "
                             "replies give each word's times (default: "
                             f"{DEFAULT_TRANSCRIBER_MODEL})")
    parser.add_argument("--transcriber-api-key-env", default=default_api_key_env(),
                        help="Environment variable holding the transcriber's API key")
    parser.add_argument("--transcriber-api-base-url", default=default_api_base_url(),
                        help="The provider base URL of the transcriber")
    parser.add_argument("--voice", default=DEFAULT_VOICE, metavar="NAME",
                        help="The voice of a spoken run's simulated user, as its model names it "
                             f"(default: {DEFAULT_VOICE})")
    parser.add_argument("--max-call-seconds", type=float, default=DEFAULT_MAX_CALL_SECONDS,
                        metavar="SECONDS",
                        help="Limit on how long a spoken conversation's call lasts. A call that "
                             "hits it is judged on what came before the stop (default: "
                             f"{DEFAULT_MAX_CALL_SECONDS:g})")


def add_force_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--force", action="store_true",
                        help="Write into an output directory that already exists: its contents "
                             "are moved to a backup beside it, never deleted. Under --budget, "
                             "this happens only once the budget allows the run. Refused while an "
                             "earlier backup is there")


#: What the variables an env file holds are for, where a command calls a
#: model.
PROVIDER_KEY = "the key of the provider a model is called through"

#: Which env file a command that plays or judges loads, where no
#: ``--env-file`` names one.
PROFILE_ENV_FILE = "the profile's env_file, else .env,"


def add_profile_arg(parser: argparse.ArgumentParser) -> None:
    """The ``--profile`` flag. Its value is consumed at preload time (before the
    parser is built), so the argument here exists only so argparse accepts it and it
    shows up in --help; the handler does not read ``args.profile``."""
    parser.add_argument(
        "--profile",
        help="A run profile (TOML/JSON) that sets the provider and the models for each stage "
             "once, instead of per command. An explicit flag still overrides it",
    )


def add_grant_arg(parser: argparse.ArgumentParser) -> None:
    """The grant a paid command (``run``, ``judge``) runs under."""
    parser.add_argument(
        "--budget",
        dest="grant",
        metavar="PATH",
        help="The budget this command's spend is under (write one with `evenwhen "
        "budget`). It estimates before its first provider call, reconciles against the "
        "spend the budget's ledger records, and records the citation and closing measurement "
        "in the run's lineage. A `judge` also stops asking where what it has billed and its "
        "calls in flight would pass what the budget has left, keeping the answers it paid for.",
    )


#: The epilog of ``run`` and ``judge``: the environment they read.
PROVIDERS_EPILOG = (
    "Environment: EVENWHEN_API_KEY_ENV names the variable the provider key is read "
    "from, the default of --simulated-user-api-key-env and --judge-api-key-env; "
    "EVENWHEN_MAX_PARALLELISM is the default of run's --max-parallelism; "
    "EVENWHEN_API_BASE_URL is set by a --profile or an --env-file, and an ambient "
    "shell export of it is refused; EVENWHEN_DEBUG=1 prints full tracebacks. A "
    "--profile pins the provider and model split once instead of repeating them per command."
)
