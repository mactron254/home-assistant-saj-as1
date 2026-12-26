"""Tests that the sensors work in the Energy dashboard."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from functools import partial
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from modbus_connection import ModbusConnectionError
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_test_home_assistant
from pytest_homeassistant.components.recorder.common import (
    async_wait_recording_done,
    do_adhoc_statistics,
    get_start_time,
    statistics_during_period,
)
from pytest_homeassistant.typing import (
    MockHAClientWebSocket,
    RecorderInstanceContextManager,
    WebSocketGenerator,
)

from custom_components.saj_as1.api import Bucket
from custom_components.saj_as1.const import DOMAIN
from homeassistant.components.recorder import Recorder
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.loader import DATA_CUSTOM_COMPONENTS
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from .aio3 import OTHER_SERIAL, FakeAio3
from .common import pass_polls, setup_entry

# Every slot of the dashboard that this battery can fill.
PREFERENCES: dict[str, Any] = {
    "energy_sources": [
        {
            "type": "grid",
            "stat_energy_from": "sensor.saj_as1_total_grid_import_energy",
            "stat_energy_to": "sensor.saj_as1_total_grid_export_energy",
            "power_config": {"stat_rate": "sensor.saj_as1_grid_power"},
        },
        {
            "type": "solar",
            "stat_energy_from": "sensor.saj_as1_total_solar_energy",
            "stat_rate": "sensor.saj_as1_solar_power",
            "config_entry_solar_forecast": None,
        },
        {
            "type": "battery",
            "stat_energy_from": "sensor.saj_as1_total_battery_discharge_energy",
            "stat_energy_to": "sensor.saj_as1_total_battery_charge_energy",
            "power_config": {"stat_rate": "sensor.saj_as1_battery_power"},
            "stat_soc": "sensor.saj_as1_battery_state_of_charge",
        },
        {
            "type": "home",
            "stat_energy_to": "sensor.saj_as1_total_load_energy",
            "stat_rate": "sensor.saj_as1_load_power",
        },
    ],
    "device_consumption": [],
}


FIVE_MINUTES = timedelta(minutes=5)


def next_period() -> datetime:
    """Return when the next statistics period starts.

    Always ahead, because access tokens are not valid before they are issued.
    """
    return get_start_time(dt_util.utcnow()) + FIVE_MINUTES


async def record_statistics(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, *entries: MockConfigEntry
) -> None:
    """Set up entries and compile statistics, which the validation wants to see."""
    start = next_period()
    freezer.move_to(start)
    for entry in entries:
        await setup_entry(hass, entry)
    await pass_polls(hass, freezer)
    await async_wait_recording_done(hass)
    do_adhoc_statistics(hass, start=start)
    await async_wait_recording_done(hass)


async def import_statistics(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    entry: MockConfigEntry,
    readings: list[tuple[int, int]],
) -> list[tuple[Any, Any]]:
    """Return the state and the sum of the import counter after each reading.

    The counters are read once in each period of the statistics.
    """
    counter = "sensor.saj_as1_total_grid_import_energy"
    first = next_period()
    for index, reading in enumerate(readings):
        aio3.registers[0x40FD], aio3.registers[0x40FE] = reading
        start = first + index * FIVE_MINUTES
        if index:
            await pass_polls(hass, freezer)
        else:
            freezer.move_to(start)
            await setup_entry(hass, entry)
        await pass_polls(hass, freezer, 9)
        await async_wait_recording_done(hass)
        do_adhoc_statistics(hass, start=start)
        await async_wait_recording_done(hass)
    rows = statistics_during_period(
        hass, first, period="5minute", statistic_ids={counter}, types={"state", "sum"}
    )[counter]
    return [(row["state"], round(row["sum"], 2)) for row in rows]


async def save_and_validate(
    client: MockHAClientWebSocket, preferences: dict[str, Any]
) -> dict[str, Any]:
    """Save the preferences as the dashboard does, and return what is wrong."""
    await client.send_json_auto_id({"type": "energy/save_prefs", **preferences})
    response = await client.receive_json()
    assert response["success"], response

    await client.send_json_auto_id({"type": "energy/validate"})
    response = await client.receive_json()
    assert response["success"], response
    result: dict[str, Any] = response["result"]
    return result


async def test_energy_dashboard_validates(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    freezer: FrozenDateTimeFactory,
    config_entry: MockConfigEntry,
) -> None:
    """Fill the dashboard as a user would, and run Home Assistant's own validation."""
    assert await async_setup_component(hass, "energy", {})
    await record_statistics(hass, freezer, config_entry)
    client = await hass_ws_client(hass)
    assert await save_and_validate(client, PREFERENCES) == {
        "energy_sources": [[], [], [], []],
        "device_consumption": [],
        "device_consumption_gas": [],
        "device_consumption_water": [],
    }

    # The validation above says nothing about the state of charge.
    await client.send_json_auto_id({"type": "recorder/list_statistic_ids"})
    response = await client.receive_json()
    units = {
        statistic["statistic_id"]: statistic["statistics_unit_of_measurement"]
        for statistic in response["result"]
    }
    assert units["sensor.saj_as1_battery_state_of_charge"] == "%"


