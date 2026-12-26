"""Energy counters that go down: false readings, resets and energy that is forgotten."""

from dataclasses import asdict
import logging

import pytest

from custom_components.saj_as1 import api
from custom_components.saj_as1.api import (
    Bucket,
    CounterMemory,
    LowData,
    ModbusResponseError,
    PollResult,
    SajAs1Client,
)

from .fakes import FakeDevice

ENERGY = 0x40BF
COUNTERS = {
    "total_pv_energy": 0x40C5,
    "total_battery_charge_energy": 0x40CD,
    "total_battery_discharge_energy": 0x40D5,
    "total_load_energy": 0x40E5,
    "total_grid_export_energy": 0x40F5,
    "total_grid_import_energy": 0x40FD,
    "total_grid_consumption_energy": 0x410D,
}
IMPORT = "total_grid_import_energy"
LOAD = "total_load_energy"
SOLAR = "total_pv_energy"


def counters(kwh: float, **others: float) -> tuple[int, ...]:
    """Return the block with every counter at ``kwh``, except the ones given."""
    registers = [0] * 80
    for name, address in COUNTERS.items():
        value = round(others.get(name, kwh) * 100)
        registers[address - ENERGY : address - ENERGY + 2] = divmod(value, 0x10000)
    return tuple(registers)


async def next_reading(client: SajAs1Client, device: FakeDevice) -> PollResult:
    """Poll when the counters are due again."""
    device.now += 300
    return await client.poll()


async def readings(client: SajAs1Client, device: FakeDevice, name: str) -> list[float]:
    """Read everything that was scripted. Return what one counter shows each time."""
    seen = []
    for index in range(device.scripted(ENERGY)):
        await (next_reading(client, device) if index else client.poll())
        seen.append(getattr(values(client), name))
    return seen


def restarted(client: SajAs1Client, device: FakeDevice) -> SajAs1Client:
    """Return a new client that only knows what has to outlive the first one."""
    return SajAs1Client(
        device,
        clock=device.clock,
        sleep=device.sleep,
        counter_memory=client.counter_memory,
    )


def values(client: SajAs1Client) -> LowData:
    """Return the counters that the client gives out."""
    assert client.data.low is not None
    return client.data.low


@pytest.mark.parametrize("name", COUNTERS)
async def test_one_false_reading_is_not_taken(
    client: SajAs1Client, device: FakeDevice, name: str
) -> None:
    device.script(ENERGY, counters(2000), counters(2000.5, **{name: 0}), counters(2001))
    await client.poll()
    before = values(client)

    result = await next_reading(client, device)

    assert values(client) is before
    assert result.data is client.data
    assert Bucket.LOW not in result.refreshed
    assert not result.failed

    assert Bucket.LOW in (await next_reading(client, device)).refreshed
    assert set(asdict(values(client)).values()) == {2001}


