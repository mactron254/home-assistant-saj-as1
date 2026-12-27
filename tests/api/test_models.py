"""Register map and decoding, with expected values worked out by hand."""

import pytest

from custom_components.saj_as1.api import Bucket, LowData, UserMode, WorkingMode
from custom_components.saj_as1.api.models import (
    decode_config,
    decode_device_day,
    decode_high,
    decode_low,
    decode_medium,
)
from custom_components.saj_as1.api.registers import BLOCKS

MINUS_TWO = 65534


def registers(bucket: Bucket, values: dict[int, int]) -> dict[int, int]:
    """Return a whole bucket of zeros with some registers set."""
    result = {
        address: 0
        for block in BLOCKS[bucket]
        for address in range(block.address, block.address + block.count)
    }
    assert values.keys() <= result.keys()
    return result | values


def test_register_map() -> None:
    layout = {
        bucket: [(block.address, block.count, block.sensitive) for block in blocks]
        for bucket, blocks in BLOCKS.items()
    }
    assert layout == {
        Bucket.HIGH: [(0x406D, 1, False), (0x406F, 1, False), (0x4099, 13, False)],
        Bucket.MEDIUM: [
            (0x4004, 13, False),
            (0x4031, 3, False),
            (0xA000, 18, False),
        ],
        Bucket.CONFIG: [(0x3371, 4, True), (0x3604, 44, True)],
        Bucket.LOW: [(0x40BF, 80, False)],
    }


def test_high_bucket() -> None:
    values = {
        0x406D: 65286,
        0x406F: 7625,
        0x409A: 11,
        0x409B: 12,
        0x409C: 13,
        0x409D: 14,
        0x409E: 15,
        0x409F: 16,
        0x40A0: 17,
        0x40A1: 65036,
        0x40A5: 18,
    }
    data = decode_high(registers(Bucket.HIGH, values))
    assert data.battery_power == -250
    assert data.battery_soc == 76.25
    assert data.grid_to_load_power == 11
    assert data.pv_to_grid_power == 12
    assert data.battery_to_grid_power == 13
    assert data.battery_to_load_power == 14
    assert data.pv_to_battery_power == 15
    assert data.grid_to_battery_power == 16
    assert data.reported_load_power == 17
    assert data.grid_power == -500
    assert data.pv_power == 18


def test_one_way_powers_are_never_negative() -> None:
    one_way = (*range(0x409A, 0x40A1), 0x40A5)
    data = decode_high(registers(Bucket.HIGH, dict.fromkeys(one_way, MINUS_TWO)))
    assert data.grid_to_load_power == 0
    assert data.pv_to_grid_power == 0
    assert data.battery_to_grid_power == 0
    assert data.battery_to_load_power == 0
    assert data.pv_to_battery_power == 0
    assert data.grid_to_battery_power == 0
    assert data.reported_load_power == 0
    assert data.pv_power == 0


@pytest.mark.parametrize(
    ("values", "house"),
    [
        pytest.param({0x40A1: 120}, 120, id="idle, and too little for the device"),
        pytest.param({0x40A1: 180, 0x409A: 180, 0x40A0: 180}, 180, id="idle"),
        pytest.param(
            {0x40A5: 500, 0x40A1: 65436, 0x409B: 100, 0x4099: 400, 0x40A0: 500},
            400,
            id="idle with sun",
        ),
        pytest.param(
            {0x406D: 300, 0x409D: 150, 0x409C: 80, 0x40A1: 65456, 0x40A0: 300},
            150,
            id="discharging, and some is exported",
        ),
        pytest.param(
            {0x406D: 300, 0x409D: 230, 0x40A1: 40, 0x40A0: 300},
            270,
            id="discharging, and the grid gives too little for its flow",
        ),
        pytest.param(
            {
                0x406D: 64636,
                0x40A5: 1200,
                0x4099: 80,
                0x409B: 150,
                0x409E: 970,
                0x40A1: 65386,
                0x40A0: 300,
            },
            80,
            id="charging from the sun",
        ),
        pytest.param(
            {0x406D: 62836, 0x409A: 330, 0x409F: 2770, 0x40A1: 3100, 0x40A0: 400},
            330,
            id="charging from the grid",
        ),
        pytest.param({0x40A5: 100, 0x40A1: 65236}, 0, id="never negative"),
    ],
)
def test_power_of_the_house(values: dict[int, int], house: int) -> None:
    """Neither what the inverter uses nor what is exported counts as the house."""
    data = decode_high(registers(Bucket.HIGH, values))
    assert data.load_power == house


