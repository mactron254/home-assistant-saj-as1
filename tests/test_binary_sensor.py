"""Tests for the sensors that tell of errors and warnings."""

import json
from pathlib import Path
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, snapshot_platform
from syrupy.assertion import SnapshotAssertion

from custom_components.saj_as1.api import Bucket
from custom_components.saj_as1.api.faults import (
    INVERTER_ERRORS,
    INVERTER_WARNINGS,
    MODULE_ERRORS,
    MODULE_WARNINGS,
)
from custom_components.saj_as1.diagnostics import async_get_config_entry_diagnostics
from homeassistant.const import (
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .aio3 import FakeAio3
from .common import pass_polls, setup_entry

ERROR = "binary_sensor.saj_as1_error"
WARNING = "binary_sensor.saj_as1_warning"

TRANSLATIONS = (
    Path(__file__).parent.parent / "custom_components" / "saj_as1" / "translations"
)


def shown(hass: HomeAssistant, entity_id: str) -> tuple[str, list[str] | None]:
    """Return the state and the causes of one of the sensors."""
    state = hass.states.get(entity_id)
    assert state is not None
    causes = state.attributes.get("causes")
    return state.state, None if causes is None else list(causes)


async def test_all_binary_sensors(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
    config_entry: MockConfigEntry,
) -> None:
    with patch("custom_components.saj_as1.PLATFORMS", [Platform.BINARY_SENSOR]):
        await setup_entry(hass, config_entry)
    await snapshot_platform(hass, entity_registry, snapshot, config_entry.entry_id)


async def test_an_error_appears_and_clears(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, config_entry)
    assert shown(hass, ERROR) == (STATE_OFF, [])

    aio3.registers[0x4008] = 1 << 8  # code 9
    aio3.registers[0xA004] = 1 << 9  # second module
    await pass_polls(hass, freezer, 2)
    assert shown(hass, ERROR) == (
        STATE_ON,
        ["battery_voltage_high", "module_short_circuit"],
    )
    assert shown(hass, WARNING) == (STATE_OFF, [])

    aio3.registers[0x4008] = 0
    await pass_polls(hass, freezer, 2)
    assert shown(hass, ERROR) == (STATE_ON, ["module_short_circuit"])

    aio3.registers[0xA004] = 0
    await pass_polls(hass, freezer, 2)
    assert shown(hass, ERROR) == (STATE_OFF, [])


async def test_a_warning_is_not_an_error(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, config_entry)
    aio3.registers[0x4005] = 1 << 10  # code 91
    await pass_polls(hass, freezer, 2)
    assert shown(hass, WARNING) == (STATE_ON, ["meter_communication_lost"])
    assert shown(hass, ERROR) == (STATE_OFF, [])

    aio3.registers[0x4005] = 0
    await pass_polls(hass, freezer, 2)
    assert shown(hass, WARNING) == (STATE_OFF, [])


async def test_what_is_not_understood_is_only_in_the_diagnostics(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    """A reserved bit, and the two words whose meaning is not known."""
    aio3.registers[0x400C] = 1 << 4  # code 37
    aio3.registers[0x400A] = 1
    aio3.registers[0x400E] = 2
    await setup_entry(hass, config_entry)

    assert shown(hass, ERROR) == shown(hass, WARNING) == (STATE_OFF, [])
    diagnostics = await async_get_config_entry_diagnostics(hass, config_entry)
    values = diagnostics["last_values"]["medium"]
    assert values["slave_faults"] == 16
    assert (values["master_faults_2"], values["slave_faults_2"]) == (1, 2)


async def test_without_recent_values_there_is_no_all_clear(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, config_entry)
    aio3.reject(Bucket.MEDIUM)
    await pass_polls(hass, freezer, 6)

    assert shown(hass, ERROR) == shown(hass, WARNING) == (STATE_UNAVAILABLE, None)


@pytest.mark.parametrize("language", ["en", "es"])
def test_every_cause_has_a_text(language: str) -> None:
    text = (TRANSLATIONS / f"{language}.json").read_text(encoding="utf-8")
    entities = json.loads(text)["entity"]["binary_sensor"]
    translated = {
        key: set(entity["state_attributes"]["causes"]["state"])
        for key, entity in entities.items()
    }
    assert translated == {
        "error": {*INVERTER_ERRORS.values(), *MODULE_ERRORS.values()},
        "warning": {*INVERTER_WARNINGS.values(), *MODULE_WARNINGS.values()},
    }
