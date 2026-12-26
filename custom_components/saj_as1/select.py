"""Select for the SAJ AS1 integration."""

from typing import override

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import ConfigData, UserMode
from .coordinator import SajAs1ConfigEntry
from .entity import SajAs1Entity
from .settings import MODES, mode_name, plan_mode

# The battery takes one change at a time.
PARALLEL_UPDATES = 1

_MANUAL = UserMode.MANUAL.name.lower()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SajAs1ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the select of a config entry."""
    async_add_entities(
        [
            SajAs1ModeSelect(
                entry.runtime_data,
                SelectEntityDescription(key="user_mode", translation_key="user_mode"),
                lambda data: data.config,
            )
        ]
    )


class SajAs1ModeSelect(SajAs1Entity[ConfigData], SelectEntity):
    """What the user wants the battery to do."""

    @property
    @override
    def options(self) -> list[str]:
        """Return the modes to choose from.

        Manual maintenance is only there while the battery is in it, so that it shows.
        """
        return [*MODES, _MANUAL] if self.current_option == _MANUAL else MODES

    @property
    @override
    def current_option(self) -> str | None:
        """Return the mode that the battery is in, or None if it is not a known one."""
        if (config := self._values_fn(self.coordinator.data)) is None:
            return None
        return mode_name(config.user_mode)

    @override
    async def async_select_option(self, option: str) -> None:
        """Change the mode, and wait until the battery confirms it."""
        await self.coordinator.async_change_settings(
            plan_mode(option), with_slots=False
        )
