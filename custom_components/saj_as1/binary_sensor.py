"""Binary sensors for the SAJ AS1 integration."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, override

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import MediumData
from .coordinator import SajAs1ConfigEntry
from .entity import SajAs1Entity

# The coordinator does all the reading.
PARALLEL_UPDATES = 0

ATTR_CAUSES = "causes"


@dataclass(frozen=True, kw_only=True)
class SajAs1ProblemEntityDescription(BinarySensorEntityDescription):
    """Describes a binary sensor that is on while there is a problem of some kind."""

    device_class: BinarySensorDeviceClass = BinarySensorDeviceClass.PROBLEM
    entity_category: EntityCategory = EntityCategory.DIAGNOSTIC
    causes_fn: Callable[[MediumData], tuple[str, ...]]


PROBLEMS: tuple[SajAs1ProblemEntityDescription, ...] = (
    SajAs1ProblemEntityDescription(
        key="error",
        translation_key="error",
        causes_fn=lambda values: values.errors,
    ),
    SajAs1ProblemEntityDescription(
        key="warning",
        translation_key="warning",
        causes_fn=lambda values: values.warnings,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SajAs1ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensors of a config entry."""
    coordinator = entry.runtime_data
    async_add_entities(
        SajAs1ProblemSensor(coordinator, description, lambda data: data.medium)
        for description in PROBLEMS
    )


class SajAs1ProblemSensor(SajAs1Entity[MediumData], BinarySensorEntity):
    """Binary sensor that is on while the device reports a problem."""

    entity_description: SajAs1ProblemEntityDescription

    @property
    def _causes(self) -> tuple[str, ...] | None:
        values = self._values_fn(self.coordinator.data)
        return None if values is None else self.entity_description.causes_fn(values)

    @property
    @override
    def is_on(self) -> bool | None:
        """Return whether there is a problem."""
        return None if (causes := self._causes) is None else bool(causes)

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return what the problem is. The list is empty while there is none."""
        causes = self._causes
        return {ATTR_CAUSES: None if causes is None else list(causes)}
