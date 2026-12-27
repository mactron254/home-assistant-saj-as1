"""The whole path, with the real Modbus client against a server on this machine.

The other tests replace the connection. This one checks what they take for granted:
that an exception response with a code outside the standard keeps the link up, that the
first poll goes over the link of the identity read, and that the link is closed after
each poll and opened again for the next one.
"""

import asyncio
from collections import Counter, defaultdict
from collections.abc import AsyncGenerator, Generator
import logging
import struct
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
from modbus_connection.tmodbus import ModbusConnection
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.saj_as1.api.registers import BLOCKS, IDENTITY_BLOCK, Bucket
from custom_components.saj_as1.const import CONF_ALLOW_CHANGES, CONF_UNIT_ID, DOMAIN
from custom_components.saj_as1.transport import modbus_params
from homeassistant.components.logger.helpers import get_integration_loggers
from homeassistant.components.modbus import async_get_unit
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant

from .aio3 import PRODUCT_CODE, REGISTERS, SERIAL, FakeAio3
from .common import is_loaded, pass_polls, retry_setup, setup_entry, state_of


class LoopbackAio3:
    """A Modbus TCP server that can reject requests and hang up on new links."""

    def __init__(self) -> None:
        """Start with no connections, and with nothing failing."""
        self.registers = dict(REGISTERS)
        self.written_on: list[tuple[int, int, int]] = []
        self.odd_answers = False
        self.links = 0
        self.rejections: Counter[int] = Counter()
        self.refused_links: set[int] = set()
        self.rejected_on: list[int] = []
        self.served_on: dict[int, int] = {}
        self.delays: dict[int, float] = {}
        self.asked: defaultdict[int, asyncio.Event] = defaultdict(asyncio.Event)

    async def serve(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """Answer requests until the client hangs up."""
        self.links += 1
        link = self.links
        try:
            while link not in self.refused_links:
                header = await reader.readexactly(7)
                transaction, _, length, unit = struct.unpack(">HHHB", header)
                # In a write, the last one is the value.
                function, address, count = struct.unpack(
                    ">BHH", await reader.readexactly(length - 1)
                )
                assert unit == 1
                assert function in (3, 6)
                self.asked[address].set()
                await asyncio.sleep(self.delays.get(address, 0))
                if self.rejections[address]:
                    self.rejections[address] -= 1
                    self.rejected_on.append(link)
                    pdu = struct.pack(">BB", function | 0x80, address >> 8)
                elif function == 6:
                    self.written_on.append((link, address, count))
                    self.registers[address] = count
                    echo = 0 if self.odd_answers else count
                    pdu = struct.pack(">BHH", function, address, echo)
                else:
                    self.served_on[address] = link
                    values = [self.registers.get(address + i, 0) for i in range(count)]
                    pdu = struct.pack(f">BB{count}H", function, 2 * count, *values)
                writer.write(struct.pack(">HHHB", transaction, 0, len(pdu) + 1, unit))
                writer.write(pdu)
                await writer.drain()
        except asyncio.IncompleteReadError, ConnectionError:
            pass
        finally:
            writer.close()


@pytest.fixture
async def server(socket_enabled: None) -> AsyncGenerator[tuple[LoopbackAio3, int]]:
    """Run the server on a free port of the loopback interface."""
    device = LoopbackAio3()
    listener = await asyncio.start_server(device.serve, "127.0.0.1", 0)
    async with listener:
        yield device, listener.sockets[0].getsockname()[1]


@pytest.fixture(autouse=True)
def real_client(aio3: FakeAio3) -> Generator[None]:
    """Put the real Modbus client back, in place of the fake AIO3."""
    with patch(
        "homeassistant.components.modbus.connection.ModbusConnection",
        ModbusConnection,
    ):
        yield


@pytest.fixture
def config_entry(server: tuple[LoopbackAio3, int]) -> MockConfigEntry:
    """Return an entry for the server."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="SAJ AS1",
        unique_id=SERIAL,
        data={CONF_HOST: "127.0.0.1", CONF_PORT: server[1], CONF_UNIT_ID: 1},
        options={CONF_ALLOW_CHANGES: True},
    )


async def test_real_client_over_loopback(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    server: tuple[LoopbackAio3, int],
    config_entry: MockConfigEntry,
) -> None:
    device = server[0]
    device.rejections[0x406D] = 1
    await setup_entry(hass, config_entry)

    assert state_of(hass, "battery_power") == "-1500"
    assert state_of(hass, "total_grid_import_energy") == "2506.0"
    # Rejected, and read again on the same link.
    assert device.rejected_on == [1]
    assert device.served_on[0x406D] == 1
    # The one of the identity.
    assert device.served_on[IDENTITY_BLOCK.address] == 1
    assert device.links == 1

    await pass_polls(hass, freezer)
    assert device.links == 2
    assert state_of(hass, "battery_power") == "-1500"

    assert await hass.config_entries.async_unload(config_entry.entry_id)


async def test_reconnection_after_a_rejected_identity(
    hass: HomeAssistant,
    server: tuple[LoopbackAio3, int],
    config_entry: MockConfigEntry,
) -> None:
    """The library drops the link after two rejections, so the poll needs another."""
    device = server[0]
    device.rejections[IDENTITY_BLOCK.address] = 2
    await setup_entry(hass, config_entry)

    assert config_entry.state is ConfigEntryState.LOADED
    assert device.rejected_on == [1, 1]
    assert device.served_on[0x406D] == 2
    assert await hass.config_entries.async_unload(config_entry.entry_id)


async def test_that_reconnection_fails(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    server: tuple[LoopbackAio3, int],
    config_entry: MockConfigEntry,
) -> None:
    """Home Assistant tries the setup again later, and that works."""
    device = server[0]
    device.rejections[IDENTITY_BLOCK.address] = 2
    device.refused_links = {2}
    await setup_entry(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert config_entry.error_reason_translation_key == "communication_error"
    assert not hass.states.async_all("sensor")

    await retry_setup(hass, freezer)
    assert is_loaded(config_entry)
    assert state_of(hass, "battery_power") == "-1500"
    assert device.links == 3
    assert await hass.config_entries.async_unload(config_entry.entry_id)


async def test_the_debug_log_has_no_serial_number(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The Modbus client can log every frame, and one of them has the serial number.

    So its logger must not be among those that the debug button of the integration
    turns on.
    """
    # The test harness lowers every logger. Home Assistant does not.
    caplog.set_level(logging.INFO)
    for name in await get_integration_loggers(hass, DOMAIN):
        caplog.set_level(logging.DEBUG, logger=name)
    await setup_entry(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED

    assert any(record.levelno == logging.DEBUG for record in caplog.records)
    text = caplog.text.upper()
    for secret in (SERIAL, PRODUCT_CODE):
        assert secret not in text
        assert secret.encode().hex().upper() not in text.replace(" ", "")
    assert await hass.config_entries.async_unload(config_entry.entry_id)


@pytest.mark.parametrize("host", ["", "   ", "aio3..example", "a" * 64])
async def test_an_address_that_cannot_exist(
    hass: HomeAssistant, socket_enabled: None, host: str
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: host, CONF_PORT: 1, CONF_UNIT_ID: 1}
    )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_another_integration_reads_through_the_same_connection(
    hass: HomeAssistant,
    server: tuple[LoopbackAio3, int],
    config_entry: MockConfigEntry,
) -> None:
    """Its request is on its way when the poll ends and closes the link."""
    device = server[0]
    last = BLOCKS[Bucket.LOW][-1].address
    device.delays = {last: 0.1, 0x1000: 0.7}
    other = MockConfigEntry(domain="other")
    other.add_to_hass(hass)
    unit = async_get_unit(hass, other, modbus_params(config_entry.data), 1)
    config_entry.add_to_hass(hass)

    async with asyncio.timeout(10):
        setup = hass.async_create_task(
            hass.config_entries.async_setup(config_entry.entry_id)
        )
        await device.asked[last].wait()
        assert await unit.read_holding_registers(0x1000, 1) == [0]
        assert await setup
        # The poll has closed the link, and the other integration opens another.
        links = device.links
        assert await unit.read_holding_registers(0x1000, 1) == [0]
        assert device.links == links + 1

    assert state_of(hass, "total_grid_import_energy") == "2506.0"
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    # The connection is still there for the other one.
    assert await unit.read_holding_registers(0x1000, 1) == [0]
    assert device.links == links + 1
    await hass.async_stop(force=True)


async def _change_everything(hass: HomeAssistant) -> None:
    """Change a slot and then the mode."""
    await hass.services.async_call(
        DOMAIN,
        "set_slot",
        {"type": "charge", "slot": 1, "start": "02:00", "power": 600},
        blocking=True,
    )
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.saj_as1_battery_mode", "option": "time_of_use"},
        blocking=True,
    )