async def test_two_batteries_on_one_grid_connection_validate(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    freezer: FrozenDateTimeFactory,
    network: dict[str, FakeAio3],
    config_entry: MockConfigEntry,
) -> None:
    """As the README says: two battery sources, and the grid of the first one."""
    assert await async_setup_component(hass, "energy", {})
    host = "second-aio3.example"
    network[host] = FakeAio3()
    network[host].become(OTHER_SERIAL)
    second_entry = MockConfigEntry(
        domain=DOMAIN,
        title="SAJ AS1 (0002)",
        unique_id=OTHER_SERIAL,
        data={**config_entry.data, CONF_HOST: host},
    )
    await record_statistics(hass, freezer, config_entry, second_entry)

    second_battery = {
        "type": "battery",
        "stat_energy_from": "sensor.saj_as1_total_battery_discharge_energy_2",
        "stat_energy_to": "sensor.saj_as1_total_battery_charge_energy_2",
        "power_config": {"stat_rate": "sensor.saj_as1_battery_power_2"},
        "stat_soc": "sensor.saj_as1_battery_state_of_charge_2",
    }
    sources = [*PREFERENCES["energy_sources"], second_battery]
    client = await hass_ws_client(hass)
    result = await save_and_validate(client, {**PREFERENCES, "energy_sources": sources})
    assert result["energy_sources"] == [[], [], [], [], []]


