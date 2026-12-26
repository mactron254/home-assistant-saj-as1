"""Actions to change the slots of the battery from automations, and to read them."""

from typing import Any, Final

import probatio

from homeassistant.const import ATTR_DEVICE_ID
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import service

from .api import SlotKind
from .const import DOMAIN, SajAs1Service
from .const import SajAs1ServiceArgument as Argument
from .coordinator import SajAs1ConfigEntry, SajAs1Coordinator
from .settings import (
    SLOT_CONTENTS,
    SLOT_LIST,
    SLOT_NUMBER,
    mode_name,
    plan_slot,
    plan_slots,
    slots_in_use,
)

_KINDS: Final = [kind.value for kind in SlotKind]

_BATTERY: Final[dict[Any, Any]] = {probatio.Optional(ATTR_DEVICE_ID): cv.string}
"""Only needed if there are several."""

SET_SLOT_SCHEMA: Final = probatio.Schema(
    {
        **_BATTERY,
        probatio.Required(Argument.TYPE): probatio.In(_KINDS),
        probatio.Required(Argument.SLOT): SLOT_NUMBER,
        probatio.Optional(Argument.ENABLED): cv.boolean,
        **{probatio.Optional(key): value for key, value in SLOT_CONTENTS.items()},
    }
)
SET_SLOTS_SCHEMA: Final = probatio.All(
    probatio.Schema(
        {
            **_BATTERY,
            probatio.Optional(Argument.CHARGE): SLOT_LIST,
            probatio.Optional(Argument.DISCHARGE): SLOT_LIST,
        }
    ),
    cv.has_at_least_one_key(*_KINDS),
)
GET_SLOTS_SCHEMA: Final = probatio.Schema(_BATTERY)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""
    only_who_may_control = service.verify_domain_control(DOMAIN)
    hass.services.async_register(
        DOMAIN,
        SajAs1Service.SET_SLOT,
        only_who_may_control(_async_set_slot),
        schema=SET_SLOT_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SajAs1Service.SET_SLOTS,
        only_who_may_control(_async_set_slots),
        schema=SET_SLOTS_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SajAs1Service.GET_SLOTS,
        _async_get_slots,
        schema=GET_SLOTS_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )


@callback
def _async_get_coordinator(call: ServiceCall) -> SajAs1Coordinator:
    """Return the battery of an action, or the only one there is."""
    entry: SajAs1ConfigEntry
    if device_id := call.data.get(ATTR_DEVICE_ID):
        _, entry = service.async_get_device_and_config_entry(
            call.hass, DOMAIN, device_id
        )
    else:
        entry = service.async_get_config_entry(call.hass, DOMAIN, None)
    return entry.runtime_data


async def _async_set_slot(call: ServiceCall) -> None:
    """Change one slot."""
    data = call.data
    plan = plan_slot(
        SlotKind(data[Argument.TYPE]),
        data[Argument.SLOT],
        data,
        data.get(Argument.ENABLED),
    )
    await _async_get_coordinator(call).async_change_settings(plan, with_slots=True)


async def _async_set_slots(call: ServiceCall) -> None:
    """Replace all the slots of a kind, or of both."""
    plan = plan_slots(
        {kind: call.data[kind.value] for kind in SlotKind if kind.value in call.data}
    )
    await _async_get_coordinator(call).async_change_settings(plan, with_slots=True)


async def _async_get_slots(call: ServiceCall) -> ServiceResponse:
    """Return the slots in use, as they were in the last poll that read them."""
    config = _async_get_coordinator(call).data.config
    if config is None:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="settings_not_read"
        )
    if (slots := config.slots) is None:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="slots_not_readable"
        )
    return {
        "mode": mode_name(config.user_mode),
        **{kind.value: slots_in_use(slots, kind) for kind in SlotKind},
    }
