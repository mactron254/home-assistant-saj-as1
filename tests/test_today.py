"""Tests for the energy of the day: midnights, restarts and what is stored."""

from datetime import datetime, timedelta
from itertools import pairwise
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from modbus_connection import ModbusConnectionError
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.recorder.common import (
    async_wait_recording_done,
    do_adhoc_statistics,
    statistics_during_period,
)

from custom_components.saj_as1.api import Bucket
from custom_components.saj_as1.const import DOMAIN
from homeassistant.components.recorder import Recorder
from homeassistant.components.sensor import ATTR_LAST_RESET
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .aio3 import FakeAio3
from .common import pass_polls, setup_entry, state_of

LOAD = "load_energy_today"
IMPORT = "grid_import_energy_today"
TOTAL_LOAD = "total_load_energy"
TODAY = {
    "solar_energy_today": "9.1",
    "battery_charge_energy_today": "3.2",
    "battery_discharge_energy_today": "2.3",
    LOAD: "10.4",
    "grid_export_energy_today": "1.5",
    IMPORT: "4.7",
}
"""What the device has counted today when the tests start."""

LOAD_COUNTER = 0x40E6
"""Low word of the lifetime counter of the house."""

KEY = f"{DOMAIN}.saj_as1_entry"
FIVE_MINUTES = timedelta(minutes=5)


