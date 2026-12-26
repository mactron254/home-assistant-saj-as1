"""Warns while the earlier integration polls the same AIO3."""

from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
    ConfigEntryState,
)
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import DOMAIN, LEGACY_DOMAIN
from .coordinator import SajAs1ConfigEntry

_POLLING_STATES = (ConfigEntryState.LOADED, ConfigEntryState.SETUP_RETRY)


def _issue_id(entry: SajAs1ConfigEntry) -> str:
    return f"legacy_integration_{entry.entry_id}"


@callback
def async_track_legacy_integration(
    hass: HomeAssistant, entry: SajAs1ConfigEntry
) -> None:
    """Keep a repair issue open while both integrations poll the same device.

    The earlier integration opens its own connection, and the AIO3 does not cope well
    with two clients.

    The issue is only deleted when no enabled entry of the other integration is left for
    this device. In between, for example while Home Assistant starts or reloads one of
    the two, it is left as it is. If the user has ignored it, that is forgotten when it
    is deleted, and it would show up again.
    """

    @callback
    def update() -> None:
        rivals = [
            legacy
            for legacy in hass.config_entries.async_entries(
                LEGACY_DOMAIN, include_disabled=False
            )
            if str(legacy.data.get(CONF_HOST, "")).strip().lower()
            == entry.data[CONF_HOST]
        ]
        for legacy in rivals:
            if legacy.state in _POLLING_STATES:
                ir.async_create_issue(
                    hass,
                    DOMAIN,
                    _issue_id(entry),
                    # Home Assistant hides the issue if the entry is disabled, and
                    # deletes it with the entry. It does not ask the integration to
                    # unload an entry whose setup failed.
                    config_entry_id=entry.entry_id,
                    is_fixable=False,
                    severity=ir.IssueSeverity.WARNING,
                    translation_key="legacy_integration",
                    translation_placeholders={"legacy_title": legacy.title},
                )
                return
        if not rivals:
            ir.async_delete_issue(hass, DOMAIN, _issue_id(entry))

    @callback
    def entry_changed(change: ConfigEntryChange, changed: ConfigEntry) -> None:
        if changed.domain == LEGACY_DOMAIN:
            update()

    entry.async_on_unload(
        async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, entry_changed)
    )
    update()
