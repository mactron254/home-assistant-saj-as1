"""Helpers shared by the tests."""

from freezegun.api import FrozenDateTimeFactory
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.saj_as1.const import SCAN_INTERVAL
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Add a config entry and set it up."""
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def pass_polls(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, count: int = 1
) -> None:
    """Let time pass until ``count`` more polls have run."""
    for _ in range(count):
        freezer.tick(SCAN_INTERVAL)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)


def state_of(hass: HomeAssistant, key: str) -> str:
    """Return the state of the sensor with this English entity ID suffix."""
    state = hass.states.get(f"sensor.saj_as1_{key}")
    assert state is not None, key
    return state.state


def is_loaded(entry: ConfigEntry) -> bool:
    """Return whether an entry is set up, for tests that have seen it fail before."""
    return entry.state is ConfigEntryState.LOADED


async def retry_setup(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """Let time pass until Home Assistant tries a failed setup again."""
    freezer.tick(SCAN_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