@pytest.fixture
async def before_midnight(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> datetime:
    """Go to 23:50 in Madrid. Return the midnight that comes."""
    await hass.config.async_set_time_zone("Europe/Madrid")
    midnight = dt_util.start_of_local_day(dt_util.now() + timedelta(days=2))
    freezer.move_to(midnight - timedelta(minutes=10))
    return midnight


def last_reset(hass: HomeAssistant, key: str) -> datetime:
    """Return when the day of a sensor started."""
    state = hass.states.get(f"sensor.saj_as1_{key}")
    assert state is not None
    reset = dt_util.parse_datetime(state.attributes[ATTR_LAST_RESET])
    assert reset is not None
    return reset


async def test_the_first_day_starts_with_what_the_device_has_counted(
    hass: HomeAssistant,
    before_midnight: datetime,
    config_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, config_entry)
    assert {key: state_of(hass, key) for key in TODAY} == TODAY
    assert {last_reset(hass, key) for key in TODAY} == {
        before_midnight - timedelta(days=1)
    }


async def test_every_sensor_starts_again_at_midnight(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    before_midnight: datetime,
    config_entry: MockConfigEntry,
) -> None:
    """In the first poll of the day, without waiting for the counters to be read."""
    await setup_entry(hass, config_entry)
    # The last poll of the day is at 23:59:30.
    await pass_polls(hass, freezer, 19)
    assert {key: state_of(hass, key) for key in TODAY} == TODAY

    aio3.reject(Bucket.LOW)
    await pass_polls(hass, freezer)
    assert dt_util.now() == before_midnight
    assert {state_of(hass, key) for key in TODAY} == {"0.0"}
    assert {last_reset(hass, key) for key in TODAY} == {before_midnight}
    assert state_of(hass, TOTAL_LOAD) == "9004.0"

    aio3.recover()
    aio3.registers[LOAD_COUNTER] += 3
    await pass_polls(hass, freezer)
    assert state_of(hass, LOAD) == "0.03"
    assert state_of(hass, IMPORT) == "0.0"


@pytest.mark.usefixtures("before_midnight")
async def test_a_reload_goes_on_with_the_day(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, config_entry)
    await pass_polls(hass, freezer, 40)
    aio3.registers[LOAD_COUNTER] += 25
    assert await hass.config_entries.async_reload(config_entry.entry_id)
    # The daily counter of the device still has the 10.4 of the day before.
    assert state_of(hass, LOAD) == "0.25"


@pytest.mark.usefixtures("before_midnight")
async def test_a_night_with_home_assistant_off(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """What was used before midnight does not count for the new day."""
    await setup_entry(hass, config_entry)
    assert await hass.config_entries.async_unload(config_entry.entry_id)

    freezer.tick(timedelta(hours=8))
    aio3.registers[LOAD_COUNTER] += 250
    aio3.registers[0x40E0] = 240
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert state_of(hass, LOAD) == "2.4"
    assert state_of(hass, TOTAL_LOAD) == "9006.5"


@pytest.mark.usefixtures("before_midnight")
async def test_without_readings_there_is_no_energy_of_the_day_either(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """Not a 0 that would look like a day without using anything."""
    await setup_entry(hass, config_entry)
    aio3.go_silent(ModbusConnectionError("refused"))
    await pass_polls(hass, freezer, 40)
    assert {state_of(hass, key) for key in TODAY} == {STATE_UNAVAILABLE}


async def test_the_file_of_the_first_version_still_works(
    hass: HomeAssistant,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    hass_storage: dict[str, Any],
) -> None:
    """It has nothing about the day. This is what 0.1.0 wrote, to the letter."""
    reading = {
        "total_pv_energy": 10000.5,
        "total_battery_charge_energy": 2001.5,
        "total_battery_discharge_energy": 1802.5,
        "total_load_energy": 9003.5,
        "total_grid_export_energy": 3004.5,
        "total_grid_import_energy": 2505.5,
        "total_grid_consumption_energy": 2406.5,
    }
    lost = dict.fromkeys(reading, 0.0) | {"total_load_energy": 2.42}
    hass_storage[KEY] = {
        "version": 1,
        "minor_version": 1,
        "key": KEY,
        "data": {"last_reading": reading, "lost": lost, "last_drop": lost},
    }
    await setup_entry(hass, config_entry)
    assert state_of(hass, TOTAL_LOAD) == "9006.42"
    assert {key: state_of(hass, key) for key in TODAY} == TODAY

    # And 0.1.0 can read it again, because it only accepts these names.
    stored = hass_storage[KEY]["data"]
    assert stored.keys() == {"last_reading", "lost", "last_drop"}
    assert all(values.keys() == reading.keys() for values in stored.values())


@pytest.mark.usefixtures("aio3")
async def test_the_file_of_the_day_is_deleted_with_the_entry(
    hass: HomeAssistant, config_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    await setup_entry(hass, config_entry)
    assert f"{KEY}.day" in hass_storage
    assert await hass.config_entries.async_remove(config_entry.entry_id)
    assert not [key for key in hass_storage if key.startswith(DOMAIN)]


async def test_the_statistics_add_up_over_a_midnight_and_a_restart(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    before_midnight: datetime,
    config_entry: MockConfigEntry,
) -> None:
    """An hour around midnight, in which the device forgets 3 kWh as it does.

    The sum of the day has to grow like the one of the total, and never go down.
    """
    ids = {f"sensor.saj_as1_{LOAD}", f"sensor.saj_as1_{TOTAL_LOAD}"}
    first = dt_util.as_utc(before_midnight) - timedelta(minutes=30)
    freezer.move_to(first)
    await setup_entry(hass, config_entry)
    for period in range(12):
        start = first + period * FIVE_MINUTES
        if start == before_midnight:
            aio3.registers[LOAD_COUNTER] -= 300
        if period == 9:
            assert await hass.config_entries.async_reload(config_entry.entry_id)
        aio3.registers[LOAD_COUNTER] += 10
        await pass_polls(hass, freezer, 10)
        await async_wait_recording_done(hass)
        do_adhoc_statistics(hass, start=start)
        await async_wait_recording_done(hass)

    rows = statistics_during_period(
        hass, first, period="5minute", statistic_ids=ids, types={"sum", "state"}
    )
    day, total = (
        [row["sum"] for row in rows[f"sensor.saj_as1_{key}"]]
        for key in (LOAD, TOTAL_LOAD)
    )
    assert len(day) == len(total) == 12
    assert all(after >= before for before, after in pairwise(day))
    assert day == pytest.approx(total)
    assert day[-1] == pytest.approx(1.0, abs=0.11)
    # Half an hour of the new day.
    assert float(state_of(hass, LOAD)) == pytest.approx(0.5, abs=0.11)


async def test_a_day_with_more_use_than_the_last_one_is_counted_whole(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    before_midnight: datetime,
    config_entry: MockConfigEntry,
) -> None:
    """Home Assistant was off at midnight, so the statistics never see a lower value.

    They only know that it is another day because of the time of the last reset.
    """
    sensor = f"sensor.saj_as1_{LOAD}"
    first = dt_util.as_utc(before_midnight) - timedelta(minutes=30)
    second = first + timedelta(hours=20)
    for start, used_that_day in ((first, 1040), (second, 1200)):
        freezer.move_to(start)
        aio3.registers[0x40E0] = used_that_day
        await setup_entry(hass, config_entry)
        await pass_polls(hass, freezer)
        await async_wait_recording_done(hass)
        do_adhoc_statistics(hass, start=start)
        await async_wait_recording_done(hass)
        assert await hass.config_entries.async_unload(config_entry.entry_id)

    rows = statistics_during_period(
        hass, first, period="5minute", statistic_ids={sensor}, types={"sum", "state"}
    )
    assert [(row["state"], row["sum"]) for row in rows[sensor]] == [
        (10.4, 0.0),
        (12.0, 12.0),
    ]
