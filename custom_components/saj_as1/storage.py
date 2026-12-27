"""Keeps what the library has learned from the energy counters between restarts."""

from dataclasses import asdict
from datetime import datetime
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .api import (
    CapacityMemory,
    CounterMemory,
    DayEnergy,
    DayMemory,
    LevelReading,
    LowData,
)
from .const import DOMAIN

_VERSION = 1

_LEVEL_READINGS = ("start", "furthest", "last")
"""The parts of ``CapacityMemory`` that are readings."""


class CounterStore:
    """The stored counters of one config entry.

    The device forgets part of the energy that it has counted, and the library adds it
    back. The totals would go down after a restart if that were not kept, and the energy
    of the day would start again.

    The day has a file of its own, and so does the capacity of the battery, which takes
    days to learn. The first one is as it was in 0.1.0, so nothing is lost by going to a
    newer version, or back to that one.
    """

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Read and write nothing yet."""
        self._store = Store[dict[str, dict[str, float]]](
            hass, _VERSION, f"{DOMAIN}.{entry_id}"
        )
        self._day_store = Store[dict[str, Any]](
            hass, _VERSION, f"{DOMAIN}.{entry_id}.day"
        )
        self._capacity_store = Store[dict[str, Any]](
            hass, _VERSION, f"{DOMAIN}.{entry_id}.capacity"
        )

    async def async_load_counters(self) -> CounterMemory | None:
        """Return what was stored, or None if nothing was."""
        if (stored := await self._store.async_load()) is None:
            return None
        return CounterMemory(
            **{name: LowData(**counters) for name, counters in stored.items()}
        )

    async def async_load_day(self) -> DayMemory | None:
        """Return what was stored about the day, or None if nothing was."""
        if (stored := await self._day_store.async_load()) is None:
            return None
        return DayMemory(
            read_at=datetime.fromisoformat(stored["read_at"]),
            energy=DayEnergy(**stored["energy"]),
            totals=DayEnergy(**stored["totals"]),
        )

    async def async_load_capacity(self) -> CapacityMemory | None:
        """Return what was stored about the capacity, or None if nothing was."""
        if (stored := await self._capacity_store.async_load()) is None:
            return None
        return CapacityMemory(
            **{name: _level_reading(stored[name]) for name in _LEVEL_READINGS},
            charges=tuple(stored["charges"]),
            discharges=tuple(stored["discharges"]),
        )

    async def async_save(
        self, counters: CounterMemory, day: DayMemory, capacity: CapacityMemory | None
    ) -> None:
        """Write it at once, so that a power cut does not lose it."""
        await self._store.async_save(asdict(counters))
        await self._day_store.async_save(
            asdict(day) | {"read_at": day.read_at.isoformat()}
        )
        if capacity:
            contents = asdict(capacity)
            for name in _LEVEL_READINGS:
                contents[name]["read_at"] = contents[name]["read_at"].isoformat()
            await self._capacity_store.async_save(contents)

    async def async_remove(self) -> None:
        """Delete the files."""
        await self._store.async_remove()
        await self._day_store.async_remove()
        await self._capacity_store.async_remove()


def _level_reading(stored: dict[str, Any]) -> LevelReading:
    return LevelReading(
        **(stored | {"read_at": datetime.fromisoformat(stored["read_at"])})
    )
