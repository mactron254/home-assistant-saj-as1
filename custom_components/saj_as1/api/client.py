"""Client that polls a SAJ AS1, and changes its settings, through a transport."""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import datetime
import time
from types import MappingProxyType
from typing import TYPE_CHECKING

from .backoff import Backoff, BackoffPolicy
from .capacity import CapacityLearner
from .counters import CounterGuard
from .day import DayCounter
from .exceptions import (
    BackoffActiveError,
    BlockReadError,
    PollAbortedError,
    SajConnectionError,
    SajError,
    WrongDeviceError,
)
from .models import (
    SajData,
    decode_config,
    decode_device_day,
    decode_high,
    decode_identity,
    decode_low,
    decode_medium,
)
from .reader import BlockReader, ReadPolicy
from .registers import BLOCKS, IDENTITY_BLOCK, SLOT_LAYOUTS, USER_MODE_BLOCK, Bucket
from .schedule import DEFAULT_INTERVALS, TOLERANCE, PollSchedule
from .settings import DeviceSettings
from .time_left import RecentPower
from .writer import RegisterWriter, WritePolicy

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
    from datetime import date

    from .capacity import CapacityMemory, LearnedCapacity
    from .counters import CounterMemory
    from .day import DayMemory
    from .models import ConfigData, DayEnergy, DeviceIdentity, Registers, Settings
    from .transport import ModbusTransport


def _local_time() -> datetime:
    return datetime.now().astimezone()


@dataclass(frozen=True, slots=True, kw_only=True)
class PollResult:
    """Outcome of a poll that was not cut short by a connection failure.

    Attributes:
        data: Last good values of every bucket.
        refreshed: Buckets with values from this poll. The energy counters are left out
            if they went down and the next reading still has to confirm it.
        failed: Buckets that were due but could not be read, with the reason. ``data``
            still holds their previous values.

    """

    data: SajData
    refreshed: tuple[Bucket, ...]
    failed: Mapping[Bucket, BlockReadError]