async def test_an_outage_and_a_restart_do_not_add_the_lifetime_total(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """The dashboard adds up increases, so a counter that restarts at 0 ruins it."""
    counter = "sensor.saj_as1_total_grid_import_energy"
    first = next_period()
    freezer.move_to(first)
    await setup_entry(hass, config_entry)
    await pass_polls(hass, freezer, 10)
    await async_wait_recording_done(hass)
    do_adhoc_statistics(hass, start=first)

    aio3.go_silent(ModbusConnectionError("refused"))
    await pass_polls(hass, freezer, 3)
    aio3.recover()
    aio3.reject(Bucket.LOW)
    assert await hass.config_entries.async_reload(config_entry.entry_id)
    await pass_polls(hass, freezer)
    aio3.recover()
    aio3.registers[0x40FE] += 50  # half a kWh more
    await pass_polls(hass, freezer, 6)
    await async_wait_recording_done(hass)
    do_adhoc_statistics(hass, start=first + FIVE_MINUTES)
    await async_wait_recording_done(hass)

    statistics = statistics_during_period(
        hass, first, period="5minute", statistic_ids={counter}, types={"state", "sum"}
    )
    assert [(row["state"], row["sum"]) for row in statistics[counter]] == [
        (2506.0, 0.0),
        (2506.5, 0.5),
    ]


@pytest.mark.parametrize(
    "false_value",
    [
        pytest.param((0, 0), id="zero"),
        pytest.param((0, 0xD2E8), id="high-word-lost"),
    ],
)
async def test_a_false_reading_does_not_add_the_lifetime_total(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    false_value: tuple[int, int],
) -> None:
    """One reading of the counters is wrong, and the next one is good again."""
    good = aio3.registers[0x40FD], aio3.registers[0x40FE]
    rows = await import_statistics(
        hass,
        freezer,
        aio3,
        config_entry,
        [good, false_value, (good[0], good[1] + 50), (good[0], good[1] + 70)],
    )
    assert rows == [(2506.0, 0.0), (2506.0, 0.0), (2506.5, 0.5), (2506.7, 0.7)]


async def test_a_real_reset_keeps_adding_up(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    good = aio3.registers[0x40FD], aio3.registers[0x40FE]
    rows = await import_statistics(
        hass, freezer, aio3, config_entry, [good, (0, 0), (0, 30), (0, 50)]
    )
    assert rows == [(2506.0, 0.0), (2506.0, 0.0), (0.3, 0.3), (0.5, 0.5)]


async def test_energy_that_the_device_forgets_is_not_taken_away(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """Every midnight, the real device goes back by what it did not save."""
    high, low = aio3.registers[0x40FD], aio3.registers[0x40FE]
    rows = await import_statistics(
        hass,
        freezer,
        aio3,
        config_entry,
        [(high, low + change) for change in (0, 3, -500, -497, -494)],
    )
    assert rows == [
        (2506.0, 0.0),
        (2506.03, 0.03),
        (2506.03, 0.03),
        (2506.06, 0.06),
        (2506.09, 0.09),
    ]


@pytest.mark.parametrize("persistent_database", [True])
async def test_a_restart_only_adds_what_was_missed(
    async_test_recorder: RecorderInstanceContextManager,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """Home Assistant runs twice on the same database, an hour apart.

    The counters grow meanwhile, and are rejected at first after the restart.
    """
    counter = "sensor.saj_as1_total_grid_import_energy"

    @asynccontextmanager
    async def home_assistant(start: datetime) -> AsyncGenerator[HomeAssistant]:
        """Run Home Assistant for five minutes, and stop it without unloading."""
        freezer.move_to(start)
        async with async_test_home_assistant() as hass, async_test_recorder(hass):
            # What the hass fixture does to let custom integrations load.
            hass.data.pop(DATA_CUSTOM_COMPONENTS)
            entry = MockConfigEntry(
                domain=DOMAIN,
                title=config_entry.title,
                unique_id=config_entry.unique_id,
                data=dict(config_entry.data),
            )
            await setup_entry(hass, entry)
            yield hass
            await async_wait_recording_done(hass)
            do_adhoc_statistics(hass, start=start)
            await async_wait_recording_done(hass)
            await hass.async_stop()

    first = next_period()
    async with home_assistant(first) as hass:
        await pass_polls(hass, freezer, 8)

    second = first + timedelta(hours=1)
    aio3.registers[0x40FE] += 50  # half a kWh more
    aio3.reject(Bucket.LOW)
    async with home_assistant(second) as hass:
        await pass_polls(hass, freezer, 2)
        aio3.recover()
        await pass_polls(hass, freezer, 4)

    async with async_test_home_assistant() as hass, async_test_recorder(hass) as db:
        statistics = await db.async_add_executor_job(
            partial(
                statistics_during_period,
                hass,
                first,
                period="5minute",
                statistic_ids={counter},
                types={"state", "sum"},
            )
        )
        await hass.async_stop()
    assert [(row["state"], row["sum"]) for row in statistics[counter]] == [
        (2506.0, 0.0),
        (2506.5, 0.5),
    ]
