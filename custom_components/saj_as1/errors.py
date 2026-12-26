"""Explains to the user why the settings of the battery were not changed."""

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .api import (
    ChangeFailedError,
    ForbiddenWriteError,
    InvalidSlotError,
    SajError,
    SlotKind,
    SlotsNotReadableError,
    WrongDeviceError,
)
from .const import DOMAIN


def explain_failed_change(err: SajError) -> HomeAssistantError:
    """Return the error to show for one of the library.

    The ones that the user can put right with other values are validation errors.
    """
    match err:
        case InvalidSlotError():
            return _explain_invalid_slot(err)
        case ForbiddenWriteError():
            return ServiceValidationError(
                translation_domain=DOMAIN, translation_key="mode_not_available"
            )
        case ChangeFailedError():
            key = f"change_{err.reason.value}"
        case WrongDeviceError():
            key = "wrong_device"
        case SlotsNotReadableError():
            key = "slots_not_readable"
        case _:
            key = "change_not_started"
    return HomeAssistantError(translation_domain=DOMAIN, translation_key=key)


def _explain_invalid_slot(err: InvalidSlotError) -> ServiceValidationError:
    """Name the slot. Charge and discharge are words, so each has its own text."""
    kind, number = err.slot_id
    if err.other is None:
        key = f"{kind.value}_slot_{err.problem.value}"
        placeholders = {"slot": str(number)}
    elif err.other[0] is kind:
        key = f"{kind.value}_slots_overlap"
        placeholders = {"slot": str(number), "other": str(err.other[1])}
    else:
        key = "charge_and_discharge_overlap"
        numbers = dict((err.slot_id, err.other))
        placeholders = {
            "charge": str(numbers[SlotKind.CHARGE]),
            "discharge": str(numbers[SlotKind.DISCHARGE]),
        }
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders=placeholders,
    )
