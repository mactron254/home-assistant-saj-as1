"""Runs Home Assistant and the fake AIO3 on a clock that the device moves.

In the other tests a poll takes no time. Here every pause, read and failed connection
takes what it took on the real device, so what depends on when a poll ends shows.
"""

from collections import deque
from collections.abc import Generator
from contextlib import contextmanager
import json
from pathlib import Path
from typing import Any, cast
from unittest.mock import Mock, patch

from freezegun.api import FrozenDateTimeFactory
from modbus_connection import ModbusExceptionError, ModbusTimeoutError
from pytest_homeassistant.common import async_fire_time_changed_exact

from custom_components.saj_as1.api import ReadPolicy, SajAs1Client
from custom_components.saj_as1.api.registers import BLOCKS
from custom_components.saj_as1.identity import RECONNECT_PAUSE
from homeassistant.core import HomeAssistant
from homeassistant.util.async_ import get_scheduled_timer_handles

from .aio3 import HOST, PORT, FakeAio3

_FAILURES = Path(__file__).parent / "fixtures" / "aio3_failures.json"


def recorded_failures() -> dict[str, Any]:
    """Return when and how the real device failed, and how long its reads took."""
    return cast(dict[str, Any], json.loads(_FAILURES.read_text(encoding="utf-8")))


def _block_with(address: int) -> int:
    """Return where the block that has this register starts.

    The runs were recorded with 0x4004, 0x400F and 0x4010 in separate requests, and now
    they are part of the same block. The one of 0x40C5 starts some registers earlier.
    """
    return next(
        block.address
        for blocks in BLOCKS.values()
        for block in blocks
        if block.address <= address < block.address + block.count
    )


class SimulatedTime:
    """Moves the clock while the device works, and between polls."""

    def __init__(
        self, hass: HomeAssistant, freezer: FrozenDateTimeFactory, device: FakeAio3
    ) -> None:
        """Make the device slow. Nothing fails until told so."""
        recorded = recorded_failures()
        self._hass = hass
        self._freezer = freezer
        self._connect_timeout: float = recorded["connect_timeout"]
        self._durations: dict[int, list[float]] = {}
        for address, durations in recorded["read_durations"].items():
            # In order of address, so the first one of a block that was three is kept.
            self._durations.setdefault(_block_with(int(address, 16)), durations)
        self._reads = 0
        self._start = hass.loop.time()
        self._outages: deque[tuple[float, float]] = deque()
        self._exceptions: dict[int, deque[tuple[float, float]]] = {}
        device.before_connect = self._connect
        device.before_read = self._read

    @property
    def now(self) -> float:
        """Seconds since the simulation started."""
        return self._hass.loop.time() - self._start

    def add_outage(self, start: float, end: float) -> None:
        """Accept no connections during this time. Call it in order."""
        self._outages.append((start, end))

    def add_exception(self, at: float, address: int, duration: float) -> None:
        """Reject the first read of this address after ``at``. Call it in order."""
        self._exceptions.setdefault(address, deque()).append((at, duration))

    def add_recorded_run(self, index: int, at: float) -> None:
        """Repeat the failures of a real run, from ``at`` on."""
        run = recorded_failures()["runs"][index]
        for start, end in run["outages"]:
            self.add_outage(at + start, at + end)
        for when, address, duration in run["exceptions"]:
            self.add_exception(at + when, _block_with(int(address, 16)), duration)

    async def sleep(self, seconds: float) -> None:
        """Take the place of ``asyncio.sleep`` in the pauses between reads."""
        self._freezer.tick(seconds)

    async def _connect(self) -> None:
        while self._outages and self._outages[0][1] <= self.now:
            self._outages.popleft()
        if self._outages and self._outages[0][0] <= self.now:
            self._freezer.tick(self._connect_timeout)
            raise ModbusTimeoutError(f"could not connect to {HOST}:{PORT}")

    async def _read(self, address: int) -> None:
        exceptions = self._exceptions.get(address)
        if exceptions and exceptions[0][0] <= self.now:
            self._freezer.tick(exceptions.popleft()[1])
            raise ModbusExceptionError.from_code(address >> 8)
        durations = self._durations.get(address, [0.2])
        self._reads += 1
        self._freezer.tick(durations[self._reads % len(durations)])

    async def run_until(self, end: float) -> None:
        """Let Home Assistant work until ``end``, one timer at a time."""
        while True:
            pending = [
                handle.when()
                for handle in get_scheduled_timer_handles(self._hass.loop)
                if not handle.cancelled()
            ]
            now = self._hass.loop.time()
            wait = min(pending, default=float("inf")) - now
            if self.now + wait > end:
                self._freezer.tick(max(0.0, end - self.now))
                return
            self._freezer.tick(max(0.0, wait) + 0.001)
            async_fire_time_changed_exact(self._hass)
            await self._hass.async_block_till_done(wait_background_tasks=True)


@contextmanager
def simulated_time(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, device: FakeAio3
) -> Generator[SimulatedTime]:
    """Bring back the pauses that the other tests remove, on the simulated clock."""
    time = SimulatedTime(hass, freezer, device)
    module = "custom_components.saj_as1.identity"
    defaults = SajAs1Client.__init__.__kwdefaults__
    with (
        patch.dict(defaults, {"sleep": time.sleep}),
        patch("custom_components.saj_as1.api.client.ReadPolicy", ReadPolicy),
        patch(f"{module}.ReadPolicy", ReadPolicy),
        patch(f"{module}.RECONNECT_PAUSE", RECONNECT_PAUSE),
        patch(f"{module}.asyncio", Mock(sleep=time.sleep)),
    ):
        yield time
