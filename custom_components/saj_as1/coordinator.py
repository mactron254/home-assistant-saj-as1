"""Polls the SAJ AS1, changes its settings, and decides which values are shown."""

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from functools import partial
from logging import DEBUG, WARNING
from time import monotonic
from typing import override

from modbus_connection import ModbusUnit

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
    UpdateFailedUnreachable,
)
from homeassistant.util import dt as dt_util

from .api import (
    BlockReadError,
    Bucket,
    CapacityMemory,
    ConfigData,
    CounterMemory,
    DayEnergy,
    DayMemory,
    DeviceIdentity,
    HighData,
    LearnedCapacity,
    LowData,
    MediumData,
    SajAs1Client,
    SajConnectionError,
    SajData,
    SajError,
    Settings,
    TimeLeft,
    estimate_time_left,
)
from .const import (
    CONF_ALLOW_CHANGES,
    DOMAIN,
    LOGGER,
    MAX_AGE,
    MAX_SILENCE,
    SCAN_INTERVAL,
)
from .errors import explain_failed_change
from .identity import is_battery_of
from .storage import CounterStore
from .transport import (
    UnitTransport,
    async_get_device_lock,
    error_text,
    modbus_params,
)

type SajAs1ConfigEntry = ConfigEntry[SajAs1Coordinator]


@dataclass(frozen=True, slots=True, kw_only=True)
class SajAs1Data:
    """What the entities can show. None is what has not been read recently enough.

    Attributes:
        high: The bucket of this name, as the next three.
        medium: Inverter, grid and battery status.
        config: User settings.
        low: Lifetime energy counters.
        day: The local day of ``energy_today``.
        energy_today: What the totals of ``low`` have grown that day.
        capacity: What has been learned so far. It does not get old.
        time_left: Worked out from ``high``, ``medium``, ``config`` and ``capacity``.

    """

    high: HighData | None
    medium: MediumData | None
    config: ConfigData | None
    low: LowData | None
    day: date
    energy_today: DayEnergy | None
    capacity: LearnedCapacity
    time_left: TimeLeft | None


