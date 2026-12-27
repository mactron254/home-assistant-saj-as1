"""Tests for what the dashboard card asks for."""

from collections.abc import Generator
from typing import Any
from unittest.mock import Mock, patch

from aiohttp import web
from freezegun.api import FrozenDateTimeFactory
from modbus_connection import ModbusConnectionError, ModbusExceptionError
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import MockHAClientWebSocket, WebSocketGenerator

from custom_components.saj_as1.const import CONF_ALLOW_CHANGES, CONF_UNIT_ID, DOMAIN
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component

from .aio3 import OTHER_SERIAL, PORT, UNIT_ID, FakeAio3
from .common import pass_polls, setup_entry
from .test_services import CHARGE_1, DISCHARGE_1

NOW = {
    "available": True,
    "allowed": True,
    "mode": "self_use",
    "charge": [CHARGE_1],
    "discharge": [DISCHARGE_1],
}
CHARGE_2 = CHARGE_1 | {"slot": 2, "start": "13:00", "end": "14:00", "days": ["sat"]}


@pytest.fixture
async def client(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    config_entry: MockConfigEntry,
) -> MockHAClientWebSocket:
    """Return a client of a Home Assistant with the battery."""
    await setup_entry(hass, config_entry)
    return await hass_ws_client(hass)


@pytest.fixture(autouse=True)
def no_heartbeat() -> Generator[None]:
    """Keep the connections open while the tests move the clock."""

    def response(*, heartbeat: float, **kwargs: Any) -> web.WebSocketResponse:
        return web.WebSocketResponse(**kwargs)

    with patch(
        "homeassistant.components.websocket_api.http.web",
        Mock(wraps=web, WebSocketResponse=response),
    ):
        yield


async def subscribe(client: MockHAClientWebSocket, **data: Any) -> Any:
    """Subscribe, and return the first event or the error."""
    await client.send_json_auto_id({"type": "saj_as1/subscribe", **data})
    result = await client.receive_json()
    if not result["success"]:
        return result["error"]
    return (await client.receive_json())["event"]


async def save(client: MockHAClientWebSocket, **data: Any) -> dict[str, Any]:
    """Save, and return the answer. Events may come before it."""
    await client.send_json_auto_id({"type": "saj_as1/save", "base": NOW, **data})
    while (answer := await client.receive_json())["type"] != "result":
        pass
    return dict(answer)


async def test_following_a_battery(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    client: MockHAClientWebSocket,
) -> None:
    """Only what changes is sent, not every poll."""
    assert await subscribe(client) == NOW
    await pass_polls(hass, freezer, 11)
    aio3.registers[0x3371] = 2
    await pass_polls(hass, freezer, 10)
    assert (await client.receive_json())["event"] == NOW | {"mode": "time_of_use"}


async def test_a_battery_that_goes_and_comes_back(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    client: MockHAClientWebSocket,
    config_entry: MockConfigEntry,
) -> None:
    await subscribe(client)
    aio3.go_silent(ModbusConnectionError("gone"))
    await pass_polls(hass, freezer, 4)
    assert (await client.receive_json())["event"] == {"available": False}
    aio3.recover()
    await pass_polls(hass, freezer, 4)
    assert (await client.receive_json())["event"] == NOW

    await hass.config_entries.async_unload(config_entry.entry_id)
    assert (await client.receive_json())["event"] == {"available": False}
    await hass.config_entries.async_setup(config_entry.entry_id)
    assert (await client.receive_json())["event"] == NOW
    # It follows the new coordinator, and no longer the old one.
    aio3.registers[0x3371] = 3
    await pass_polls(hass, freezer, 11)
    assert (await client.receive_json())["event"] == NOW | {"mode": "backup"}

    await client.send_json_auto_id({"type": "unsubscribe_events", "subscription": 1})
    assert (await client.receive_json())["success"]
    await hass.config_entries.async_unload(config_entry.entry_id)
    assert await subscribe(client) == {"available": False}


async def test_slots_that_cannot_be_read(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    client: MockHAClientWebSocket,
) -> None:
    async def reject(address: int) -> None:
        if address in (0x3604, 0x3606):
            raise ModbusExceptionError.from_code(address >> 8)

    aio3.before_read = reject
    await pass_polls(hass, freezer, 20)
    nothing = NOW | {"charge": None, "discharge": None}
    assert await subscribe(client) == nothing
    answer = await save(client, base=nothing, mode="backup")
    assert answer["success"]
    answer = await save(client, base=nothing, charge=[])
    assert answer["error"]["translation_key"] == "slots_not_readable"


