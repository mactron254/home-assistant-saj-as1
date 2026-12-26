"""Tests for things that happen at the same time."""

import asyncio

from freezegun.api import FrozenDateTimeFactory
from modbus_connection import ModbusConnectionError
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.saj_as1.api import Bucket
from custom_components.saj_as1.api.registers import BLOCKS, IDENTITY_BLOCK
from custom_components.saj_as1.const import CONF_UNIT_ID, DOMAIN, SCAN_INTERVAL
from homeassistant.components.modbus import async_get_unit
from homeassistant.components.modbus.connection import async_get_connection_info
from homeassistant.components.select import ATTR_OPTION, SERVICE_SELECT_OPTION
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import (
    ATTR_ENTITY_ID,
    CONF_HOST,
    CONF_PORT,
    STATE_UNAVAILABLE,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .aio3 import HOST, OTHER_SERIAL, PORT, SERIAL, UNIT_ID, FakeAio3
from .common import pass_polls, setup_entry, state_of

USER_INPUT = {CONF_HOST: HOST, CONF_PORT: PORT, CONF_UNIT_ID: UNIT_ID}
FIRST_OF_A_POLL = BLOCKS[Bucket.HIGH][0].address


class Hold:
    """Keeps the device from answering one address until it is told to go on."""

    def __init__(self, device: FakeAio3, address: int) -> None:
        """Hold the next read of this address."""
        self.reads: list[int] = []
        self.reached = asyncio.Event()
        self.go_on = asyncio.Event()
        self._address = address
        device.before_read = self._before_read

    async def _before_read(self, address: int) -> None:
        self.reads.append(address)
        if address == self._address:
            self.reached.set()
            await self.go_on.wait()


async def start_poll(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hold: Hold
) -> None:
    """Let the next poll begin, and return while the device is not answering."""
    freezer.tick(SCAN_INTERVAL)
    async_fire_time_changed(hass)
    async with asyncio.timeout(5):
        await hold.reached.wait()


async def start_user_flow(hass: HomeAssistant) -> str:
    """Open the form for a new battery and return the flow ID."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    return result["flow_id"]


async def test_unload_during_a_poll(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """The poll does not finish, and nothing of it stays behind."""
    await setup_entry(hass, config_entry)
    hold = Hold(aio3, FIRST_OF_A_POLL)
    await start_poll(hass, freezer, hold)

    async with asyncio.timeout(5):
        assert await hass.config_entries.async_unload(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.NOT_LOADED
    assert async_get_connection_info(hass) == []
    assert not aio3.connections[0].connected

    requests = aio3.requests
    hold.go_on.set()
    await pass_polls(hass, freezer, 3)
    assert aio3.requests == requests
    assert state_of(hass, "battery_power") == STATE_UNAVAILABLE


async def test_reload_during_a_poll(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, config_entry)
    hold = Hold(aio3, BLOCKS[Bucket.HIGH][1].address)
    await start_poll(hass, freezer, hold)
    aio3.before_read = None

    async with asyncio.timeout(5):
        assert await hass.config_entries.async_reload(config_entry.entry_id)
    aio3.registers[0x40A5] = 2222
    await pass_polls(hass, freezer)
    assert state_of(hass, "solar_power") == "2222"
    assert len(async_get_connection_info(hass)) == 1


async def test_stop_during_a_poll(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """Home Assistant does not unload the entries when it stops."""
    await setup_entry(hass, config_entry)
    hold = Hold(aio3, FIRST_OF_A_POLL)
    await start_poll(hass, freezer, hold)

    async with asyncio.timeout(5):
        await hass.async_stop(force=True)
    assert not aio3.connections[0].connected


async def test_a_change_waits_for_a_reconfigure(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    """Writing while something else reads would close the link that it is using."""
    await setup_entry(hass, config_entry)
    flow = await config_entry.start_reconfigure_flow(hass)
    hold = Hold(aio3, IDENTITY_BLOCK.address)
    check = hass.async_create_task(
        hass.config_entries.flow.async_configure(flow["flow_id"], USER_INPUT)
    )
    async with asyncio.timeout(5):
        await hold.reached.wait()

    change = hass.async_create_task(
        hass.services.async_call(
            Platform.SELECT,
            SERVICE_SELECT_OPTION,
            {
                ATTR_ENTITY_ID: "select.saj_as1_battery_mode",
                ATTR_OPTION: "backup",
            },
            blocking=True,
        )
    )
    for _ in range(20):
        await asyncio.sleep(0)
    reads = list(hold.reads)

    hold.go_on.set()
    async with asyncio.timeout(5):
        await check
        await change
    assert reads == [IDENTITY_BLOCK.address]
    assert aio3.writes == [(0x3371, 3)]
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_reconfigure_waits_for_the_poll(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """Both use one link, and each closes it when it has finished."""
    await setup_entry(hass, config_entry)
    flow = await config_entry.start_reconfigure_flow(hass)
    hold = Hold(aio3, FIRST_OF_A_POLL)
    await start_poll(hass, freezer, hold)

    check = hass.async_create_task(
        hass.config_entries.flow.async_configure(flow["flow_id"], USER_INPUT)
    )
    for _ in range(20):
        await asyncio.sleep(0)
    assert hold.reads == [FIRST_OF_A_POLL]

    hold.go_on.set()
    result = await check
    await hass.async_block_till_done(wait_background_tasks=True)
    assert result["reason"] == "reconfigure_successful"
    high = [block.address for block in BLOCKS[Bucket.HIGH]]
    assert hold.reads[: len(high) + 1] == [*high, IDENTITY_BLOCK.address]
    assert config_entry.state is ConfigEntryState.LOADED


async def test_the_setup_of_another_entry_waits_for_the_poll(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """An old battery that is still configured at the address of the new one."""
    await setup_entry(hass, config_entry)
    old_battery = MockConfigEntry(
        domain=DOMAIN, unique_id=OTHER_SERIAL, data=dict(config_entry.data)
    )
    old_battery.add_to_hass(hass)
    hold = Hold(aio3, FIRST_OF_A_POLL)
    await start_poll(hass, freezer, hold)

    setup = hass.async_create_task(
        hass.config_entries.async_setup(old_battery.entry_id)
    )
    for _ in range(20):
        await asyncio.sleep(0)
    assert hold.reads == [FIRST_OF_A_POLL]

    hold.go_on.set()
    await setup
    assert hold.reads[-1] == IDENTITY_BLOCK.address
    assert old_battery.state is ConfigEntryState.SETUP_RETRY


async def test_the_poll_waits_for_a_reconfigure_that_aborts(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, config_entry)
    flow = await config_entry.start_reconfigure_flow(hass)
    aio3.become(OTHER_SERIAL)
    hold = Hold(aio3, IDENTITY_BLOCK.address)
    check = hass.async_create_task(
        hass.config_entries.flow.async_configure(flow["flow_id"], USER_INPUT)
    )
    async with asyncio.timeout(5):
        await hold.reached.wait()
    freezer.tick(SCAN_INTERVAL)
    async_fire_time_changed(hass)
    for _ in range(20):
        await asyncio.sleep(0)
    assert hold.reads == [IDENTITY_BLOCK.address]

    hold.go_on.set()
    assert (await check)["reason"] == "unique_id_mismatch"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert FIRST_OF_A_POLL in hold.reads
    assert not aio3.connections[0].connected


@pytest.mark.parametrize("error", [None, ModbusConnectionError("reset by peer")])
async def test_an_aborted_flow_does_not_leave_the_link_open(
    hass: HomeAssistant,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    error: ModbusConnectionError | None,
) -> None:
    """The entry keeps the connection, so releasing the unit does not close it."""
    await setup_entry(hass, config_entry)
    aio3.teardown_error = error
    assert not aio3.connections[0].connected
    flow = await config_entry.start_reconfigure_flow(hass)
    aio3.become(OTHER_SERIAL)
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], USER_INPUT)
    assert result["reason"] == "unique_id_mismatch"
    assert not aio3.connections[0].connected


async def test_two_flows_for_one_battery(hass: HomeAssistant, aio3: FakeAio3) -> None:
    """For example in two browser windows. Only one entry comes out of it."""
    first, second = [await start_user_flow(hass) for _ in range(2)]
    results = await asyncio.gather(
        *(
            hass.config_entries.flow.async_configure(flow_id, USER_INPUT)
            for flow_id in (first, second)
        )
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    # The second one finds the battery taken: by the flow, or by its entry.
    assert results[0]["type"] is FlowResultType.CREATE_ENTRY
    assert results[1]["type"] is FlowResultType.ABORT
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1
    assert not hass.config_entries.flow.async_progress()


async def test_two_flows_for_two_batteries(
    hass: HomeAssistant, network: dict[str, FakeAio3]
) -> None:
    network["b.example"] = FakeAio3()
    network["b.example"].become(OTHER_SERIAL)
    first, second = [await start_user_flow(hass) for _ in range(2)]
    results = await asyncio.gather(
        hass.config_entries.flow.async_configure(first, USER_INPUT),
        hass.config_entries.flow.async_configure(
            second, {**USER_INPUT, CONF_HOST: "b.example"}
        ),
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [result["type"] for result in results] == [FlowResultType.CREATE_ENTRY] * 2
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    assert {entry.unique_id for entry in entries} == {SERIAL, OTHER_SERIAL}


async def test_an_abandoned_form_does_not_block_the_battery(
    hass: HomeAssistant, aio3: FakeAio3
) -> None:
    """The first try fails after the serial number is known, and its tab is closed."""
    aio3.drop_link_at(Bucket.HIGH)
    result = await hass.config_entries.flow.async_configure(
        await start_user_flow(hass), USER_INPUT
    )
    assert result["errors"] == {"base": "cannot_connect"}

    aio3.recover()
    result = await hass.config_entries.flow.async_configure(
        await start_user_flow(hass), USER_INPUT
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_another_integration_on_the_same_connection(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """Home Assistant shares the connection, and closes it after the last user."""
    other = MockConfigEntry(domain="other")
    other.add_to_hass(hass)
    await setup_entry(hass, config_entry)
    unit = async_get_unit(hass, other, aio3.params[0], UNIT_ID)
    assert len(aio3.connections) == 1

    hold = Hold(aio3, FIRST_OF_A_POLL)
    await start_poll(hass, freezer, hold)
    assert await unit.read_holding_registers(0x40A5, 1) == [3000]
    hold.go_on.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert await unit.read_holding_registers(0x40A5, 1) == [3000]
    await pass_polls(hass, freezer, 3)
    assert state_of(hass, "solar_power") == "3000"

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    assert await unit.read_holding_registers(0x40A5, 1) == [3000]
    assert [info.units for info in async_get_connection_info(hass)] == [
        {other.entry_id: [UNIT_ID]}
    ]


async def test_failing_polls_during_a_reconfigure(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, config_entry)
    aio3.go_silent(ModbusConnectionError("refused"))
    flow = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], USER_INPUT)
    assert result["errors"] == {"base": "cannot_connect"}
    assert config_entry.state is ConfigEntryState.LOADED
    assert state_of(hass, "battery_power") == "-1500"