async def test_a_small_drop_is_held_back_too(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.script(ENERGY, counters(2000), counters(2000, total_load_energy=1999.99))
    await client.poll()
    await next_reading(client, device)
    assert values(client).total_load_energy == 2000


async def test_a_reset_is_taken_when_the_next_reading_confirms_it(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.script(ENERGY, counters(2000), counters(0), counters(0.3), counters(0.6))
    await client.poll()

    await next_reading(client, device)
    assert values(client).total_pv_energy == 2000

    assert Bucket.LOW in (await next_reading(client, device)).refreshed
    assert values(client).total_pv_energy == 0.3

    await next_reading(client, device)
    assert values(client).total_pv_energy == 0.6


@pytest.mark.parametrize("false_values", [(655.36, 0), (0, 655.36)])
async def test_two_false_readings_that_disagree_confirm_nothing(
    client: SajAs1Client, device: FakeDevice, false_values: tuple[float, float]
) -> None:
    """Neither if the second one is lower, nor if it is higher."""
    device.script(ENERGY, counters(2000), *map(counters, false_values), counters(2001))
    await client.poll()
    for _ in range(2):
        await next_reading(client, device)
        assert values(client).total_pv_energy == 2000
    await next_reading(client, device)
    assert values(client).total_pv_energy == 2001


async def test_the_last_reading_held_back_is_the_one_to_confirm(
    client: SajAs1Client, device: FakeDevice
) -> None:
    """A false reading right before a real reset does not get in its way."""
    device.script(ENERGY, counters(2000), counters(655.36), counters(0), counters(0.1))
    await client.poll()
    for _ in range(3):
        await next_reading(client, device)
    assert values(client).total_pv_energy == 0.1


async def test_one_counter_that_disagrees_is_enough(
    client: SajAs1Client, device: FakeDevice
) -> None:
    """The others look like a reset that goes on counting."""
    device.script(
        ENERGY, counters(2000), counters(0), counters(0.1, **{IMPORT: 655.36})
    )
    await client.poll()
    for _ in range(2):
        await next_reading(client, device)
    assert set(asdict(values(client)).values()) == {2000}


async def test_a_reset_followed_by_a_long_outage_takes_one_reading_more(
    client: SajAs1Client, device: FakeDevice
) -> None:
    """So much energy between two readings looks like another false one at first."""
    device.script(ENERGY, counters(2000), counters(0), counters(9), counters(9.2))
    seen = []
    await client.poll()
    for _ in range(3):
        await next_reading(client, device)
        seen.append(values(client).total_pv_energy)
    assert seen == [2000, 2000, 9.2]


async def test_the_readings_held_back_are_counted(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.script(
        ENERGY, counters(2000), counters(0), counters(2001), counters(3), counters(3)
    )
    seen = []
    await client.poll()
    seen.append(client.counter_readings_held_back)
    for _ in range(4):
        await next_reading(client, device)
        seen.append(client.counter_readings_held_back)
    assert seen == [0, 1, 1, 2, 2]


async def test_a_confirmed_reset_does_not_let_the_next_drop_through(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.script(ENERGY, counters(2000), counters(5), counters(10), counters(7))
    await client.poll()
    for _ in range(3):
        await next_reading(client, device)
    assert values(client).total_pv_energy == 10


async def test_a_good_reading_makes_it_forget_the_false_one(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.script(
        ENERGY, counters(2000), counters(0), counters(2001), counters(0), counters(2002)
    )
    seen = []
    await client.poll()
    for _ in range(4):
        await next_reading(client, device)
        seen.append(values(client).total_pv_energy)
    assert seen == [2000, 2001, 2001, 2002]


async def test_a_rejected_read_confirms_nothing(
    client: SajAs1Client, device: FakeDevice
) -> None:
    rejected = ModbusResponseError(0x40)
    device.script(
        ENERGY, counters(2000), counters(0), rejected, rejected, counters(2001)
    )
    await client.poll()
    await next_reading(client, device)
    assert Bucket.LOW in (await next_reading(client, device)).failed
    assert values(client).total_pv_energy == 2000

    device.now += 30
    await client.poll()
    assert values(client).total_pv_energy == 2001


async def test_the_confirmation_waits_for_the_normal_interval(
    client: SajAs1Client, device: FakeDevice
) -> None:
    """A device that answers zeros while it starts could do so for a while."""
    device.script(ENERGY, counters(2000), counters(0))
    await client.poll()
    await next_reading(client, device)
    device.timeline.clear()

    for _ in range(9):
        device.now += 30
        await client.poll()
    assert f"{ENERGY:04X}" not in device.reads


async def test_the_first_reading_is_taken_as_it_is(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.script(ENERGY, counters(0))
    assert Bucket.LOW in (await client.poll()).refreshed
    assert values(client).total_pv_energy == 0


async def test_the_log_says_what_went_down_and_what_became_of_it(
    client: SajAs1Client, device: FakeDevice, caplog: pytest.LogCaptureFixture
) -> None:
    held_back = (
        "Energy counters went down (total_grid_import_energy from 2000.0 to 0.0 kWh)."
        " Keeping the previous values unless the next reading confirms it"
    )
    caplog.set_level(logging.INFO, logger=api.__name__)
    device.script(
        ENERGY,
        counters(2000),
        counters(2000, **{IMPORT: 0}),
        counters(2001),
        *[counters(3)] * 2,
    )
    await client.poll()
    await next_reading(client, device)
    assert [(r.levelname, r.message) for r in caplog.records] == [
        ("WARNING", held_back)
    ]

    caplog.clear()
    await next_reading(client, device)
    assert not caplog.records

    await next_reading(client, device)
    caplog.clear()
    await next_reading(client, device)
    assert [(r.levelname, r.message) for r in caplog.records] == [
        ("WARNING", "The energy counters did go down. Taking the new values")
    ]


async def test_the_energy_that_the_device_forgets_is_added_back(
    client: SajAs1Client, device: FakeDevice
) -> None:
    """What the real one does at midnight, after hours with the battery empty."""
    device.script(
        ENERGY,
        counters(2000, **{SOLAR: 1500}),
        counters(2000.03, **{SOLAR: 1500}),
        counters(1995, **{SOLAR: 1499.5}),
        counters(1995.03, **{SOLAR: 1499.5}),
        counters(1995.06, **{SOLAR: 1499.5}),
    )
    assert await readings(client, device, IMPORT) == [
        2000,
        2000.03,
        2000.03,
        2000.06,
        2000.09,
    ]
    assert values(client).total_pv_energy == 1500


async def test_what_is_forgotten_adds_up_night_after_night(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.script(
        ENERGY, *map(counters, (2000, 1998, 1998.5, 1999.5, 1996.5, 1997, 1998))
    )
    assert await readings(client, device, LOAD) == [
        2000,
        2000,
        2000.5,
        2001.5,
        2001.5,
        2002,
        2003,
    ]
    assert client.counter_memory is not None
    assert client.counter_memory.lost.total_load_energy == 5


@pytest.mark.parametrize(
    ("fallen", "shown"),
    [
        pytest.param(100, 200.1, id="forgotten"),
        pytest.param(99.99, 100.09, id="reset"),
    ],
)
async def test_a_drop_too_large_for_a_day_is_a_reset(
    client: SajAs1Client, device: FakeDevice, fallen: float, shown: float
) -> None:
    device.script(ENERGY, *map(counters, (200, fallen, round(fallen + 0.1, 2))))
    assert (await readings(client, device, IMPORT))[-1] == shown


async def test_a_reset_also_forgets_what_was_added(
    client: SajAs1Client, device: FakeDevice
) -> None:
    """The total has to be the one of the device again, except in what did not fall."""
    device.script(
        ENERGY,
        *map(counters, (2000, 1998, 1998)),
        *[counters(0, **{LOAD: 1998})] * 2,
    )
    assert await readings(client, device, IMPORT) == [2000, 2000, 2000, 2000, 0]
    assert values(client).total_load_energy == 2000


async def test_energy_that_comes_back_is_not_counted_twice(
    client: SajAs1Client, device: FakeDevice
) -> None:
    """Seen once on the real device, some hours after it had forgotten it."""
    device.script(
        ENERGY, *map(counters, (2000, 1998, 1998.1, 1991, 1991.02, 1998.2, 1998.3))
    )
    assert await readings(client, device, IMPORT) == [
        2000,
        2000,
        2000.1,
        2000.1,
        2000.12,
        2000.2,
        2000.3,
    ]


async def test_energy_only_comes_back_if_every_counter_gets_its_own(
    client: SajAs1Client, device: FakeDevice
) -> None:
    """Otherwise it is a lot of use in a short time, such as charging a car."""
    device.script(
        ENERGY,
        counters(2000),
        *[counters(1999.5, **{SOLAR: 1999.9})] * 2,
        counters(2000.2, **{SOLAR: 1999.9}),
    )
    assert (await readings(client, device, IMPORT))[-1] == 2000.7
    assert values(client).total_pv_energy == 2000


async def test_a_new_client_goes_on_with_what_was_added(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.script(ENERGY, *map(counters, (2000, 1998, 1998.1)))
    await readings(client, device, IMPORT)

    client = restarted(client, device)
    assert client.data.low is None
    device.script(ENERGY, *map(counters, (1998.2, 1998.3)))
    assert await readings(client, device, IMPORT) == [2000.2, 2000.3]


async def test_a_drop_between_two_clients_is_noticed(
    client: SajAs1Client, device: FakeDevice
) -> None:
    """The first reading waits for the next one, with nothing to show meanwhile."""
    device.script(ENERGY, counters(2000))
    await client.poll()

    client = restarted(client, device)
    device.script(ENERGY, *map(counters, (1998, 1998.1)))
    assert Bucket.LOW not in (await client.poll()).refreshed
    assert client.data.low is None
    await next_reading(client, device)
    assert set(asdict(values(client)).values()) == {2000.1}


async def test_the_memory_is_empty_until_the_counters_are_read(
    client: SajAs1Client, device: FakeDevice
) -> None:
    rejected = ModbusResponseError(0x40)
    device.script(ENERGY, rejected, rejected, counters(2000))
    await client.poll()
    assert client.counter_memory is None

    device.now += 30
    await client.poll()
    assert client.counter_memory == CounterMemory.starting_at(values(client))


async def test_what_happens_every_night_is_not_a_warning(
    client: SajAs1Client, device: FakeDevice, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=api.__name__)
    device.script(
        ENERGY,
        counters(2000),
        *[counters(2000, **{IMPORT: 1998})] * 2,
        counters(2000, **{IMPORT: 2000.1}),
    )
    await readings(client, device, IMPORT)
    went_down = (
        "Energy counters went down (total_grid_import_energy from 2000.0 to 1998.0"
        " kWh). Keeping the previous values unless the next reading confirms it"
    )
    added = (
        "The device has forgotten energy that it had counted. Adding it back"
        " (total_grid_import_energy: 2.0 kWh)"
    )
    returned = "The device has its forgotten energy again. No longer adding it"
    assert [(r.levelname, r.message) for r in caplog.records] == [
        ("INFO", went_down),
        ("INFO", added),
        ("INFO", returned),
    ]
