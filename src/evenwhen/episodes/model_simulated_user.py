"""The simulated user of chat conversations, played in this process by a model.

The model plays the brief, in the second person, and writes in the manner its conversation
drew, where it drew one (``episodes/model_prompt.py``): the framing is its system message, and
its brief, the conversation so far and the turn's contract its user message. It answers with a
message, or with a stop, which ends its turns; a reply that is neither is drawn again, up to a
cap, and where every draw fails the simulated user gives no message. A provider that refuses the
call, for its key or its account, stops the run at once: every call after it would be refused
too.

Each call is logged in the run's call log of the simulated user, with its system and user
messages, ``{"system", "user"}``, as JSON. The calls of one conversation share a routing
session, drawn for the conversation on its first message and let go when the conversation ends.
"""
from __future__ import annotations

import secrets
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from evenwhen.authoring.reply import SIMULATED_USER_SENDER
from evenwhen.core.call_log import CallLog, CallRequest, call_record, call_record_error
from evenwhen.core.contracts import COUNTERPART_STAGE, STATUS_ACCEPTED, STATUS_REJECTED
from evenwhen.core.json_contracts import (
    canonical_json,
    parse_json_object,
    require_exact_fields,
    required_str,
)
from evenwhen.core.model_provider import provider_run_parameters
from evenwhen.core.provider_errors import (
    InsufficientBalanceError,
    ProviderRefusedError,
    UnreadableResponseError,
    is_insufficient_balance,
    network_attempts_of,
    refused_by_the_provider,
)
from evenwhen.core.provider_routing import routing_session
from evenwhen.core.refusal import cli_text_of
from evenwhen.core.report_format import counted
from evenwhen.episodes.model_prompt import (
    MODEL_PROMPT_VERSION,
    render_model_prompt,
    system_message,
)
from evenwhen.episodes.settings import default_counterpart_attempts
from evenwhen.episodes.shown_brief import render_brief
from evenwhen.episodes.simulated_user import Asked, Message, NoMessage
from evenwhen.runs import artifacts as run_artifacts


