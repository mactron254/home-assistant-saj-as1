"""Tests for what the README says about another battery in the place of the old one."""

from datetime import datetime, timedelta
from typing import Any, Literal

from freezegun.api import FrozenDateTimeFactory
from modbus_connection import ModbusConnectionError
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.recorder.common import (
    async_wait_recording_done,
    do_adhoc_statistics,
    statistics_during_period,
)

from custom_components.saj_as1.const import CONF_UNIT_ID, DOMAIN
from homeassistant.components.recorder import Recorder
from homeassistant.config_entries import (
    SOURCE_USER,
    ConfigEntry,
    ConfigEntryDisabler,
    ConfigEntryState,
)
from homeassistant.const import CONF_HOST, CONF_PORT, STATE_OFF
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .aio3 import HOST, OTHER_SERIAL, PORT, SERIAL, UNIT_ID, FakeAio3
from .common import pass_polls, setup_entry, state_of
from .test_energy import FIVE_MINUTES, next_period

IMPORT = "sensor.saj_as1_total_grid_import_energy"
TOTAL_COUNTERS = (0x40C5, 0x40CD, 0x40D5, 0x40E5, 0x40F5, 0x40FD, 0x410D)


def replace_battery(aio3: FakeAio3, counted: float) -> None:
    """Put another battery at the same address, that has counted so many kWh."""
    aio3.become(OTHER_SERIAL)
    for address in TOTAL_COUNTERS:
        high, low = divmod(round(counted * 100), 0x10000)
        aio3.registers |= {address: high, address + 1: low}


