"""Names of the faults that the inverter and the battery modules report.

SAJ numbers the ones of the inverter from 1 to 96, and prints errors in red and warnings
in yellow. The ones of the battery modules have no number, only a bit. The codes and
bits that SAJ marks as reserved are not here, so they never count as a fault.

A few codes share a name, because both controllers of the inverter watch the grid and
each one has its own code for the same thing.
"""

from types import MappingProxyType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping

INVERTER_ERRORS: Mapping[int, str] = MappingProxyType(
    {
        1: "controller_communication_lost",
        2: "temperature_high",
        3: "temperature_low",
        4: "dc_injection",
        5: "sync_pulse",
        6: "relay",
        7: "memory",
        8: "battery_input_short_circuit",
        9: "battery_voltage_high",
        10: "battery_open_circuit",
        11: "dc_overcurrent",
        12: "battery_discharge",
        13: "battery_controller_overcurrent",
        14: "bus_soft_start_timeout",
        15: "bus_voltage_high",
        16: "bus_voltage_low",
        17: "bus_voltage_high_hardware",
        18: "inverter_overcurrent",
        19: "inverter_overcurrent_hardware",
        20: "inverter_short_circuit",
        21: "overload",
        33: "fan",
        34: "output_terminal",
        35: "inverter_waveform",
        36: "bms_communication_lost",
        65: "display_communication_lost",
        66: "display_memory",
        67: "display_clock",
        68: "bms",
    }
)
"""Name of each error code of the inverter."""

INVERTER_WARNINGS: Mapping[int, str] = MappingProxyType(
    {
        25: "grid_voltage_high",
        26: "grid_voltage_low",
        27: "grid_frequency_high",
        28: "grid_frequency_low",
        29: "grid_lost",
        30: "grid_voltage_high_10_min",
        31: "overload",
        49: "grid_voltage_mismatch",
        50: "grid_frequency_mismatch",
        51: "ground_lost",
        52: "live_neutral_wrong",
        53: "can_communication_lost",
        54: "battery_charge_low",
        55: "battery_voltage_high",
        56: "battery_voltage_low",
        57: "grid_voltage_high",
        58: "grid_voltage_low",
        59: "grid_frequency_high",
        60: "grid_frequency_low",
        61: "grid_lost",
        81: "cell_voltage_high",
        82: "cell_voltage_low",
        83: "battery_charge_current_high",
        85: "battery_discharge_current_high",
        86: "battery_discharge_temperature_high",
        87: "battery_charge_temperature_high",
        88: "bms_voltage_low",
        89: "bms_communication_lost",
        91: "meter_communication_lost",
        92: "drm0",
    }
)
"""Name of each warning code of the inverter."""

MODULE_ERRORS: Mapping[int, str] = MappingProxyType(
    {
        1: "module_voltage_high",
        2: "module_voltage_low",
        3: "module_temperature_high",
        4: "module_temperature_low",
        5: "module_mosfet_temperature_high",
        6: "module_ambient_temperature_high",
        7: "module_discharge_current_high",
        8: "module_charge_current_high",
        9: "module_short_circuit",
        11: "module_internal",
        12: "module_voltage_detection",
        13: "module_current_detection",
        14: "module_temperature_detection",
        15: "module_mosfet_detection",
    }
)
"""Name of each bit in the fault word of a battery module."""

_ONLY_ERRORS = range(12, 16)

MODULE_WARNINGS: Mapping[int, str] = MappingProxyType(
    {bit: name for bit, name in MODULE_ERRORS.items() if bit not in _ONLY_ERRORS}
)
"""Name of each bit in the warning word of a battery module, which has fewer."""


def active_codes(word: int, lowest: int = 0) -> Iterator[int]:
    """Yield the code of each bit that is set. ``lowest`` is the code of bit 0."""
    return (lowest + bit for bit in range(word.bit_length()) if word >> bit & 1)


def names_of(codes: Iterable[int], names: Mapping[int, str]) -> Iterator[str]:
    """Yield the names of the codes that have one."""
    return (names[code] for code in codes if code in names)
