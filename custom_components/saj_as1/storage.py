"""Keeps what the library knows about the energy counters between restarts."""

from dataclasses import asdict
from datetime import datetime
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .api import CounterMemory, DayEnergy, DayMemory, LowData
from .const import DOMAIN

_VERSION = 1


class CounterStore:
    """The stored counters of one config entry.

    The device forgets part of the energy that it has counted, and the library adds it
    back. The totals would go down after a restart if that were not kept, and the energy
    of the day would start again.

    The day has a file of its own. The other one is as it was in 0.1.0, so nothing is
    lost by going to a newer version, or back to that one.
    """

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Read and write nothing yet."""
        self._store = Store[dict[str, dict[str, float]]](
            hass, _VERSION, f"{DOMAIN}.{entry_id}"
        )
        self._day_store = Store[dict[str, Any]](
            hass, _VERSION, f"{DOMAIN}.{entry_id}.day"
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

    async def async_save(self, counters: CounterMemory, day: DayMemory) -> None:
        """Write it at once, so that a power cut does not lose it."""
        await self._store.async_save(asdict(counters))
        await self._day_store.async_save(
            asdict(day) | {"read_at": day.read_at.isoformat()}
        )

    async def async_remove(self) -> None:
        """Delete the files."""
        await self._store.async_remove()
        await self._day_store.async_remove()
