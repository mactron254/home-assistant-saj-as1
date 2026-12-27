"""Learning how much energy the battery really takes and gives."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.saj_as1.api import LearnedCapacity, LowData
from custom_components.saj_as1.api.capacity import RUNS_KEPT, CapacityLearner

NOON = datetime(2026, 12, 25, 12, tzinfo=ZoneInfo("Europe/Madrid"))
NOTHING = LearnedCapacity()


class Battery:
    """Takes a reading every five minutes."""

    def __init__(self, learner: CapacityLearner | None = None) -> None:
        """Start with counters that already have something."""
        self.learner = learner or CapacityLearner()
        self.now = NOON
        self.charged = self.discharged = 1000.0

    def read(self, level: float, energy: float = 0, minutes: float = 5) -> None:
        """Read this level, after so much energy has gone in, or out if negative."""
        self.now += timedelta(minutes=minutes)
        self.charged += max(0, energy)
        self.discharged += max(0, -energy)
        counters = dict.fromkeys(LowData.__dataclass_fields__, 0.0) | {
            "total_battery_charge_energy": round(self.charged, 2),
            "total_battery_discharge_energy": round(self.discharged, 2),
        }
        self.learner.take(self.now, level, LowData(**counters))

    def cycle(self, given: float, taken: float) -> None:
        """Go from 100 % to 20 % and back, a quarter at a time."""
        for level in (80, 60, 40, 20):
            self.read(level, -given / 4)
        for level in (40, 60, 80, 100):
            self.read(level, taken / 4)

    @property
    def learned(self) -> LearnedCapacity:
        """Return what has been learned so far."""
        return self.learner.learned


@pytest.fixture
def full() -> Battery:
    """Return a battery that has just been charged."""
    battery = Battery()
    battery.read(100)
    return battery


def test_each_direction_has_its_own_capacity(full: Battery) -> None:
    """It takes more than it gives."""
    assert Battery().learned == NOTHING
    full.cycle(given=1.6, taken=2.4)
    # 1.6 kWh are 80 %. The charge is not over until the level goes down again.
    assert full.learned == LearnedCapacity(discharge=2.0)
    full.read(96)
    assert full.learned == LearnedCapacity(discharge=2.0)
    full.read(95)
    assert full.learned == LearnedCapacity(charge=3.0, discharge=2.0)


def test_a_small_turn_does_not_end_it(full: Battery) -> None:
    """A cloud goes away for a moment in the middle of a discharge."""
    full.read(60, -0.8)
    full.read(64, 0.1)
    full.read(20, -0.9)
    full.read(25)
    assert full.learned == LearnedCapacity(discharge=2.0)


def test_less_than_half_the_battery_says_nothing(full: Battery) -> None:
    full.read(51, -1)
    full.read(100, 1)
    full.read(90)
    assert full.learned == NOTHING

    full.read(50, -1)
    full.read(55)
    assert full.learned == LearnedCapacity(discharge=2.0)


def test_waiting_does_not_count(full: Battery) -> None:
    """A full battery is topped up for hours, and an empty one waits."""
    for _ in range(12):
        full.read(100, 0.05)
    full.read(20, -1.6)
    for _ in range(12):
        full.read(20)
    full.read(100, 2.4)
    full.read(95)
    assert full.learned == LearnedCapacity(charge=3.0, discharge=2.0)


@pytest.mark.parametrize(
    ("energy", "minutes"),
    [
        pytest.param(0, 61, id="too-long-without-readings"),
        pytest.param(0, -5, id="the-clock-went-back"),
        pytest.param(-5.01, 5, id="too-much-energy"),
        pytest.param(5.01, 5, id="too-much-energy-the-other-way"),
    ],
)
def test_it_starts_again_when_something_was_missed(
    full: Battery, energy: float, minutes: float
) -> None:
    full.read(60, -0.8)
    full.read(59, energy, minutes)
    full.read(20, -0.8)
    full.read(25)
    assert full.learned == NOTHING
    # And goes on from there.
    full.read(100, 2.25)
    full.read(95)
    assert full.learned == LearnedCapacity(charge=2.81)


def test_a_counter_that_went_back_is_not_energy(full: Battery) -> None:
    full.read(60, -0.8)
    full.discharged -= 1
    full.read(20)
    full.read(25)
    assert full.learned == NOTHING


def test_the_level_and_the_energy_do_not_agree(full: Battery) -> None:
    """A battery that empties while it is being charged is not one to learn from."""
    full.read(20, 0.5)
    full.read(25)
    assert full.learned == NOTHING


def test_one_odd_result_does_not_matter(full: Battery) -> None:
    for given in (1.6, 4.0, 1.52):
        full.cycle(given, taken=2.4)
    assert full.learned.discharge == 2.0


def test_old_results_are_forgotten(full: Battery) -> None:
    """A battery module may have been replaced."""
    for _ in range(RUNS_KEPT):
        full.cycle(given=1.6, taken=2.4)
    for _ in range(RUNS_KEPT // 2 + 1):
        assert full.learned.discharge == 2.0
        full.cycle(given=4.0, taken=4.4)
    assert full.learned.discharge == 5.0
    assert full.learner.memory
    assert len(full.learner.memory.discharges) == RUNS_KEPT


def test_the_hour_of_the_summer_time() -> None:
    """The clock jumps from two to three, but it is only five minutes later."""
    battery = Battery()
    battery.now = datetime(2027, 3, 28, 1, 50, tzinfo=NOON.tzinfo)
    battery.read(100)
    battery.now = datetime(2027, 3, 28, 3, 0, tzinfo=NOON.tzinfo)
    battery.read(60, -0.8, minutes=0)
    battery.read(20, -0.8)
    battery.read(25)
    assert battery.learned == LearnedCapacity(discharge=2.0)


def test_another_learner_goes_on(full: Battery) -> None:
    full.read(60, -0.8)
    full.learner = CapacityLearner(full.learner.memory)
    full.read(20, -0.8)
    full.read(25)
    assert full.learned == LearnedCapacity(discharge=2.0)


def test_the_battery_of_the_device_tests() -> None:
    """Three nights of a worn one, in rounded levels: it hardly gives a third.

    The numbers are made up, with the shape of the real ones: slow to the middle, and
    then all at once.
    """
    battery = Battery()
    battery.read(100)
    for _ in range(3):
        for level, energy in ((75, 0.8), (50, 0.7), (20, 0.1), (15, 0.02), (12, 0)):
            battery.read(level, -energy)
        for level, energy in ((35, 1.1), (55, 1.2), (100, 0.7)):
            battery.read(level, energy)
    battery.read(95)
    assert battery.learned == LearnedCapacity(charge=3.41, discharge=1.84)
