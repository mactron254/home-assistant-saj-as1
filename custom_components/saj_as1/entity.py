"""Base entity for the SAJ AS1 integration."""

from collections.abc import Callable
from typing import override

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import SajAs1Coordinator, SajAs1Data


class SajAs1Entity[ValuesT](CoordinatorEntity[SajAs1Coordinator]):
    """Entity that shows a value from one part of the coordinator's data."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: SajAs1Coordinator,
        description: EntityDescription,
        values_fn: Callable[[SajAs1Data], ValuesT | None],
    ) -> None:
        """Initialize the entity.

        ``values_fn`` picks the part. It returns None while there is nothing recent
        enough to show.
        """
        super().__init__(coordinator)
        self.entity_description = description
        self._values_fn = values_fn
        entry = coordinator.config_entry
        # The unique ID of the entry is the serial number, if the battery has one.
        battery_id = entry.unique_id or entry.entry_id
        self._attr_unique_id = f"{battery_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, battery_id)},
            manufacturer="SAJ",
            model="AS1",
            name="SAJ AS1",
            serial_number=entry.unique_id,
        )
        identity = coordinator.identity
        # Versions are left out if unknown, because None would erase the ones on record.
        if identity is not None and identity.master_software_version is not None:
            self._attr_device_info.sw_version = identity.master_software_version
        if identity is not None and identity.control_hardware_version is not None:
            self._attr_device_info.hw_version = identity.control_hardware_version

    @property
    @override
    def available(self) -> bool:
        """Return whether the part of this entity has recent values."""
        return super().available and self._values_fn(self.coordinator.data) is not None
