"""Tests for the powers of one direction, and for the time left."""

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.saj_as1.api import Bucket
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant

from .aio3 import FakeAio3
from .common import pass_polls, setup_entry, state_of

BATTERY_POWER = 0x406D
GRID_POWER = 0x40A1
CHARGE = "charging_time_left"
DISCHARGE = "discharging_time_left"


@pytest.mark.parametrize(
    ("watts", "forward", "backward"),
    [(1200, "1200", "0"), (0, "0", "0"), (-1200, "0", "1200")],
)
async def test_each_direction_has_its_own_power(
    hass: HomeAssistant,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    watts: int,
    forward: str,
    backward: str,
) -> None:
    aio3.registers[BATTERY_POWER] = aio3.registers[GRID_POWER] = watts & 0xFFFF
    await setup_entry(hass, config_entry)

    assert state_of(hass, "battery_discharge_power") == forward
    assert state_of(hass, "battery_charge_power") == backward
    assert state_of(hass, "grid_import_power") == forward
    assert state_of(hass, "grid_export_power") == backward
    # The signed ones are still there.
    assert state_of(hass, "battery_power") == state_of(hass, "grid_power") == str(watts)


async def test_the_time_left_follows_the_battery(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """Two modules at 99 % of their capacity are 10.14 kWh, and 64 % are left."""
    await setup_entry(hass, config_entry)
    # 36 % at 1500 W.
    assert (state_of(hass, CHARGE), state_of(hass, DISCHARGE)) == (
        "2.43",
        STATE_UNKNOWN,
    )

    aio3.registers[BATTERY_POWER] = 500
    await pass_polls(hass, freezer)
    # 52 %, down to the 12 % configured, at 500 W.
    assert (state_of(hass, CHARGE), state_of(hass, DISCHARGE)) == (
        STATE_UNKNOWN,
        "10.54",
    )

    # Twice the power does not halve the time at once.
    aio3.registers[BATTERY_POWER] = 1000
    await pass_polls(hass, freezer)
    assert state_of(hass, DISCHARGE) == "7.03"

    aio3.registers[BATTERY_POWER] = 0
    await pass_polls(hass, freezer)
    assert state_of(hass, CHARGE) == state_of(hass, DISCHARGE) == STATE_UNKNOWN


async def test_without_the_settings_only_the_charge_is_known(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """The minimum charge is one of them."""
    aio3.reject(Bucket.CONFIG)
    await setup_entry(hass, config_entry)
    assert state_of(hass, CHARGE) == "2.43"

    aio3.registers[BATTERY_POWER] = 500
    await pass_polls(hass, freezer)
    assert state_of(hass, DISCHARGE) == STATE_UNKNOWN


@pytest.mark.parametrize("bucket", [Bucket.HIGH, Bucket.MEDIUM])
async def test_without_power_or_capacity_the_time_left_is_unavailable(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry, bucket: Bucket
) -> None:
    aio3.reject(bucket)
    await setup_entry(hass, config_entry)
    assert state_of(hass, CHARGE) == state_of(hass, DISCHARGE) == STATE_UNAVAILABLE
