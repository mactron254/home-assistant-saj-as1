"""Learn how much energy the battery really takes and gives.

The device says how healthy the battery is, but a worn one gives much less than that. So
the capacity is taken from the energy counters and the charge level: what went in or out
between a low and a high level, for each percent.
"""

from dataclasses import dataclass, replace
from datetime import UTC, timedelta
from statistics import median
from typing import TYPE_CHECKING

from .counters import PLAUSIBLE_GROWTH

if TYPE_CHECKING:
    from datetime import datetime

    from .models import LowData

SMALLEST_RUN = 50.0
"""Percent that a charge or a discharge needs to say something about the whole battery.

The level does not go down evenly. A worn battery was seen to give most of its energy in
the first half and next to nothing in the second.
"""

TURN = 5.0
"""Percent that the level has to go back before a charge or a discharge is over."""

RUNS_KEPT = 5
"""Charges, and discharges, that count. Older ones are of a younger battery."""

LONGEST_GAP = timedelta(hours=1)
"""Longest time between two readings. The level may have gone up and down meanwhile."""


@dataclass(frozen=True, slots=True, kw_only=True)
class LearnedCapacity:
    """Energy of the whole battery, from empty to full, in kWh.

    None is what has not been learned yet.

    Attributes:
        charge: What it takes. Part of it is lost.
        discharge: What it gives.

    """

    charge: float | None = None
    discharge: float | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class LevelReading:
    """The charge level and the counters at some moment.

    Attributes:
        read_at: In UTC, because a local day may have an hour more or less.
        level: Percent.
        charged: Total energy that has gone into the battery, in kWh.
        discharged: Total energy that has come out of it.

    """

    read_at: datetime
    level: float
    charged: float
    discharged: float


@dataclass(frozen=True, slots=True, kw_only=True)
class CapacityMemory:
    """What has been learned. It has to outlive the client, because it takes days.

    Attributes:
        start: Where the charge or the discharge in progress began.
        furthest: The highest level since then in a charge, or the lowest in a
            discharge. The same reading as ``start`` before it goes either way.
        last: The last reading.
        charges: The capacity in each of the last charges, in kWh. The newest is last.
        discharges: The same for the discharges.

    """

    start: LevelReading
    furthest: LevelReading
    last: LevelReading
    charges: tuple[float, ...] = ()
    discharges: tuple[float, ...] = ()


class CapacityLearner:
    """Follow the charge level up and down, and learn from each long way.

    A charge ends where the level was highest before it went down by ``TURN``, and a
    discharge begins there. The other way round, the same. If the level stays there for
    a while, the last reading counts, so that a full battery that is topped up, or an
    empty one that waits, does not change the next result.

    The median of the last ones is taken, so a single odd one does not matter.

    Attributes:
        memory: What a new learner needs to go on from here. None before any reading.

    """

    def __init__(self, memory: CapacityMemory | None = None) -> None:
        """Go on from what an earlier one left."""
        self.memory = memory

    @property
    def learned(self) -> LearnedCapacity:
        """What is known so far."""
        if self.memory is None:
            return LearnedCapacity()
        return LearnedCapacity(
            charge=_middle(self.memory.charges),
            discharge=_middle(self.memory.discharges),
        )

    def take(self, now: datetime, level: float, totals: LowData) -> None:
        """Add a reading of the counters, and the charge level at that time."""
        new = LevelReading(
            read_at=now.astimezone(UTC),
            level=level,
            charged=totals.total_battery_charge_energy,
            discharged=totals.total_battery_discharge_energy,
        )
        if self.memory is None:
            self.memory = CapacityMemory(start=new, furthest=new, last=new)
        elif _goes_on_from(self.memory.last, new):
            self.memory = _after(self.memory, new)
        else:
            self.memory = replace(self.memory, start=new, furthest=new, last=new)


def _middle(capacities: tuple[float, ...]) -> float | None:
    return round(median(capacities), 2) if capacities else None


def _goes_on_from(old: LevelReading, new: LevelReading) -> bool:
    """Return whether nothing can have been missed between two readings."""
    return timedelta(0) <= new.read_at - old.read_at <= LONGEST_GAP and all(
        0 <= growth <= PLAUSIBLE_GROWTH
        for growth in (new.charged - old.charged, new.discharged - old.discharged)
    )


def _after(memory: CapacityMemory, new: LevelReading) -> CapacityMemory:
    """Take a reading that goes on from the last one."""
    start, furthest = memory.start, memory.furthest
    if furthest.level == start.level:
        # It has not gone either way yet. If it still has not, it starts here.
        if new.level == start.level:
            start = new
        return replace(memory, start=start, furthest=new, last=new)
    charging = furthest.level > start.level
    ahead = new.level - furthest.level if charging else furthest.level - new.level
    if ahead >= 0:
        return replace(memory, furthest=new, last=new)
    if -ahead < TURN:
        return replace(memory, last=new)

    memory = replace(memory, start=furthest, furthest=new, last=new)
    if (capacity := _capacity_between(start, furthest)) is None:
        return memory
    if charging:
        return replace(memory, charges=(*memory.charges, capacity)[-RUNS_KEPT:])
    return replace(memory, discharges=(*memory.discharges, capacity)[-RUNS_KEPT:])


def _capacity_between(start: LevelReading, end: LevelReading) -> float | None:
    """Return the energy for 100 %, or None if it cannot be told from this."""
    percent = end.level - start.level
    energy = end.charged - start.charged - (end.discharged - start.discharged)
    # Both have the same sign, unless the level went one way and the energy the other.
    if abs(percent) < SMALLEST_RUN or energy * percent <= 0:
        return None
    return round(energy / percent * 100, 3)
