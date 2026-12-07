"""The errors a model call can end in: refused by the provider for its key or
account, an exhausted balance, a response with nothing to read, a reply cut
off at its token cap, a provider that could not be reached, a failing status,
and a timeout; and the network attempts a failed call carries."""

from __future__ import annotations

from evenwhen.core.completion import ProviderCompletion
from evenwhen.core.refusal import Refusal


class ProviderRefusedError(Refusal, RuntimeError):
    """The model provider refused a call for its key or its account: every
    call after it would be refused too, so the stage stops at once."""


class NotSent(ProviderRefusedError):
    """A call refused before it was sent, as one whose model's key is missing: no call was made,
    so no call log holds it."""


class InsufficientBalanceError(ProviderRefusedError):
    """The model provider reported an exhausted balance/quota mid-stage. Raised to abort the
    run rather than degrade it into a silently-corrupt 'complete' result."""


class RunLimitReached(InsufficientBalanceError):
    """Evenwhen's service refused work that could take the run's charges past its ceiling or the
    account's balance below zero: the run stops there, and resuming it once the ceiling is
    raised or credit is added plays what it left."""


def is_insufficient_balance(exc: BaseException) -> bool:
    """True when an exception is a provider balance/quota exhaustion — a hard stop where every
    remaining call will also fail, so the stage must abort rather than record each as a rejected
    row and run to a green exit over a half-corrupt dataset. Matches HTTP 402, Payment Required,
    as the status or as the error code a gateway's body carries, whatever its message
    ('insufficient balance', or OpenRouter's 'Insufficient credits' and 'requires more
    credits'), and HTTP 429 'insufficient_quota' (exhausted quota, which is not a transient
    rate limit and must not be retried-then-folded)."""
    if isinstance(exc, ProviderStatusError) and exc.status == 402:
        return True
    msg = str(exc).lower()
    if "http 402" in msg or ("402" in msg and ("insufficient balance" in msg
                                               or "insufficient_balance" in msg)):
        return True
    if "429" in msg and "insufficient_quota" in msg:
        return True
    return False


class UnreadableResponseError(RuntimeError):
    """A provider that answered with a response holding no completion to
    read: a body that is not a JSON object, no message, empty content, or
    usage that is not what it says. The call is billed all the same:
    ``completion`` carries whatever usage the response reported, and is None
    only where the body could not be read at all."""

    def __init__(self, message: str, completion: ProviderCompletion | None) -> None:
        super().__init__(message)
        self.completion = completion


class TruncatedReplyError(UnreadableResponseError):
    """A call truncated at its token cap before it wrote any reply: billed for
    what it spent, with nothing to read. ``completion`` carries its usage."""

    completion: ProviderCompletion


def network_attempts_of(error: BaseException) -> dict[str, int]:
    """The network attempts a failed call made, and how many of them timed
    out, as a call-log row records them (``network_attempts``,
    ``network_timeout_attempts``): a failure raised once the call reached
    the network carries them; any other, nothing."""
    completion = getattr(error, "completion", None)
    if isinstance(completion, ProviderCompletion):
        return {"network_attempts": completion.network_attempts,
                "network_timeout_attempts": completion.network_timeout_attempts}
    attempts = getattr(error, "network_attempts", None)
    if not isinstance(attempts, int):
        return {}
    return {"network_attempts": attempts,
            "network_timeout_attempts": int(getattr(error, "network_timeout_attempts", 0))}


def counted(error: BaseException, attempts: int, timeout_attempts: int) -> BaseException:
    """``error``, carrying the network attempts its call made
    (:func:`network_attempts_of`)."""
    error.network_attempts = attempts
    error.network_timeout_attempts = timeout_attempts
    return error


class TransientProviderError(RuntimeError):
    """Raised when a provider call fails in a retryable way (5xx, 429, timeout, connection drop)."""


class ProviderUnreachableError(TransientProviderError):
    """A provider call that reached no provider: the connection was refused,
    dropped or never made. Retried; one that outlasts the retries never
    answered."""


class ProviderStatusError(RuntimeError):
    """A provider that answered with a failing status in place of a
    completion: ``status``, the HTTP status or the error code its body
    carried."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


#: The statuses by which a provider refuses a call for its key or its
#: account: the key is not accepted, the account cannot pay, or the key may
#: not make the call.
REFUSING_STATUSES = frozenset({401, 402, 403})


def refused_by_the_provider(exc: BaseException) -> bool:
    """Whether a provider's failure is a refusal every later call would meet
    too: a status in :data:`REFUSING_STATUSES`, or an exhausted balance or
    quota."""
    return ((isinstance(exc, ProviderStatusError) and exc.status in REFUSING_STATUSES)
            or is_insufficient_balance(exc))


class RetryableStatusError(TransientProviderError, ProviderStatusError):
    """A failing status worth retrying: a 5xx or a rate limit."""


class ProviderTimeoutError(TransientProviderError):
    """A retryable failure where the request was sent and (as far as we can tell) processed
    server-side, but the response never arrived in time — a socket timeout or the per-call
    thread deadline elapsing, or a response whose status, or the error code its body carries,
    says the request timed out (408, 504). Unlike a retryable 5xx (which usually means the
    server rejected the request before doing the work, and so did not bill), a timed-out
    request is billed server-side even though its response is discarded. Cost bills exactly
    these abandoned attempts as double-spend (``runs.cost_report``)."""
