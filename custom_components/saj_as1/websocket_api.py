"""What the dashboard card talks to."""

from typing import Any, Final

import probatio

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.components import websocket_api
from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
    ConfigEntryState,
)
from homeassistant.const import ATTR_DEVICE_ID
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceValidationError,
    Unauthorized,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .api import SlotKind
from .const import DOMAIN
from .const import SajAs1ServiceArgument as Argument
from .coordinator import SajAs1ConfigEntry, SajAs1Coordinator
from .settings import MODES, SLOT_LIST, mode_name, plan_card, slots_in_use

_MODE: Final = "mode"
_BASE: Final = "base"


@callback
def async_setup_websocket_api(hass: HomeAssistant) -> None:
    """Register the commands."""
    websocket_api.async_register_command(hass, _ws_subscribe)
    websocket_api.async_register_command(hass, _ws_save)


@callback
def _async_find_entry(hass: HomeAssistant, device_id: str | None) -> SajAs1ConfigEntry:
    """Return the entry of a battery, set up or not, or the only one there is."""
    if device_id is not None:
        _, entry = dr.async_get_device_and_config_entry_for_domain(
            hass, device_id, domain=DOMAIN
        )
        if entry is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="battery_not_found"
            )
        return entry
    entries = hass.config_entries.async_entries(
        DOMAIN, include_ignore=False, include_disabled=False
    )
    if len(entries) != 1:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="several_batteries" if entries else "battery_not_found",
        )
    return entries[0]


@callback
def _card_data(coordinator: SajAs1Coordinator) -> dict[str, Any]:
    """Return what the card shows. The slots are None if they cannot be read."""
    config = coordinator.data.config
    if config is None or not coordinator.last_update_success:
        return {"available": False}
    return {
        "available": True,
        "allowed": coordinator.changes_allowed,
        _MODE: mode_name(config.user_mode),
        **{
            kind.value: slots_in_use(config.slots, kind) if config.slots else None
            for kind in SlotKind
        },
    }


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/subscribe",
        probatio.Optional(ATTR_DEVICE_ID): str,
    }
)
@callback
def _ws_subscribe(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Send the settings of a battery now and whenever they change."""
    entry = _async_find_entry(hass, msg.get(ATTR_DEVICE_ID))
    last_sent: dict[str, Any] | None = None
    stop_listening: CALLBACK_TYPE | None = None

    @callback
    def send() -> None:
        nonlocal last_sent
        loaded = entry.state is ConfigEntryState.LOADED
        data = _card_data(entry.runtime_data) if loaded else {"available": False}
        if data != last_sent:
            last_sent = data
            connection.send_event(msg["id"], data)

    @callback
    def follow() -> None:
        """Listen to the coordinator there is now. Each setup makes a new one."""
        nonlocal stop_listening
        if stop_listening:
            stop_listening()
            stop_listening = None
        if entry.state is ConfigEntryState.LOADED:
            stop_listening = entry.runtime_data.async_add_listener(send)
        send()

    @callback
    def entry_changed(change: ConfigEntryChange, changed: ConfigEntry) -> None:
        if changed is entry:
            follow()

    stop_following = async_dispatcher_connect(
        hass, SIGNAL_CONFIG_ENTRY_CHANGED, entry_changed
    )

    @callback
    def unsubscribe() -> None:
        stop_following()
        if stop_listening:
            stop_listening()

    connection.subscriptions[msg["id"]] = unsubscribe
    connection.send_result(msg["id"])
    follow()


@websocket_api.websocket_command(
    {
        probatio.Required("type"): f"{DOMAIN}/save",
        probatio.Optional(ATTR_DEVICE_ID): str,
        probatio.Required(_BASE): dict,
        probatio.Optional(_MODE): probatio.In(MODES),
        probatio.Optional(Argument.CHARGE.value): SLOT_LIST,
        probatio.Optional(Argument.DISCHARGE.value): SLOT_LIST,
    }
)
@websocket_api.async_response
async def _ws_save(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Change what the user has edited, and answer when the battery confirms it."""
    entry = _async_find_entry(hass, msg.get(ATTR_DEVICE_ID))
    if not any(
        connection.user.permissions.check_entity(entity.entity_id, POLICY_CONTROL)
        for entity in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        )
    ):
        raise Unauthorized(
            context=connection.context(msg),
            permission=POLICY_CONTROL,
            config_entry_id=entry.entry_id,
        )
    if entry.state is not ConfigEntryState.LOADED:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="settings_not_read"
        )
    slots = {kind.value for kind in SlotKind} & msg.keys()
    await entry.runtime_data.async_change_settings(
        plan_card(
            msg[_BASE],
            {part: msg[part] for part in (_MODE, *sorted(slots)) if part in msg},
        ),
        with_slots=bool(slots),
    )
    connection.send_result(msg["id"])
