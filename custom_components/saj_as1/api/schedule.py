"""Decide which buckets are due on each poll."""

from types import MappingProxyType
from typing import TYPE_CHECKING

from .registers import Bucket

if TYPE_CHECKING:
    from collections.abc import Mapping

DEFAULT_INTERVALS: Mapping[Bucket, float] = MappingProxyType(
    {
        Bucket.HIGH: 30.0,
        Bucket.MEDIUM: 60.0,
        Bucket.CONFIG: 300.0,
        Bucket.LOW: 300.0,
    }
)
"""Seconds between reads of each bucket."""

TOLERANCE = 1.0
"""Seconds a poll may come early, so that timer jitter does not cost a bucket a turn."""


class PollSchedule:
    """Track when each bucket has to be read again.

    Callers pass the current monotonic time. A bucket that has not been read is due.
    """

    def __init__(self, intervals: Mapping[Bucket, float] = DEFAULT_INTERVALS) -> None:
        """Start with every bucket due."""
        if set(intervals) != set(Bucket) or min(intervals.values()) <= TOLERANCE:
            raise ValueError(f"every bucket needs an interval above {TOLERANCE:g} s")
        self._intervals = dict(intervals)
        self._due_at: dict[Bucket, float] = {}

    def due(self, now: float) -> tuple[Bucket, ...]:
        """Return the buckets to read at ``now``, in read order."""
        latest = now + TOLERANCE
        return tuple(
            bucket
            for bucket in Bucket
            if bucket not in self._due_at or self._due_at[bucket] <= latest
        )

    def mark_read(self, bucket: Bucket, now: float) -> None:
        """Schedule the next read one interval after ``now``."""
        self._due_at[bucket] = now + self._intervals[bucket]

    def mark_failed(self, bucket: Bucket, now: float) -> None:
        """Schedule a failed bucket for the next poll, not a whole interval later."""
        self._due_at[bucket] = now + min(self._intervals.values())

    def expire(self, bucket: Bucket) -> None:
        """Make a bucket due at once."""
        self._due_at.pop(bucket, None)

    def next_due_in(self, now: float) -> float:
        """Return the seconds until some bucket is due, or 0 if one already is."""
        if len(self._due_at) < len(Bucket):
            return 0.0
        return max(0.0, min(self._due_at.values()) - now)
