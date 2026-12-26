"""Which bits of the fault words count, and under which name."""

import pytest

from custom_components.saj_as1.api import Bucket, MediumData
from custom_components.saj_as1.api.faults import (
    INVERTER_ERRORS,
    INVERTER_WARNINGS,
    MODULE_ERRORS,
    MODULE_WARNINGS,
)
from custom_components.saj_as1.api.models import decode_medium

from .test_models import registers

DISPLAY = 0x4005
MASTER = 0x4007
MASTER_2 = 0x4009
SLAVE = 0x400B
SLAVE_2 = 0x400D
MODULE_FAULTS = (0xA002, 0xA004, 0xA006, 0xA008)
MODULE_WARNING_WORDS = (0xA003, 0xA005, 0xA007, 0xA009)


def with_bits(address: int, *bits: int) -> dict[int, int]:
    """Return a 32-bit word, high register first, with these bits set."""
    word = sum(1 << bit for bit in bits)
    return {address: word >> 16, address + 1: word & 0xFFFF}


def medium(values: dict[int, int]) -> MediumData:
    """Decode a bucket of zeros with some registers set."""
    return decode_medium(registers(Bucket.MEDIUM, values))


def test_nothing_is_active_when_every_word_is_zero() -> None:
    assert medium({}).errors == medium({}).warnings == ()


@pytest.mark.parametrize(
    ("address", "bit", "errors", "warnings"),
    [
        # Codes 1, 21, 25 and 31, and the reserved 22 and 32.
        (MASTER, 0, ("controller_communication_lost",), ()),
        (MASTER, 20, ("overload",), ()),
        (MASTER, 24, (), ("grid_voltage_high",)),
        (MASTER, 30, (), ("overload",)),
        (MASTER, 21, (), ()),
        (MASTER, 31, (), ()),
        # Codes 33, 36, 49 and 61, and the reserved 37 and 64.
        (SLAVE, 0, ("fan",), ()),
        (SLAVE, 3, ("bms_communication_lost",), ()),
        (SLAVE, 16, (), ("grid_voltage_mismatch",)),
        (SLAVE, 28, (), ("grid_lost",)),
        (SLAVE, 4, (), ()),
        (SLAVE, 31, (), ()),
        # Codes 65, 68, 81 and 92, and the reserved 69, 84 and 96.
        (DISPLAY, 0, ("display_communication_lost",), ()),
        (DISPLAY, 3, ("bms",), ()),
        (DISPLAY, 16, (), ("cell_voltage_high",)),
        (DISPLAY, 27, (), ("drm0",)),
        (DISPLAY, 4, (), ()),
        (DISPLAY, 19, (), ()),
        (DISPLAY, 31, (), ()),
    ],
)
def test_one_bit_of_the_inverter(
    address: int, bit: int, errors: tuple[str, ...], warnings: tuple[str, ...]
) -> None:
    data = medium(with_bits(address, bit))
    assert (data.errors, data.warnings) == (errors, warnings)


@pytest.mark.parametrize("address", MODULE_FAULTS)
def test_the_fault_word_of_every_module_gives_errors(address: int) -> None:
    data = medium({address: 1 << 1 | 1 << 15})
    assert data.errors == ("module_voltage_high", "module_mosfet_detection")
    assert data.warnings == ()


@pytest.mark.parametrize("address", MODULE_WARNING_WORDS)
def test_the_warning_word_of_every_module_gives_warnings(address: int) -> None:
    data = medium({address: 1 << 2 | 1 << 11})
    assert data.errors == ()
    assert data.warnings == ("module_voltage_low", "module_internal")


def test_reserved_bits_of_the_modules_do_not_count() -> None:
    faults = dict.fromkeys(MODULE_FAULTS, 1 << 0 | 1 << 10)
    warnings = dict.fromkeys(MODULE_WARNING_WORDS, 1 << 0 | 1 << 10 | 0xF000)
    data = medium(faults | warnings)
    assert data.errors == data.warnings == ()


@pytest.mark.parametrize("address", [MASTER_2, SLAVE_2])
def test_words_without_a_known_meaning_do_not_count(address: int) -> None:
    data = medium(with_bits(address, *range(32)))
    assert data.errors == data.warnings == ()
    assert {data.master_faults_2, data.slave_faults_2} == {0, 0xFFFFFFFF}


def test_several_at_once_are_sorted_and_named_once() -> None:
    """Both controllers have a code for the lack of grid, and two modules agree."""
    data = medium(
        with_bits(MASTER, 8, 1, 28)
        | with_bits(SLAVE, 28, 0)
        | {0xA002: 1 << 3, 0xA006: 1 << 3 | 1 << 9, 0xA009: 1 << 4}
    )
    assert data.errors == (
        "temperature_high",
        "battery_voltage_high",
        "fan",
        "module_temperature_high",
        "module_short_circuit",
    )
    assert data.warnings == ("grid_lost", "module_temperature_low")


def test_every_code_is_an_error_a_warning_or_reserved() -> None:
    """The reserved ones, as SAJ's document lists them."""
    reserved = {22, 23, 24, 32, *range(37, 49), 62, 63, 64}
    reserved |= {*range(69, 81), 84, 90, *range(93, 97)}
    errors, warnings = set(INVERTER_ERRORS), set(INVERTER_WARNINGS)

    assert errors | warnings | reserved == set(range(1, 97))
    assert len(errors) + len(warnings) + len(reserved) == 96
    assert set(range(16)) - set(MODULE_ERRORS) == {0, 10}
    assert set(range(16)) - set(MODULE_WARNINGS) == {0, 10, 12, 13, 14, 15}
