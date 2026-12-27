"""Replay of a 30-minute run recorded on the real device, with synthetic readings.

The requests, outcomes, retries, link events and relative times (``t``, in seconds) are
the recorded ones, except that five of the requests are now two, and that some ask for
more registers, which are 0 here. Every register value is invented,
for a made-up house whose power flows and energy counters add up.
"""

from collections import deque
from itertools import groupby
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from custom_components.saj_as1.api import ModbusResponseError, SajAs1Client, UserMode
from custom_components.saj_as1.api.models import (
    decode_config,
    decode_high,
    decode_low,
    decode_medium,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

LOG = Path(__file__).parent / "fixtures" / "aio3_replay.jsonl"

JOINED = {
    "0x4004": (0x4004, 13),
    "0x400F": (0x4004, 13),
    "0x4010": (0x4004, 13),
    "0x3608": (0x3604, 44),
    "0x361D": (0x3604, 44),
}
"""Registers that the spike read one by one, with the block that has them now."""

WIDENED = {"0x3371": ("0x3371", 0, 3), "0x40C5": ("0x40BF", 6, 0)}
"""Requests that are longer now: the new start, and the registers added on each side."""

type Record = dict[str, Any]


def _join(reads: list[Record], start: int, count: int) -> Iterator[Record]:
    """Yield the reads of the block that replaces these.

    A rejection of any of them becomes one of the whole block.
    """
    registers = [0] * count
    block = {"address": f"0x{start:04X}", "count": count}
    accepted: Record | None = None
    for read in reads:
        if read["outcome"] == "ok":
            [registers[int(read["address"], 16) - start]] = read["registers"]
            accepted = accepted or read
        else:
            yield read | block
            accepted = None
    assert accepted
    yield accepted | block | {"registers": registers}


def _widen(record: Record) -> Record:
    """Return the request that is made now instead of this one."""
    if record.get("address") not in WIDENED:
        return record
    address, before, after = WIDENED[record["address"]]
    registers = record["registers"]
    return record | {
        "address": address,
        "count": before + record["count"] + after,
        "registers": registers and [0] * before + registers + [0] * after,
    }


@pytest.fixture(scope="module")
def records() -> list[Record]:
    """Return the log, with the requests that are made now."""
    lines = LOG.read_text(encoding="utf-8").splitlines()
    log = [
        _widen(record) for line in lines if "event" not in (record := json.loads(line))
    ]
    joined: list[Record] = []
    for block, group in groupby(log, lambda r: JOINED.get(r.get("address", ""))):
        part = list(group)
        joined += _join(part, *block) if block else part
    return joined


def test_last_good_values(records: list[Record]) -> None:
    raw: dict[int, int] = {}
    for record in records:
        if record["type"] == "read" and record["outcome"] == "ok":
            raw.update(enumerate(record["registers"], int(record["address"], 16)))

    high = decode_high(raw)
    assert high.battery_soc == 63.8
    assert high.battery_power == high.battery_to_load_power == 400
    assert high.grid_power == high.grid_to_load_power == 215
    assert (high.pv_power, high.pv_to_grid_power) == (307, 0)
    assert high.load_power == high.reported_load_power == 922

    medium = decode_medium(raw)
    assert (medium.working_mode, medium.error_count) == (2, 7)
    assert medium.errors == medium.warnings == ()
    assert medium.radiator_temperature == 29.6
    assert (medium.grid_voltage, medium.grid_current) == (230.4, 1.65)
    assert medium.grid_frequency == 49.94
    assert (medium.battery_count, medium.battery_cycles) == (1, 345)
    assert (medium.battery_voltage, medium.battery_current) == (51.3, 7.8)
    assert (medium.battery_soh, medium.battery_temperature) == (97.3, 25.6)

    config = decode_config(raw)
    assert config.user_mode == UserMode.SELF_USE
    assert (config.charge_power_percent, config.discharge_power_percent) == (80, 70)

    low = decode_low(raw)
    assert low.total_pv_energy == 8001.58
    assert low.total_battery_charge_energy == 3000.77
    assert low.total_battery_discharge_energy == 2700.57
    assert low.total_load_energy == 9201.31
    assert low.total_grid_export_energy == 2500.35
    assert low.total_grid_import_energy == 4000.28
    assert low.total_grid_consumption_energy == 3850.17


class ReplayTransport:
    """Answer each read with the next recorded one, and insist that they match."""

    def __init__(self, reads: list[Record]) -> None:
        """Queue the recorded reads."""
        self.pending = deque(reads)
        self.connected = False

    async def read_holding_registers(self, address: int, count: int) -> Sequence[int]:
        """Check the request against the log and give back the recorded answer."""
        record = self.pending.popleft()
        assert (f"0x{address:04X}", count) == (record["address"], record["count"])
        assert self.connected == record["connected_before"]
        self.connected = True
        if record["outcome"] == "ok":
            registers: list[int] = record["registers"]
            return registers
        raise ModbusResponseError(
            int(record["outcome"].removeprefix("modbus_exception_"))
        )

    async def write_register(self, address: int, value: int) -> None:
        """Fail, because a poll never writes."""
        raise AssertionError(f"0x{address:04X}")

    async def disconnect(self) -> None:
        """Note that the link is down."""
        self.connected = False


@pytest.mark.parametrize(
    ("first", "last", "exceptions", "soc"),
    [
        pytest.param(0, 19, 2, 63.83, id="before-the-outage"),
        pytest.param(30, 59, 8, 63.8, id="after-the-outage"),
    ],
)
async def test_the_client_repeats_the_recorded_requests(
    records: list[Record], first: int, last: int, exceptions: int, soc: float
) -> None:
    """Same requests, order, retries and connections as the spike, tick by tick.

    Both stretches start on a tick where every bucket is due. Ticks 20 to 29 are left
    out: after the outage the library reads the owed buckets at once, while the spike
    waited for their next slot.
    """
    ticks = [r for r in records if r["type"] == "tick" and first <= r["tick"] <= last]
    reads = [r for r in records if r["type"] == "read" and first <= r["tick"] <= last]
    assert sum(r["outcome"] != "ok" for r in reads) == exceptions
    transport = ReplayTransport(reads)
    now = 0.0

    async def no_sleep(_seconds: float) -> None:
        pass

    client = SajAs1Client(transport, clock=lambda: now, sleep=no_sleep)
    for tick in ticks:
        now = tick["tick"] * 30.0
        result = await client.poll()
        assert [bucket.name for bucket in result.refreshed] == tick["buckets"]
        assert not result.failed

    assert not transport.pending
    assert client.data.high is not None
    assert client.data.high.battery_soc == soc
