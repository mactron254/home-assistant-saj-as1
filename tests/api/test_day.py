"""The energy of each day, counted over midnights and restarts."""

from datetime import UTC, datetime, timedelta, timezone
from typing import TYPE_CHECKING

import pytest

from custom_components.saj_as1.api import (
    DayEnergy,
    DayMemory,
    ModbusResponseError,
    SajAs1Client,
)

from .fakes import FakeDevice

if TYPE_CHECKING:
    from datetime import date

ENERGY = 0x40BF
LOCAL = timezone(timedelta(hours=1))
LATE = datetime(2026, 12, 24, 23, 51, tzinfo=LOCAL)
"""Nine minutes before midnight, so that the readings are at 23:51, 23:56, 00:01..."""


def energy(total: float, today: float = 0) -> tuple[int, ...]:
    """Return the block with all the lifetime counters and all the daily ones equal."""
    lifetime = divmod(round(total * 100), 0x10000)
    daily = divmod(round(today * 100), 0x10000)
    one = (*daily, 0, 0, 0, 0, *lifetime)
    return one * 10


class Clocks:
    """The clocks of a client, both moved by the fake device."""

    def __init__(self, device: FakeDevice, start: datetime = LATE) -> None:
        """Start at a local time."""
        self._device = device
        self._offset = start - timedelta(seconds=device.now)

    def local_time(self) -> datetime:
        """Return the local time."""
        return self._offset + timedelta(seconds=self._device.now)

    def client(self, memory: DayMemory | None = None) -> SajAs1Client:
        """Return a client. With a memory, it is the one after a restart."""
        return SajAs1Client(
            self._device,
            day_memory=memory,
            clock=self._device.clock,
            sleep=self._device.sleep,
            local_time=self.local_time,
        )


@pytest.fixture
def clocks(device: FakeDevice) -> Clocks:
    """Return the clocks, nine minutes before midnight."""
    return Clocks(device)


def shown(client: SajAs1Client, day: date) -> float | None:
    """Return the energy of the day, which is the same for all the counters."""
    if (values := client.energy_on(day)) is None:
        return None
    [value] = {getattr(values, name) for name in DayEnergy.__slots__}
    assert isinstance(value, float)
    return value


async def readings(
    client: SajAs1Client, device: FakeDevice, clocks: Clocks, *values: tuple[int, ...]
) -> list[tuple[str, float | None]]:
    """Read these values, five minutes apart. Return the time and the energy of each."""
    device.script(ENERGY, *values)
    seen = []
    for _ in values:
        start = device.now
        await client.poll()
        now = clocks.local_time()
        seen.append((f"{now:%H:%M}", shown(client, now.date())))
        device.now = start + 300
    return seen


