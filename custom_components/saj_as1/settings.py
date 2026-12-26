"""The settings of the battery as Home Assistant shows them and asks for them.

The library has its own slots, with registers in mind. Here they are what people write
in an automation, and what the card and the answer of ``get_slots`` get.
"""

from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import time
from typing import Any, Final

import probatio

from homeassistant.const import WEEKDAYS
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util.json import JsonObjectType, JsonValueType

from .api import (
    POWER_STEP,
    RATED_POWER,
    SLOT_COUNT,
    Settings,
    Slot,
    SlotKind,
    Slots,
    SlotsNotReadableError,
    UserMode,
)
from .const import DOMAIN
from .const import SajAs1ServiceArgument as Argument

type Plan = Callable[[Settings], Settings]
"""What to change, as the library asks for it."""

MODES: Final = [
    mode.name.lower()
    for mode in (UserMode.SELF_USE, UserMode.TIME_OF_USE, UserMode.BACKUP)
]
"""The modes to choose from. Manual maintenance is left out on purpose."""


def _time(value: Any) -> time:
    """Take a time without its seconds, which the battery has no room for."""
    return cv.time(value).replace(second=0, microsecond=0)


def _power(value: float) -> int:
    """Take the nearest power that the battery can store."""
    return int(value / POWER_STEP + 0.5) * POWER_STEP


def _without_repeated_numbers(slots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    numbers = [slot[Argument.SLOT] for slot in slots]
    if len(set(numbers)) < len(numbers):
        raise probatio.Invalid("the same slot is there more than once")
    return slots


SLOT_NUMBER: Final = probatio.All(
    probatio.Coerce(int), probatio.Range(min=1, max=SLOT_COUNT)
)
SLOT_CONTENTS: Final[dict[Argument, Any]] = {
    Argument.START: _time,
    Argument.END: _time,
    Argument.DAYS: probatio.All(cv.ensure_list, [probatio.In(WEEKDAYS)]),
    Argument.POWER: probatio.All(
        probatio.Coerce(float), probatio.Range(min=0, max=RATED_POWER), _power
    ),
}
SLOT_LIST: Final = probatio.All(
    cv.ensure_list,
    [
        {
            probatio.Required(Argument.SLOT): SLOT_NUMBER,
            **{probatio.Required(key): value for key, value in SLOT_CONTENTS.items()},
        }
    ],
    _without_repeated_numbers,
)
"""The slots of a kind that are to be in use, and no others."""


def mode_name(mode: int) -> str | None:
    """Return the key of a user mode, or None for one the library does not know."""
    return UserMode(mode).name.lower() if mode in UserMode else None


def slots_in_use(slots: Slots, kind: SlotKind) -> list[JsonValueType]:
    """Return the slots of a kind that are in use, each with its number."""
    return [
        describe_slot(number, slot)
        for number, slot in enumerate(slots.of(kind), 1)
        if slot.enabled
    ]


def describe_slot(number: int, slot: Slot) -> JsonObjectType:
    """Return a slot with the fields of the actions."""
    return {
        Argument.SLOT.value: number,
        Argument.START.value: _hour_and_minute(slot.start),
        Argument.END.value: _hour_and_minute(slot.end),
        Argument.DAYS.value: [WEEKDAYS[day] for day in sorted(slot.days)],
        Argument.POWER.value: slot.power,
    }


def _hour_and_minute(value: time | None) -> str | None:
    return None if value is None else value.isoformat("minutes")


def _library_values(contents: Mapping[str, Any]) -> dict[str, Any]:
    """Return validated contents with the names and types of the library's ``Slot``."""
    values: dict[str, Any] = {
        key.value: contents[key] for key in SLOT_CONTENTS if key in contents
    }
    if Argument.DAYS in values:
        values[Argument.DAYS] = frozenset(map(WEEKDAYS.index, contents[Argument.DAYS]))
    return values


def _slots_of(settings: Settings) -> Slots:
    if settings.slots is None:
        raise SlotsNotReadableError("the slots have not been read")
    return settings.slots


def plan_mode(mode: str) -> Plan:
    """Change the user mode."""
    return lambda current: replace(current, user_mode=UserMode[mode.upper()].value)


def plan_slot(
    kind: SlotKind, number: int, contents: Mapping[str, Any], enabled: bool | None
) -> Plan:
    """Change one slot. What is not given stays as it is."""

    def plan(current: Settings) -> Settings:
        slots = _slots_of(current)
        slot = replace(slots[kind, number], **_library_values(contents))
        if enabled is not None:
            slot = replace(slot, enabled=enabled)
        return replace(current, slots=slots.with_slot((kind, number), slot))

    return plan


def plan_slots(wanted: Mapping[SlotKind, list[dict[str, Any]]]) -> Plan:
    """Leave only these slots in use. A kind that is not given stays as it is.

    The battery keeps the hours of the others, as SAJ's registers allow.
    """

    def plan(current: Settings) -> Settings:
        slots = _slots_of(current)
        for kind, given in wanted.items():
            by_number = {slot[Argument.SLOT]: slot for slot in given}
            slots = slots.with_kind(
                kind,
                tuple(
                    Slot(enabled=True, **_library_values(by_number[number]))
                    if number in by_number
                    else replace(slot, enabled=False)
                    for number, slot in enumerate(slots.of(kind), 1)
                ),
            )
        return replace(current, slots=slots)

    return plan


def plan_card(base: Mapping[str, Any], changes: Mapping[str, Any]) -> Plan:
    """Change what the user has edited in the card, if it is still what they saw.

    ``base`` has what the card was showing. The battery may have been changed from SAJ's
    app since the last poll, and the user has to see that before replacing it.
    """
    slots = {kind: changes[kind.value] for kind in SlotKind if kind.value in changes}

    def plan(current: Settings) -> Settings:
        now: dict[str, Any] = {"mode": mode_name(current.user_mode)}
        if slots:
            now |= {
                kind.value: slots_in_use(_slots_of(current), kind) for kind in slots
            }
        if any(now[part] != base.get(part) for part in changes):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="changed_meanwhile"
            )
        if slots:
            current = plan_slots(slots)(current)
        if "mode" in changes:
            current = plan_mode(changes["mode"])(current)
        return current

    return plan