def test_medium_bucket() -> None:
    values = {
        0x4004: 2,
        0x4005: 1,
        0x4006: 34464,
        0x4007: 2,
        0x4008: 34465,
        0x4009: 3,
        0x400A: 34466,
        0x400B: 4,
        0x400C: 34467,
        0x400D: 5,
        0x400E: 34468,
        0x400F: 7,
        0x4010: 65436,
        0x4031: 2304,
        0x4032: 65411,
        0x4033: 4985,
        0xA000: 1,
        **dict(enumerate((11, 21, 12, 22, 13, 23, 14, 24), 0xA002)),
        0xA00D: 9730,
        0xA00E: 505,
        0xA00F: 65036,
        0xA010: 65361,
        0xA011: 345,
    }
    data = decode_medium(registers(Bucket.MEDIUM, values))
    assert data.working_mode == 2
    assert data.display_faults == 100_000
    assert data.master_faults == 165_537
    assert data.master_faults_2 == 231_074
    assert data.slave_faults == 296_611
    assert data.slave_faults_2 == 362_148
    assert data.error_count == 7
    assert data.radiator_temperature == -10.0
    assert data.grid_voltage == 230.4
    assert data.grid_current == -1.25
    assert data.grid_frequency == 49.85
    assert data.battery_count == 1
    assert data.module_faults == (11, 12, 13, 14)
    assert data.module_warnings == (21, 22, 23, 24)
    assert data.battery_soh == 97.3
    assert data.battery_voltage == 50.5
    assert data.battery_current == -5.0
    assert data.battery_temperature == -17.5
    assert data.battery_cycles == 345


@pytest.mark.parametrize(
    ("raw", "percent"), [(0x3E50, 80), (0x4146, 70), (0x7F64, 100), (0x7F00, 0)]
)
def test_power_limit_is_the_low_byte(raw: int, percent: int) -> None:
    data = decode_config(registers(Bucket.CONFIG, {0x3608: raw, 0x361D: raw}))
    assert data.charge_power_percent == percent
    assert data.discharge_power_percent == percent


def test_minimum_charge() -> None:
    data = decode_config(registers(Bucket.CONFIG, {0x3371: 1, 0x3373: 80, 0x3374: 35}))
    assert data.minimum_soc == 35


def test_user_mode_accepts_values_outside_the_enum() -> None:
    known = decode_config(registers(Bucket.CONFIG, {0x3371: 1}))
    unknown = decode_config(registers(Bucket.CONFIG, {0x3371: 9}))
    assert known.user_mode == UserMode.SELF_USE
    assert unknown.user_mode == 9


def test_working_mode_accepts_values_outside_the_enum() -> None:
    known = decode_medium(registers(Bucket.MEDIUM, {0x4004: 1}))
    unknown = decode_medium(registers(Bucket.MEDIUM, {0x4004: 10}))
    assert known.working_mode == WorkingMode.WAITING
    assert unknown.working_mode == 10
    assert unknown.working_mode not in WorkingMode


def test_working_modes_are_the_ones_of_the_r5_protocol() -> None:
    assert [mode.name for mode in sorted(WorkingMode)] == [
        "INITIALIZING",
        "WAITING",
        "RUNNING",
        "OFF_GRID",
        "ON_GRID_WITH_LOAD",
        "FAULT",
        "UPDATE",
        "DEBUG",
        "SELF_CHECK",
        "RESET",
    ]
    assert sorted(WorkingMode) == list(range(10))


def test_user_modes_are_the_ones_of_the_protocol() -> None:
    assert {mode.value: mode.name for mode in UserMode} == {
        1: "SELF_USE",
        2: "TIME_OF_USE",
        3: "BACKUP",
        4: "MANUAL",
    }


@pytest.mark.parametrize(
    ("address", "field"),
    [
        (0x40C5, "total_pv_energy"),
        (0x40CD, "total_battery_charge_energy"),
        (0x40D5, "total_battery_discharge_energy"),
        (0x40E5, "total_load_energy"),
        (0x40F5, "total_grid_export_energy"),
        (0x40FD, "total_grid_import_energy"),
        (0x410D, "total_grid_consumption_energy"),
    ],
)
def test_energy_counters_are_32_bits_high_word_first(address: int, field: str) -> None:
    data = decode_low(registers(Bucket.LOW, {address: 2, address + 1: 34464}))

    assert getattr(data, field) == 1655.36
    others = [getattr(data, name) for name in data.__slots__ if name != field]
    assert others == [0.0] * 6


@pytest.mark.parametrize(
    ("address", "field"),
    [
        (0x40BF, "pv_energy"),
        (0x40C7, "battery_charge_energy"),
        (0x40CF, "battery_discharge_energy"),
        (0x40DF, "load_energy"),
        (0x40EF, "grid_export_energy"),
        (0x40F7, "grid_import_energy"),
    ],
)
def test_daily_counters_are_32_bits_too(address: int, field: str) -> None:
    raw = registers(Bucket.LOW, {address: 1, address + 1: 2})
    data = decode_device_day(raw)

    assert getattr(data, field) == 655.38
    assert [getattr(data, name) for name in data.__slots__ if name != field] == [
        0.0
    ] * 5
    assert not any(getattr(decode_low(raw), name) for name in LowData.__slots__)