async def test_nothing_is_known_before_the_first_reading(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.script(ENERGY, *[ModbusResponseError(0x40)] * 2)
    await client.poll()
    assert client.energy_on(LATE.date()) is None
    assert client.day_memory is None


async def test_the_first_day_is_complete(device: FakeDevice, clocks: Clocks) -> None:
    """The device has been counting since midnight, long before the first reading."""
    seen = await readings(
        clocks.client(), device, clocks, energy(2000, 7.5), energy(2000.2, 7.7)
    )
    assert seen == [("23:51", 7.5), ("23:56", 7.7)]


async def test_a_new_day_starts_at_local_midnight(
    device: FakeDevice, clocks: Clocks
) -> None:
    """Whatever the daily counters of the device do. Here they never start again."""
    client = clocks.client()
    seen = await readings(
        client,
        device,
        clocks,
        energy(2000, 7.5),
        energy(2000.2, 7.7),
        energy(2000.3, 7.8),
        energy(2000.4, 7.9),
    )
    assert seen == [("23:51", 7.5), ("23:56", 7.7), ("00:01", 0.1), ("00:06", 0.2)]


async def test_the_day_is_at_zero_before_its_first_reading(
    device: FakeDevice, clocks: Clocks
) -> None:
    client = clocks.client()
    await readings(client, device, clocks, energy(2000, 7.5))
    assert shown(client, LATE.date()) == 7.5
    assert shown(client, LATE.date() + timedelta(days=1)) == 0


async def test_what_the_device_forgets_at_midnight_is_not_missed(
    device: FakeDevice, clocks: Clocks
) -> None:
    """Its totals go back by 3 kWh, and that reading waits for the next one."""
    seen = await readings(
        clocks.client(),
        device,
        clocks,
        energy(2000, 7.5),
        energy(2000.2, 7.7),
        energy(1997, 0.05),
        energy(1997.1, 0.15),
        energy(1997.3, 0.35),
    )
    assert seen == [
        ("23:51", 7.5),
        ("23:56", 7.7),
        ("00:01", 0),
        ("00:06", 0.1),
        ("00:11", 0.3),
    ]


async def test_a_drop_during_the_day_takes_nothing_away(
    device: FakeDevice, clocks: Clocks
) -> None:
    device.now -= 3600 * 6
    seen = await readings(
        clocks.client(),
        device,
        clocks,
        energy(2000, 5),
        energy(1999, 4),
        energy(1999.1, 4.1),
    )
    assert [value for _, value in seen] == [5, 5, 5.1]


async def test_a_reset_of_the_lifetime_counters_takes_nothing_away(
    device: FakeDevice, clocks: Clocks
) -> None:
    device.now -= 3600 * 6
    seen = await readings(
        clocks.client(), device, clocks, energy(2000, 5), *map(energy, (0, 0.1, 0.3))
    )
    assert [value for _, value in seen] == [5, 5, 5, 5.2]


async def test_a_restart_goes_on_with_the_day(
    device: FakeDevice, clocks: Clocks
) -> None:
    device.now -= 3600 * 6
    client = clocks.client()
    await readings(client, device, clocks, energy(2000, 5), energy(2000.5, 5.5))

    device.now += 3600
    seen = await readings(
        # The daily counters of the device are not needed for this.
        clocks.client(client.day_memory),
        device,
        clocks,
        energy(2001.5),
        energy(2001.6),
    )
    assert [value for _, value in seen] == [6.5, 6.6]


@pytest.mark.parametrize(
    ("minutes", "first"),
    [
        # From 23:51: what the totals have grown, although the device is not at 0 yet.
        pytest.param(10, 0.5, id="a-restart"),
        pytest.param(15, 0.5, id="the-longest-gap"),
        # What was used before midnight is not known, so the device says it.
        pytest.param(16, 0.3, id="longer"),
        pytest.param(8 * 60, 0.3, id="a-night-off"),
        pytest.param(3 * 24 * 60, 0.3, id="days-off"),
    ],
)
async def test_a_midnight_that_nobody_was_watching(
    device: FakeDevice, clocks: Clocks, minutes: int, first: float
) -> None:
    client = clocks.client()
    start = device.now
    await readings(client, device, clocks, energy(2000, 7.5))

    device.now = start + minutes * 60
    seen = await readings(
        clocks.client(client.day_memory),
        device,
        clocks,
        energy(2000.5, 0.3),
        energy(2000.7, 0.5),
    )
    assert [value for _, value in seen] == [first, pytest.approx(first + 0.2)]


async def test_a_clock_that_was_wrong_for_a_while_does_no_harm(
    device: FakeDevice, clocks: Clocks
) -> None:
    """Some computers start in the past, until they get the time from the internet."""
    device.now -= 3600 * 6
    client = clocks.client()
    await readings(client, device, clocks, energy(2000, 5))

    past = Clocks(device, datetime(2026, 1, 1, tzinfo=LOCAL))
    client = past.client(client.day_memory)
    await readings(client, device, past, energy(2000.1, 5.1))

    seen = await readings(
        clocks.client(client.day_memory), device, clocks, energy(2000.2, 5.2)
    )
    assert [value for _, value in seen] == [5.2]


async def test_the_day_is_the_local_one(device: FakeDevice) -> None:
    """At 23:51 UTC it is already tomorrow in Madrid."""
    clocks = Clocks(device, LATE.replace(tzinfo=UTC).astimezone(LOCAL))
    client = clocks.client()
    await readings(client, device, clocks, energy(2000, 1))
    assert shown(client, LATE.date()) == 0
    assert shown(client, LATE.date() + timedelta(days=1)) == 1


async def test_the_default_clock_knows_its_time_zone(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.script(ENERGY, energy(2000, 1))
    await client.poll()
    assert client.day_memory is not None
    assert client.day_memory.read_at.utcoffset() is not None
    assert shown(client, client.day_memory.read_at.date()) == 1
