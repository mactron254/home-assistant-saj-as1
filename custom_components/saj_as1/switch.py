"""Switch for the SAJ AS1 integration."""

from typing import Any, override

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_ALLOW_CHANGES
from .coordinator import SajAs1ConfigEntry, SajAs1Data
from .entity import SajAs1Entity

# It does not talk to the battery.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SajAs1ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switch of a config entry."""
    async_add_entities(
        [
            SajAs1ChangesSwitch(
                entry.runtime_data,
                SwitchEntityDescription(
                    key=CONF_ALLOW_CHANGES,
                    translation_key=CONF_ALLOW_CHANGES,
                    entity_category=EntityCategory.CONFIG,
                ),
                lambda data: data,
            )
        ]
    )


class SajAs1ChangesSwitch(SajAs1Entity[SajAs1Data], SwitchEntity):
    """Whether Home Assistant may change the settings of the battery.

    It is kept in the config entry, so it is known before there is any entity, and it
    counts even if the user disables this one.
    """

    @property
    @override
    def available(self) -> bool:
        """Return True, because this does not come from the battery."""
        return True

    @property
    @override
    def is_on(self) -> bool:
        """Return whether changes are allowed."""
        return self.coordinator.changes_allowed

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Allow changes."""
        self._allow(True)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Refuse any change from now on. One in progress goes on to the end."""
        self._allow(False)

    def _allow(self, allowed: bool) -> None:
        entry = self.coordinator.config_entry
        self.hass.config_entries.async_update_entry(
            entry, options={**entry.options, CONF_ALLOW_CHANGES: allowed}
        )
        self.async_write_ha_state()
