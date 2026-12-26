"""Schedule and backoff on their own, with explicit times."""

import pytest

from custom_components.saj_as1.api import DEFAULT_INTERVALS, BackoffPolicy, Bucket
from custom_components.saj_as1.api.backoff import Backoff
from custom_components.saj_as1.api.schedule import PollSchedule


def test_backoff_delays() -> None:
    backoff = Backoff(BackoffPolicy(initial=2, factor=3, maximum=20))

    assert [backoff.record_failure(now=0) for _ in range(5)] == [2, 6, 18, 20, 20]
    assert backoff.failures == 5


def test_backoff_counts_from_the_last_failure() -> None:
    backoff = Backoff(BackoffPolicy())
    assert backoff.remaining(now=0) == 0

    backoff.record_failure(now=100)
    assert backoff.remaining(now=100) == 8
    assert backoff.remaining(now=107) == 1
    assert backoff.remaining(now=109) == 0

    backoff.record_success()
    assert backoff.failures == 0
    assert backoff.remaining(now=100) == 0


def test_backoff_survives_a_very_long_outage() -> None:
    backoff = Backoff(BackoffPolicy())
    delays = [backoff.record_failure(now=0) for _ in range(5000)]
    assert delays[-1] == 60


@pytest.mark.parametrize(
    ("initial", "factor", "maximum"), [(-1, 2, 60), (8, 0.5, 60), (8, 2, 4)]
)
def test_invalid_backoff_policies_are_rejected(
    initial: float, factor: float, maximum: float
) -> None:
    with pytest.raises(ValueError, match="backoff needs"):
        BackoffPolicy(initial=initial, factor=factor, maximum=maximum)


def test_default_intervals() -> None:
    assert dict(DEFAULT_INTERVALS) == {
        Bucket.HIGH: 30,
        Bucket.MEDIUM: 60,
        Bucket.CONFIG: 300,
        Bucket.LOW: 300,
    }


def test_everything_is_due_at_first_in_read_order() -> None:
    schedule = PollSchedule()
    assert schedule.due(now=0) == (
        Bucket.HIGH,
        Bucket.MEDIUM,
        Bucket.CONFIG,
        Bucket.LOW,
    )
    assert schedule.next_due_in(now=0) == 0


def test_a_slightly_early_poll_still_counts() -> None:
    schedule = PollSchedule()
    for bucket in Bucket:
        schedule.mark_read(bucket, now=0)

    assert schedule.due(now=28.9) == ()
    assert schedule.due(now=29.5) == (Bucket.HIGH,)
    assert schedule.due(now=59.5) == (Bucket.HIGH, Bucket.MEDIUM)
    assert schedule.due(now=299.5) == tuple(Bucket)
    assert schedule.next_due_in(now=10) == 20
    assert schedule.next_due_in(now=40) == 0


def test_a_failed_bucket_waits_for_the_next_poll_only() -> None:
    schedule = PollSchedule()
    for bucket in Bucket:
        schedule.mark_read(bucket, now=0)
    schedule.mark_failed(Bucket.LOW, now=0)

    assert schedule.due(now=15) == ()
    assert schedule.due(now=30) == (Bucket.HIGH, Bucket.LOW)


@pytest.mark.parametrize(
    "intervals",
    [
        {Bucket.HIGH: 30.0},
        dict.fromkeys(Bucket, 0.0),
        dict.fromkeys(Bucket, 1.0),
        {**DEFAULT_INTERVALS, Bucket.LOW: 1.0},
    ],
)
def test_invalid_intervals_are_rejected(intervals: dict[Bucket, float]) -> None:
    with pytest.raises(ValueError, match="every bucket needs an interval"):
        PollSchedule(intervals)
