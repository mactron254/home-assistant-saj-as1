"""Tests for the capacity that is learned, as Home Assistant shows and keeps it."""

from typing import Any

from freezegun.api import FrozenDateTimeFactory
from modbus_connection import ModbusConnectionError
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.saj_as1.api import Bucket
from custom_components.saj_as1.const import DOMAIN
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant

from .aio3 import FakeAio3
from .common import pass_polls, setup_entry, state_of

KEY = f"{DOMAIN}.saj_as1_entry.capacity"
CAPACITY = "real_battery_capacity"
CHARGE = "charging_time_left"
DISCHARGE = "discharging_time_left"

BATTERY_POWER = 0x406D
LEVEL = 0x406F
CHARGED = 0x40CE
DISCHARGED = 0x40D6


async def go_to(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    level: int,
    energy: float,
) -> None:
    """Get to a level after so much energy has gone in, or out if negative."""
    aio3.registers[LEVEL] = level * 100
    aio3.registers[CHARGED if energy > 0 else DISCHARGED] += round(abs(energy) * 100)
    # The counters are read every ten polls.
    await pass_polls(hass, freezer, 10)


async def test_the_time_left_uses_what_has_been_learned(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """The device says 10.14 kWh, and gives four in the 80 % that it goes down."""
    aio3.registers[BATTERY_POWER] = 500
    await setup_entry(hass, config_entry)
    await go_to(hass, freezer, aio3, 100, 3)
    await go_to(hass, freezer, aio3, 60, -2)
    assert state_of(hass, CAPACITY) == STATE_UNKNOWN
    # 48 % of 10.14 kWh, down to the 12 % configured, at 500 W.
    assert state_of(hass, DISCHARGE) == "9.73"

    await go_to(hass, freezer, aio3, 20, -2)
    await go_to(hass, freezer, aio3, 62, 3)
    assert state_of(hass, CAPACITY) == "5.0"
    # 50 % of 5 kWh.
    assert state_of(hass, DISCHARGE) == "5.0"

    # The charge is not known yet, so it still is what the device says.
    aio3.registers[BATTERY_POWER] = 0x10000 - 1000
    await pass_polls(hass, freezer)
    assert state_of(hass, CHARGE) == "3.85"
    await go_to(hass, freezer, aio3, 100, 1.8)
    await go_to(hass, freezer, aio3, 90, -0.5)
    # 4.8 kWh were 80 %. It says 100 % for one that takes 6, and 10 % are left.
    aio3.registers[BATTERY_POWER] = 0x10000 - 1000
    await pass_polls(hass, freezer)
    assert state_of(hass, CHARGE) == "0.6"
    assert state_of(hass, CAPACITY) == "5.0"


async def test_a_restart_keeps_it(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    hass_storage: dict[str, Any],
) -> None:
    """Also what it has seen of the discharge in progress."""
    await setup_entry(hass, config_entry)
    await go_to(hass, freezer, aio3, 100, 3)
    await go_to(hass, freezer, aio3, 60, -2)
    assert await hass.config_entries.async_reload(config_entry.entry_id)
    await go_to(hass, freezer, aio3, 20, -2)
    await go_to(hass, freezer, aio3, 30, 1)
    assert state_of(hass, CAPACITY) == "5.0"

    assert await hass.config_entries.async_reload(config_entry.entry_id)
    assert state_of(hass, CAPACITY) == "5.0"
    assert hass_storage[KEY]["data"]["discharges"] == [5.0]

    assert await hass.config_entries.async_remove(config_entry.entry_id)
    assert KEY not in hass_storage


async def test_an_outage(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, config_entry)
    aio3.go_silent(ModbusConnectionError("refused"))
    await pass_polls(hass, freezer, 3)
    assert state_of(hass, CAPACITY) == STATE_UNAVAILABLE


@pytest.mark.parametrize("rejected", [Bucket.HIGH, Bucket.LOW])
async def test_nothing_is_kept_without_both_readings(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    hass_storage: dict[str, Any],
    rejected: Bucket,
) -> None:
    """The charge level and the counters are read apart."""
    aio3.reject(rejected)
    await setup_entry(hass, config_entry)
    await pass_polls(hass, freezer, 11)
    assert state_of(hass, CAPACITY) == STATE_UNKNOWN
    assert KEY not in hass_storage

    aio3.recover()
    await pass_polls(hass, freezer, 11)
    assert KEY in hass_storage
