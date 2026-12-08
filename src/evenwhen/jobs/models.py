"""The models a job judges with: their defaults, how a job names them, and the checks made
before anything is spent."""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Any

from evenwhen.core.contracts import (
    BRIEF_CHECK_STAGE,
    DEFAULT_JUDGE_MAX_TOKENS,
    DEFAULT_JUDGE_MODEL,
    DEFAULT_JUDGE_REASONING_EFFORT,
    DEFAULT_JUDGE_TEMPERATURE,
    JUDGE_STAGE,
    NO_REASONING,
)
from evenwhen.core.model_clients import ModelClients, TextModel
from evenwhen.core.model_provider import reasoning_effort_refusal
from evenwhen.core.refusal import Refusal, RefusedValue
from evenwhen.core.route_dialects import dialect_at, refuse_unknown_dialect
from evenwhen.evaluation.estimate_interface import PricedJudges, PricedModel

#: The route and the key a model is reached by where nothing names them.
DEFAULT_API_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_API_KEY_ENV = "OPENROUTER_API_KEY"
#: The counterpart's model by default, through OpenRouter, the default route.
#: It reasons at :data:`DEFAULT_COUNTERPART_REASONING_EFFORT`: OpenRouter
#: refuses it reasoning off.
DEFAULT_MODEL = "google/gemini-3.8-flash"
#: What names no brief check, and what a judging of written conversations comes to where
#: nothing names one.
NO_BRIEF_CHECK = "none"
#: The brief check of spoken conversations by default, through OpenRouter, the default route.
DEFAULT_BRIEF_CHECK_MODEL = "google/gemini-3.8-flash"
#: What names no second pass.
NO_SECOND_PASS = "none"
#: The second pass by default, through OpenRouter, the default route: its model, and how hard it
#: reasons.
DEFAULT_SECOND_PASS_MODEL = "openai/gpt-6.1-terra"
DEFAULT_SECOND_PASS_REASONING_EFFORT = "high"

#: The models a run judges with, by the prefix of their settings: the judge and the brief check.
JUDGE, BRIEF_CHECK = "judge", "brief_check"
#: The model that plays the counterpart, by the prefix of its settings.
COUNTERPART = "counterpart"

#: How long one call of a judging model may take, in seconds, before it is abandoned and
#: retried.
DEFAULT_JUDGING_TIMEOUT_SECONDS = 120

#: The counterpart of a spoken run by default: OpenAI's full-duplex speech
#: model on its Live API, through OpenAI's API and its key, whatever names
#: the text counterpart's model and route.
DEFAULT_SPOKEN_COUNTERPART_MODEL = "gpt-live-1"
DEFAULT_SPOKEN_COUNTERPART_BASE_URL = "https://api.openai.com/v1"
DEFAULT_SPOKEN_COUNTERPART_KEY_ENV = "OPENAI_API_KEY"
#: The transcriber of a spoken run by default, through OpenRouter, the
#: default route: a model whose replies carry each word's times.
DEFAULT_TRANSCRIBER_MODEL = "microsoft/mai-transcribe-2"

DEFAULT_BRIEF_CHECK_REASONING_EFFORT = "low"
DEFAULT_COUNTERPART_REASONING_EFFORT = "low"
#: The temperature the counterpart's model is sent where it does not reason
#: and nothing names one.
DEFAULT_COUNTERPART_TEMPERATURE = 0.2

#: The stage each judging model's calls are logged under, by its role.
STAGE_OF = {JUDGE: JUDGE_STAGE, BRIEF_CHECK: BRIEF_CHECK_STAGE}


@dataclass(frozen=True)
class Judges:
    """The judging models a job names, each by its model and how it is reached and called: the
    judge, the brief check and the second pass, which is reached as the judge is. A model None
    is named by none. A route dialect None is the one its base URL speaks
    (:func:`route_dialect_of`)."""

    judge_model: str | None = None
    judge_api_key_env: str = DEFAULT_API_KEY_ENV
    judge_api_base_url: str = DEFAULT_API_BASE_URL
    judge_route_dialect: str | None = None
    judge_temperature: float = DEFAULT_JUDGE_TEMPERATURE
    judge_max_tokens: int = DEFAULT_JUDGE_MAX_TOKENS
    judge_reasoning_effort: str = DEFAULT_JUDGE_REASONING_EFFORT
    judge_timeout_seconds: float = DEFAULT_JUDGING_TIMEOUT_SECONDS
    brief_check_model: str | None = None
    brief_check_api_key_env: str = DEFAULT_API_KEY_ENV
    brief_check_api_base_url: str = DEFAULT_API_BASE_URL
    brief_check_route_dialect: str | None = None
    brief_check_temperature: float = DEFAULT_JUDGE_TEMPERATURE
    brief_check_max_tokens: int = DEFAULT_JUDGE_MAX_TOKENS
    brief_check_reasoning_effort: str = DEFAULT_BRIEF_CHECK_REASONING_EFFORT
    brief_check_timeout_seconds: float = DEFAULT_JUDGING_TIMEOUT_SECONDS
    second_pass_model: str | None = None
    second_pass_reasoning_effort: str | None = None


