"""Tests for the mode of the battery, and for what happens around any change."""

import asyncio
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
from modbus_connection import (
    ModbusConnectionError,
    ModbusExceptionError,
    ModbusProtocolError,
)
import pytest
from pytest_homeassistant.common import MockConfigEntry, snapshot_platform
from syrupy.assertion import SnapshotAssertion

from custom_components.saj_as1.api import Bucket
from custom_components.saj_as1.api.registers import IDENTITY_BLOCK
from homeassistant.components.select import (
    ATTR_OPTION,
    ATTR_OPTIONS,
    SERVICE_SELECT_OPTION,
)
from homeassistant.components.select import (
    DOMAIN as SELECT_DOMAIN,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er

from .aio3 import OTHER_SERIAL, FakeAio3
from .common import pass_polls, setup_entry, state_of

MODE = "select.saj_as1_battery_mode"
USER_MODE = 0x3371


async def select(hass: HomeAssistant, option: str) -> None:
    """Choose a mode, as the user would."""
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: MODE, ATTR_OPTION: option},
        blocking=True,
    )


def mode(hass: HomeAssistant) -> str:
    """Return the state of the select."""
    state = hass.states.get(MODE)
    assert state
    return state.state


async def test_the_select(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
    config_entry: MockConfigEntry,
) -> None:
    with patch("custom_components.saj_as1.PLATFORMS", [Platform.SELECT]):
        await setup_entry(hass, config_entry)
    await snapshot_platform(hass, entity_registry, snapshot, config_entry.entry_id)


@pytest.mark.parametrize(
    ("option", "value"), [("self_use", 1), ("time_of_use", 2), ("backup", 3)]
)
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_changing_the_mode(
    hass: HomeAssistant,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    option: str,
    value: int,
) -> None:
    aio3.registers[USER_MODE] = 3 if value == 1 else 1
    await setup_entry(hass, config_entry)

    await select(hass, option)

    assert aio3.writes == [(USER_MODE, value)]
    # Without waiting for a poll, and in the sensor too.
    assert mode(hass) == state_of(hass, "user_mode") == option


