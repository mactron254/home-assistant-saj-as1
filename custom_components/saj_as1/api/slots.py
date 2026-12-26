"""The charge and discharge slots of the time-of-use mode, and the rules they follow.

The device has room for seven of each. A slot is three registers, and a bit in one of
two more says whether it is in use.
"""

from dataclasses import dataclass, replace
from datetime import time
from enum import Enum
from typing import TYPE_CHECKING

from .exceptions import InvalidSlotError, SlotProblem

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from .models import Registers

SLOT_COUNT = 7
"""Slots of each kind."""

RATED_POWER = 3000
"""W of an AS1-3KS-5.1, of which the device stores a percentage."""

POWER_STEP = RATED_POWER // 100
"""W of 1 %, the smallest change."""

_REGISTERS_PER_SLOT = 3
_DAYS = range(7)


class SlotKind(Enum):
    """What the battery does during a slot."""

    CHARGE = "charge"
    DISCHARGE = "discharge"

    @property
    def enable_register(self) -> int:
        """Register with a bit for each slot in use. Bit 0 is the first one."""
        return _ENABLE_REGISTERS[self]


_ENABLE_REGISTERS = {SlotKind.CHARGE: 0x3604, SlotKind.DISCHARGE: 0x3605}
_FIRST_REGISTERS = {SlotKind.CHARGE: 0x3606, SlotKind.DISCHARGE: 0x361B}

type SlotId = tuple[SlotKind, int]
"""The kind of a slot and its number, from 1 to 7."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Slot:
    """One slot.

    Attributes:
        enabled: Whether it is in use. The device keeps the rest when it is not.
        start: None if the registers do not hold a time, as with the next one.
        end: Later than ``start`` on the same day.
        days: Days of the week. 0 is Monday, as in ``date.weekday``.
        power: W, in steps of ``POWER_STEP``.

    """

    enabled: bool
    start: time | None
    end: time | None
    days: frozenset[int]
    power: int

    def holds_the_same_as(self, other: Slot) -> bool:
        """Return whether both are equal, in use or not."""
        return replace(self, enabled=other.enabled) == other


@dataclass(frozen=True, slots=True, kw_only=True)
class Slots:
    """Every slot, in use or not. The first of each kind is number 1."""

    charge: tuple[Slot, ...]
    discharge: tuple[Slot, ...]

    def of(self, kind: SlotKind) -> tuple[Slot, ...]:
        """Return the slots of a kind."""
        return self.charge if kind is SlotKind.CHARGE else self.discharge

    def __getitem__(self, slot_id: SlotId) -> Slot:
        """Return one slot."""
        kind, number = slot_id
        return self.of(kind)[number - 1]

    def with_slot(self, slot_id: SlotId, slot: Slot) -> Slots:
        """Return the same slots with one replaced."""
        kind, number = slot_id
        slots = list(self.of(kind))
        slots[number - 1] = slot
        return self.with_kind(kind, tuple(slots))

    def with_kind(self, kind: SlotKind, slots: tuple[Slot, ...]) -> Slots:
        """Return the same slots with all of a kind replaced."""
        if kind is SlotKind.CHARGE:
            return replace(self, charge=slots)
        return replace(self, discharge=slots)


def slot_ids() -> Iterator[SlotId]:
    """Return every slot there is, in the order of its registers."""
    for kind in SlotKind:
        for number in range(1, SLOT_COUNT + 1):
            yield kind, number


def slot_registers(slot_id: SlotId) -> tuple[int, int, int]:
    """Return where a slot has its start, its end, and its days with its power."""
    kind, number = slot_id
    first = _FIRST_REGISTERS[kind] + _REGISTERS_PER_SLOT * (number - 1)
    return first, first + 1, first + 2


def enable_bit(slot_id: SlotId) -> int:
    """Return the bit of a slot in the enable register of its kind."""
    return 1 << (slot_id[1] - 1)


def decode_slots(registers: Registers) -> Slots:
    """Decode the registers from 0x3604 to 0x362F."""
    slots = {slot_id: _decode_slot(registers, slot_id) for slot_id in slot_ids()}
    return Slots(
        **{
            kind.value: tuple(slot for (k, _), slot in slots.items() if k is kind)
            for kind in SlotKind
        }
    )


def _decode_slot(registers: Registers, slot_id: SlotId) -> Slot:
    start, end, days_and_power = (registers[a] for a in slot_registers(slot_id))
    return Slot(
        enabled=bool(registers[slot_id[0].enable_register] & enable_bit(slot_id)),
        start=_decode_time(start),
        end=_decode_time(end),
        days=frozenset(day for day in _DAYS if days_and_power >> 8 & 1 << day),
        power=(days_and_power & 0xFF) * POWER_STEP,
    )


def _decode_time(value: int) -> time | None:
    """Take the hour from the high byte and the minute from the low one."""
    try:
        return time(value >> 8, value & 0xFF)
    except ValueError:
        return None


def encode_slot(slot_id: SlotId, slot: Slot) -> Mapping[int, int]:
    """Return the registers of a slot, except its enable bit.

    A time that is None is left out, so that its register stays as it is.
    """
    start, end, days_and_power = slot_registers(slot_id)
    days = sum(1 << day for day in slot.days)
    registers = {days_and_power: days << 8 | slot.power // POWER_STEP}
    for address, value in ((start, slot.start), (end, slot.end)):
        if value is not None:
            registers[address] = value.hour << 8 | value.minute
    return dict(sorted(registers.items()))


def check_slots(wanted: Slots, current: Slots) -> None:
    """Refuse slots that make no sense, among the ones that change.

    The others were there before, from SAJ's app, whose rules are not known. They must
    not get in the way of a change that has nothing to do with them.

    Raises:
        InvalidSlotError: Something is wrong with the first slot that it names.

    """
    changed = [i for i in slot_ids() if wanted[i] != current[i]]
    for slot_id in changed:
        slot = wanted[slot_id]
        if not slot.enabled and slot.holds_the_same_as(current[slot_id]):
            # Whatever it holds, it can always be taken out of use.
            continue
        if problem := _problem_with(slot):
            raise InvalidSlotError(slot_id, problem)
    for slot_id in changed:
        for other in slot_ids():
            if other != slot_id and _overlap(wanted[slot_id], wanted[other]):
                raise InvalidSlotError(slot_id, SlotProblem.OVERLAP, other)


def _problem_with(slot: Slot) -> SlotProblem | None:
    if not 0 <= slot.power <= RATED_POWER or slot.power % POWER_STEP:
        return SlotProblem.POWER
    if not slot.enabled:
        # It does nothing, so it may be half filled in.
        return None
    if slot.start is None or slot.end is None or slot.end <= slot.start:
        return SlotProblem.TIMES
    if not slot.days:
        return SlotProblem.DAYS
    return None


def _overlap(one: Slot, other: Slot) -> bool:
    """Return whether both are in use at some moment of the week.

    One that ends when the other starts is fine.
    """
    if not (one.enabled and other.enabled and one.days & other.days):
        return False
    if one.start is None or one.end is None or other.start is None or other.end is None:
        return False
    return one.start < other.end and other.start < one.end
