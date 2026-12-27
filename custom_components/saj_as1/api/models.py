"""Decoded values, and the functions that build them from raw registers.

Decoders take the registers of a whole bucket as an ``address -> raw value`` mapping,
so each field below shows the protocol address it comes from.

Address, type and scale of every field match the ``saj_as1_modbus`` integration by
mactron254 (v1.0.2) unless its comment says "not in saj_as1_modbus". Names follow what
each register did in logged data, which is not always what that integration calls it.
The README lists the differences.
"""

from dataclasses import dataclass
from enum import IntEnum
from typing import TYPE_CHECKING

from .faults import (
    INVERTER_ERRORS,
    INVERTER_WARNINGS,
    MODULE_ERRORS,
    MODULE_WARNINGS,
    active_codes,
    names_of,
)
from .slots import SlotKind, decode_slots

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from .slots import Slots

type Registers = Mapping[int, int]
"""Raw unsigned 16-bit values by register address."""

_SIGN_BIT = 0x8000
_AS1_DEVICE_TYPE = 0x0052
_NO_VERSION = 0xFFFF


def _int16(registers: Registers, address: int) -> int:
    value = registers[address]
    return value - 0x10000 if value & _SIGN_BIT else value


def _uint32(registers: Registers, address: int) -> int:
    """Two registers, high word first."""
    return registers[address] << 16 | registers[address + 1]


def _tenths(value: int) -> float:
    return round(value / 10, 1)


def _hundredths(value: int) -> float:
    return round(value / 100, 2)


def _low_byte(value: int) -> int:
    return value & 0xFF


def _text(registers: Registers, address: int, count: int) -> str | None:
    """ASCII text, two characters per register, high byte first and padded with zeros.

    Returns None unless it is printable and holds something other than zeros.
    """
    raw = b"".join(registers[a].to_bytes(2) for a in range(address, address + count))
    text = raw.rstrip(b"\0").decode("latin-1").strip(" ")
    usable = text.isascii() and text.isprintable() and text.strip("0")
    return text if usable else None


def _version(value: int) -> str | None:
    """Thousandths, as text to keep the trailing zeros."""
    return None if value == _NO_VERSION else f"{value // 1000}.{value % 1000:03}"


class WorkingMode(IntEnum):
    """What the inverter is doing (register 0x4004).

    The list is the one of SAJ's R5, R6 and C6 inverters, because the document of the
    AS1 has none. Only WAITING and RUNNING have been seen on an AS1, and they fit.
    """

    INITIALIZING = 0
    WAITING = 1
    RUNNING = 2
    OFF_GRID = 3
    ON_GRID_WITH_LOAD = 4
    FAULT = 5
    UPDATE = 6
    DEBUG = 7
    SELF_CHECK = 8
    RESET = 9


class UserMode(IntEnum):
    """Operating mode selected by the user (register 0x3371)."""

    SELF_USE = 1
    TIME_OF_USE = 2
    BACKUP = 3
    MANUAL = 4


@dataclass(frozen=True, slots=True, kw_only=True)
class HighData:
    """Power and state of charge.

    Attributes:
        battery_power: W. Positive while discharging, negative while charging.
        battery_soc: %.
        grid_to_load_power: W. Leaves out grid power that charges the battery.
        pv_to_grid_power: W. Leaves out battery power sent to the grid.
        battery_to_grid_power: W.
        battery_to_load_power: W. Leaves out battery power sent to the grid.
        pv_to_battery_power: W.
        grid_to_battery_power: W.
        reported_load_power: W. What the device gives as the power of the house. Do not
            show it: see ``load_power``.
        grid_power: W at the grid meter. Positive while importing, negative while
            exporting.
        pv_power: W.

    """

    battery_power: int
    battery_soc: float
    grid_to_load_power: int
    pv_to_grid_power: int
    battery_to_grid_power: int
    battery_to_load_power: int
    pv_to_battery_power: int
    grid_to_battery_power: int
    reported_load_power: int
    grid_power: int
    pv_power: int

    @property
    def load_power(self) -> int:
        """Power of the house in W, from what comes in and what goes out.

        There is no other register for it than the one of ``reported_load_power``. With
        the battery idle, that one is 0 until the house takes some 150 W. While the
        battery works, it leaves out what goes to the grid and counts what the inverter
        itself uses.

        The flows of the battery do not have what the inverter uses, and
        ``battery_power`` does. The flows of the grid are 0 up to 50 W, so
        ``grid_power`` is used for it.
        """
        battery = (
            self.battery_to_load_power
            + self.battery_to_grid_power
            - self.pv_to_battery_power
            - self.grid_to_battery_power
        )
        return max(0, self.pv_power + self.grid_power + battery)