async def add_battery(hass: HomeAssistant) -> ConfigEntry:
    """Add the battery that there is now, as the user does."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
        data={CONF_HOST: HOST, CONF_PORT: PORT, CONF_UNIT_ID: UNIT_ID},
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry: ConfigEntry = result["result"]
    assert entry.unique_id == OTHER_SERIAL
    return entry


def entity_ids(hass: HomeAssistant, entry: ConfigEntry) -> set[str]:
    """Return the entity IDs of an entry."""
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    return {entity.entity_id for entity in entities}


async def compile_statistics(hass: HomeAssistant, start: datetime) -> None:
    """Add what has been recorded since then to the statistics."""
    await async_wait_recording_done(hass)
    do_adhoc_statistics(hass, start=start)
    await async_wait_recording_done(hass)


def import_sums(
    hass: HomeAssistant, first: datetime, period: Literal["5minute", "hour"] = "5minute"
) -> list[tuple[Any, Any]]:
    """Return the state and the sum of the import counter in each period."""
    rows = statistics_during_period(
        hass, first, period=period, statistic_ids={IMPORT}, types={"state", "sum"}
    )[IMPORT]
    return [(row["state"], round(row["sum"], 2)) for row in rows]


@pytest.mark.parametrize(
    ("counted", "added"),
    [
        pytest.param(0, 0, id="new"),
        pytest.param(12, 12, id="almost-new"),
        pytest.param(900, 900, id="used"),
        # More than the old one: Home Assistant only sees the difference.
        pytest.param(4000, 1494, id="very-used"),
    ],
)
async def test_the_dashboard_goes_on_with_the_new_one(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    counted: float,
    added: float,
) -> None:
    """The old entry is deleted first, so the entities get the same IDs."""
    first = next_period()
    freezer.move_to(first)
    await setup_entry(hass, config_entry)
    await pass_polls(hass, freezer, 9)
    before = entity_ids(hass, config_entry)
    [old_device] = dr.async_entries_for_config_entry(
        dr.async_get(hass), config_entry.entry_id
    )
    await compile_statistics(hass, first)

    await hass.config_entries.async_remove(config_entry.entry_id)
    replace_battery(aio3, counted)
    freezer.move_to(first + FIVE_MINUTES)
    entry = await add_battery(hass)
    await pass_polls(hass, freezer, 9)
    await compile_statistics(hass, first + FIVE_MINUTES)

    assert entity_ids(hass, entry) == before
    assert import_sums(hass, first) == [(2506, 0), (counted, added)]
    # What names the device has to be told of the new one, and the switch turned on.
    [device] = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert device.id != old_device.id
    switch = hass.states.get("switch.saj_as1_allow_changes")
    assert switch
    assert switch.state == STATE_OFF


@pytest.mark.parametrize("disabled", [False, True])
async def test_the_old_one_is_kept(
    hass: HomeAssistant,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    disabled: bool,
) -> None:
    """The new entities have other IDs, also if the old entry is deleted later."""
    await setup_entry(hass, config_entry)
    before = entity_ids(hass, config_entry)
    if disabled:
        await hass.config_entries.async_set_disabled_by(
            config_entry.entry_id, ConfigEntryDisabler.USER
        )
    replace_battery(aio3, 12)
    entry = await add_battery(hass)
    assert entity_ids(hass, entry) == {f"{entity_id}_2" for entity_id in before}

    await hass.config_entries.async_remove(config_entry.entry_id)
    assert entity_ids(hass, entry) == {f"{entity_id}_2" for entity_id in before}


async def test_the_old_entry_does_not_load_with_the_new_battery(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """The serial number is only looked at when loading, and before a change."""
    await setup_entry(hass, config_entry)
    aio3.go_silent(ModbusConnectionError("refused"))
    await pass_polls(hass, freezer, 20)
    aio3.recover()
    replace_battery(aio3, 12)
    await pass_polls(hass, freezer, 25)
    # It reads the new one as if it were the old one.
    assert state_of(hass, "battery_power") == "-1500"
    assert state_of(hass, "total_grid_import_energy") == "12.0"

    with pytest.raises(HomeAssistantError) as error:
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": "select.saj_as1_battery_mode", "option": "backup"},
            blocking=True,
        )
    assert error.value.translation_key == "wrong_device"
    assert aio3.writes == []

    await hass.config_entries.async_reload(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert config_entry.error_reason_translation_key == "wrong_device"


async def test_only_a_module_is_replaced(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    """The serial number is the one of the device, so everything goes on."""
    await setup_entry(hass, config_entry)
    before = entity_ids(hass, config_entry)
    # Its health and its cycles.
    aio3.registers |= {0xA00D: 10000, 0xA011: 0}
    assert await hass.config_entries.async_reload(config_entry.entry_id)
    assert config_entry.unique_id == SERIAL
    assert entity_ids(hass, config_entry) == before
    assert state_of(hass, "total_grid_import_energy") == "2506.0"


@pytest.mark.parametrize(
    ("days", "last"),
    [
        # All that was missed comes at once.
        pytest.param(9, 34, id="nine-days"),
        # It starts again, which takes away all that there was before.
        pytest.param(12, 0, id="twelve-days"),
    ],
)
async def test_an_entity_that_comes_back(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    days: int,
    last: float,
) -> None:
    """Home Assistant keeps ten days of what it needs to go on with a counter.

    It is the same for the entities of the integration before this one. Each bar of the
    Energy dashboard is what the sum of an hour grows, and it can be below zero.
    """
    first = next_period()
    # An hour is added up when its last five minutes are over.
    first += (55 - first.minute) % 60 * timedelta(minutes=1)
    freezer.move_to(first)
    await setup_entry(hass, config_entry)
    await pass_polls(hass, freezer, 9)
    await compile_statistics(hass, first)
    aio3.registers[0x40FE] += 1000
    freezer.move_to(first + timedelta(hours=1))
    await pass_polls(hass, freezer, 9)
    await compile_statistics(hass, first + timedelta(hours=1))

    await hass.config_entries.async_unload(config_entry.entry_id)
    later = first + timedelta(days=days)
    freezer.move_to(later)
    await hass.services.async_call(
        "recorder", "purge", {"keep_days": 10}, blocking=True
    )
    await async_wait_recording_done(hass)
    aio3.registers[0x40FE] += 2400
    await hass.config_entries.async_setup(config_entry.entry_id)
    await pass_polls(hass, freezer, 5)
    await compile_statistics(hass, later)
    sums = import_sums(hass, first - timedelta(hours=1), "hour")
    assert sums == [(2506, 0), (2516, 10), (2540, last)]