async def test_saving_everything_at_once(
    hass: HomeAssistant, aio3: FakeAio3, client: MockHAClientWebSocket
) -> None:
    await subscribe(client)
    new = {
        "mode": "time_of_use",
        "charge": [CHARGE_1, CHARGE_2],
        "discharge": [],
    }
    answer = await save(client, **new)
    assert answer["success"]
    # In a single event, with the mode as the last thing to be written.
    assert aio3.writes[-1] == (0x3371, 2)
    assert await subscribe(client) == NOW | new


@pytest.mark.parametrize(
    ("part", "changed", "changes"),
    [
        ("mode", {0x3371: 3}, {"mode": "time_of_use"}),
        ("charge", {0x3608: 0x7F0A}, {"charge": []}),
        ("discharge", {0x3605: 0}, {"mode": "backup", "discharge": [DISCHARGE_1]}),
    ],
)
async def test_the_app_changed_it_meanwhile(
    aio3: FakeAio3,
    client: MockHAClientWebSocket,
    part: str,
    changed: dict[int, int],
    changes: dict[str, Any],
) -> None:
    """The user gets to see what there is now before replacing it."""
    aio3.registers |= changed
    await client.send_json_auto_id({"type": "saj_as1/subscribe"})
    assert (await client.receive_json())["success"]
    assert (await client.receive_json())["event"] == NOW

    await client.send_json_auto_id({"type": "saj_as1/save", "base": NOW, **changes})
    now = (await client.receive_json())["event"]
    assert [key for key in NOW if NOW[key] != now[key]] == [part]
    answer = await client.receive_json()
    assert answer["error"]["translation_domain"] == DOMAIN
    assert answer["error"]["translation_key"] == "changed_meanwhile"
    assert aio3.writes == []

    assert (await save(client, base=now, **changes))["success"]
    assert aio3.writes


async def test_the_app_changed_something_else(
    aio3: FakeAio3, client: MockHAClientWebSocket
) -> None:
    """What the user has not touched does not get in the way, and stays."""
    aio3.registers |= {0x3371: 3, 0x3605: 0}
    assert (await save(client, charge=[]))["success"]
    assert aio3.writes == [(0x3604, 0)]


async def test_errors_say_what_is_wrong(
    aio3: FakeAio3, client: MockHAClientWebSocket
) -> None:
    clash = CHARGE_1 | {"slot": 2}
    error = (await save(client, charge=[CHARGE_1, clash]))["error"]
    assert error["translation_key"] == "charge_slots_overlap"
    assert error["translation_placeholders"] == {"slot": "2", "other": "1"}
    assert (await save(client, mode="manual"))["error"]["code"] == "invalid_format"
    assert aio3.writes == []


async def test_a_user_who_can_only_look(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    hass_read_only_access_token: str,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, config_entry)
    client = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await save(client, mode="backup"))["error"]["code"] == "unauthorized"
    assert aio3.writes == []


async def test_which_battery(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    device_registry: dr.DeviceRegistry,
    network: dict[str, FakeAio3],
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    assert await async_setup_component(hass, DOMAIN, {})
    client = await hass_ws_client(hass)
    error = await subscribe(client)
    assert error["translation_key"] == "battery_not_found"

    await setup_entry(hass, config_entry)
    second = network["second.example"] = FakeAio3()
    second.become(OTHER_SERIAL)
    second.registers[0x3371] = 3
    second_entry = MockConfigEntry(
        domain=DOMAIN,
        title="Second",
        unique_id=OTHER_SERIAL,
        data={CONF_HOST: "second.example", CONF_PORT: PORT, CONF_UNIT_ID: UNIT_ID},
        options={CONF_ALLOW_CHANGES: True},
    )
    await setup_entry(hass, second_entry)
    [device] = dr.async_entries_for_config_entry(device_registry, second_entry.entry_id)

    assert (await subscribe(client))["translation_key"] == "several_batteries"
    error = await subscribe(client, device_id="?")
    assert error["translation_key"] == "battery_not_found"
    now = await subscribe(client, device_id=device.id)
    assert now["mode"] == "backup"
    answer = await save(client, device_id=device.id, base=now, mode="self_use")
    assert answer["success"]
    assert second.writes == [(0x3371, 1)]
    assert aio3.writes == []

    await hass.config_entries.async_unload(second_entry.entry_id)
    answer = await save(client, device_id=device.id, base=now, mode="backup")
    assert answer["error"]["translation_key"] == "settings_not_read"
