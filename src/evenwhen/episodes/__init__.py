"""Playing episodes: the agent and its counterpart, turn by turn."""

import secrets

# One attempt, and one more where the first failed on Evenwhen's part, or on
# the operator's systems before the agent replied.
# Shared by the runner and every estimate made before a run spends: a cap only
# the runner knew would leave the estimate without the reserve for the second
# attempt.
MAX_ATTEMPTS = 2


#: What joins an episode's id and an attempt's number in the attempt's name.
ATTEMPT_MARK = "__attempt_"

#: Whether a turn was recorded as its sender gave it, or failed; and whether
#: an episode ran to an end, or a turn failed.
ACCEPTED, FAILED_TURN = "accepted", "failed"
COMPLETED = "completed"

#: Why an episode that ran to an end ended, the single declared enumeration: a
#: sender said it is done, a sender repeated one message, the turn limit was
#: reached, or, on a spoken episode, neither the agent nor the counterpart
#: spoke for the voice endpoint's ``done_after_silence``, the counterpart
#: hung up after its goodbye, or the call reached its time limit. A turn
#: that failed ends an episode with the stop reason
#: ``failed``, and a snapshot of the operator's systems that failed after the
#: agent replied with ``snapshot_failed``; neither is one of these.
DONE, REPEATED, TURN_LIMIT, SILENCE, HUNG_UP, TIME_LIMIT = (
    "done", "repeated", "turn_limit", "silence", "hung_up", "time_limit")
NON_FAILURE_STOP_REASONS: tuple[str, ...] = (
    DONE, REPEATED, TURN_LIMIT, SILENCE, HUNG_UP, TIME_LIMIT)
FAILED_STOP, SNAPSHOT_FAILED = "failed", "snapshot_failed"


def attempt_id(episode: str, attempt: int) -> str:
    """The name one attempt at an episode goes by in the run's own artifacts
    — its units in the call logs and its file of snapshots:
    ``<episode>__attempt_<n>``."""
    return f"{episode}{ATTEMPT_MARK}{attempt}"


def session_id() -> str:
    """The id one attempt at an episode is played under: what ``reply`` is
    handed and what ``create_account`` is called with. Drawn fresh for every attempt, so
    no attempt and no run resumes another's session, and nothing of the
    package can be read from it."""
    return secrets.token_hex(16)