@dataclass(frozen=True)
class JudgingModels:
    """The models of one judging pass, by name: the judge, and the brief check and the model of
    its second pass where it has them."""

    judge: str
    brief_check: str | None = None
    second_pass: str | None = None


def profile_key(role: str, name: str) -> str:
    """The profile's key for the setting ``name`` of ``role``'s model."""
    return f"[{'simulated_user' if role == COUNTERPART else role}].{name}"


#: Whose model each role names, as a sentence names it.
_WHOSE = {JUDGE: "the judge's", BRIEF_CHECK: "the brief check's",
          COUNTERPART: "the simulated user's"}


def setting(settings: Any, role: str, name: str) -> Any:
    """The setting ``name`` of the model of ``role``, as ``settings`` names it."""
    return getattr(settings, f"{role}_{name}")


def route_dialect_of(settings: Any, role: str) -> str:
    """The dialect the route of ``role``'s model speaks: the one ``settings`` state, else the
    one its base URL speaks (:func:`~evenwhen.core.route_dialects.dialect_at`)."""
    stated = setting(settings, role, "route_dialect")
    if stated is None:
        return dialect_at(setting(settings, role, "api_base_url"))
    refuse_unknown_dialect(stated)
    return str(stated)


#: How a refusal of a temperature beside a reasoning effort names each model
#: and what it does without reasoning, and the temperature named where none
#: is given: the judge's holds the one sent without reasoning, and the
#: counterpart's holds none.
_BESIDE_AN_EFFORT = {JUDGE: ("a judge", "judge", DEFAULT_JUDGE_TEMPERATURE),
                     BRIEF_CHECK: ("a brief check", "run it",
                                   DEFAULT_JUDGE_TEMPERATURE),
                     COUNTERPART: ("a simulated user", "run it", None)}


def refuse_reasoning_effort(settings: Any, model: str, role: str) -> None:
    """Refuse, before anything is estimated or spent, a reasoning effort the
    model of ``role`` or its route is known not to take, and a temperature
    beside one: a model that reasons is sent no temperature."""
    effort = setting(settings, role, "reasoning_effort")
    temperature = setting(settings, role, "temperature")
    route = setting(settings, role, "api_base_url")
    dialect = route_dialect_of(settings, role)
    refusal = reasoning_effort_refusal(model, route, dialect, effort)
    if refusal:
        raise Refusal(f"{_WHOSE[role]} reasoning effort, {profile_key(role, 'reasoning_effort')}: "
                      f"{refusal}")
    who, without, unset = _BESIDE_AN_EFFORT[role]
    if effort != NO_REASONING and temperature != unset:
        off = not reasoning_effort_refusal(model, route, dialect, NO_REASONING)
        refused = (f"{who} with reasoning isn't sent a temperature, because reasoning models "
                   "refuse one")
        raise Refusal(
            f"{_WHOSE[role]} temperature {temperature} is set beside its reasoning effort "
            f"{effort}: {refused}",
            f". Drop {profile_key(role, 'temperature')}"
            + (f", or {without} with {profile_key(role, 'reasoning_effort')} = \"none\""
               if off else ""))


def key_missing(clients: ModelClients, client: object, role: str) -> str:
    """Why the key of ``client``, the model of ``role``, cannot be had, as a refusal says it;
    ``""`` where it can."""
    key_env = clients.missing_key(client)
    if key_env is not None:
        return (f"{_WHOSE[role]} key is read from {key_env}, which isn't set: set it in the "
                f"environment or in .env, or name another variable with "
                f"{profile_key(role, 'api_key_env')}")
    return ""


def key_missing_refusal(clients: ModelClients, client: object, role: str) -> Refusal | None:
    """The refusal of a model of ``role`` whose key cannot be had (:func:`key_missing`); None
    where it can."""
    missing = key_missing(clients, client, role)
    return (Refusal(f"the key of {_WHOSE[role]} model isn't set", cli_statement=missing)
            if missing else None)


def refuse_without_its_key(clients: ModelClients, client: object, role: str) -> None:
    """Refuse, before anything is spent, a model whose key cannot be had: a run would otherwise
    make its accounts and play its episodes before the first call of ``role``'s model failed for
    it."""
    refusal = key_missing_refusal(clients, client, role)
    if refusal is not None:
        raise refusal


def the_judge_model(settings: Judges) -> str:
    """The judge: the one named, else :data:`DEFAULT_JUDGE_MODEL`."""
    return settings.judge_model or DEFAULT_JUDGE_MODEL


