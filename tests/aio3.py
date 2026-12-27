"""A fake AIO3: a SAJ AS1 answering over the Modbus connection of Home Assistant.

It takes the place of the connection class, so the tests run the real sharing code of
the ``modbus`` integration and the real library in ``api``. Nothing opens a socket.
"""

from collections.abc import Awaitable, Callable, Iterable
from typing import override

from modbus_connection import (
    ModbusConnectionError,
    ModbusError,
    ModbusExceptionError,
    ModbusTcpParams,
)
from modbus_connection.mock import MockModbusConnection, MockModbusUnit

from custom_components.saj_as1.api.registers import (
    BLOCKS,
    IDENTITY_BLOCK,
    Block,
    Bucket,
)

HOST = "aio3.example"
PORT = 502
UNIT_ID = 1
SERIAL = "FAKE-SERIAL-0001"
OTHER_SERIAL = "FAKE-SERIAL-0002"
PRODUCT_CODE = "FAKE-PRODUCT-1"
AS1_DEVICE_TYPE = 0x0052


def _uint32(address: int, value: int) -> dict[int, int]:
    """Lay out a 32-bit value, high word first."""
    return {address: value >> 16, address + 1: value & 0xFFFF}


def _text(address: int, text: str | None) -> dict[int, int]:
    """Lay out a String(20), two characters per register. None is all zeros."""
    data = (text or "").encode().ljust(20, b"\0")
    return {
        address + index: int.from_bytes(data[2 * index : 2 * index + 2])
        for index in range(10)
    }


# Every value is made up. They differ from each other so that a mix-up shows.
REGISTERS: dict[int, int] = {
    # Identity. The versions are in thousandths, and 0xFFFF means there is none.
    0x8F00: AS1_DEVICE_TYPE,
    **_text(0x8F03, SERIAL),
    **_text(0x8F0D, PRODUCT_CODE),
    0x8F17: 1001,  # display_software_version
    0x8F18: 1002,  # master_software_version
    0x8F19: 1003,  # slave_software_version
    0x8F1A: 2001,  # display_hardware_version
    0x8F1B: 2002,  # control_hardware_version
    0x8F1C: 0xFFFF,  # power_hardware_version
    # Power, in W. The battery is charging and the house is exporting.
    0x406D: 0x10000 - 1500,  # battery_power
    0x406F: 6400,  # battery_soc, in hundredths
    0x409A: 11,  # grid_to_load_power
    0x409B: 700,  # pv_to_grid_power
    0x409C: 14,  # battery_to_grid_power
    0x409D: 13,  # battery_to_load_power
    0x409E: 1500,  # pv_to_battery_power
    0x409F: 27,  # grid_to_battery_power
    0x40A0: 790,  # reported_load_power. The house uses 800.
    0x40A1: 0x10000 - 700,  # grid_power
    0x40A5: 3000,  # pv_power
    # Status.
    0x4004: 2,  # working_mode
    **_uint32(0x4005, 0),  # display_faults
    **_uint32(0x4007, 0),  # master_faults
    **_uint32(0x4009, 0),  # master_faults_2
    **_uint32(0x400B, 0),  # slave_faults
    **_uint32(0x400D, 0),  # slave_faults_2
    0x400F: 7,  # error_count
    0x4010: 315,  # radiator_temperature, in tenths
    0x4031: 2301,  # grid_voltage, in tenths
    0x4032: 412,  # grid_current, in hundredths
    0x4033: 5001,  # grid_frequency, in hundredths
    0xA000: 2,  # battery_count
    **dict.fromkeys(range(0xA002, 0xA00A), 0),  # module_faults and module_warnings
    0xA00D: 9900,  # battery_soh, in hundredths
    0xA00E: 1042,  # battery_voltage, in tenths
    0xA00F: 0x10000 - 1440,  # battery_current, in hundredths
    0xA010: 214,  # battery_temperature, in tenths
    0xA011: 123,  # battery_cycles
    # Settings.
    0x3371: 1,  # user_mode
    0x3372: 0,
    0x3373: 80,
    0x3374: 12,  # minimum_soc
    # Slots: one of each kind in use, every day. The rest are empty.
    **dict.fromkeys(range(0x3604, 0x3630), 0),
    0x3604: 0b1,
    0x3605: 0b1,
    0x3606: 0x0100,  # From 01:00 to 06:30, at 90 %.
    0x3607: 0x061E,
    0x3608: 0x7F5A,
    0x361B: 0x1300,  # From 19:00 to 22:00, at 80 %.
    0x361C: 0x1600,
    0x361D: 0x7F50,
    # Daily counters, in hundredths of a kWh.
    **_uint32(0x40BF, 910),  # pv_energy
    **_uint32(0x40C7, 320),  # battery_charge_energy
    **_uint32(0x40CF, 230),  # battery_discharge_energy
    **_uint32(0x40DF, 1040),  # load_energy
    **_uint32(0x40EF, 150),  # grid_export_energy
    **_uint32(0x40F7, 470),  # grid_import_energy
    # Lifetime counters, in hundredths of a kWh.
    **_uint32(0x40C5, 1_000_100),  # total_pv_energy
    **_uint32(0x40CD, 200_200),  # total_battery_charge_energy
    **_uint32(0x40D5, 180_300),  # total_battery_discharge_energy
    **_uint32(0x40E5, 900_400),  # total_load_energy
    **_uint32(0x40F5, 300_500),  # total_grid_export_energy
    **_uint32(0x40FD, 250_600),  # total_grid_import_energy
    **_uint32(0x410D, 240_700),  # total_grid_consumption_energy
}


