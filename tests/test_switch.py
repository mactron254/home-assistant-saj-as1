"""Tests for the switch that lets Home Assistant change the battery."""

from typing import Any
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
from modbus_connection import ModbusConnectionError
import pytest
from pytest_homeassistant.common import MockConfigEntry, snapshot_platform
from pytest_homeassistant.typing import WebSocketGenerator
from syrupy.assertion import SnapshotAssertion

from custom_components.saj_as1.const import DOMAIN
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er

from .aio3 import FakeAio3
from .common import pass_polls, setup_entry

SWITCH = "switch.saj_as1_allow_changes"


async def turn(hass: HomeAssistant, action: str) -> None:
    """Turn the switch on or off."""
    await hass.services.async_call(
        SWITCH_DOMAIN, action, {ATTR_ENTITY_ID: SWITCH}, blocking=True
    )


def switch(hass: HomeAssistant) -> str:
    """Return the state of the switch."""
    state = hass.states.get(SWITCH)
    assert state
    return state.state


async def test_the_switch(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
    config_entry: MockConfigEntry,
) -> None:
    with patch("custom_components.saj_as1.PLATFORMS", [Platform.SWITCH]):
        await setup_entry(hass, config_entry)
    await snapshot_platform(hass, entity_registry, snapshot, config_entry.entry_id)


@pytest.mark.parametrize("updated", [False, True])
@pytest.mark.parametrize(
    ("domain", "action", "data"),
    [
        (
            "select",
            "select_option",
            {"entity_id": "select.saj_as1_battery_mode", "option": "backup"},
        ),
        (DOMAIN, "set_slot", {"type": "charge", "slot": 1, "power": 300}),
        (DOMAIN, "set_slots", {"charge": []}),
    ],
)
async def test_nothing_changes_until_the_user_allows_it(
    hass: HomeAssistant,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    updated: bool,
    domain: str,
    action: str,
    data: dict[str, Any],
) -> None:
    """In a new entry, and in one of a version that did not have the switch."""
    if updated:
        config_entry.add_to_hass(hass)
        hass.config_entries.async_update_entry(config_entry, options={})
        await hass.config_entries.async_setup(config_entry.entry_id)
        entry_id = config_entry.entry_id
    else:
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}, data=dict(config_entry.data)
        )
        entry_id = result["result"].entry_id
    await hass.async_block_till_done()
    assert switch(hass) == STATE_OFF

    requests = aio3.requests
    with pytest.raises(ServiceValidationError) as error:
        await hass.services.async_call(domain, action, data, blocking=True)
    assert error.value.translation_key == "changes_not_allowed"
    assert (aio3.requests, aio3.writes) == (requests, [])

    await turn(hass, SERVICE_TURN_ON)
    assert switch(hass) == STATE_ON
    await hass.services.async_call(domain, action, data, blocking=True)
    assert len(aio3.writes) == 1

    # It is remembered.
    assert await hass.config_entries.async_reload(entry_id)
    assert switch(hass) == STATE_ON
    await turn(hass, SERVICE_TURN_OFF)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(domain, action, data, blocking=True)
    assert await hass.config_entries.async_reload(entry_id)
    assert switch(hass) == STATE_OFF


async def test_the_slots_can_be_read_anyway(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, config_entry)
    await turn(hass, SERVICE_TURN_OFF)
    response = await hass.services.async_call(
        DOMAIN, "get_slots", {}, blocking=True, return_response=True
    )
    assert response
    assert response["mode"] == "self_use"


async def test_it_does_not_need_the_battery(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, config_entry)
    connections = len(aio3.connections)
    aio3.go_silent(ModbusConnectionError("refused"))
    await pass_polls(hass, freezer, 3)
    await turn(hass, SERVICE_TURN_OFF)
    assert switch(hass) == STATE_OFF
    # Nor does it load the entry again.
    assert len(aio3.connections) == connections


async def test_the_card_knows(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, config_entry)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "saj_as1/subscribe"})
    assert (await client.receive_json())["success"]
    now = (await client.receive_json())["event"]
    assert now["allowed"] is True

    await turn(hass, SERVICE_TURN_OFF)
    assert (await client.receive_json())["event"] == now | {"allowed": False}
    await client.send_json_auto_id(
        {"type": "saj_as1/save", "base": now, "mode": "backup"}
    )
    answer = await client.receive_json()
    assert answer["error"]["translation_key"] == "changes_not_allowed"
    assert aio3.writes == []
