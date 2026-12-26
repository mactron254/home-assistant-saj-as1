"""Turn the energy counters of the device into totals that never go back.

The real device does not keep its counters well. Most midnights they go back by what it
counted while the battery was empty and waiting.
"""

from dataclasses import asdict, dataclass
import logging
from typing import Self

from .models import LowData

_LOGGER = logging.getLogger(__name__)

PLAUSIBLE_GROWTH = 5.0
"""Most kWh that a counter can grow from one reading to the next.

It takes 60 kW to get there in the five minutes between two readings, which is more than
a home can use.
"""

MOST_FORGOTTEN = 100.0
"""Most kWh that a counter can go back because the device has forgotten them.

Several times what a home uses in a day. A larger drop is a reset.
"""

_NOTHING = dict.fromkeys(LowData.__dataclass_fields__, 0.0)


@dataclass(frozen=True, slots=True, kw_only=True)
class CounterMemory:
    """What is known about the counters. It has to outlive the client.

    Without it, the totals would go down by everything in ``lost`` after a restart.

    Attributes:
        last_reading: The counters as the device gave them the last time.
        lost: Energy that the device counted and has forgotten since, in kWh.
        last_drop: The part of ``lost`` that comes from the last time it did so.

    """

    last_reading: LowData
    lost: LowData
    last_drop: LowData

    @classmethod
    def starting_at(cls, reading: LowData) -> Self:
        """Return the memory after the first reading of all."""
        nothing = LowData(**_NOTHING)
        return cls(last_reading=reading, lost=nothing, last_drop=nothing)

    @property
    def totals(self) -> LowData:
        """The counters with the forgotten energy added."""
        lost = asdict(self.lost)
        return LowData(
            **{
                name: round(value + lost[name], 2)
                for name, value in asdict(self.last_reading).items()
            }
        )


class CounterGuard:
    """Decide what a reading of the counters means when one of them has gone down.

    Whoever adds up the increases of a lifetime counter is misled by any drop. One that
    is large is taken for a reset, and the whole total is counted again when the right
    value returns. One that is small is taken away.

    So a drop is held back until the next reading confirms it. It does if it goes on
    from the one held back: no counter is lower, and none has grown more than
    ``PLAUSIBLE_GROWTH``. If it is still low but does not go on from there, it is held
    back instead. A drop followed by a long outage may look like that. Then the reading
    after it confirms it, so there is no need to know how much time has passed.

    What a confirmed drop means depends on its size, for each counter:

    - Up to ``MOST_FORGOTTEN``, the device has forgotten energy that was real. It is
      added to every reading from then on. What was used between the last reading before
      the drop and the first one after it is not known, and stays out.
    - A larger one is a reset, and the total starts again with the device.

    The device may also remember the energy again. Then every counter that went down
    grows at least that much from one reading to the next, and it is no longer added. If
    it was just a lot of use, the total is short by the last drop, and never by more.

    A value that is too high passes, and so does the very first reading, which has
    nothing to be compared with. The same false value twice in a row passes for a drop.

    Attributes:
        memory: What a new guard needs to go on from here. None before any reading.
        times_held_back: Readings held back so far, false or not.

    """

    def __init__(self, memory: CounterMemory | None = None) -> None:
        """Start with nothing held back."""
        self.memory = memory
        self.times_held_back = 0
        self._held_back: LowData | None = None

    def take(self, new: LowData) -> LowData | None:
        """Return the totals after a reading, or None if it is held back."""
        if self.memory is None:
            self.memory = CounterMemory.starting_at(new)
        elif not (drops := _drops(self.memory.last_reading, new)):
            self.memory = _after_growth(self.memory, new)
        elif self._held_back is not None and _goes_on_from(self._held_back, new):
            self.memory = _after_drop(self.memory, self._held_back, new)
        else:
            _LOGGER.log(
                _level(drops),
                "Energy counters went down (%s). Keeping the previous values unless the"
                " next reading confirms it",
                _describe_drops(self.memory.last_reading, new),
            )
            self._held_back = new
            self.times_held_back += 1
            return None
        self._held_back = None
        return self.memory.totals


def _drops(old: LowData, new: LowData) -> dict[str, float]:
    """Return how much lower each counter is now, without the ones that are not."""
    after = asdict(new)
    return {
        name: round(value - after[name], 2)
        for name, value in asdict(old).items()
        if after[name] < value
    }


def _goes_on_from(old: LowData, new: LowData) -> bool:
    """Return whether every counter could have got from one reading to the other."""
    before = asdict(old)
    return all(
        0 <= value - before[name] <= PLAUSIBLE_GROWTH
        for name, value in asdict(new).items()
    )


def _after_growth(memory: CounterMemory, new: LowData) -> CounterMemory:
    """Take a reading in which no counter is lower than in the last one."""
    before, after = asdict(memory.last_reading), asdict(new)
    lost, last_drop = asdict(memory.lost), asdict(memory.last_drop)
    dropped = {name: kwh for name, kwh in last_drop.items() if kwh}
    if dropped and all(
        round(after[name] - before[name], 2) >= kwh for name, kwh in dropped.items()
    ):
        _LOGGER.info("The device has its forgotten energy again. No longer adding it")
        lost |= {name: round(lost[name] - kwh, 2) for name, kwh in dropped.items()}
        last_drop = _NOTHING
    return CounterMemory(
        last_reading=new, lost=LowData(**lost), last_drop=LowData(**last_drop)
    )


def _after_drop(
    memory: CounterMemory, first_after: LowData, new: LowData
) -> CounterMemory:
    """Take a reading that confirms the drop seen in the one before it."""
    drops = _drops(memory.last_reading, first_after)
    forgotten = {name: kwh for name, kwh in drops.items() if kwh <= MOST_FORGOTTEN}
    lost = asdict(memory.lost)
    if len(forgotten) < len(drops):
        _LOGGER.warning("The energy counters did go down. Taking the new values")
        lost |= dict.fromkeys(drops.keys() - forgotten.keys(), 0.0)
    if forgotten:
        _LOGGER.info(
            "The device has forgotten energy that it had counted. Adding it back (%s)",
            ", ".join(f"{name}: {kwh} kWh" for name, kwh in forgotten.items()),
        )
        lost |= {name: round(lost[name] + kwh, 2) for name, kwh in forgotten.items()}
    return CounterMemory(
        last_reading=new,
        lost=LowData(**lost),
        last_drop=LowData(**(_NOTHING | forgotten)),
    )


def _level(drops: dict[str, float]) -> int:
    """Return how much a drop matters. The small ones come almost every night."""
    return logging.WARNING if max(drops.values()) > MOST_FORGOTTEN else logging.INFO


def _describe_drops(old: LowData, new: LowData) -> str:
    """Name the counters that are lower than before, with their values."""
    before, after = asdict(old), asdict(new)
    return ", ".join(
        f"{name} from {before[name]} to {after[name]} kWh" for name in _drops(old, new)
    )