type Place = Bucket | Block
"""What can fail: a bucket of the polls, or the identity block."""

EVERYTHING: tuple[Place, ...] = (IDENTITY_BLOCK, *Bucket)


def _addresses(places: Iterable[Place]) -> set[int]:
    """Return where each block of these places starts."""
    return {
        block.address
        for place in places
        for block in ((place,) if isinstance(place, Block) else BLOCKS[place])
    }


class _Unit(MockModbusUnit):
    """A unit that can be slow to answer."""

    def __init__(self, connection: _Connection, unit_id: int) -> None:
        super().__init__(connection, unit_id)
        self._device = connection.device

    @override
    async def read_holding_registers(self, address: int, count: int) -> list[int]:
        await self._ensure_connected()
        if self._device.before_read is not None:
            await self._device.before_read(address)
        return await super().read_holding_registers(address, count)

    @override
    async def write_register(self, address: int, value: int) -> None:
        await self._ensure_connected()
        self._device.writes.append((address, value))
        if self._device.before_write is not None:
            await self._device.before_write(address)
        if address not in self._device.forgets:
            await super().write_register(address, value)

    @override
    async def disconnect(self) -> None:
        await super().disconnect()
        if self._device.teardown_error is not None:
            raise self._device.teardown_error


class _Connection(MockModbusConnection):
    """A connection that can be slow to open."""

    def __init__(self, device: FakeAio3) -> None:
        super().__init__()
        self.device = device

    @override
    async def _connect_client(self) -> object:
        if self.device.before_connect is not None:
            await self.device.before_connect()
        self.device.links += 1
        return await super()._connect_client()

    @override
    def for_unit(self, unit_id: int) -> MockModbusUnit:
        if unit_id not in self._units:
            self._units[unit_id] = _Unit(self, unit_id)
        return self._units[unit_id]


class FakeAio3:
    """The device, across every connection opened to it.

    ``before_connect`` and ``before_read`` run where the real device takes its time.
    They can wait, move the clock, or raise what the Modbus client would. The second
    one gets the address, and so does ``before_write``. ``teardown_error`` is raised
    after closing a link. ``writes`` has every write received, and ``forgets`` the
    registers that take them and keep their old value.
    """

    def __init__(self) -> None:
        """Start answering, with no connections."""
        self.registers = dict(REGISTERS)
        self.before_connect: Callable[[], Awaitable[None]] | None = None
        self.before_read: Callable[[int], Awaitable[None]] | None = None
        self.before_write: Callable[[int], Awaitable[None]] | None = None
        self.teardown_error: ModbusError | None = None
        self.writes: list[tuple[int, int]] = []
        self.forgets: set[int] = set()
        self.links = 0
        self.connections: list[MockModbusConnection] = []
        self.params: list[ModbusTcpParams] = []
        self._units: list[MockModbusUnit] = []
        self._failure: ModbusError | None = None
        self._rejected: set[int] = set()
        self._dropped: set[int] = set()

    def open_connection(self, params: ModbusTcpParams) -> MockModbusConnection:
        """Stand in for the connection class of the ``modbus`` integration."""
        connection = _Connection(self)
        unit = connection.for_unit(UNIT_ID)
        unit.holding = self.registers  # type: ignore[assignment]
        self.params.append(params)
        self.connections.append(connection)
        self._units.append(unit)
        self._apply(unit)
        return connection

    @property
    def requests(self) -> int:
        """Number of reads received."""
        return sum(len(unit.read_events) for unit in self._units)

    def become(self, serial: str | None, device_type: int = AS1_DEVICE_TYPE) -> None:
        """Answer as another device. None is one without a serial number."""
        self.registers |= {0x8F00: device_type, **_text(0x8F03, serial)}

    def go_silent(self, error: ModbusError) -> None:
        """Stop answering."""
        self._failure = error
        self._apply_all()

    def reject(self, *places: Place) -> None:
        """Answer every read of these places with an exception response."""
        self._rejected = _addresses(places)
        self._apply_all()

    def drop_link_at(self, *places: Place) -> None:
        """Lose the connection on every read of these places."""
        self._dropped = _addresses(places)
        self._apply_all()

    def recover(self) -> None:
        """Answer everything again."""
        self._failure = None
        self._rejected = set()
        self._dropped = set()
        self._apply_all()

    def _apply_all(self) -> None:
        for unit in self._units:
            self._apply(unit)

    def _apply(self, unit: MockModbusUnit) -> None:
        unit.fail_requests(self._failure)
        for address in _addresses(EVERYTHING):
            error: ModbusError | None = None
            if address in self._dropped:
                error = ModbusConnectionError("connection lost")
            elif address in self._rejected:
                # The AIO3 sends the high byte of the address as the exception code.
                error = ModbusExceptionError.from_code(address >> 8)
            unit.fail_read(address, error)