async def test_manual_maintenance_is_shown_but_not_offered(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    offered = ["self_use", "time_of_use", "backup"]
    aio3.registers[USER_MODE] = 4
    await setup_entry(hass, config_entry)
    state = hass.states.get(MODE)
    assert state
    assert state.state == "manual"
    assert state.attributes[ATTR_OPTIONS] == [*offered, "manual"]

    await select(hass, "manual")
    assert aio3.writes == []

    await select(hass, "self_use")
    state = hass.states.get(MODE)
    assert state
    assert state.attributes[ATTR_OPTIONS] == offered
    with pytest.raises(ServiceValidationError) as error:
        await select(hass, "manual")
    assert error.value.translation_key == "not_valid_option"
    assert aio3.writes == [(USER_MODE, 1)]


async def test_manual_maintenance_cannot_be_put_back(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    """It is still on the list, because nobody has seen that the battery left it."""
    aio3.registers[USER_MODE] = 4
    await setup_entry(hass, config_entry)
    aio3.registers[USER_MODE] = 1

    with pytest.raises(ServiceValidationError) as error:
        await select(hass, "manual")
    assert error.value.translation_key == "mode_not_available"
    assert aio3.writes == []
    assert mode(hass) == "self_use"


async def test_a_mode_that_is_not_known(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    aio3.registers[USER_MODE] = 9
    await setup_entry(hass, config_entry)
    assert mode(hass) == STATE_UNKNOWN
    await select(hass, "backup")
    assert mode(hass) == "backup"


# When it goes wrong


async def test_the_battery_rejects_it(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    async def reject(address: int) -> None:
        raise ModbusExceptionError.from_code(address >> 8)

    await setup_entry(hass, config_entry)
    aio3.before_write = reject
    with pytest.raises(HomeAssistantError) as error:
        await select(hass, "backup")
    assert error.value.translation_key == "change_rejected"
    assert aio3.writes == [(USER_MODE, 3)] * 3
    assert mode(hass) == "self_use"


async def test_the_battery_does_not_keep_it(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, config_entry)
    aio3.forgets = {USER_MODE}
    with pytest.raises(HomeAssistantError) as error:
        await select(hass, "backup")
    assert error.value.translation_key == "change_not_confirmed"
    assert aio3.writes == [(USER_MODE, 3)]
    assert mode(hass) == "self_use"


async def test_an_odd_answer_is_checked_by_reading(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    """The AIO3 sends odd codes, so its answer to a write may not be an exact copy."""

    async def answer_oddly(address: int) -> None:
        aio3.registers[address] = 3
        raise ModbusProtocolError("not the same")

    await setup_entry(hass, config_entry)
    aio3.before_write = answer_oddly
    await select(hass, "backup")
    assert aio3.writes == [(USER_MODE, 3)]
    assert mode(hass) == "backup"


async def test_no_connection(
    hass: HomeAssistant,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The user reads plain words, and the details are in the log."""
    await setup_entry(hass, config_entry)
    aio3.go_silent(ModbusConnectionError("nobody there"))
    with pytest.raises(HomeAssistantError) as error:
        await select(hass, "backup")
    assert error.value.translation_key == "change_not_started"
    assert "nobody there" not in str(error.value)
    assert "nobody there" in caplog.text
    assert aio3.writes == []
    assert mode(hass) == "self_use"


async def test_the_battery_refuses_to_say_which_one_it_is(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, config_entry)
    aio3.reject(IDENTITY_BLOCK)
    with pytest.raises(HomeAssistantError) as error:
        await select(hass, "backup")
    assert error.value.translation_key == "change_not_started"
    assert aio3.writes == []


@pytest.mark.parametrize(
    ("serial", "device_type"), [(OTHER_SERIAL, 0x0052), (None, 0x0023)]
)
async def test_another_device_has_taken_the_address(
    hass: HomeAssistant,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    serial: str | None,
    device_type: int,
) -> None:
    await setup_entry(hass, config_entry)
    aio3.become(serial, device_type)
    with pytest.raises(HomeAssistantError) as error:
        await select(hass, "backup")
    assert error.value.translation_key == "wrong_device"
    assert aio3.writes == []


async def test_the_connection_is_lost_halfway(
    hass: HomeAssistant,
    aio3: FakeAio3,
    freezer: FrozenDateTimeFactory,
    config_entry: MockConfigEntry,
) -> None:
    """Nobody knows which mode the battery is in until it says so."""

    async def take_it_and_die(address: int) -> None:
        aio3.registers[address] = 3
        aio3.go_silent(ModbusConnectionError("gone"))

    await setup_entry(hass, config_entry)
    aio3.before_write = take_it_and_die
    with pytest.raises(HomeAssistantError) as error:
        await select(hass, "backup")
    assert error.value.translation_key == "change_interrupted"
    assert mode(hass) == STATE_UNAVAILABLE
    # Only what has to do with the settings.
    assert state_of(hass, "battery_power") == "-1500"

    aio3.recover()
    await pass_polls(hass, freezer)
    assert mode(hass) == "backup"


# At the same time as something else


async def test_a_poll_waits(
    hass: HomeAssistant,
    aio3: FakeAio3,
    freezer: FrozenDateTimeFactory,
    config_entry: MockConfigEntry,
) -> None:
    writing, go_on = asyncio.Event(), asyncio.Event()

    async def wait(_address: int) -> None:
        writing.set()
        await go_on.wait()

    await setup_entry(hass, config_entry)
    aio3.before_write = wait
    aio3.registers[0x406D] = 800
    change = hass.async_create_task(select(hass, "backup"))
    async with asyncio.timeout(5):
        await writing.wait()
    requests = aio3.requests

    freezer.tick(35)
    poll = hass.async_create_task(config_entry.runtime_data.async_refresh())
    for _ in range(20):
        await asyncio.sleep(0)
    assert not poll.done()
    assert aio3.requests == requests

    go_on.set()
    async with asyncio.timeout(5):
        await change
        await poll
    assert mode(hass) == "backup"
    assert state_of(hass, "battery_power") == "800"


async def test_whoever_asked_stops_waiting(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    """An automation that starts again cancels its call. The change goes on."""
    writing, go_on = asyncio.Event(), asyncio.Event()

    async def wait(_address: int) -> None:
        writing.set()
        await go_on.wait()

    await setup_entry(hass, config_entry)
    aio3.before_write = wait
    call = asyncio.create_task(select(hass, "backup"))
    async with asyncio.timeout(5):
        await writing.wait()
    call.cancel()
    with pytest.raises(asyncio.CancelledError):
        await call
    go_on.set()
    await hass.async_block_till_done()
    assert mode(hass) == "backup"


async def test_unloading_waits_for_the_change(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    writing, go_on = asyncio.Event(), asyncio.Event()

    async def wait(_address: int) -> None:
        writing.set()
        await go_on.wait()

    await setup_entry(hass, config_entry)
    aio3.before_write = wait
    change = hass.async_create_task(select(hass, "backup"))
    async with asyncio.timeout(5):
        await writing.wait()
    unload = hass.async_create_task(
        hass.config_entries.async_unload(config_entry.entry_id)
    )
    for _ in range(20):
        await asyncio.sleep(0)
    assert config_entry.state is ConfigEntryState.UNLOAD_IN_PROGRESS

    go_on.set()
    async with asyncio.timeout(5):
        await change
        assert await unload
    assert aio3.registers[USER_MODE] == 3


async def test_the_settings_are_read_again_soon(
    hass: HomeAssistant,
    aio3: FakeAio3,
    freezer: FrozenDateTimeFactory,
    config_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, config_entry)
    await select(hass, "backup")
    aio3.registers[USER_MODE] = 2
    await pass_polls(hass, freezer)
    assert mode(hass) == "time_of_use"


async def test_the_settings_are_not_read_for_a_while(
    hass: HomeAssistant,
    aio3: FakeAio3,
    freezer: FrozenDateTimeFactory,
    config_entry: MockConfigEntry,
) -> None:
    """A change also brings them back, without waiting for a poll."""
    await setup_entry(hass, config_entry)
    aio3.reject(Bucket.CONFIG)
    await pass_polls(hass, freezer, 30)
    assert mode(hass) == STATE_UNAVAILABLE
    aio3.recover()
    await config_entry.runtime_data.async_change_settings(
        lambda current: current, with_slots=False
    )
    assert mode(hass) == "self_use"
