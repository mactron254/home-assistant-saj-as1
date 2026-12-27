"""Tests for a home with two batteries, each behind an AIO3 in its own subnet."""

from freezegun.api import FrozenDateTimeFactory
from modbus_connection import ModbusConnectionError, ModbusTcpParams
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.saj_as1.const import CONF_UNIT_ID, DOMAIN
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PORT, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .aio3 import OTHER_SERIAL, PORT, SERIAL, UNIT_ID, FakeAio3
from .common import is_loaded, pass_polls, retry_setup, setup_entry

# From the ranges reserved for documentation.
FIRST_HOST = "192.0.2.10"
SECOND_HOST = "198.51.100.10"
NEW_HOST = "203.0.113.10"

FIRST_POWER = "sensor.saj_as1_battery_power"
SECOND_POWER = "sensor.saj_as1_battery_power_2"


def entry_data(host: str) -> dict[str, str | int]:
    """Return what the user enters for a battery."""
    return {CONF_HOST: host, CONF_PORT: PORT, CONF_UNIT_ID: UNIT_ID}


def power(hass: HomeAssistant, entity_id: str) -> str:
    """Return the state of a battery power sensor."""
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state.state


async def add_battery(hass: HomeAssistant, host: str) -> ConfigFlowResult:
    """Go through the config flow."""
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], entry_data(host)
    )
    await hass.async_block_till_done()
    return result


@pytest.fixture
def first(network: dict[str, FakeAio3]) -> FakeAio3:
    """Return the first device."""
    network[FIRST_HOST] = device = FakeAio3()
    return device


@pytest.fixture
def second(network: dict[str, FakeAio3]) -> FakeAio3:
    """Return the second device, which is discharging."""
    network[SECOND_HOST] = device = FakeAio3()
    device.become(OTHER_SERIAL)
    device.registers[0x406D] = 2500
    return device


@pytest.fixture
def first_entry(first: FakeAio3) -> MockConfigEntry:
    """Return the entry of the first device."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="SAJ AS1 (0001)",
        unique_id=SERIAL,
        data=entry_data(FIRST_HOST),
    )


@pytest.fixture
def second_entry(second: FakeAio3) -> MockConfigEntry:
    """Return the entry of the second device."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="SAJ AS1 (0002)",
        unique_id=OTHER_SERIAL,
        data=entry_data(SECOND_HOST),
    )


async def test_each_battery_has_its_own_device_and_entities(
    hass: HomeAssistant,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
    first: FakeAio3,
    second: FakeAio3,
    first_entry: MockConfigEntry,
    second_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, first_entry)
    await setup_entry(hass, second_entry)

    assert first_entry.state is ConfigEntryState.LOADED
    assert second_entry.state is ConfigEntryState.LOADED
    assert first.params == [ModbusTcpParams(host=FIRST_HOST, port=PORT)]
    assert second.params == [ModbusTcpParams(host=SECOND_HOST, port=PORT)]

    unique_ids: list[set[str]] = []
    for entry, serial in ((first_entry, SERIAL), (second_entry, OTHER_SERIAL)):
        devices = dr.async_entries_for_config_entry(device_registry, entry.entry_id)
        assert [device.serial_number for device in devices] == [serial]
        entities = er.async_entries_for_config_entry(entity_registry, entry.entry_id)
        assert {entity.device_id for entity in entities} == {devices[0].id}
        assert all(entity.unique_id.startswith(f"{serial}_") for entity in entities)
        unique_ids.append({entity.unique_id for entity in entities})
    assert len(unique_ids[0]) == len(unique_ids[1]) == 46
    assert unique_ids[0].isdisjoint(unique_ids[1])

    assert power(hass, FIRST_POWER) == "-1500"
    assert power(hass, SECOND_POWER) == "2500"


async def test_an_outage_of_one_does_not_affect_the_other(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    first: FakeAio3,
    second: FakeAio3,
    first_entry: MockConfigEntry,
    second_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, first_entry)
    await setup_entry(hass, second_entry)

    first.go_silent(ModbusConnectionError("refused"))
    second.registers[0x406D] = 2600
    await pass_polls(hass, freezer, 3)
    assert power(hass, FIRST_POWER) == STATE_UNAVAILABLE
    assert power(hass, SECOND_POWER) == "2600"

    first.recover()
    await pass_polls(hass, freezer, 2)
    assert power(hass, FIRST_POWER) == "-1500"
    assert power(hass, SECOND_POWER) == "2600"


async def test_one_that_cannot_be_set_up_does_not_affect_the_other(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    first: FakeAio3,
    first_entry: MockConfigEntry,
    second_entry: MockConfigEntry,
) -> None:
    first.go_silent(ModbusConnectionError("refused"))
    await setup_entry(hass, first_entry)
    await setup_entry(hass, second_entry)
    assert first_entry.state is ConfigEntryState.SETUP_RETRY
    assert second_entry.state is ConfigEntryState.LOADED

    first.recover()
    await retry_setup(hass, freezer)
    assert is_loaded(first_entry)
    assert is_loaded(second_entry)


async def test_unloading_one_does_not_affect_the_other(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    first: FakeAio3,
    second: FakeAio3,
    first_entry: MockConfigEntry,
    second_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, first_entry)
    await setup_entry(hass, second_entry)
    assert await hass.config_entries.async_unload(first_entry.entry_id)

    requests = first.requests
    second.registers[0x406D] = 2600
    await pass_polls(hass, freezer)
    assert first.requests == requests
    assert power(hass, FIRST_POWER) == STATE_UNAVAILABLE
    assert second_entry.state is ConfigEntryState.LOADED
    assert power(hass, SECOND_POWER) == "2600"

    assert await hass.config_entries.async_remove(first_entry.entry_id)
    await pass_polls(hass, freezer)
    assert hass.states.get(FIRST_POWER) is None
    assert power(hass, SECOND_POWER) == "2600"


@pytest.mark.usefixtures("second")
async def test_adding_the_second_and_then_moving_the_first(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    network: dict[str, FakeAio3],
    first: FakeAio3,
) -> None:
    """The user only ever enters addresses."""
    result = await add_battery(hass, FIRST_HOST)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    first_entry = result["result"]
    assert is_loaded(first_entry)

    result = await add_battery(hass, SECOND_HOST)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    second_entry = result["result"]
    assert is_loaded(first_entry)
    assert is_loaded(second_entry)
    assert (first_entry.title, second_entry.title) == (
        "SAJ AS1 (0001)",
        "SAJ AS1 (0002)",
    )

    # The router gives the first one an address in a third subnet.
    network[NEW_HOST] = network.pop(FIRST_HOST)
    result = await add_battery(hass, NEW_HOST)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert hass.config_entries.async_entries(DOMAIN) == [first_entry, second_entry]
    assert first_entry.data == entry_data(NEW_HOST)
    assert second_entry.data == entry_data(SECOND_HOST)

    first.registers[0x406D] = 900
    await pass_polls(hass, freezer)
    assert is_loaded(first_entry)
    assert is_loaded(second_entry)
    assert power(hass, FIRST_POWER) == "900"
    assert power(hass, SECOND_POWER) == "2500"
