"""Tests for what is kept between restarts: the energy that the device forgets."""

from typing import Any

from freezegun.api import FrozenDateTimeFactory
from modbus_connection import ModbusConnectionError
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.saj_as1.api import Bucket
from custom_components.saj_as1.const import DOMAIN
from homeassistant.const import CONF_HOST, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant

from .aio3 import OTHER_SERIAL, FakeAio3
from .common import pass_polls, setup_entry, state_of

IMPORT = "total_grid_import_energy"
KEY = f"{DOMAIN}.saj_as1_entry"


async def forget(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, aio3: FakeAio3
) -> None:
    """Take 5 kWh from the counter of the device, and let it be confirmed."""
    aio3.registers[0x40FE] -= 500
    await pass_polls(hass, freezer, 20)


async def test_a_reload_keeps_the_energy_that_the_device_has_forgotten(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, config_entry)
    await forget(hass, freezer, aio3)
    assert state_of(hass, IMPORT) == "2506.0"

    aio3.registers[0x40FE] += 10
    assert await hass.config_entries.async_reload(config_entry.entry_id)
    assert state_of(hass, IMPORT) == "2506.1"


async def test_a_drop_while_home_assistant_is_off_is_noticed(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """The entity waits for the reading that confirms it. The others do not."""
    await setup_entry(hass, config_entry)
    assert await hass.config_entries.async_unload(config_entry.entry_id)

    aio3.registers[0x40FE] -= 500
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert state_of(hass, IMPORT) == STATE_UNAVAILABLE
    assert state_of(hass, "grid_power") == "-700"

    aio3.registers[0x40FE] += 3
    await pass_polls(hass, freezer, 10)
    assert state_of(hass, IMPORT) == "2506.03"


async def test_it_is_only_written_when_the_counters_are_read(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    hass_storage: dict[str, Any],
) -> None:
    aio3.reject(Bucket.LOW)
    await setup_entry(hass, config_entry)
    assert KEY not in hass_storage

    aio3.recover()
    await pass_polls(hass, freezer)
    written = hass_storage.pop(KEY)
    assert written["data"]["last_reading"][IMPORT] == 2506

    await pass_polls(hass, freezer, 9)
    assert KEY not in hass_storage
    await pass_polls(hass, freezer)
    assert KEY in hass_storage


async def test_an_outage_leaves_it_as_it_was(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    hass_storage: dict[str, Any],
) -> None:
    await setup_entry(hass, config_entry)
    await forget(hass, freezer, aio3)
    before = hass_storage[KEY]["data"]

    aio3.go_silent(ModbusConnectionError("refused"))
    await pass_polls(hass, freezer, 20)
    assert state_of(hass, IMPORT) == STATE_UNAVAILABLE
    assert hass_storage[KEY]["data"] == before


@pytest.mark.usefixtures("aio3")
async def test_it_is_deleted_with_the_entry(
    hass: HomeAssistant, config_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    await setup_entry(hass, config_entry)
    assert KEY in hass_storage
    assert await hass.config_entries.async_remove(config_entry.entry_id)
    assert KEY not in hass_storage


async def test_each_battery_has_its_own(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    network: dict[str, FakeAio3],
    config_entry: MockConfigEntry,
) -> None:
    host = "second-aio3.example"
    network[host] = FakeAio3()
    network[host].become(OTHER_SERIAL)
    second = MockConfigEntry(
        domain=DOMAIN,
        title="SAJ AS1 (0002)",
        unique_id=OTHER_SERIAL,
        data={**config_entry.data, CONF_HOST: host},
    )
    await setup_entry(hass, config_entry)
    await setup_entry(hass, second)
    await forget(hass, freezer, aio3)
    network[host].registers[0x40FE] += 10

    for entry in (config_entry, second):
        assert await hass.config_entries.async_reload(entry.entry_id)
    assert state_of(hass, IMPORT) == "2506.0"
    assert state_of(hass, f"{IMPORT}_2") == "2506.1"
