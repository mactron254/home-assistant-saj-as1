"""The registers of the slots, and the rules that a slot has to follow."""

from dataclasses import replace
from datetime import time

import pytest

from custom_components.saj_as1.api import (
    InvalidSlotError,
    Slot,
    SlotId,
    SlotKind,
    SlotProblem,
    Slots,
    slot_ids,
)
from custom_components.saj_as1.api.registers import WRITABLE_REGISTERS
from custom_components.saj_as1.api.slots import (
    check_slots,
    decode_slots,
    encode_slot,
    slot_registers,
)

CHARGE_1 = (SlotKind.CHARGE, 1)
CHARGE_2 = (SlotKind.CHARGE, 2)
DISCHARGE_1 = (SlotKind.DISCHARGE, 1)

NOTHING = dict.fromkeys(range(0x3604, 0x3630), 0)
EMPTY = decode_slots(NOTHING)
NIGHT = Slot(
    enabled=True, start=time(1), end=time(6), days=frozenset({0, 1}), power=2400
)


def test_where_each_slot_is() -> None:
    """As in SAJ's document: the first and last registers of each kind."""
    assert slot_registers(CHARGE_1) == (0x3606, 0x3607, 0x3608)
    assert slot_registers((SlotKind.CHARGE, 7)) == (0x3618, 0x3619, 0x361A)
    assert slot_registers(DISCHARGE_1) == (0x361B, 0x361C, 0x361D)
    assert slot_registers((SlotKind.DISCHARGE, 7)) == (0x362D, 0x362E, 0x362F)


def test_the_slots_and_the_mode_are_all_that_can_be_written() -> None:
    slots = {address for slot_id in slot_ids() for address in slot_registers(slot_id)}
    assert len(slots) == 7 * 3 * 2
    assert slots | {0x3371, 0x3604, 0x3605} == WRITABLE_REGISTERS


def test_a_slot_is_decoded_and_encoded() -> None:
    """1 is on Wednesday and Sunday, and 2 is there but not in use."""
    registers = NOTHING | {
        0x3604: 0b1000001,
        0x3606: 0x0D05,
        0x3607: 0x173B,
        0x3608: 0b0100_0100 << 8 | 41,
        0x3609: 0x0100,
        0x360B: 0x7F64,
    }
    slots = decode_slots(registers)

    assert slots[CHARGE_1] == Slot(
        enabled=True,
        start=time(13, 5),
        end=time(23, 59),
        days=frozenset({2, 6}),
        power=1230,
    )
    assert slots[CHARGE_2] == Slot(
        enabled=False,
        start=time(1),
        end=time(0),
        days=frozenset(range(7)),
        power=3000,
    )
    assert slots[SlotKind.CHARGE, 7].enabled
    assert not any(slot.enabled for slot in slots.discharge)
    for slot_id in slot_ids():
        for address, value in encode_slot(slot_id, slots[slot_id]).items():
            assert value == registers[address]


def test_a_register_that_is_not_a_time() -> None:
    slots = decode_slots(NOTHING | {0x3606: 0x1800, 0x3607: 0xFFFF})
    slot = slots[CHARGE_1]
    assert slot.start is None
    assert slot.end is None
    assert set(encode_slot(CHARGE_1, slot)) == {0x3608}


def test_a_slot_that_ends_when_another_starts_is_fine() -> None:
    wanted = (
        EMPTY.with_slot(CHARGE_1, NIGHT)
        .with_slot(CHARGE_2, replace(NIGHT, start=time(6), end=time(7)))
        .with_slot(DISCHARGE_1, replace(NIGHT, days=frozenset({2})))
    )
    check_slots(wanted, EMPTY)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"end": time(1)}, SlotProblem.TIMES),
        ({"end": time(0, 59)}, SlotProblem.TIMES),
        ({"start": None}, SlotProblem.TIMES),
        ({"end": None}, SlotProblem.TIMES),
        ({"days": frozenset()}, SlotProblem.DAYS),
        ({"power": 3030}, SlotProblem.POWER),
        ({"power": -30}, SlotProblem.POWER),
        ({"power": 1000}, SlotProblem.POWER),
    ],
)
def test_a_slot_that_makes_no_sense(
    change: dict[str, object], problem: SlotProblem
) -> None:
    bad = replace(NIGHT, **change)  # type: ignore[arg-type]
    with pytest.raises(InvalidSlotError) as error:
        check_slots(EMPTY.with_slot(CHARGE_2, bad), EMPTY)
    assert (error.value.slot_id, error.value.problem) == (CHARGE_2, problem)
    assert error.value.other is None


@pytest.mark.parametrize("other", [CHARGE_2, DISCHARGE_1])
@pytest.mark.parametrize(
    ("start", "end"), [(0, 2), (5, 7), (2, 3), (0, 23), (1, 6)], ids=str
)
def test_slots_that_overlap(other: SlotId, start: int, end: int) -> None:
    current = EMPTY.with_slot(CHARGE_1, NIGHT)
    clash = replace(NIGHT, start=time(start), end=time(end), days=frozenset({1, 5}))
    with pytest.raises(InvalidSlotError) as error:
        check_slots(current.with_slot(other, clash), current)
    assert (error.value.slot_id, error.value.problem) == (other, SlotProblem.OVERLAP)
    assert error.value.other == CHARGE_1


def test_what_was_there_before_does_not_get_in_the_way() -> None:
    """SAJ's app may allow what this does not, and its slots are not ours to judge."""
    crossing = replace(NIGHT, start=time(22), end=time(6))
    current = (
        EMPTY.with_slot(CHARGE_1, NIGHT)
        .with_slot(CHARGE_2, NIGHT)
        .with_slot(DISCHARGE_1, crossing)
        .with_slot((SlotKind.DISCHARGE, 2), replace(NIGHT, days=frozenset()))
        .with_slot((SlotKind.DISCHARGE, 3), replace(NIGHT, start=None, power=7650))
    )
    new = replace(NIGHT, start=time(12), end=time(13))
    check_slots(current.with_slot((SlotKind.CHARGE, 7), new), current)


def test_a_slot_can_always_be_taken_out_of_use() -> None:
    broken = replace(NIGHT, start=None, days=frozenset(), power=7650)
    current = EMPTY.with_slot(CHARGE_1, broken)
    check_slots(current.with_slot(CHARGE_1, replace(broken, enabled=False)), current)
    with pytest.raises(InvalidSlotError):
        check_slots(current, EMPTY.with_slot(CHARGE_1, replace(broken, enabled=False)))


def test_a_slot_that_is_not_in_use_may_be_half_filled_in() -> None:
    half = replace(NIGHT, enabled=False, end=None, days=frozenset())
    check_slots(EMPTY.with_slot(CHARGE_1, half), EMPTY)
    with pytest.raises(InvalidSlotError):
        check_slots(EMPTY.with_slot(CHARGE_1, replace(half, power=9000)), EMPTY)


def test_all_the_slots_of_a_kind_can_be_replaced() -> None:
    seven = (NIGHT,) * 7
    assert EMPTY.with_kind(SlotKind.DISCHARGE, seven) == Slots(
        charge=EMPTY.charge, discharge=seven
    )
    assert EMPTY.with_kind(SlotKind.CHARGE, seven).of(SlotKind.CHARGE) == seven
