"""Tests for the config flow."""

from collections.abc import Callable
from typing import Any
from unittest.mock import patch

from modbus_connection import (
    ModbusConnectionError,
    ModbusTcpParams,
    ModbusTlsParams,
)
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.saj_as1.api import Bucket
from custom_components.saj_as1.api.registers import IDENTITY_BLOCK
from custom_components.saj_as1.const import CONF_UNIT_ID, DOMAIN
from homeassistant.components.modbus import async_get_temporary_unit
from homeassistant.config_entries import (
    SOURCE_USER,
    ConfigEntryState,
    ConfigFlowResult,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData

from .aio3 import EVERYTHING, HOST, OTHER_SERIAL, PORT, SERIAL, UNIT_ID, FakeAio3
from .common import is_loaded, setup_entry, state_of

USER_INPUT = {CONF_HOST: HOST, CONF_PORT: PORT, CONF_UNIT_ID: UNIT_ID}
NEW_HOST = "new-aio3.example"


async def start_flow(hass: HomeAssistant) -> str:
    """Open the form and return the flow ID."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {}
    return result["flow_id"]


async def test_user_flow(hass: HomeAssistant, aio3: FakeAio3) -> None:
    flow_id = await start_flow(hass)
    # Selectors return floats, and people paste addresses with spaces and capitals.
    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_HOST: " AIO3.Example ", CONF_PORT: 502.0, CONF_UNIT_ID: 1.0}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "SAJ AS1 (0001)"
    assert result["data"] == USER_INPUT
    assert result["result"].unique_id == SERIAL
    assert result["result"].state is ConfigEntryState.LOADED
    # The connection of the check was closed. The entry opened its own.
    assert len(aio3.connections) == 2
    assert not aio3.connections[0].connected


async def test_defaults(hass: HomeAssistant) -> None:
    flow_id = await start_flow(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, {CONF_HOST: HOST})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == USER_INPUT
    assert result["result"].unique_id == SERIAL


@pytest.mark.parametrize(
    ("break_device", "error"),
    [
        (
            lambda aio3: aio3.go_silent(ModbusConnectionError("refused")),
            "cannot_connect",
        ),
        # The identity gets through, and the link breaks before the first register.
        (lambda aio3: aio3.drop_link_at(Bucket.HIGH), "cannot_connect"),
        (lambda aio3: aio3.reject(*Bucket), "no_valid_answer"),
        (lambda aio3: aio3.reject(IDENTITY_BLOCK), "no_identity"),
        (lambda aio3: aio3.reject(*EVERYTHING), "no_identity"),
        (lambda aio3: aio3.become(SERIAL, device_type=0x0051), "not_an_as1"),
    ],
)
async def test_errors_can_be_recovered_from(
    hass: HomeAssistant,
    aio3: FakeAio3,
    break_device: Callable[[FakeAio3], None],
    error: str,
) -> None:
    break_device(aio3)
    flow_id = await start_flow(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, USER_INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}
    assert not hass.config_entries.async_entries(DOMAIN)

    aio3.recover()
    aio3.become(SERIAL)
    result = await hass.config_entries.flow.async_configure(flow_id, USER_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == SERIAL


async def test_one_rejected_bucket_does_not_block_the_flow(
    hass: HomeAssistant, aio3: FakeAio3
) -> None:
    aio3.reject(Bucket.HIGH)
    flow_id = await start_flow(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, USER_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == SERIAL


async def test_link_settings_in_use(hass: HomeAssistant) -> None:
    flow_id = await start_flow(hass)
    # Another integration that reaches the same address with other settings.
    async with async_get_temporary_unit(
        hass, ModbusTlsParams(host=HOST, port=PORT), UNIT_ID
    ):
        result = await hass.config_entries.flow.async_configure(flow_id, USER_INPUT)
    assert result["errors"] == {"base": "link_settings_in_use"}

    result = await hass.config_entries.flow.async_configure(flow_id, USER_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == SERIAL


async def test_unexpected_error(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    flow_id = await start_flow(hass)
    with patch(
        "custom_components.saj_as1.api.client.decode_high",
        side_effect=ZeroDivisionError,
    ):
        result = await hass.config_entries.flow.async_configure(flow_id, USER_INPUT)
    assert result["errors"] == {"base": "unknown"}
    assert "Unexpected error while testing the connection" in caplog.text

    result = await hass.config_entries.flow.async_configure(flow_id, USER_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == SERIAL


async def test_the_same_battery_cannot_be_added_twice(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    flow_id = await start_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        flow_id, {**USER_INPUT, CONF_HOST: HOST.upper()}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_adding_a_battery_again_updates_its_address(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, config_entry)
    flow_id = await start_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_HOST: NEW_HOST, CONF_PORT: 1502, CONF_UNIT_ID: UNIT_ID}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert hass.config_entries.async_entries(DOMAIN) == [config_entry]
    assert config_entry.data == {**USER_INPUT, CONF_HOST: NEW_HOST, CONF_PORT: 1502}
    assert config_entry.state is ConfigEntryState.LOADED
    assert aio3.params[-1] == ModbusTcpParams(host=NEW_HOST, port=1502)


async def test_adding_a_battery_again_revives_an_entry_that_found_another(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    """The router gave its address to another battery, and a new one to this."""
    aio3.become(OTHER_SERIAL)
    await setup_entry(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY

    aio3.become(SERIAL)
    flow_id = await start_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        flow_id, {**USER_INPUT, CONF_HOST: NEW_HOST}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "already_configured"
    assert is_loaded(config_entry)
    assert state_of(hass, "battery_power") == "-1500"


async def test_another_battery_at_a_known_address_can_be_added(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    """For example a replacement that got the address of the old one."""
    aio3.become(OTHER_SERIAL)
    await setup_entry(hass, config_entry)
    flow_id = await start_flow(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, USER_INPUT)
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == OTHER_SERIAL
    assert result["result"].state is ConfigEntryState.LOADED
    assert config_entry.unique_id == SERIAL
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_a_battery_without_serial_number(
    hass: HomeAssistant, aio3: FakeAio3
) -> None:
    """It works, but is only recognized by its address."""
    aio3.become(None)
    flow_id = await start_flow(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, USER_INPUT)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "SAJ AS1"
    assert result["result"].unique_id is None
    assert result["result"].state is ConfigEntryState.LOADED

    # Known by the address alone, so there is no need to ask the device.
    requests = aio3.requests
    flow_id = await start_flow(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, USER_INPUT)
    assert result["reason"] == "already_configured"
    assert aio3.requests == requests


async def test_no_serial_number_at_the_address_of_an_identified_battery(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, config_entry)
    aio3.become(None)
    flow_id = await start_flow(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, USER_INPUT)
    assert result["reason"] == "already_configured"


async def test_reconfigure(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, config_entry)
    result = await config_entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    new_input: dict[str, Any] = {**USER_INPUT, CONF_HOST: NEW_HOST}
    aio3.go_silent(ModbusConnectionError("refused"))
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], new_input
    )
    assert result["errors"] == {"base": "cannot_connect"}
    assert config_entry.data == USER_INPUT

    aio3.recover()
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], new_input
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data == new_input
    assert config_entry.state is ConfigEntryState.LOADED
    assert aio3.params[-1].host == NEW_HOST
    assert state_of(hass, "battery_power") == "-1500"


async def test_reconfigure_without_changes(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, config_entry)
    result = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["reason"] == "reconfigure_successful"


async def test_reconfigure_to_another_entry(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    other = MockConfigEntry(domain=DOMAIN, data={**USER_INPUT, CONF_HOST: NEW_HOST})
    other.add_to_hass(hass)
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_HOST: NEW_HOST}
    )
    assert result["reason"] == "already_configured"
    assert config_entry.data == USER_INPUT


async def test_reconfigure_rejects_another_battery(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, config_entry)
    result = await config_entry.start_reconfigure_flow(hass)
    aio3.become(OTHER_SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_HOST: NEW_HOST}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "unique_id_mismatch"
    assert config_entry.data == USER_INPUT
    assert config_entry.unique_id == SERIAL


async def test_reconfigure_needs_the_serial_number_it_had(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, config_entry)
    result = await config_entry.start_reconfigure_flow(hass)
    aio3.become(None)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_HOST: NEW_HOST}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "no_identity"}
    assert config_entry.data == USER_INPUT

    aio3.become(SERIAL)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_HOST: NEW_HOST}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data[CONF_HOST] == NEW_HOST


@pytest.mark.parametrize("host", [HOST, NEW_HOST])
@pytest.mark.parametrize("serial", [None, SERIAL])
async def test_reconfigure_an_entry_without_serial_number(
    hass: HomeAssistant,
    aio3: FakeAio3,
    unidentified_entry: MockConfigEntry,
    serial: str | None,
    host: str,
) -> None:
    """It keeps its identity, even if the battery has a serial number now."""
    aio3.become(serial)
    await setup_entry(hass, unidentified_entry)
    result = await unidentified_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_HOST: host}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert unidentified_entry.data[CONF_HOST] == host
    assert unidentified_entry.unique_id is None
    assert unidentified_entry.state is ConfigEntryState.LOADED


async def test_reconfigure_to_a_battery_of_another_entry(
    hass: HomeAssistant, unidentified_entry: MockConfigEntry
) -> None:
    other = MockConfigEntry(
        domain=DOMAIN, unique_id=SERIAL, data={**USER_INPUT, CONF_HOST: "b.example"}
    )
    other.add_to_hass(hass)
    unidentified_entry.add_to_hass(hass)
    result = await unidentified_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_HOST: NEW_HOST}
    )
    assert result["reason"] == "already_configured"
    assert unidentified_entry.data == USER_INPUT
    # Only adding it again moves an entry.
    assert other.data[CONF_HOST] == "b.example"


def suggested_values(result: ConfigFlowResult) -> dict[str, Any]:
    """Return what the fields of a form are filled in with."""
    schema = result["data_schema"]
    assert schema is not None
    return {
        str(field): field.description["suggested_value"]
        for field in schema.schema
        if field.description
    }


async def test_the_form_remembers_what_was_typed(
    hass: HomeAssistant, aio3: FakeAio3
) -> None:
    aio3.go_silent(ModbusConnectionError("refused"))
    typed = {CONF_HOST: NEW_HOST, CONF_PORT: 1502, CONF_UNIT_ID: 7}
    result = await hass.config_entries.flow.async_configure(
        await start_flow(hass), typed
    )
    assert suggested_values(result) == typed


async def test_reconfigure_starts_from_the_current_address(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reconfigure_flow(hass)
    assert suggested_values(result) == USER_INPUT

    aio3.go_silent(ModbusConnectionError("refused"))
    typed = {**USER_INPUT, CONF_HOST: NEW_HOST}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], typed)
    assert result["step_id"] == "reconfigure"
    assert suggested_values(result) == typed


@pytest.mark.parametrize(
    "wrong",
    [{CONF_PORT: 0}, {CONF_PORT: 65536}, {CONF_UNIT_ID: 0}, {CONF_UNIT_ID: 248}],
)
async def test_numbers_that_modbus_does_not_allow(
    hass: HomeAssistant, aio3: FakeAio3, wrong: dict[str, int]
) -> None:
    flow_id = await start_flow(hass)
    with pytest.raises(InvalidData):
        await hass.config_entries.flow.async_configure(flow_id, {**USER_INPUT, **wrong})
    assert aio3.requests == 0
