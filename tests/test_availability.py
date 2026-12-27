"""Tests for when entities become unavailable, and when they return."""

import logging

from freezegun.api import FrozenDateTimeFactory
from modbus_connection import ModbusConnectionError, ModbusTimeoutError
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.saj_as1.api import Bucket
from custom_components.saj_as1.const import LOGGER
from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event

from .aio3 import FakeAio3
from .common import pass_polls, setup_entry, state_of

COUNTER = "total_grid_import_energy"


@pytest.fixture(autouse=True)
def log_level(caplog: pytest.LogCaptureFixture) -> None:
    """Record what a user sees with the log level at info."""
    caplog.set_level(logging.INFO, logger=LOGGER.name)


def messages(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return what the integration has logged."""
    return [r.getMessage() for r in caplog.records if r.name == LOGGER.name]


async def test_a_short_outage_is_not_shown(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The AIO3 stops accepting connections for about a minute now and then."""
    await setup_entry(hass, config_entry)
    aio3.go_silent(ModbusConnectionError("refused"))
    await pass_polls(hass, freezer, 2)
    assert state_of(hass, "battery_power") == "-1500"

    aio3.recover()
    aio3.registers[0x406D] = 900
    await pass_polls(hass, freezer)

    assert state_of(hass, "battery_power") == "900"
    assert messages(caplog) == []


@pytest.mark.parametrize(
    "error", [ModbusConnectionError("refused"), ModbusTimeoutError("no answer")]
)
async def test_a_long_outage_makes_everything_unavailable(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
) -> None:
    await setup_entry(hass, config_entry)
    aio3.go_silent(error)  # type: ignore[arg-type]
    await pass_polls(hass, freezer, 3)
    # Whether changes are allowed does not come from the battery.
    states = {state.entity_id: state.state for state in hass.states.async_all()}
    assert states.pop("switch.saj_as1_allow_changes") == STATE_ON
    assert set(states.values()) == {STATE_UNAVAILABLE}

    await pass_polls(hass, freezer, 5)
    assert len(messages(caplog)) == 1
    assert messages(caplog)[0].startswith(
        "SAJ AS1 is unavailable: Could not read the battery: battery_power"
    )
    assert "next attempt" not in messages(caplog)[0]

    aio3.recover()
    await pass_polls(hass, freezer, 2)
    assert state_of(hass, "battery_power") == "-1500"
    assert state_of(hass, COUNTER) == "2506.0"
    assert messages(caplog)[1:] == ["Fetching SAJ AS1 data recovered"]


async def test_only_the_entities_of_a_rejected_bucket_become_unavailable(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await setup_entry(hass, config_entry)
    aio3.reject(Bucket.LOW)

    # Twelve and a half minutes after the last good read, not before.
    await pass_polls(hass, freezer, 24)
    assert state_of(hass, COUNTER) == "2506.0"
    await pass_polls(hass, freezer, 3)
    assert state_of(hass, COUNTER) == STATE_UNAVAILABLE
    assert state_of(hass, "battery_power") == "-1500"
    assert len(messages(caplog)) == 1
    assert "the low registers have not been read" in messages(caplog)[0]
    # It is no failure of the integration, and the entities already show it.
    assert not [
        r for r in caplog.records if r.name == LOGGER.name and r.levelno > logging.INFO
    ]

    aio3.recover()
    await pass_polls(hass, freezer)
    assert state_of(hass, COUNTER) == "2506.0"
    assert messages(caplog)[1:] == ["SAJ AS1: the low registers are being read again"]


async def test_counters_that_make_no_sense_become_unavailable(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """A reading that is held back does not make the last good one any younger."""
    await setup_entry(hass, config_entry)
    seen = [state_of(hass, COUNTER)]
    good = aio3.registers[0x40FD]
    for high_word in (0, 1, 0, good):
        aio3.registers[0x40FD] = high_word
        for _ in range(10):
            await pass_polls(hass, freezer)
            if (state := state_of(hass, COUNTER)) != seen[-1]:
                seen.append(state)
    assert seen == ["2506.0", STATE_UNAVAILABLE, "2506.0"]
    assert state_of(hass, "battery_power") == "-1500"


async def test_values_read_before_the_link_dropped_count(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """The counters come last, so an aborted poll may still have read the power."""
    await setup_entry(hass, config_entry)
    aio3.drop_link_at(Bucket.LOW)
    aio3.registers[0x406D] = 900
    await pass_polls(hass, freezer, 40)

    assert state_of(hass, "battery_power") == "900"
    assert state_of(hass, COUNTER) == STATE_UNAVAILABLE


@pytest.mark.parametrize("link_drops", [True, False])
async def test_a_counter_never_starts_at_zero(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    link_drops: bool,
) -> None:
    """A made-up 0 would make Home Assistant add the lifetime total again."""
    seen: list[str] = []

    @callback
    def record(event: Event[EventStateChangedData]) -> None:
        if (state := event.data["new_state"]) is not None:
            seen.append(state.state)

    async_track_state_change_event(hass, f"sensor.saj_as1_{COUNTER}", record)

    if link_drops:
        aio3.drop_link_at(Bucket.LOW)
    else:
        aio3.reject(Bucket.LOW)
    await setup_entry(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED
    assert state_of(hass, "battery_power") == "-1500"

    aio3.recover()
    await pass_polls(hass, freezer)
    assert seen == [STATE_UNAVAILABLE, "2506.0"]


async def test_a_link_that_closes_badly_does_not_cost_a_poll(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    aio3.teardown_error = ModbusConnectionError("reset by peer")
    await setup_entry(hass, config_entry)
    aio3.registers[0x406D] = 900
    await pass_polls(hass, freezer)

    assert state_of(hass, "battery_power") == "900"
    assert messages(caplog) == []


async def test_no_value_is_not_zero(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    """Home Assistant does not ask an unavailable entity for its value.

    So this asks the entity, in case that ever changes.
    """
    aio3.reject(Bucket.LOW)
    await setup_entry(hass, config_entry)
    entity = hass.data["sensor"].get_entity(f"sensor.saj_as1_{COUNTER}")
    assert isinstance(entity, SensorEntity)
    assert entity.native_value is None


async def test_the_device_is_left_alone_while_the_library_backs_off(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, config_entry)
    aio3.go_silent(ModbusConnectionError("refused"))
    await pass_polls(hass, freezer, 3)

    # The third failure in a row starts a pause of 32 s, longer than a poll interval.
    requests = aio3.requests
    await pass_polls(hass, freezer)
    assert aio3.requests == requests
    await pass_polls(hass, freezer)
    assert aio3.requests == requests + 1
