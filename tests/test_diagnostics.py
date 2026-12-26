"""Tests for diagnostics."""

from http import HTTPStatus
import json
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from modbus_connection import ModbusConnectionError
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.diagnostics import (
    get_diagnostics_for_config_entry,
)
from pytest_homeassistant.typing import ClientSessionGenerator
from syrupy.assertion import SnapshotAssertion

from custom_components.saj_as1.api import Bucket
from custom_components.saj_as1.api.registers import IDENTITY_BLOCK
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from .aio3 import HOST, PRODUCT_CODE, SERIAL, FakeAio3
from .common import pass_polls, setup_entry


async def test_diagnostics(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    snapshot: SnapshotAssertion,
) -> None:
    aio3.reject(Bucket.CONFIG)
    await setup_entry(hass, config_entry)
    freezer.tick(12)

    assert (
        await get_diagnostics_for_config_entry(hass, hass_client, config_entry)
        == snapshot
    )


async def test_a_counter_reading_held_back_leaves_a_trace(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, config_entry)
    aio3.registers.update({0x40FD: 0, 0x40FE: 0})
    await pass_polls(hass, freezer, 10)

    diagnostics: dict[str, Any] = await get_diagnostics_for_config_entry(
        hass, hass_client, config_entry
    )
    assert diagnostics["counter_readings_held_back"] == 1
    assert diagnostics["last_values"]["low"]["total_grid_import_energy"] == 2506
    # Not a fresh reading, and not a failed one either.
    assert diagnostics["seconds_since_last_read"]["low"] == 300
    assert diagnostics["failed_reads"] == {}


async def test_the_energy_that_the_device_has_forgotten_is_there(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """The totals of the device are those of the entities without it."""
    await setup_entry(hass, config_entry)
    aio3.registers[0x40FE] -= 500
    await pass_polls(hass, freezer, 20)

    diagnostics: dict[str, Any] = await get_diagnostics_for_config_entry(
        hass, hass_client, config_entry
    )
    lost = diagnostics["energy_lost_by_the_device"]
    assert lost.pop("total_grid_import_energy") == 5
    assert not any(lost.values())
    assert diagnostics["last_values"]["low"]["total_grid_import_energy"] == 2506


async def test_private_data_is_never_included(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """The whole file is checked, because Home Assistant adds data of its own.

    The text of a connection error names the host.
    """
    assert await async_setup_component(hass, "diagnostics", {})
    await setup_entry(hass, config_entry)
    aio3.go_silent(ModbusConnectionError(f"could not connect to {HOST}:502"))
    await pass_polls(hass, freezer, 3)

    diagnostics = await get_diagnostics_for_config_entry(
        hass, hass_client, config_entry
    )
    assert isinstance(diagnostics, dict)
    assert diagnostics["last_error"] == "UpdateFailedUnreachable"
    assert diagnostics["consecutive_connection_failures"] == 3

    client = await hass_client()
    response = await client.get(
        f"/api/diagnostics/config_entry/{config_entry.entry_id}"
    )
    assert response.status == HTTPStatus.OK
    file = await response.text()
    assert json.loads(file)["data"] == diagnostics
    for secret in (HOST, SERIAL, PRODUCT_CODE):
        assert secret not in file


async def test_without_identity(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    aio3: FakeAio3,
    unidentified_entry: MockConfigEntry,
) -> None:
    aio3.reject(IDENTITY_BLOCK)
    await setup_entry(hass, unidentified_entry)
    diagnostics = await get_diagnostics_for_config_entry(
        hass, hass_client, unidentified_entry
    )
    assert isinstance(diagnostics, dict)
    assert diagnostics["identity"] is None
    assert diagnostics["identified_by_serial_number"] is False
