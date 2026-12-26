"""Backoff after connection failures.

Nothing here sleeps or reads a clock: callers pass the current monotonic time, which
keeps the behaviour fully testable.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True, kw_only=True)
class BackoffPolicy:
    """How long to leave the device alone after consecutive connection failures.

    With the defaults the delays are 8, 16, 32, 60, 60... seconds. The first is the
    recovery pause the AIO3 was tested with. The cap keeps recovery quick after the
    outages of about one minute that the device showed.

    Attributes:
        initial: Delay after the first failure, in seconds.
        factor: Growth of the delay with each further failure.
        maximum: Upper limit of the delay, in seconds.

    """

    initial: float = 8.0
    factor: float = 2.0
    maximum: float = 60.0

    def __post_init__(self) -> None:
        """Reject values that would shrink the delay or make it negative."""
        if self.initial < 0 or self.factor < 1 or self.maximum < self.initial:
            raise ValueError("backoff needs 0 <= initial <= maximum and factor >= 1")


class Backoff:
    """Track consecutive connection failures and when the next attempt is allowed."""

    def __init__(self, policy: BackoffPolicy) -> None:
        """Start with no failures."""
        self._policy = policy
        self._failures = 0
        self._delay = 0.0
        self._retry_at = 0.0

    @property
    def failures(self) -> int:
        """Number of consecutive connection failures."""
        return self._failures

    def record_failure(self, now: float) -> float:
        """Register a failure at ``now`` and return the delay until the next attempt."""
        policy = self._policy
        self._delay = (
            min(self._delay * policy.factor, policy.maximum)
            if self._failures
            else policy.initial
        )
        self._failures += 1
        self._retry_at = now + self._delay
        return self._delay

    def record_success(self) -> None:
        """Forget past failures."""
        self._failures = 0

    def remaining(self, now: float) -> float:
        """Return the seconds left before the next attempt is allowed, or 0."""
        return max(0.0, self._retry_at - now) if self._failures else 0.0
