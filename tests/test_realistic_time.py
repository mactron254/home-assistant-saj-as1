"""Polling with the durations and the failures of the real device."""

import logging

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.saj_as1.const import LOGGER
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event

from .aio3 import FakeAio3
from .common import setup_entry
from .simulated_time import SimulatedTime

POWER = "sensor.saj_as1_battery_power"
COUNTER = "sensor.saj_as1_total_grid_import_energy"


def record_states(
    hass: HomeAssistant, time: SimulatedTime, *entity_ids: str
) -> list[tuple[float, str, str]]:
    """Return a list that gets every state from now on, with its time."""
    states: list[tuple[float, str, str]] = []

    @callback
    def record(event: Event[EventStateChangedData]) -> None:
        if (state := event.data["new_state"]) is not None:
            states.append((time.now, state.entity_id, state.state))

    async_track_state_change_event(hass, entity_ids, record)
    return states


@pytest.mark.parametrize("length", [60, 80])
@pytest.mark.parametrize("start", range(300, 335, 5))
async def test_a_real_outage_is_not_shown(
    hass: HomeAssistant,
    time: SimulatedTime,
    config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
    start: int,
    length: int,
) -> None:
    """Each failed connection takes ten seconds, so two of them end after 80 s."""
    caplog.set_level(logging.INFO, logger=LOGGER.name)
    time.add_outage(start, start + length)
    await setup_entry(hass, config_entry)
    states = record_states(hass, time, POWER, COUNTER)
    await time.run_until(600)

    assert STATE_UNAVAILABLE not in {state for _, _, state in states}
    assert not [r for r in caplog.records if r.name == LOGGER.name]


async def test_a_long_outage_is_shown_and_ends_soon_after_the_device_returns(
    hass: HomeAssistant, time: SimulatedTime, config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, config_entry)
    states = record_states(hass, time, POWER)
    await time.run_until(300)
    time.add_outage(300, 1500)
    await time.run_until(1700)

    (lost, _, unavailable), (back, _, power) = states
    assert (unavailable, power) == (STATE_UNAVAILABLE, "-1500")
    # The third failed poll in a row.
    assert 390 < lost < 430
    # At most the longest delay of the library, a failed connection and a poll.
    assert 1500 < back < 1500 + 60 + 10 + 10


@pytest.mark.parametrize("outage", [0, 80])
async def test_a_false_counter_is_never_shown(
    hass: HomeAssistant,
    time: SimulatedTime,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    outage: int,
) -> None:
    """Not even if the device is gone when the counters are due again."""
    await setup_entry(hass, config_entry)
    states = record_states(hass, time, COUNTER)
    good = dict(aio3.registers)
    await time.run_until(200)
    aio3.registers.update({0x40FD: 0, 0x40FE: 0})
    await time.run_until(500)
    aio3.registers.update({0x40FD: good[0x40FD], 0x40FE: good[0x40FE] + 50})
    if outage:
        time.add_outage(600, 600 + outage)
    await time.run_until(1000)

    assert [state for _, _, state in states] == ["2506.5"]
    assert 600 + outage < states[0][0] < 750