class SajAs1Client:
    """Work with a SAJ AS1 at the pace its AIO3 stick needs.

    Call ``poll`` regularly, every 30 seconds with the default intervals. Each call
    reads only the buckets that are due. ``read_identity`` and ``change_settings`` are
    separate and on demand. Only one of the three talks to the device at a time.
    """

    def __init__(
        self,
        transport: ModbusTransport,
        *,
        intervals: Mapping[Bucket, float] = DEFAULT_INTERVALS,
        read_policy: ReadPolicy | None = None,
        write_policy: WritePolicy | None = None,
        backoff_policy: BackoffPolicy | None = None,
        counter_memory: CounterMemory | None = None,
        day_memory: DayMemory | None = None,
        capacity_memory: CapacityMemory | None = None,
        clock: Callable[[], float] = time.monotonic,
        local_time: Callable[[], datetime] = _local_time,
        sleep: Callable[[float], Awaitable[object]] = asyncio.sleep,
    ) -> None:
        """Create a client.

        Args:
            transport: Access to the device. The caller keeps ownership of it.
            intervals: Seconds between reads of each bucket.
            read_policy: Pauses and retry limits.
            write_policy: The same, for the changes.
            backoff_policy: Delays after connection failures.
            counter_memory: What an earlier client for the same device left in its
                property of this name.
            day_memory: The same, for the energy of the day.
            capacity_memory: The same, for the capacity of the battery.
            clock: Monotonic clock, in seconds. Replaceable for tests.
            local_time: Time of day with its time zone, which says when a day starts.
            sleep: Coroutine function used for every pause. Replaceable for tests.

        """
        self._policy = read_policy or ReadPolicy()
        self._reader = BlockReader(transport, self._policy, sleep)
        self._settings = DeviceSettings(
            self._reader,
            RegisterWriter(
                transport, self._reader, write_policy or WritePolicy(), sleep
            ),
        )
        self._schedule = PollSchedule(intervals)
        self._backoff = Backoff(backoff_policy or BackoffPolicy())
        self._counters = CounterGuard(counter_memory)
        self._day = DayCounter(day_memory)
        self._capacity = CapacityLearner(capacity_memory)
        self._battery_power = RecentPower()
        self._clock = clock
        self._local_time = local_time
        self._data = SajData()
        self._lock = asyncio.Lock()

    @property
    def data(self) -> SajData:
        """Last good values of every bucket."""
        return self._data

    @property
    def consecutive_connection_failures(self) -> int:
        """Polls and identity reads in a row that ended in a connection failure."""
        return self._backoff.failures

    @property
    def counter_readings_held_back(self) -> int:
        """Readings of the energy counters not taken because one went down."""
        return self._counters.times_held_back

    @property
    def counter_memory(self) -> CounterMemory | None:
        """What a later client needs so that the energy totals do not go back.

        A new object after every reading taken. None if there has not been any.
        """
        return self._counters.memory

    @property
    def day_memory(self) -> DayMemory | None:
        """What a later client needs to go on counting the energy of the day.

        A new object at the same time as ``counter_memory``.
        """
        return self._day.memory

    @property
    def capacity_memory(self) -> CapacityMemory | None:
        """What a later client needs to go on learning the capacity.

        A new object at the same time as ``counter_memory``. None if the charge level
        has never been read.
        """
        return self._capacity.memory

    @property
    def learned_capacity(self) -> LearnedCapacity:
        """What the battery takes and gives, as far as it is known."""
        return self._capacity.learned

    def energy_on(self, day: date) -> DayEnergy | None:
        """Return the energy of this day so far, or None before any reading.

        Ask for the current local day. The last good values may be from the day before,
        and then it is 0.
        """
        return self._day.energy_on(day)

    @property
    def slot_requests(self) -> int:
        """Requests that it takes to read the slots, or 0 if they cannot be read."""
        return self._settings.slot_requests

    @property
    def average_battery_power(self) -> float | None:
        """W over the last minutes, for ``estimate_time_left``. None if it is idle."""
        return self._battery_power.average

    def seconds_until_next_poll(self) -> float:
        """Return how long to wait before ``poll`` has something to do."""
        now = self._clock()
        return max(self._backoff.remaining(now), self._schedule.next_due_in(now))

    async def poll(self) -> PollResult:
        """Read the buckets that are due.

        A block that keeps getting exception responses only fails its own bucket, which
        is due again on the next poll. A connection failure ends the poll. Buckets
        already read by then are kept in ``data``.

        Raises:
            PollAbortedError: A connection failure ended the poll.
            BackoffActiveError: It is too soon after a connection failure. The device
                was not contacted.

        """
        async with self._lock:
            now = self._clock()
            self._check_backoff(now)
            due = self._schedule.due(now)
            if not due:
                return PollResult(
                    data=self._data, refreshed=(), failed=MappingProxyType({})
                )
            async with self._link():
                return await self._poll_buckets(due, now)

    async def read_identity(self) -> DeviceIdentity:
        """Read the device type, serial number, product code and versions.

        This is one request, outside the polling schedule. It waits for a poll in
        progress to finish, and shares the backoff with ``poll``.

        Raises:
            BlockReadError: The device answered with an exception response twice.
            PollAbortedError: A connection failure ended the read.
            BackoffActiveError: It is too soon after a connection failure. The device
                was not contacted.

        """
        async with self._lock:
            self._check_backoff(self._clock())
            async with self._link():
                return await self._read_identity()

    async def _read_identity(self) -> DeviceIdentity:
        return decode_identity(await self._reader.read_all((IDENTITY_BLOCK,)))

    async def change_settings(
        self,
        plan: Callable[[Settings], Settings],
        *,
        with_slots: bool,
        is_right_device: Callable[[DeviceIdentity], bool],
    ) -> None:
        """Change the user mode, the slots, or both, and confirm it with the device.

        First it asks the device which one it is. Another one may have taken its address
        since the last time, and reading it was harmless, but writing to it is not.

        ``plan`` gets the settings that the device has at that moment and returns the
        ones that it should have. Only what differs is written, one register at a time.
        Whatever it raises gets to the caller, and nothing is written.

        It waits for a poll in progress to finish, and takes from 10 seconds to more
        than a minute. Do not cancel it halfway. The new settings are in ``data`` when
        it ends. If it fails and nobody knows how the device was left, ``data.config``
        is None until the next poll.

        Args:
            plan: What to change.
            with_slots: Whether ``plan`` needs the slots. If not, they are None in what
                it gets, and are neither read nor written.
            is_right_device: Whether this is the device to change.

        Raises:
            WrongDeviceError: It is not. Nothing was written, as with the rest except
                the last one.
            InvalidSlotError: A slot makes no sense.
            ForbiddenWriteError: The mode is not one of those that may be chosen.
            SlotsNotReadableError: The device does not let the slots be read.
            BlockReadError: The device refused to say what it has now.
            PollAbortedError: A connection failure, before writing anything.
            BackoffActiveError: It is too soon after a connection failure. The device
                was not contacted.
            ChangeFailedError: Something went wrong after starting to write.

        """
        async with self._lock:
            self._check_backoff(self._clock())
            before = self._settings.registers
            try:
                async with self._link():
                    if not is_right_device(await self._read_identity()):
                        raise WrongDeviceError("another device answers here")
                    await self._reader.pause()
                    await self._settings.change(plan, with_slots=with_slots)
            finally:
                if self._settings.registers is not before:
                    self._data = replace(self._data, config=self._known_config())
                # A look at everything with the next poll, just in case.
                self._schedule.expire(Bucket.CONFIG)

    def _known_config(self) -> ConfigData | None:
        """Return the settings that the device said last, if they are all known."""
        registers = self._settings.registers
        needed = (USER_MODE_BLOCK, *SLOT_LAYOUTS[-1])
        if all(block.address in registers for block in needed):
            return decode_config(registers)
        return None

    def _check_backoff(self, now: float) -> None:
        # As in the schedule, a poll that comes a little early counts. A regular timer
        # misses the end of the delay by a fraction of a second, and would lose a turn.
        if (retry_in := self._backoff.remaining(now)) > TOLERANCE:
            raise BackoffActiveError(retry_in)

    @asynccontextmanager
    async def _link(self) -> AsyncIterator[None]:
        """Tell the backoff what happens inside, and drop the link after."""
        keep_link = False
        try:
            yield
            keep_link = not self._policy.disconnect_after_poll
        except SajConnectionError as err:
            retry_in = self._backoff.record_failure(self._clock())
            raise PollAbortedError(str(err), retry_in) from err
        except SajError as err:
            if isinstance(err.__cause__, SajConnectionError):
                self._backoff.record_failure(self._clock())
            else:
                # The device answered, so the connection itself works.
                self._backoff.record_success()
            raise
        finally:
            if not keep_link:
                await self._reader.disconnect()
        self._backoff.record_success()

    async def _poll_buckets(self, due: tuple[Bucket, ...], now: float) -> PollResult:
        refreshed: list[Bucket] = []
        failed: dict[Bucket, BlockReadError] = {}
        for index, bucket in enumerate(due):
            if index:
                await self._reader.pause()
            try:
                registers = await self._read_bucket(bucket)
            except BlockReadError as err:
                self._schedule.mark_failed(bucket, now)
                failed[bucket] = err
                continue
            self._schedule.mark_read(bucket, now)
            if self._store(bucket, registers):
                refreshed.append(bucket)
        return PollResult(
            data=self._data, refreshed=tuple(refreshed), failed=MappingProxyType(failed)
        )

    async def _read_bucket(self, bucket: Bucket) -> Registers:
        """Read every block of a bucket. One failed block discards the whole bucket."""
        if bucket is Bucket.CONFIG:
            return await self._settings.read()
        return await self._reader.read_all(BLOCKS[bucket])

    def _store(self, bucket: Bucket, registers: Registers) -> bool:
        """Keep the values of a bucket. Return whether they could be trusted."""
        match bucket:
            case Bucket.HIGH:
                high = decode_high(registers)
                self._battery_power.add(self._clock(), high.battery_power)
                self._data = replace(self._data, high=high)
            case Bucket.MEDIUM:
                self._data = replace(self._data, medium=decode_medium(registers))
            case Bucket.CONFIG:
                self._data = replace(self._data, config=decode_config(registers))
            case Bucket.LOW:
                low = self._counters.take(decode_low(registers))
                if low is None:
                    return False
                device_day = decode_device_day(registers)
                now = self._local_time()
                self._day.take(now, low, device_day)
                if self._data.high:
                    self._capacity.take(now, self._data.high.battery_soc, low)
                self._data = replace(self._data, low=low, device_day=device_day)
        return True