def the_brief_check_model(settings: Judges, on_by_default: bool) -> str | None:
    """The brief check: the one named, else :data:`DEFAULT_BRIEF_CHECK_MODEL` where
    ``on_by_default``, as on spoken conversations, where the simulated user departs from its
    brief far more than in writing. None where it is named ``none``, or none is named and it is
    not on by default, and no brief is read. Refused where its reasoning effort is one its model
    or route is known not to take."""
    model = (settings.brief_check_model
             or (DEFAULT_BRIEF_CHECK_MODEL if on_by_default else NO_BRIEF_CHECK))
    if model == NO_BRIEF_CHECK:
        return None
    refuse_reasoning_effort(settings, model, BRIEF_CHECK)
    return model


def priced(settings: Any, role: str, model: str | None) -> PricedModel | None:
    """The model of ``role`` as the estimate prices it; None where ``model`` names none."""
    return (PricedModel(model, route_dialect_of(settings, role),
                        setting(settings, role, "reasoning_effort"),
                        setting(settings, role, "max_tokens"))
            if model is not None else None)


def refused_judge_model(settings: Judges) -> str:
    """The judge, refused where its reasoning effort is one its model or route is known not to
    take."""
    judge_model = the_judge_model(settings)
    refuse_reasoning_effort(settings, judge_model, JUDGE)
    return judge_model


def the_second_pass_model(settings: Judges, judge_model: str) -> tuple[Judges, str | None]:
    """The model of the second pass, :data:`DEFAULT_SECOND_PASS_MODEL` where none is named, and
    ``settings`` naming it and how hard it reasons; None where it names ``none``, whatever effort
    is given beside that. Refused before anything is spent: an effort its model or route is known
    not to take, and the judge again, since the same model on the same prompts answers from what
    it kept, and every flag would be confirmed by construction."""
    if settings.second_pass_model == NO_SECOND_PASS:
        return settings, None
    model = settings.second_pass_model or DEFAULT_SECOND_PASS_MODEL
    effort = settings.second_pass_reasoning_effort or DEFAULT_SECOND_PASS_REASONING_EFFORT
    settings = dataclasses.replace(settings, second_pass_model=model,
                                   second_pass_reasoning_effort=effort)
    refusal = reasoning_effort_refusal(model, settings.judge_api_base_url,
                                       route_dialect_of(settings, JUDGE), effort)
    if refusal:
        raise Refusal(f"the second pass's reasoning effort, [second_pass].reasoning_effort: "
                      f"{refusal}")
    if model == judge_model and effort == settings.judge_reasoning_effort:
        same = (f"the second pass is the same as the judge, {model} at {effort}, so it would only "
                "repeat each flag's answer")
        raise RefusedValue(f"{same}. A second pass needs another model or effort, or none",
                           ". Name another model or effort in the profile's [second_pass], or "
                           f"set its model to \"{NO_SECOND_PASS}\"", cli_statement=same)
    return settings, str(model)


def priced_second_pass(settings: Judges, second_pass_model: str | None) -> PricedModel | None:
    return (PricedModel(second_pass_model, route_dialect_of(settings, JUDGE),
                        settings.second_pass_reasoning_effort, settings.judge_max_tokens)
            if second_pass_model is not None else None)


def priced_judges(settings: Judges, models: JudgingModels) -> PricedJudges:
    """The judging models of a pass, ``models``, as the estimate prices them under
    ``settings``."""
    return PricedJudges(
        PricedModel(models.judge, route_dialect_of(settings, JUDGE),
                    settings.judge_reasoning_effort, settings.judge_max_tokens),
        brief_check=priced(settings, BRIEF_CHECK, models.brief_check),
        second_pass=priced_second_pass(settings, models.second_pass))


def judged_by(settings: Judges, judge_model: str,
              brief_check_model: str | None = None) -> dict[str, Any]:
    """What a run's lineage keeps of the models it was judged with."""
    return {"judge_model": judge_model, "judge_reasoning_effort": settings.judge_reasoning_effort,
            **({"brief_check_model": brief_check_model,
                "brief_check_reasoning_effort": settings.brief_check_reasoning_effort}
               if brief_check_model is not None else {})}


def as_the_second_pass(settings: Judges) -> Judges:
    """``settings`` as a judging pass of the second pass takes them: its model in the judge's
    place, with the judge's temperature by default, and no brief check."""
    return dataclasses.replace(
        settings, judge_model=settings.second_pass_model,
        judge_reasoning_effort=settings.second_pass_reasoning_effort,
        judge_temperature=DEFAULT_JUDGE_TEMPERATURE, brief_check_model=NO_BRIEF_CHECK)


def text_model(settings: Any, model: str, role: str) -> TextModel:
    """The text model ``model`` of ``role``, reached and called as ``settings`` say."""
    return TextModel(model=model, base_url=setting(settings, role, "api_base_url"),
                     route_dialect=route_dialect_of(settings, role),
                     key_env=setting(settings, role, "api_key_env"),
                     temperature=setting(settings, role, "temperature"),
                     max_tokens=setting(settings, role, "max_tokens"),
                     timeout_seconds=setting(settings, role, "timeout_seconds"),
                     reasoning_effort=setting(settings, role, "reasoning_effort"))