@dataclass
class ModelSimulatedUser:
    """A model, through ``provider``, playing the simulated user from its brief, each message
    asked of it up to the number of times ``attempts`` gives as the message begins."""

    provider: Any
    attempts: Callable[[], int] = default_counterpart_attempts
    _log: CallLog | None = field(default=None, init=False, repr=False)
    _sessions: dict[str, str] = field(default_factory=dict, init=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    @property
    def model(self) -> str:
        return str(self.provider.model)

    def describe(self) -> dict[str, Any]:
        """The model, and the generation controls that can change what it says."""
        return {"model": self.model, "provider": provider_run_parameters(self.provider)}

    def begin(self, run: str, *, resume: bool) -> None:
        """Log the pass's calls in the run's call log of the simulated user, emptied first
        unless the pass resumes the run."""
        self._log = CallLog(run_artifacts.call_log(Path(run), COUNTERPART_STAGE),
                            truncate=not resume)

    def end(self) -> None:
        """Log no more calls, and let go of every conversation's routing session."""
        if self._log is not None:
            self._log.close()
        with self._lock:
            self._sessions.clear()

    def end_conversation(self, conversation: str) -> None:
        """Let go of the conversation's routing session."""
        with self._lock:
            self._sessions.pop(conversation, None)

    def next_message(self, asked: Asked) -> Message:
        """One message of the simulated user's, or its stop, drawn again on a draw that is
        neither. Its first message is never a stop: the contract it is shown admits a message
        only, and a stop drawn anyway is refused. Each draw marks the part of its message every
        turn of the conversation shares as the prompt's shared beginning, ``cached_prefix``, so
        a model that caches only at a breakpoint serves it to the conversation's later turns. A
        draw the provider answered with nothing to read is logged rejected, with the usage it
        reported; one it did not answer, or refused, is logged as an error, with its network
        attempts."""
        if self._log is None:
            raise RuntimeError("the simulated user is asked for a message before a pass began")
        log = self._log
        unit = f"{asked.conversation}:{SIMULATED_USER_SENDER}:turn:{asked.turn}"
        first = not asked.may_stop
        user, shared = render_model_prompt(brief=render_brief(asked.brief), seen=asked.messages,
                                           manner=asked.manner, first_message=first)
        system = system_message(manner=asked.manner is not None)
        request = CallRequest(canonical_json({"system": system, "user": user}),
                              template_version=MODEL_PROMPT_VERSION)
        session = self._session(asked.conversation)
        draws = max(1, self.attempts())
        reason = ""
        for draw in range(1, draws + 1):
            logged = {"stage": COUNTERPART_STAGE, "unit_id": unit, "attempt": draw,
                      "max_attempts": draws, "request": request}
            try:
                completion = self.provider.complete_with_metadata(
                    user, system=system, session=session, cached_prefix=shared)
            except Exception as exc:  # noqa: BLE001 — every other provider failure is drawn again
                reason = f"{type(exc).__name__}: {cli_text_of(exc)}"
                billed = exc.completion if isinstance(exc, UnreadableResponseError) else None
                if billed is not None:
                    log.record(call_record(**logged, status=STATUS_REJECTED, completion=billed,
                                           reason=reason))
                else:
                    log.record(call_record_error(**logged, model=self.provider.model,
                                                 reason=reason, **network_attempts_of(exc)))
                if refused_by_the_provider(exc):
                    raise _refused(exc, reason) from exc
                continue
            try:
                said = _model_reply(parse_json_object(completion.output, unit), unit,
                                    allow_stop=not first)
            except ValueError as exc:
                reason = f"{type(exc).__name__}: {exc}"
                log.record(call_record(**logged, status=STATUS_REJECTED, completion=completion,
                                       reason=reason))
                continue
            log.record(call_record(**logged, status=STATUS_ACCEPTED, completion=completion))
            return Message(text=said, done=said is None)
        raise NoMessage("the simulated user's model gave no usable turn in "
                        f"{counted(draws, 'attempt')}: {reason}")

    def _session(self, conversation: str) -> str:
        """The routing session of the conversation's calls: each call re-sends the conversation
        so far, a prefix the upstream that served the last call holds in its cache. It is drawn
        from a nonce of its own, so nothing that holds the session id the agent is handed can
        derive it."""
        with self._lock:
            if conversation not in self._sessions:
                self._sessions[conversation] = routing_session(conversation,
                                                               secrets.token_hex(16))
            return self._sessions[conversation]


def _refused(exc: Exception, reason: str) -> ProviderRefusedError:
    """What stops the run where the provider refused the simulated user's model's call: its
    balance ran out, or it refused the key."""
    stopped = ("the run stopped: the model provider refused the simulated user's model call, so "
               "no more conversations will be played or attempted and no more accounts will be "
               "created")
    if is_insufficient_balance(exc):
        return InsufficientBalanceError(f"{stopped}. Its balance or quota ran out: add credits, "
                                        f"then run again. The provider said: {reason}")
    return ProviderRefusedError(f"{stopped}. Check the API key the run uses and what it's allowed "
                                f"to call, then run again. The provider said: {reason}")


def _model_reply(value: Mapping[str, Any], context: str, *, allow_stop: bool) -> str | None:
    """A model's answer, held to exactly ``{"next": "stop"}`` — None — or
    ``{"next": "continue", "message": <text>}`` — the text. A stop carries nothing: the
    simulated user's turns are over."""
    step = value.get("next")
    if step == "stop":
        if not allow_stop:
            raise ValueError(f"{context}: the simulated user's first message can't be a stop, "
                             "because it's sent")
        require_exact_fields(value, {"next"}, context)
        return None
    if step == "continue":
        require_exact_fields(value, {"next", "message"}, context)
        return required_str(value, "message", context)
    raise ValueError(f"{context}.next must be 'continue' or 'stop'")
