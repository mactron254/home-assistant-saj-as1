"""Work out what the battery is doing, and how long it can go on."""

from collections import deque
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from .capacity import LearnedCapacity

if TYPE_CHECKING:
    from .models import ConfigData, HighData, MediumData

MODULE_CAPACITY = 5.12
"""kWh of a new battery module: 100 Ah at 51.2 V. SAJ rounds it to 5.1."""

IDLE_POWER = 30
"""W under which the battery is not doing anything. An idle one gives 0."""

AVERAGED_TIME = 600.0
"""Seconds of readings that are averaged."""

_FULL = 100

_NOTHING_LEARNED = LearnedCapacity()


@dataclass(frozen=True, slots=True, kw_only=True)
class TimeLeft:
    """How long the battery can go on as it is now, in hours.

    Attributes:
        charge: Until it is full. None unless it is charging.
        discharge: Until it reaches its minimum charge. None unless it is discharging,
            or if the minimum is not known.

    """

    charge: float | None = None
    discharge: float | None = None


class RecentPower:
    """Average the battery power of the last minutes.

    Only the readings in the same direction as the last one count. Otherwise a cloud or
    a kettle, which turn a charge into a discharge for a while, would bring the average
    close to 0, and the time left would shoot up.
    """

    def __init__(self) -> None:
        """Start without readings."""
        self._readings: deque[tuple[float, int]] = deque()

    def add(self, now: float, power: int) -> None:
        """Add a reading, and forget the ones that are too old."""
        self._readings.append((now, power))
        while now - self._readings[0][0] > AVERAGED_TIME:
            self._readings.popleft()

    @property
    def average(self) -> float | None:
        """W, positive while discharging. None if the battery is idle."""
        if not self._readings:
            return None
        direction = _direction(self._readings[-1][1])
        if not direction:
            return None
        same = [p for _, p in self._readings if _direction(p) == direction]
        return sum(same) / len(same)


def _direction(power: int) -> int:
    """Return 1 while discharging, -1 while charging and 0 while idle."""
    return (power >= IDLE_POWER) - (power <= -IDLE_POWER)


class BatteryState(Enum):
    """What the battery is doing."""

    CHARGING = "charging"
    DISCHARGING = "discharging"
    IDLE = "idle"


def battery_state(power: int) -> BatteryState:
    """Return what the battery does with this power, positive while discharging."""
    return {
        1: BatteryState.DISCHARGING,
        0: BatteryState.IDLE,
        -1: BatteryState.CHARGING,
    }[_direction(power)]


def estimate_time_left(
    power: float | None,
    high: HighData,
    medium: MediumData,
    config: ConfigData | None,
    learned: LearnedCapacity = _NOTHING_LEARNED,
) -> TimeLeft:
    """Return the time left at this power, the one of ``RecentPower``.

    Until the capacity has been learned, it takes the word of the device for its state
    of health, and the one of the first module for all of them. A worn battery that
    gives less than that runs out sooner.
    """
    nominal = MODULE_CAPACITY * medium.battery_count * medium.battery_soh / _FULL
    if power is None or not nominal:
        return TimeLeft()
    if power < 0:
        capacity = learned.charge or nominal
        return TimeLeft(charge=_hours(capacity, _FULL - high.battery_soc, -power))
    if config is None or config.minimum_soc > _FULL:
        return TimeLeft()
    capacity = learned.discharge or nominal
    percent = high.battery_soc - config.minimum_soc
    return TimeLeft(discharge=_hours(capacity, percent, power))


def _hours(capacity: float, percent: float, power: float) -> float:
    """Return how long this part of the capacity lasts.

    The part is negative while the battery discharges below its minimum charge. Then
    there is nothing left.
    """
    return round(capacity * max(0.0, percent) / _FULL * 1000 / power, 2)
