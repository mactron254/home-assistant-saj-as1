"""Tests for what the sensors show."""

import logging
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, snapshot_platform
from syrupy.assertion import SnapshotAssertion

from custom_components.saj_as1.diagnostics import async_get_config_entry_diagnostics
from homeassistant.const import STATE_UNKNOWN, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .aio3 import FakeAio3
from .common import setup_entry, state_of

ENABLED_BY_DEFAULT = {
    "allow_changes",
    "error",
    "battery_charge_power",
    "battery_discharge_power",
    "battery_power",
    "battery_soc",
    "battery_state",
    "charge_time_left",
    "discharge_time_left",
    "grid_export_power",
    "grid_import_power",
    "grid_power",
    "learned_capacity",
    "load_power",
    "pv_power",
    "today_battery_charge_energy",
    "today_battery_discharge_energy",
    "today_grid_export_energy",
    "today_grid_import_energy",
    "today_load_energy",
    "today_pv_energy",
    "total_battery_charge_energy",
    "total_battery_discharge_energy",
    "total_grid_export_energy",
    "total_grid_import_energy",
    "total_load_energy",
    "total_pv_energy",
    "user_mode",
    "warning",
}


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_all_sensors(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    freezer: FrozenDateTimeFactory,
    snapshot: SnapshotAssertion,
    config_entry: MockConfigEntry,
) -> None:
    # The sensors of the day show the date.
    freezer.move_to("2026-12-25T20:00:00Z")
    with patch("custom_components.saj_as1.PLATFORMS", [Platform.SENSOR]):
        await setup_entry(hass, config_entry)
    await snapshot_platform(hass, entity_registry, snapshot, config_entry.entry_id)


async def test_enabled_by_default(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    config_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, config_entry)

    entries = er.async_entries_for_config_entry(entity_registry, config_entry.entry_id)
    enabled = {entry.translation_key for entry in entries if not entry.disabled_by}
    assert enabled == ENABLED_BY_DEFAULT


async def test_power_of_the_house_is_not_the_one_of_the_device(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    """At night with the battery idle, the device says 0 W while the grid gives 120."""
    aio3.registers |= dict.fromkeys((0x406D, *range(0x4099, 0x40A6)), 0)
    aio3.registers[0x40A1] = 120
    await setup_entry(hass, config_entry)

    assert state_of(hass, "load_power") == "120"
    diagnostics = await async_get_config_entry_diagnostics(hass, config_entry)
    assert diagnostics["last_values"]["high"]["reported_load_power"] == 0


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_undocumented_user_mode_is_unknown(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    aio3.registers[0x3371] = 9
    await setup_entry(hass, config_entry)

    assert state_of(hass, "user_mode") == STATE_UNKNOWN


@pytest.mark.parametrize(
    ("raw", "state"),
    [(0, "initializing"), (1, "waiting"), (5, "fault"), (10, STATE_UNKNOWN)],
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_working_mode(
    hass: HomeAssistant,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
    raw: int,
    state: str,
) -> None:
    """One that SAJ does not list is unknown, not an error, and leaves a trace."""
    aio3.registers[0x4004] = raw
    await setup_entry(hass, config_entry)

    assert state_of(hass, "working_mode") == state
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    diagnostics = await async_get_config_entry_diagnostics(hass, config_entry)
    assert diagnostics["last_values"]["medium"]["working_mode"] == raw


@pytest.mark.parametrize(
    ("power", "state"),
    [
        (-1500, "charging"),
        (-30, "charging"),
        (-29, "idle"),
        (0, "idle"),
        (29, "idle"),
        (30, "discharging"),
        (2500, "discharging"),
    ],
)
async def test_battery_state(
    hass: HomeAssistant,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    power: int,
    state: str,
) -> None:
    aio3.registers[0x406D] = power & 0xFFFF
    await setup_entry(hass, config_entry)
    assert state_of(hass, "battery_state") == state
