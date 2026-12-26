"""Many hours of polling on a simulated clock, to see what adds up."""

import asyncio
from collections import Counter
from datetime import timedelta
from itertools import pairwise
import logging

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.recorder.common import (
    async_wait_recording_done,
    do_adhoc_statistics,
    get_start_time,
    statistics_during_period,
)

from custom_components.saj_as1.const import LOGGER
from homeassistant.components.modbus.connection import async_get_connection_info
from homeassistant.components.recorder import Recorder
from homeassistant.const import EVENT_STATE_CHANGED, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.util import dt as dt_util
from homeassistant.util.async_ import get_scheduled_timer_handles

from .aio3 import FakeAio3
from .common import setup_entry
from .simulated_time import SimulatedTime, recorded_failures

HOUR = 3600
PERIOD = timedelta(minutes=5)
"""How often Home Assistant compiles statistics."""

GROWTH = {
    "sensor.saj_as1_total_grid_import_energy": (0x40FE, 1),
    "sensor.saj_as1_total_grid_export_energy": (0x40F6, 2),
    "sensor.saj_as1_total_solar_energy": (0x40C6, 3),
    "sensor.saj_as1_total_battery_charge_energy": (0x40CE, 4),
    "sensor.saj_as1_total_battery_discharge_energy": (0x40D6, 5),
    "sensor.saj_as1_total_load_energy": (0x40E6, 6),
}
"""Low word of each counter, and what it grows in every period, in 0.01 kWh."""

TODAY = {
    f"{statistic_id.replace('total_', '')}_today": statistic_id
    for statistic_id in GROWTH
}
"""The energy of the day of each one."""


def count_states(hass: HomeAssistant) -> Counter[str]:
    """Return a counter of the states written from now on."""
    states: Counter[str] = Counter()

    @callback
    def record(event: Event[EventStateChangedData]) -> None:
        if (state := event.data["new_state"]) is not None:
            states[state.state] += 1

    hass.bus.async_listen(EVENT_STATE_CHANGED, record)
    return states


def in_use(hass: HomeAssistant) -> dict[str, int]:
    """Count what must not grow with time."""
    timers = get_scheduled_timer_handles(hass.loop)
    connections = async_get_connection_info(hass)
    return {
        "tasks": len(asyncio.all_tasks()),
        "timers": sum(not timer.cancelled() for timer in timers),
        "listeners": sum(hass.bus.async_listeners().values()),
        "connections": len(connections),
        "open links": sum(connection.connected for connection in connections),
    }


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_a_day_with_the_failures_of_the_real_device(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aio3: FakeAio3,
    time: SimulatedTime,
    config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The four recorded runs, one after the other, for 24 hours.

    That is 24 outages of a minute and 324 rejected reads.
    """
    caplog.set_level(logging.INFO, logger=LOGGER.name)
    first = get_start_time(dt_util.utcnow()) + PERIOD
    freezer.move_to(first)
    recorded = recorded_failures()
    length: int = recorded["seconds_per_run"]
    for index in range(24 * HOUR // length):
        # A minute later, because setting up takes some seconds.
        time.add_recorded_run(index % len(recorded["runs"]), 60 + index * length)
    await setup_entry(hass, config_entry)
    states = count_states(hass)

    usage = []
    start = first
    while start < first + timedelta(days=1):
        await time.run_until((start + PERIOD - first).total_seconds())
        for address, growth in GROWTH.values():
            aio3.registers[address] += growth
        await async_wait_recording_done(hass)
        do_adhoc_statistics(hass, start=start)
        start += PERIOD
        if start.minute == first.minute:
            usage.append(in_use(hass))
    await async_wait_recording_done(hass)

    assert STATE_UNAVAILABLE not in states
    assert STATE_UNKNOWN not in states
    assert not [record for record in caplog.records if record.name == LOGGER.name]

    assert len(usage) == 24
    assert all(hourly == usage[0] for hourly in usage)
    assert usage[0]["connections"] == 1
    assert usage[0]["open links"] == 0
    assert len(aio3.connections) == 1
    # A poll every half a minute, and one link for each.
    assert 2600 < aio3.links < 2880

    statistics = statistics_during_period(
        hass,
        first,
        period="5minute",
        statistic_ids={*GROWTH, *TODAY},
        types={"sum"},
    )
    assert statistics.keys() == {*GROWTH, *TODAY}
    for statistic_id, (_, growth) in GROWTH.items():
        sums = [row["sum"] for row in statistics[statistic_id]]
        steps = [after - before for before, after in pairwise(sums)]
        assert len(sums) == 288
        # The counters are read every five minutes, or a little later.
        assert min(steps) >= 0, statistic_id
        assert max(steps) <= 0.02 * growth + 1e-6, statistic_id
        assert sums[-1] == pytest.approx(2.87 * growth, abs=0.02 * growth)
    # There is a midnight in between, and the energy of the day loses nothing in it.
    for today, total in TODAY.items():
        assert [row["sum"] for row in statistics[today]] == pytest.approx(
            [row["sum"] for row in statistics[total]]
        ), today


async def test_a_night_without_the_device(
    hass: HomeAssistant,
    aio3: FakeAio3,
    time: SimulatedTime,
    config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The AIO3 loses the WiFi for eight hours."""
    caplog.set_level(logging.INFO, logger=LOGGER.name)
    await setup_entry(hass, config_entry)
    await time.run_until(HOUR)
    links = aio3.links
    states = count_states(hass)
    before = in_use(hass)
    time.add_outage(HOUR, 9 * HOUR)
    await time.run_until(9 * HOUR)

    assert states[STATE_UNAVAILABLE] == 27
    assert aio3.links == links
    assert in_use(hass) == before

    await time.run_until(10 * HOUR)
    assert states[STATE_UNAVAILABLE] == 27
    assert in_use(hass) == before
    messages = [r.getMessage() for r in caplog.records if r.name == LOGGER.name]
    assert len(messages) == 2
    assert "is unavailable" in messages[0]
    assert "recovered" in messages[1]