@dataclass(frozen=True, slots=True, kw_only=True)
class MediumData:
    """Inverter status, grid measurements and battery management system.

    Attributes:
        working_mode: Raw value. Compare it with ``WorkingMode``, which may not list
            every value a firmware can report.
        display_faults: Fault word of the display board, with codes 65 to 96. This and
            the other fault words are raw. ``errors`` and ``warnings`` interpret them.
        master_faults: Fault word of the master controller, with codes 1 to 32.
        master_faults_2: A second one, whose meaning is not known.
        slave_faults: Fault word of the slave controller, with codes 33 to 64.
        slave_faults_2: A second one, whose meaning is not known.
        error_count: Raw value of SAJ's ``Error_Count``. It does not count the active
            errors: it is the same with every fault word at 0.
        radiator_temperature: °C.
        grid_voltage: V.
        grid_current: A, signed.
        grid_frequency: Hz.
        battery_count: Number of battery modules.
        module_faults: Fault word of each of the four possible battery modules.
        module_warnings: Warning word of each one.
        battery_soh: State of health in %.
        battery_voltage: V.
        battery_current: A. Positive while discharging, negative while charging.
        battery_temperature: °C.
        battery_cycles: Charge cycles.

    """

    working_mode: int
    display_faults: int
    master_faults: int
    master_faults_2: int
    slave_faults: int
    slave_faults_2: int
    error_count: int
    radiator_temperature: float
    grid_voltage: float
    grid_current: float
    grid_frequency: float
    battery_count: int
    module_faults: tuple[int, ...]
    module_warnings: tuple[int, ...]
    battery_soh: float
    battery_voltage: float
    battery_current: float
    battery_temperature: float
    battery_cycles: int

    @property
    def errors(self) -> tuple[str, ...]:
        """Names of the active errors, the ones that SAJ prints in red."""
        return self._names(INVERTER_ERRORS, self.module_faults, MODULE_ERRORS)

    @property
    def warnings(self) -> tuple[str, ...]:
        """Names of the active warnings, the ones that SAJ prints in yellow."""
        return self._names(INVERTER_WARNINGS, self.module_warnings, MODULE_WARNINGS)

    def _names(
        self,
        inverter: Mapping[int, str],
        module_words: Iterable[int],
        module: Mapping[int, str],
    ) -> tuple[str, ...]:
        """Return each name once, even if several codes or modules give it."""
        codes = (
            *active_codes(self.master_faults, lowest=1),
            *active_codes(self.slave_faults, lowest=33),
            *active_codes(self.display_faults, lowest=65),
        )
        bits = [bit for word in module_words for bit in active_codes(word)]
        return tuple(
            dict.fromkeys((*names_of(codes, inverter), *names_of(bits, module)))
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ConfigData:
    """User settings.

    Attributes:
        user_mode: Raw operating mode. Compare it with ``UserMode``, which may not
            list every value a firmware can report.
        minimum_soc: Charge at which the battery stops discharging while there is grid,
            in %. Raw value of SAJ's ``ACC_BatSetSOC_L``.
        charge_power_percent: Power limit of the first charging slot, in %.
        discharge_power_percent: Power limit of the first discharging slot, in %.
        slots: Every charge and discharge slot. None if the device only lets the power
            of the first ones be read.

    """

    user_mode: int
    minimum_soc: int
    charge_power_percent: int
    discharge_power_percent: int
    slots: Slots | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Settings:
    """The part of ``ConfigData`` that can be changed.

    Attributes:
        user_mode: Raw operating mode, as in ``ConfigData``.
        slots: None if they were not asked for.

    """

    user_mode: int
    slots: Slots | None


@dataclass(frozen=True, slots=True, kw_only=True)
class LowData:
    """Lifetime energy counters, in kWh.

    In ``SajData`` they include what the device has forgotten. See ``counters``.

    ``saj_as1_modbus`` uses the names ``total_grid_import_energy`` and
    ``total_grid_export_energy`` for other registers: 0x410D and 0x40FD.

    Attributes:
        total_pv_energy: PV production.
        total_battery_charge_energy: Energy charged into the battery.
        total_battery_discharge_energy: Energy discharged from the battery.
        total_load_energy: Energy used by the loads.
        total_grid_export_energy: Energy sent to the grid. SAJ's ``Total_SellEnergy``
            (0x40F5). It matches the lifetime export that SAJ's app shows.
        total_grid_import_energy: Energy taken from the grid. SAJ's
            ``Total_FeedInEnergy`` (0x40FD). Despite that name, it matches the lifetime
            import that SAJ's app shows.
        total_grid_consumption_energy: SAJ's ``Total_GridConsumpEnergy`` (0x410D). Not
            the import counter for an energy dashboard: its lifetime value is about 4 %
            below 0x40FD. Grid energy used to charge the battery explains most of the
            gap, but not all of it.

    """

    total_pv_energy: float
    total_battery_charge_energy: float
    total_battery_discharge_energy: float
    total_load_energy: float
    total_grid_export_energy: float
    total_grid_import_energy: float
    total_grid_consumption_energy: float


@dataclass(frozen=True, slots=True, kw_only=True)
class DayEnergy:
    """Energy of one day so far, in kWh.

    Each field is the part of the total with the same name in ``LowData``.
    """

    pv_energy: float
    battery_charge_energy: float
    battery_discharge_energy: float
    load_energy: float
    grid_export_energy: float
    grid_import_energy: float


@dataclass(frozen=True, slots=True, kw_only=True)
class SajData:
    """Last good values of each bucket. A bucket that was never read is None.

    ``device_day`` has the daily counters of the device, which are read with ``low``.
    They start again when its own clock says so, and what they do then has not been
    seen. For the energy of the day, use ``SajAs1Client.energy_on``.
    """

    high: HighData | None = None
    medium: MediumData | None = None
    config: ConfigData | None = None
    low: LowData | None = None
    device_day: DayEnergy | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class DeviceIdentity:
    """What the device says about itself. None of it is in saj_as1_modbus.

    Attributes:
        device_type: Raw device type. ``is_as1`` tells whether it is an AS1.
        serial_number: Serial number of the device, not of its battery modules. None if
            it is empty, all zeros or not printable ASCII.
        product_code: SAJ's product code, or None under the same conditions.
        display_software_version: Like "1.234". None if the device marks it as invalid,
            as with the rest of the versions.
        master_software_version: Master controller.
        slave_software_version: Slave controller.
        display_hardware_version: Display board.
        control_hardware_version: Control board.
        power_hardware_version: Power board.

    """

    device_type: int
    serial_number: str | None
    product_code: str | None
    display_software_version: str | None
    master_software_version: str | None
    slave_software_version: str | None
    display_hardware_version: str | None
    control_hardware_version: str | None
    power_hardware_version: str | None

    @property
    def is_as1(self) -> bool:
        """Whether the device type is the one SAJ assigns to the AS1 series."""
        return self.device_type == _AS1_DEVICE_TYPE


def decode_high(registers: Registers) -> HighData:
    """Decode the HIGH bucket."""
    return HighData(
        battery_power=_int16(registers, 0x406D),
        battery_soc=_hundredths(registers[0x406F]),
        # One-way flows and totals: small negative readings are noise around zero.
        grid_to_load_power=max(0, _int16(registers, 0x409A)),
        pv_to_grid_power=max(0, _int16(registers, 0x409B)),
        battery_to_grid_power=max(0, _int16(registers, 0x409C)),
        battery_to_load_power=max(0, _int16(registers, 0x409D)),
        pv_to_battery_power=max(0, _int16(registers, 0x409E)),
        grid_to_battery_power=max(0, _int16(registers, 0x409F)),
        reported_load_power=max(0, _int16(registers, 0x40A0)),
        grid_power=_int16(registers, 0x40A1),  # not in saj_as1_modbus
        pv_power=max(0, _int16(registers, 0x40A5)),
    )


def decode_medium(registers: Registers) -> MediumData:
    """Decode the MEDIUM bucket."""
    return MediumData(
        working_mode=registers[0x4004],
        # Not in saj_as1_modbus, like the words of the battery modules.
        display_faults=_uint32(registers, 0x4005),
        master_faults=_uint32(registers, 0x4007),
        master_faults_2=_uint32(registers, 0x4009),
        slave_faults=_uint32(registers, 0x400B),
        slave_faults_2=_uint32(registers, 0x400D),
        error_count=registers[0x400F],
        radiator_temperature=_tenths(_int16(registers, 0x4010)),
        grid_voltage=_tenths(registers[0x4031]),
        grid_current=_hundredths(_int16(registers, 0x4032)),
        grid_frequency=_hundredths(registers[0x4033]),
        battery_count=registers[0xA000],
        module_faults=tuple(registers[a] for a in range(0xA002, 0xA00A, 2)),
        module_warnings=tuple(registers[a] for a in range(0xA003, 0xA00A, 2)),
        battery_soh=_hundredths(registers[0xA00D]),
        battery_voltage=_tenths(registers[0xA00E]),
        battery_current=_hundredths(_int16(registers, 0xA00F)),
        battery_temperature=_tenths(_int16(registers, 0xA010)),
        battery_cycles=registers[0xA011],
    )


def decode_config(registers: Registers) -> ConfigData:
    """Decode the CONFIG bucket, whichever way the slots were read."""
    return ConfigData(
        user_mode=registers[0x3371],
        minimum_soc=registers[0x3374],  # not in saj_as1_modbus
        charge_power_percent=_low_byte(registers[0x3608]),
        discharge_power_percent=_low_byte(registers[0x361D]),
        slots=decode_slots(registers)
        if SlotKind.CHARGE.enable_register in registers
        else None,
    )


def decode_low(registers: Registers) -> LowData:
    """Decode the lifetime counters of the LOW bucket."""
    return LowData(
        total_pv_energy=_hundredths(_uint32(registers, 0x40C5)),
        total_battery_charge_energy=_hundredths(_uint32(registers, 0x40CD)),
        total_battery_discharge_energy=_hundredths(_uint32(registers, 0x40D5)),
        total_load_energy=_hundredths(_uint32(registers, 0x40E5)),
        # Not in saj_as1_modbus.
        total_grid_export_energy=_hundredths(_uint32(registers, 0x40F5)),
        total_grid_import_energy=_hundredths(_uint32(registers, 0x40FD)),
        total_grid_consumption_energy=_hundredths(_uint32(registers, 0x410D)),
    )


def decode_device_day(registers: Registers) -> DayEnergy:
    """Decode the daily counters of the LOW bucket. None is in saj_as1_modbus."""
    return DayEnergy(
        pv_energy=_hundredths(_uint32(registers, 0x40BF)),
        battery_charge_energy=_hundredths(_uint32(registers, 0x40C7)),
        battery_discharge_energy=_hundredths(_uint32(registers, 0x40CF)),
        load_energy=_hundredths(_uint32(registers, 0x40DF)),
        grid_export_energy=_hundredths(_uint32(registers, 0x40EF)),
        grid_import_energy=_hundredths(_uint32(registers, 0x40F7)),
    )


def decode_identity(registers: Registers) -> DeviceIdentity:
    """Decode the identity block."""
    return DeviceIdentity(
        device_type=registers[0x8F00],
        serial_number=_text(registers, 0x8F03, 10),
        product_code=_text(registers, 0x8F0D, 10),
        display_software_version=_version(registers[0x8F17]),
        master_software_version=_version(registers[0x8F18]),
        slave_software_version=_version(registers[0x8F19]),
        display_hardware_version=_version(registers[0x8F1A]),
        control_hardware_version=_version(registers[0x8F1B]),
        power_hardware_version=_version(registers[0x8F1C]),
    )
