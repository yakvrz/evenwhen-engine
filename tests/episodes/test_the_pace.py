"""The pace line: when a run's playing ends at the pace so far, set against
its deadline, said once enough episodes have finished and once more only
where the projection first passes the deadline. Its statement names no option of the command
line, which prints the line with them."""
from __future__ import annotations

from evenwhen.core.observer import Message
from evenwhen.episodes.deadline import Deadline, Pace


class _Printed(Pace):
    """The pace, each line as the command line prints it."""

    def finished(self, *given, **named) -> str | None:  # type: ignore[override]
        said = super().finished(*given, **named)
        return None if said is None else said.cli_text


def _pace(total: int, parallelism: int = 1, seconds: float = 1800) -> Pace:
    return _Printed(total=total, parallelism=parallelism, deadline=Deadline(0.0, seconds),
                    started=10.0)


def test_the_pace_is_said_once_three_episodes_or_a_tenth_of_the_plan_have_finished():
    small, large = _pace(20), _pace(58)
    assert [small.finished(5, 10 + 5 * n) for n in (1, 2)] == [None, None]
    assert small.finished(5, 25) is not None
    assert [large.finished(5, 10 + 5 * n) for n in range(1, 6)] == [None] * 5
    assert large.finished(5, 40) is not None


def test_a_plan_past_the_deadline_is_said_with_the_deadline_it_needs():
    pace = _pace(58)
    said = [pace.finished(43, 10 + 43 * n) for n in range(1, 7)]
    assert said[:5] == [None] * 5
    # 58 episodes one at a time at 43s each, from 10s in: 2504s after the
    # command started, past its 1800s.
    assert said[5] == (
        "pace: 6 of 58 conversations finished in 4m18s, 43s per conversation. Playing 1 at a time "
        "(--max-parallelism), the run finishes playing about 41m44s after the command started, "
        "past its deadline of 30m00s (deadline_seconds = 1800 under [limits] in the profile). "
        "Playing alone needs deadline_seconds = 2520 at least, and judging takes extra time. At "
        "the deadline the run stops and keeps what finished, and `run --resume` plays the rest")
    # Still past: nothing more is said.
    assert pace.finished(43, 311) is None


def test_the_statement_of_a_plan_past_its_deadline_names_no_option():
    pace = Pace(total=58, parallelism=1, deadline=Deadline(0.0, 1800), started=10.0)
    said = [pace.finished(43, 10 + 43 * n) for n in range(1, 7)][5]
    assert isinstance(said, Message)
    assert said.statement == (
        "pace: 6 of 58 conversations finished in 4m18s, 43s per conversation. Playing 1 at a time, "
        "the run finishes playing about 41m44s after the command started, past its deadline of "
        "30m00s. Playing alone needs a deadline of 2520s at least, and judging takes extra time. "
        "At the deadline the run stops and keeps what finished, and resuming it plays the rest")


def test_a_plan_within_its_deadline_says_judging_comes_beyond_it():
    pace = _pace(3)
    assert [pace.finished(10, 20) for _ in range(2)] == [None, None]
    assert pace.finished(10, 40).endswith(
        "within its deadline of 30m00s (deadline_seconds = 1800 under [limits] in the profile). "
        "Judging takes extra time")


def test_after_the_first_line_only_the_projection_first_passing_the_deadline_is_said():
    pace = _pace(30, parallelism=4)
    assert [pace.finished(100, 110) for _ in range(2)] == [None, None]
    # Eight rounds of four at 100s: 810s, within.
    assert "within its deadline" in pace.finished(100, 110)
    assert pace.finished(100, 210) is None
    # A slow episode brings the mean to 300s: 2410s, past.
    passed = pace.finished(1100, 1210)
    assert "past its deadline" in passed and "deadline_seconds = 2460" in passed
    # Back within, and past again: neither is said.
    assert [pace.finished(1, 1311) for _ in range(20)] == [None] * 20
    assert pace.finished(10_000, 9000) is None


def test_an_episode_in_flight_counts_as_long_as_it_has_run():
    shortest_first, alone = _pace(40, parallelism=4), _pace(40, parallelism=4)
    for _ in range(3):
        shortest_first.finished(10, 20, running=[100, 100, 100])
        alone.finished(10, 20)
    with_the_rest = shortest_first.finished(10, 20, running=[100, 100, 100])
    without = alone.finished(10, 20)
    # Four finished at 10s, three in flight at 100s so far: 49s an episode.
    assert "49s per conversation" in with_the_rest and "10s per conversation" in without


def test_an_episode_just_started_counts_as_long_as_those_finished():
    pace = _pace(40, parallelism=4)
    for _ in range(3):
        pace.finished(100, 110, running=[1, 1, 1])
    # Four finished at 100s, three just started: each counted at 100s.
    assert "1m40s per conversation" in pace.finished(100, 110, running=[1, 1, 1])


def test_an_episode_whose_scenario_faulted_says_nothing_of_how_long_one_takes():
    pace = _pace(10)
    assert pace.finished(None, 11) is None and pace.finished(30, 40) is None
    assert "30s per conversation" in pace.finished(30, 70)


def test_the_parallelism_counted_is_never_more_than_the_episodes():
    pace = _pace(3, parallelism=12)
    assert [pace.finished(10, 20) for _ in range(2)] == [None, None]
    assert "Playing 3 at a time (--max-parallelism), the run finishes playing about 20s after" in (
        pace.finished(10, 20))
