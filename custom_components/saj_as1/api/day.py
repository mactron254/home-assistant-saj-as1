"""Count the energy of each day.

The device has daily counters of its own, but its day starts when its clock says so, and
nobody has seen what they do at midnight. Its lifetime counters go back at that time. So
the energy of the day is taken from the totals of ``counters``, which never go back, and
the daily counters of the device only stand in when nobody was watching at midnight.
"""

from dataclasses import asdict, dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

from .models import DayEnergy

if TYPE_CHECKING:
    from datetime import date, datetime

    from .models import LowData

LONGEST_GAP = timedelta(minutes=15)
"""Longest time between the last reading of a day and the first one of the next.

What the totals grow in that time counts for the new day. The counters are read every
five minutes, and at midnight one reading is usually held back, which makes it ten.
"""

_NOTHING = DayEnergy(**dict.fromkeys(DayEnergy.__dataclass_fields__, 0.0))


@dataclass(frozen=True, slots=True, kw_only=True)
class DayMemory:
    """What is known about the current day. It has to outlive the client.

    It does not depend on the memory of the counters, so it does not matter if only one
    of them was stored before a power cut.

    Attributes:
        read_at: Local time of the last reading. Its date is the day being counted.
        energy: Energy of that day so far.
        totals: The totals at that time.

    """

    read_at: datetime
    energy: DayEnergy
    totals: DayEnergy


class DayCounter:
    """Add up the energy of the current day, reading by reading.

    The first reading of all takes what the device has counted today, so the first day
    is complete too. After that, each day gets what the totals grow:

    - What is used between the last reading before midnight and the first one after it
      counts for the new day. That is five minutes, or ten.
    - If more than ``LONGEST_GAP`` went by, it is not known how much of it was used
      before midnight. The new day starts with what the device has counted then.

    Attributes:
        memory: What a new counter needs to go on from here. None before any reading.

    """

    def __init__(self, memory: DayMemory | None = None) -> None:
        """Go on from what an earlier one left."""
        self.memory = memory

    def take(self, now: datetime, totals: LowData, device_day: DayEnergy) -> None:
        """Add a reading of the counters, made at this local time."""
        reached = _without_the_rest(totals)
        self.memory = DayMemory(
            read_at=now,
            energy=self._energy_at(now, reached, device_day),
            totals=reached,
        )

    def energy_on(self, day: date) -> DayEnergy | None:
        """Return the energy of a day so far, or None if nothing is known yet.

        A day that has not had any reading starts at 0.
        """
        if self.memory is None:
            return None
        return self.memory.energy if self.memory.read_at.date() == day else _NOTHING

    def _energy_at(
        self, now: datetime, reached: DayEnergy, device_day: DayEnergy
    ) -> DayEnergy:
        if self.memory is None:
            return device_day
        grown = _growth(self.memory.totals, reached)
        if self.memory.read_at.date() == now.date():
            return _sum(self.memory.energy, grown)
        if now - self.memory.read_at <= LONGEST_GAP:
            return grown
        return device_day


def _without_the_rest(totals: LowData) -> DayEnergy:
    """Return the totals that are also counted by day."""
    values = asdict(totals)
    return DayEnergy(
        **{name: values[f"total_{name}"] for name in DayEnergy.__dataclass_fields__}
    )


def _growth(old: DayEnergy, new: DayEnergy) -> DayEnergy:
    """Return how much each total has grown. One that starts again adds nothing."""
    before = asdict(old)
    return DayEnergy(
        **{
            name: max(0.0, round(value - before[name], 2))
            for name, value in asdict(new).items()
        }
    )


def _sum(one: DayEnergy, other: DayEnergy) -> DayEnergy:
    more = asdict(other)
    return DayEnergy(
        **{name: round(value + more[name], 2) for name, value in asdict(one).items()}
    )
