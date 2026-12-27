"""The SAJ AS1 integration.

It does not own the Modbus connection. It borrows a unit from the ``modbus``
integration, which shares one connection per device, and hands it to the library in
``api``, which knows the battery and the AIO3 but not Home Assistant.
"""

from homeassistant.components.modbus import async_get_unit
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    ConfigEntryError,
    ConfigEntryNotReady,
    HomeAssistantError,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .api import SajConnectionError
from .card import async_setup_card
from .const import CONF_UNIT_ID, DOMAIN
from .coordinator import SajAs1ConfigEntry, SajAs1Coordinator
from .identity import async_read_identity, is_battery_of
from .legacy import async_track_legacy_integration
from .services import async_setup_services
from .storage import CounterStore
from .transport import (
    async_close_link,
    async_get_device_lock,
    error_text,
    modbus_params,
)
from .websocket_api import async_setup_websocket_api

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up what all the batteries share: the actions and the dashboard card."""
    async_setup_services(hass)
    async_setup_websocket_api(hass)
    await async_setup_card(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SajAs1ConfigEntry) -> None:
    """Set up SAJ AS1 from a config entry."""
    # First, because the other integration may be the reason why setup fails.
    async_track_legacy_integration(hass, entry)

    params = modbus_params(entry.data)
    try:
        unit = async_get_unit(hass, entry, params, entry.data[CONF_UNIT_ID])
    except HomeAssistantError as err:
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="link_settings_in_use",
            translation_placeholders={"error": str(err)},
        ) from err

    async with async_get_device_lock(hass, params):
        try:
            identity = await async_read_identity(unit)
        except SajConnectionError as err:
            raise ConfigEntryNotReady(
                translation_domain=DOMAIN,
                translation_key="communication_error",
                translation_placeholders={"error": error_text(err)},
            ) from err
        if identity is not None and not is_battery_of(entry, identity):
            await async_close_link(unit)
            # Not a permanent error: it goes away if the router gives the address
            # back, and Home Assistant only reloads an entry whose address has been
            # updated by the config flow if that entry is loaded or being retried.
            raise ConfigEntryNotReady(
                translation_domain=DOMAIN, translation_key="wrong_device"
            )

    store = CounterStore(hass, entry.entry_id)
    coordinator = SajAs1Coordinator(
        hass,
        entry,
        unit,
        identity,
        store,
        await store.async_load_counters(),
        await store.async_load_day(),
        await store.async_load_capacity(),
    )
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_entry(hass: HomeAssistant, entry: SajAs1ConfigEntry) -> None:
    """Unload a config entry."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)
    # The connection goes away after this, and none can start any more.
    await entry.runtime_data.async_finish_changes()


async def async_remove_entry(hass: HomeAssistant, entry: SajAs1ConfigEntry) -> None:
    """Delete what was stored for a config entry."""
    await CounterStore(hass, entry.entry_id).async_remove()