class SajAs1Coordinator(DataUpdateCoordinator[SajAs1Data]):
    """Coordinator for one battery.

    The library reads the registers in buckets and keeps the last good values of each
    one, without saying how old they are. ``data`` holds what is recent enough to
    show: a bucket that was never read, or not for longer than ``MAX_AGE``, is None.

    The update fails, which makes every entity unavailable, when the device cannot be
    reached and nothing had been read for ``MAX_SILENCE``.

    Both limits are compared with the age when the poll starts. How long the poll takes
    to fail must not count: a connection that the AIO3 does not accept takes ten
    seconds, and two of them would use up the time meant for three.
    """

    config_entry: SajAs1ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: SajAs1ConfigEntry,
        unit: ModbusUnit,
        identity: DeviceIdentity | None,
        counter_store: CounterStore,
        counter_memory: CounterMemory | None,
        day_memory: DayMemory | None,
        capacity_memory: CapacityMemory | None,
    ) -> None:
        """Initialize the coordinator.

        ``identity`` is None if the device did not want to tell it, and each memory if
        nothing had been stored.
        """
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=entry.title,
            update_interval=SCAN_INTERVAL,
        )
        # The library's schedule and the ages below have to run on the same clock.
        self.client = SajAs1Client(
            UnitTransport(unit),
            counter_memory=counter_memory,
            day_memory=day_memory,
            capacity_memory=capacity_memory,
            clock=monotonic,
            local_time=dt_util.now,
        )
        self._counter_store = counter_store
        self._stored = counter_memory
        self.identity = identity
        self._device_lock = async_get_device_lock(hass, modbus_params(entry.data))
        self.failed: Mapping[Bucket, BlockReadError] = {}
        self._read_at: dict[Bucket, float] = {}
        self._outdated: frozenset[Bucket] = frozenset()
        self._changes: set[asyncio.Task[None]] = set()

    @property
    def changes_allowed(self) -> bool:
        """Whether the user lets Home Assistant change the settings."""
        return bool(self.config_entry.options.get(CONF_ALLOW_CHANGES, False))

    def age(self, bucket: Bucket) -> float | None:
        """Return the seconds since a bucket was last read, or None if it never was."""
        if (read_at := self._read_at.get(bucket)) is None:
            return None
        return monotonic() - read_at

    @override
    async def _async_update_data(self) -> SajAs1Data:
        """Poll the device and return the values that are recent enough."""
        started = monotonic()
        try:
            async with self._device_lock:
                before = self.client.data
                try:
                    result = await self.client.poll()
                finally:
                    self._record_reads(before)
        except SajConnectionError as err:
            if all(self._was_outdated(b, MAX_SILENCE, started) for b in Bucket):
                raise UpdateFailedUnreachable(
                    translation_domain=DOMAIN,
                    translation_key="communication_error",
                    translation_placeholders={"error": error_text(err)},
                ) from err
            LOGGER.debug("%s: keeping the last values: %s", self.name, err)
        else:
            self.failed = result.failed
        await self._store_counters()

        outdated = frozenset(
            b for b in Bucket if self._was_outdated(b, MAX_AGE[b], started)
        )
        if len(outdated) == len(Bucket):
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="no_valid_answer"
            )
        self._log_changes(outdated)
        return self._data_without(outdated)

    async def async_change_settings(
        self, plan: Callable[[Settings], Settings], *, with_slots: bool
    ) -> None:
        """Change the settings of the battery, and wait until it has confirmed them.

        ``plan`` gets the ones that the battery has and returns the ones that it should
        have, as in the library. No poll and no other change runs meanwhile.

        Once it has started it goes on to the end, even if whoever asked for it does not
        wait any longer, for example an automation that starts again. Half a change is
        worse than a late one.

        Raises:
            HomeAssistantError: What went wrong, for the user to read.

        """
        if not self.changes_allowed:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="changes_not_allowed"
            )
        change = self.hass.async_create_task(
            self._async_change_settings(plan, with_slots=with_slots),
            f"{self.name}: change settings",
        )
        self._changes.add(change)
        change.add_done_callback(self._changes.discard)
        await asyncio.shield(change)

    async def _async_change_settings(
        self, plan: Callable[[Settings], Settings], *, with_slots: bool
    ) -> None:
        async with self._device_lock:
            before = self.client.data
            try:
                await self.client.change_settings(
                    plan,
                    with_slots=with_slots,
                    is_right_device=partial(is_battery_of, self.config_entry),
                )
            except SajError as err:
                error = explain_failed_change(err)
                # The user reads plain words, so the details are only here.
                level = DEBUG if isinstance(error, ServiceValidationError) else WARNING
                LOGGER.log(
                    level, "%s: could not change the settings: %s", self.name, err
                )
                raise error from err
            finally:
                if self.client.data is not before:
                    self._record_reads(before)
                    self.data = self._data_without(self._outdated - {Bucket.CONFIG})
                    self.async_update_listeners()

    async def async_finish_changes(self) -> None:
        """Wait for the changes in progress."""
        if self._changes:
            await asyncio.wait(self._changes)

    def _data_without(self, outdated: frozenset[Bucket]) -> SajAs1Data:
        """Return the last values, and what depends on them, except the outdated ones.

        This runs after every poll, so the energy of the day is back at 0 half a minute
        after midnight at most, without waiting for the counters to be read.
        """
        last = self.client.data
        high = None if Bucket.HIGH in outdated else last.high
        medium = None if Bucket.MEDIUM in outdated else last.medium
        config = None if Bucket.CONFIG in outdated else last.config
        low = None if Bucket.LOW in outdated else last.low
        day = dt_util.now().date()
        capacity = self.client.learned_capacity
        return SajAs1Data(
            high=high,
            medium=medium,
            config=config,
            low=low,
            day=day,
            energy_today=self.client.energy_on(day) if low else None,
            capacity=capacity,
            time_left=estimate_time_left(
                self.client.average_battery_power, high, medium, config, capacity
            )
            if high and medium
            else None,
        )

    def _was_outdated(self, bucket: Bucket, limit: float, started: float) -> bool:
        """Return whether a bucket was too old when the poll started, and still is."""
        read_at = self._read_at.get(bucket)
        return read_at is None or started - read_at >= limit

    def _record_reads(self, before: SajData) -> None:
        """Note which buckets have been read since then.

        A poll cut short by a connection failure does not say what it read before
        that. The library builds a new object for a bucket on every good read, so a
        different object means new values, even if they are equal. There is none after a
        change of the settings that nobody could confirm.
        """
        now = monotonic()
        for bucket in Bucket:
            values = getattr(self.client.data, bucket.value)
            if values is not None and values is not getattr(before, bucket.value):
                self._read_at[bucket] = now

    async def _store_counters(self) -> None:
        """Store what the library has learned from the counters, if they were read."""
        counters, day = self.client.counter_memory, self.client.day_memory
        if counters and day and counters is not self._stored:
            await self._counter_store.async_save(
                counters, day, self.client.capacity_memory
            )
            self._stored = counters

    def _log_changes(self, outdated: frozenset[Bucket]) -> None:
        """Log once when a bucket stops being updated, and once when it returns."""
        for bucket in outdated - self._outdated:
            LOGGER.info(
                "%s: the %s registers have not been read recently, so their entities"
                " are unavailable",
                self.name,
                bucket.value,
            )
        for bucket in self._outdated - outdated:
            LOGGER.info(
                "%s: the %s registers are being read again", self.name, bucket.value
            )
        self._outdated = outdated
