"""Tests for recognizing the battery by its serial number."""

import logging
from unittest.mock import AsyncMock, Mock, patch

from freezegun.api import FrozenDateTimeFactory
from modbus_connection import ModbusConnectionError
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.saj_as1.api import Bucket, ReadPolicy
from custom_components.saj_as1.api.registers import IDENTITY_BLOCK
from custom_components.saj_as1.const import DOMAIN
from custom_components.saj_as1.identity import RECONNECT_PAUSE
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .aio3 import OTHER_SERIAL, PRODUCT_CODE, SERIAL, FakeAio3
from .common import is_loaded, pass_polls, retry_setup, setup_entry, state_of


def unique_ids(entity_registry: er.EntityRegistry, entry: MockConfigEntry) -> set[str]:
    """Return what the unique IDs of the entities of an entry start with."""
    return {
        entity.unique_id.partition("_battery_power")[0]
        for entity in er.async_entries_for_config_entry(entity_registry, entry.entry_id)
        if entity.unique_id.endswith("_battery_power")
    }


async def test_the_device_is_the_battery(
    hass: HomeAssistant,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
    config_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, config_entry)

    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, SERIAL), config_entry.entry_id
    )
    assert device is not None
    assert (device.manufacturer, device.model) == ("SAJ", "AS1")
    assert device.serial_number == SERIAL
    assert (device.sw_version, device.hw_version) == ("1.002", "2.002")
    assert unique_ids(entity_registry, config_entry) == {SERIAL}


@pytest.mark.parametrize("serial", [None, SERIAL])
async def test_an_entry_without_serial_number_is_its_own_identity(
    hass: HomeAssistant,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
    aio3: FakeAio3,
    unidentified_entry: MockConfigEntry,
    serial: str | None,
) -> None:
    """Even if the battery says one later. Otherwise the entities would be new ones."""
    aio3.become(serial)
    await setup_entry(hass, unidentified_entry)

    assert unidentified_entry.state is ConfigEntryState.LOADED
    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, unidentified_entry.entry_id), unidentified_entry.entry_id
    )
    assert device is not None
    assert device.serial_number is None
    assert (device.sw_version, device.hw_version) == ("1.002", "2.002")
    assert unique_ids(entity_registry, unidentified_entry) == {
        unidentified_entry.entry_id
    }


@pytest.mark.parametrize(
    ("serial", "device_type"),
    [(OTHER_SERIAL, 0x0052), (SERIAL, 0x0051), (None, 0x0051)],
)
async def test_another_device_is_not_read(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    serial: str | None,
    device_type: int,
) -> None:
    aio3.become(serial, device_type)
    await setup_entry(hass, config_entry)

    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert config_entry.error_reason_translation_key == "wrong_device"
    assert aio3.requests == 1
    assert not aio3.connections[0].connected
    assert not er.async_entries_for_config_entry(entity_registry, config_entry.entry_id)

    # The router gives the address back.
    aio3.become(SERIAL)
    await retry_setup(hass, freezer)
    assert is_loaded(config_entry)


async def test_a_rejected_identity_does_not_block_the_setup(
    hass: HomeAssistant,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, config_entry)
    aio3.reject(IDENTITY_BLOCK)
    assert await hass.config_entries.async_reload(config_entry.entry_id)

    assert config_entry.state is ConfigEntryState.LOADED
    assert state_of(hass, "battery_power") == "-1500"
    assert unique_ids(entity_registry, config_entry) == {SERIAL}
    # What was known about the device is kept.
    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, SERIAL), config_entry.entry_id
    )
    assert device is not None
    assert device.serial_number == SERIAL
    assert (device.sw_version, device.hw_version) == ("1.002", "2.002")


async def test_a_missing_serial_number_does_not_block_the_setup(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    aio3.become(None)
    await setup_entry(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED
    assert unique_ids(entity_registry, config_entry) == {SERIAL}


async def test_setup_is_retried_if_the_link_breaks_after_the_identity(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    aio3.drop_link_at(Bucket.HIGH)
    await setup_entry(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert config_entry.error_reason_translation_key == "communication_error"

    aio3.recover()
    await retry_setup(hass, freezer)
    assert is_loaded(config_entry)


@pytest.mark.parametrize("rejected", [False, True])
async def test_the_device_gets_the_pauses_it_was_tested_with(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry, rejected: bool
) -> None:
    """Between two blocks of a link, or between two links after a rejection."""
    if rejected:
        aio3.reject(IDENTITY_BLOCK)
    sleep = AsyncMock()
    module = "custom_components.saj_as1.identity"
    with (
        patch(f"{module}.asyncio", Mock(sleep=sleep)),
        patch(
            f"{module}.ReadPolicy",
            lambda **policy: ReadPolicy(**policy, exception_retry_delay=0),
        ),
        patch(f"{module}.RECONNECT_PAUSE", RECONNECT_PAUSE),
    ):
        await setup_entry(hass, config_entry)
    sleep.assert_awaited_once_with(1.5 if rejected else 0.3)


async def test_the_serial_number_is_never_logged(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Not even with every log at debug level, whatever fails."""
    caplog.set_level(logging.DEBUG)
    await setup_entry(hass, config_entry)
    aio3.go_silent(ModbusConnectionError("refused"))
    await pass_polls(hass, freezer, 3)
    aio3.recover()
    aio3.reject(IDENTITY_BLOCK)
    assert await hass.config_entries.async_reload(config_entry.entry_id)
    aio3.recover()
    aio3.become(OTHER_SERIAL)
    await hass.config_entries.async_reload(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY

    assert "Another device answers at this address" in caplog.text
    for secret in (SERIAL, OTHER_SERIAL, PRODUCT_CODE):
        assert secret not in caplog.text
        assert secret not in str(config_entry.reason)
