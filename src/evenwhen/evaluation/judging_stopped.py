"""What stops a judging part way: a judging model's provider that failed, the deadline, and the
spend the pass may not pass."""
from __future__ import annotations

from evenwhen.core.provider_errors import (
    InsufficientBalanceError,
    ProviderRefusedError,
    is_insufficient_balance,
)
from evenwhen.core.refusal import Refusal, cli_text_of


class JudgingStopped(Refusal, RuntimeError):
    """A judging model's provider failed, so the judging stopped: no fault of
    the package's, and nothing judged is reported."""


def stopped_judging(error: BaseException) -> InsufficientBalanceError | JudgingStopped:
    """What a failure of a judging model's provider stops the judging with:
    the balance ran out, the provider refused the call, as where no route of
    the model enforces the reply's schema, or the provider's own error,
    named."""
    kept = "The conversations are kept. The provider said:"
    if isinstance(error, InsufficientBalanceError) or is_insufficient_balance(error):
        ran_out = ("judging stopped because the model provider says its balance ran out, so no "
                   "results are reported")
        return InsufficientBalanceError(
            f"{ran_out}. {kept} {error}",
            f". Add credits, then run `evenwhen judge` again. {kept} {cli_text_of(error)}",
            cli_statement=ran_out)
    if isinstance(error, ProviderRefusedError):
        stopped = "judging stopped, so no results are reported:"
        return JudgingStopped(f"{stopped} {error}", cli_statement=f"{stopped} {cli_text_of(error)}")
    failed = ("judging stopped because a judge model's provider failed, so no results are "
              "reported")
    return JudgingStopped(
        f"{failed}. {kept} {type(error).__name__}: {error}",
        f". Run `evenwhen judge` again once the provider is back. {kept} "
        f"{type(error).__name__}: {cli_text_of(error)}", cli_statement=failed)


class DeadlinePassed(BaseException):
    """The run's deadline passed while it was judging, so no page is asked
    after it. Carried as a ``BaseException``, so the requirement's code it
    passes through, and the outcome it was asked for, cannot take it for an
    error of their own."""


class SpendReached(BaseException):
    """The next page would carry a pass past what it may spend, so no page is
    asked after it. Carried as a ``BaseException``, so the requirement's code
    it passes through cannot take it for an error of its own."""
