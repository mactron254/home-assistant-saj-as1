"""Tests for setting up and unloading the integration."""

from collections.abc import Callable

from modbus_connection import ModbusConnectionError, ModbusTcpParams, ModbusTlsParams
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.saj_as1.api import Bucket
from custom_components.saj_as1.const import DOMAIN
from homeassistant.components.modbus import async_get_unit
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant

from .aio3 import HOST, OTHER_SERIAL, PORT, UNIT_ID, FakeAio3
from .common import setup_entry, state_of


async def test_setup_and_unload(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, config_entry)

    assert config_entry.state is ConfigEntryState.LOADED
    assert aio3.params == [ModbusTcpParams(host=HOST, port=PORT)]

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()

    assert not hass.config_entries.async_loaded_entries(DOMAIN)
    assert state_of(hass, "battery_power") == STATE_UNAVAILABLE
    assert not aio3.connections[0].connected


async def test_reload_opens_a_new_connection(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, config_entry)
    assert await hass.config_entries.async_reload(config_entry.entry_id)

    assert config_entry.state is ConfigEntryState.LOADED
    assert len(aio3.connections) == 2
    assert state_of(hass, "battery_power") == "-1500"


@pytest.mark.parametrize(
    ("break_device", "reason"),
    [
        (
            lambda aio3: aio3.go_silent(ModbusConnectionError("refused")),
            "Could not read the battery: identity (0x8F00, 29 reg.): refused",
        ),
        # The library adds when it would try again, but Home Assistant decides that.
        (
            lambda aio3: aio3.drop_link_at(Bucket.HIGH),
            (
                "Could not read the battery: battery_power (0x406D, 1 reg.):"
                " connection lost"
            ),
        ),
        (
            lambda aio3: aio3.reject(*Bucket),
            "The device answers, but rejects every SAJ AS1 register",
        ),
        (
            lambda aio3: aio3.become(OTHER_SERIAL),
            (
                "Another device answers at this address, not the battery of this"
                " entry. If the battery has a new address, reconfigure the entry"
            ),
        ),
    ],
)
async def test_setup_is_retried_and_says_why(
    hass: HomeAssistant,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    break_device: Callable[[FakeAio3], None],
    reason: str,
) -> None:
    break_device(aio3)
    await setup_entry(hass, config_entry)

    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert config_entry.reason == reason


async def test_setup_fails_if_the_connection_has_other_settings(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """One connection cannot serve two integrations with different settings."""
    other = MockConfigEntry(domain="other")
    other.add_to_hass(hass)
    async_get_unit(hass, other, ModbusTlsParams(host=HOST, port=PORT), UNIT_ID)
    await setup_entry(hass, config_entry)

    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    assert config_entry.reason is not None
    assert config_entry.reason.startswith(
        "Another integration is using the same host and port with different Modbus"
        " settings: Modbus device"
    )


async def test_an_entry_that_finds_another_battery_leaves_its_link_alone(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    """The new battery has an entry too, and both share the connection."""
    aio3.become(OTHER_SERIAL)
    new_battery = MockConfigEntry(
        domain=DOMAIN, unique_id=OTHER_SERIAL, data=dict(config_entry.data)
    )
    await setup_entry(hass, new_battery)
    await setup_entry(hass, config_entry)

    assert new_battery.state is ConfigEntryState.LOADED
    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert len(aio3.connections) == 1
    assert not aio3.connections[0].connected