@pytest.mark.parametrize("odd_answers", [False, True])
async def test_writing(
    hass: HomeAssistant,
    server: tuple[LoopbackAio3, int],
    config_entry: MockConfigEntry,
    odd_answers: bool,
) -> None:
    """Function 0x06, a register at a time, each over a link of its own."""
    device = server[0]
    device.odd_answers = odd_answers
    await setup_entry(hass, config_entry)
    await _change_everything(hass)

    assert [(address, value) for _, address, value in device.written_on] == [
        (0x3604, 0),
        (0x3606, 0x0200),
        (0x3608, 0x7F14),
        (0x3604, 1),
        (0x3371, 2),
    ]
    links = [link for link, _, _ in device.written_on]
    assert len(set(links)) == len(links)
    state = hass.states.get("select.saj_as1_battery_mode")
    assert state
    assert state.state == "time_of_use"
    assert await hass.config_entries.async_unload(config_entry.entry_id)


async def test_writing_with_rejections_and_a_lost_link(
    hass: HomeAssistant, server: tuple[LoopbackAio3, int], config_entry: MockConfigEntry
) -> None:
    device = server[0]
    await setup_entry(hass, config_entry)
    device.rejections = Counter({0x3606: 1, IDENTITY_BLOCK.address: 1})
    # The one of the first write, and the one that would read it back.
    device.refused_links = {device.links + 2, device.links + 4}
    await _change_everything(hass)
    assert device.registers[0x3606] == 0x0200
    assert device.registers[0x3604] == 1
    assert device.registers[0x3371] == 2
    assert await hass.config_entries.async_unload(config_entry.entry_id)
