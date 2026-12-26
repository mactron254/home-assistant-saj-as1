"""How long the battery lasts at the power of the last minutes."""

from dataclasses import replace

import pytest

from custom_components.saj_as1.api import SajAs1Client, TimeLeft, estimate_time_left
from custom_components.saj_as1.api.models import (
    ConfigData,
    HighData,
    MediumData,
    decode_config,
    decode_high,
    decode_medium,
)

from .fakes import GOOD_REGISTERS, FakeDevice

BATTERY_POWER = 0x406D


def _decoded() -> tuple[HighData, MediumData, ConfigData]:
    raw = {
        address + index: value
        for address, values in GOOD_REGISTERS.items()
        for index, value in enumerate(values)
    }
    return decode_high(raw), decode_medium(raw), decode_config(raw)


HIGH, MEDIUM, CONFIG = _decoded()
HALF = replace(HIGH, battery_soc=50.0)
NEW = replace(MEDIUM, battery_count=1, battery_soh=100.0)
"""One module of 5.12 kWh. The minimum charge is 20 %."""


async def average(device: FakeDevice, *powers: int, every: float = 30) -> float | None:
    """Return the average after polling these powers."""
    client = SajAs1Client(device, clock=device.clock, sleep=device.sleep)
    for power in powers:
        start = device.now
        device.script(BATTERY_POWER, (power & 0xFFFF,))
        await client.poll()
        device.now = start + every
    return client.average_battery_power


@pytest.mark.parametrize(
    ("powers", "expected"),
    [
        pytest.param([], None, id="no-reading"),
        pytest.param([0], None, id="idle"),
        pytest.param([29], None, id="almost-idle"),
        pytest.param([-29], None, id="almost-idle-the-other-way"),
        pytest.param([30], 30, id="just-enough"),
        pytest.param([-30], -30, id="just-enough-the-other-way"),
        pytest.param([1000, 400, 700], 700, id="average"),
        pytest.param([-1000, -400], -700, id="average-charge"),
        pytest.param([1000, 1000, 0], None, id="it-stops"),
        pytest.param([0, 0, 1000], 1000, id="it-starts"),
        pytest.param([-900, 2000], 2000, id="a-kettle"),
        pytest.param([-900, 2000, 1000, -700], -800, id="after-the-kettle"),
    ],
)
async def test_the_average_goes_in_one_direction(
    device: FakeDevice, powers: list[int], expected: float | None
) -> None:
    assert await average(device, *powers) == expected


async def test_only_the_last_ten_minutes_count(device: FakeDevice) -> None:
    # The first one is 600 s before the last, and then 630 s.
    assert await average(device, 2100, *[1000] * 19, 1000) == pytest.approx(1052, abs=1)
    assert await average(device, 2100, *[1000] * 20, 1000) == 1000


async def test_after_a_long_outage_it_starts_again(device: FakeDevice) -> None:
    assert await average(device, 2000, 500, every=700) == 500


@pytest.mark.parametrize(
    ("power", "expected"),
    [
        # 30 % of 5.12 kWh are 1.536 kWh.
        pytest.param(512, TimeLeft(discharge=3.0), id="discharging"),
        # 50 % are 2.56 kWh.
        pytest.param(-512, TimeLeft(charge=5.0), id="charging"),
        pytest.param(None, TimeLeft(), id="idle"),
    ],
)
def test_time_left(power: float | None, expected: TimeLeft) -> None:
    assert estimate_time_left(power, HALF, NEW, CONFIG) == expected


def test_every_module_counts() -> None:
    four = replace(NEW, battery_count=4)
    assert estimate_time_left(512, HALF, four, CONFIG).discharge == 12
    assert estimate_time_left(-512, HALF, four, CONFIG).charge == 20


def test_a_worn_battery_lasts_less() -> None:
    worn = replace(NEW, battery_soh=50.0)
    assert estimate_time_left(512, HALF, worn, CONFIG).discharge == 1.5


@pytest.mark.parametrize("change", [{"battery_count": 0}, {"battery_soh": 0.0}])
def test_a_capacity_of_zero_is_not_believed(change: dict[str, float]) -> None:
    empty = replace(NEW, **change)  # type: ignore[arg-type]
    assert estimate_time_left(512, HALF, empty, CONFIG) == TimeLeft()


@pytest.mark.parametrize("soc", [20.0, 13.0])
def test_nothing_is_left_at_the_minimum_or_below(soc: float) -> None:
    low = replace(HIGH, battery_soc=soc)
    assert estimate_time_left(512, low, NEW, CONFIG).discharge == 0


def test_a_full_battery_has_nothing_left_to_charge() -> None:
    full = replace(HIGH, battery_soc=100.0)
    assert estimate_time_left(-512, full, NEW, CONFIG).charge == 0


@pytest.mark.parametrize("config", [None, replace(CONFIG, minimum_soc=0xFFFF)])
def test_without_a_minimum_only_the_charge_is_known(config: ConfigData | None) -> None:
    assert estimate_time_left(512, HALF, NEW, config) == TimeLeft()
    assert estimate_time_left(-512, HALF, NEW, config) == TimeLeft(charge=5.0)
