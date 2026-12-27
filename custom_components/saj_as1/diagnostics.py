"""Diagnostics for the SAJ AS1 integration."""

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .api import Bucket, SajData, SlotKind
from .const import SajAs1ServiceArgument
from .coordinator import SajAs1ConfigEntry
from .settings import describe_slot

TO_REDACT = {CONF_HOST, "serial_number", "product_code"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SajAs1ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    error = coordinator.last_exception
    identity = coordinator.identity
    memory = coordinator.client.counter_memory
    energy_today = coordinator.data.energy_today
    return {
        "entry_data": async_redact_data(entry.data, TO_REDACT),
        "identified_by_serial_number": entry.unique_id is not None,
        "identity": async_redact_data(asdict(identity), TO_REDACT)
        if identity
        else None,
        "changes_allowed": coordinator.changes_allowed,
        "last_update_success": coordinator.last_update_success,
        # Only the type: the text of a connection error contains the host.
        "last_error": type(error).__name__ if error else None,
        "consecutive_connection_failures": (
            coordinator.client.consecutive_connection_failures
        ),
        "seconds_since_last_read": {
            bucket.value: None
            if (age := coordinator.age(bucket)) is None
            else round(age)
            for bucket in Bucket
        },
        "failed_reads": {
            bucket.value: str(reason) for bucket, reason in coordinator.failed.items()
        },
        "counter_readings_held_back": coordinator.client.counter_readings_held_back,
        # Included in the totals below. Without it, they are those of the device.
        "energy_lost_by_the_device": asdict(memory.lost) if memory else None,
        # The daily counters of the device are in the values below, in "device_day".
        "energy_today": asdict(energy_today) if energy_today else None,
        # Until there is one, the time left takes a new battery and its state of health.
        "learned_capacity": asdict(coordinator.data.capacity),
        "requests_for_the_slots": coordinator.client.slot_requests,
        "last_values": _last_values(coordinator.client.data),
    }


def _last_values(data: SajData) -> dict[str, Any]:
    """Return the values as plain data, with the slots as in the actions."""
    values = asdict(data)
    if data.config and (slots := data.config.slots):
        values["config"]["slots"] = {
            kind.value: [
                {
                    **describe_slot(number, slot),
                    SajAs1ServiceArgument.ENABLED.value: slot.enabled,
                }
                for number, slot in enumerate(slots.of(kind), 1)
            ]
            for kind in SlotKind
        }
    return values
