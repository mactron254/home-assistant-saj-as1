"""Polling, retries and recovery, on a scripted device."""

import asyncio
import contextlib
import logging
from typing import TYPE_CHECKING

import pytest

from custom_components.saj_as1 import api
from custom_components.saj_as1.api import (
    BackoffActiveError,
    Bucket,
    ModbusResponseError,
    PollAbortedError,
    ReadPolicy,
    SajAs1Client,
    SajConnectionError,
)

from .fakes import READ_ORDER, FakeDevice

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

BATTERY_POWER = 0x406D
BATTERY_SOC = 0x406F
INVERTER_STATUS = 0x4004
BMS = 0xA000
USER_MODE = 0x3371
SLOTS = 0x3604
ENERGY = 0x40BF

# Schedule


async def test_first_poll_reads_every_block_in_the_spike_order(
    client: SajAs1Client, device: FakeDevice
) -> None:
    result = await client.poll()

    assert device.reads == READ_ORDER
    assert result.refreshed == (Bucket.HIGH, Bucket.MEDIUM, Bucket.CONFIG, Bucket.LOW)
    assert not result.failed
    assert result.data is client.data


async def test_every_bucket_ends_up_in_its_own_place(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.memory[0x3608] = 0x7F2A
    device.script(ENERGY, (0, 56, *(0,) * 4, 0, 1234, *(0,) * 72))
    data = (await client.poll()).data

    assert data.high is not None
    assert data.high.battery_power == 300
    assert data.medium is not None
    assert data.medium.battery_cycles == 300
    assert data.config is not None
    assert data.config.charge_power_percent == 42
    assert data.low is not None
    assert data.low.total_pv_energy == 12.34


async def test_one_connection_per_poll_with_a_pause_between_blocks(
    client: SajAs1Client, device: FakeDevice
) -> None:
    await client.poll()

    expected = ["connect"]
    for address in READ_ORDER:
        expected += [f"read {address}", "sleep 0.3"]
    expected[-1] = "disconnect"
    assert device.timeline == expected


async def test_buckets_follow_their_intervals(
    client: SajAs1Client, device: FakeDevice
) -> None:
    start = device.now
    polls = []
    for tick in range(21):
        device.now = start + 30 * tick
        polls.append((await client.poll()).refreshed)

    assert all(Bucket.HIGH in poll for poll in polls)
    assert [t for t, poll in enumerate(polls) if Bucket.MEDIUM in poll] == list(
        range(0, 21, 2)
    )
    assert [t for t, poll in enumerate(polls) if Bucket.CONFIG in poll] == [0, 10, 20]
    assert [t for t, poll in enumerate(polls) if Bucket.LOW in poll] == [0, 10, 20]


async def test_an_early_poll_does_not_touch_the_device(
    client: SajAs1Client, device: FakeDevice
) -> None:
    start = device.now
    await client.poll()
    device.timeline.clear()
    device.now = start + 10

    result = await client.poll()

    assert result.refreshed == ()
    assert result.data.high is not None
    assert device.timeline == []
    assert client.seconds_until_next_poll() == 20


async def test_overlapping_polls_do_not_interleave(
    client: SajAs1Client, device: FakeDevice
) -> None:
    first, second = await asyncio.gather(client.poll(), client.poll())

    assert len(first.refreshed) == 4
    assert second.refreshed == ()
    assert device.reads == READ_ORDER


# Exception responses on regular blocks


async def test_exception_then_ok_is_recovered_on_the_same_connection(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.script(BATTERY_SOC, ModbusResponseError(0x40))

    result = await client.poll()

    assert device.events_around(BATTERY_SOC) == ["read 406F", "sleep 1", "read 406F"]
    assert not result.failed
    assert result.data.high is not None
    assert result.data.high.battery_soc == 55.0


async def test_two_exceptions_fail_only_that_bucket(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.script(INVERTER_STATUS, *[ModbusResponseError(0x40)] * 2)

    result = await client.poll()

    assert result.refreshed == (Bucket.HIGH, Bucket.CONFIG, Bucket.LOW)
    error = result.failed[Bucket.MEDIUM]
    assert (error.block.address, error.code) == (INVERTER_STATUS, 0x40)
    assert result.data.medium is None
    assert client.consecutive_connection_failures == 0
    # No third attempt, the rest of MEDIUM is skipped, and CONFIG gets a new connection.
    first = device.timeline.index("read 4004")
    assert device.timeline[first : first + 7] == [
        "read 4004",
        "sleep 1",
        "read 4004",
        "disconnect",
        "sleep 0.3",
        "connect",
        "read 3371",
    ]


async def test_a_failed_bucket_keeps_old_values_and_is_due_on_the_next_poll(
    client: SajAs1Client, device: FakeDevice
) -> None:
    start = device.now
    before = (await client.poll()).data.medium
    device.now = start + 60
    device.script(BMS, ModbusResponseError(0xA0), ModbusResponseError(0xA0))

    result = await client.poll()

    assert Bucket.MEDIUM in result.failed
    assert result.data.medium is before
    assert client.seconds_until_next_poll() > 0
    device.now = start + 90
    assert Bucket.MEDIUM in (await client.poll()).refreshed


@pytest.mark.parametrize("code", [None, 0x01, 0x02, 0x06, 0x0B, 0x33, 0x40, 0xFF])
async def test_the_exception_code_never_changes_the_outcome(
    client: SajAs1Client, device: FakeDevice, code: int | None
) -> None:
    device.script(BATTERY_POWER, ModbusResponseError(code))
    device.script(USER_MODE, ModbusResponseError(code))

    result = await client.poll()

    assert len(result.refreshed) == 4
    assert device.events_around(BATTERY_POWER) == ["read 406D", "sleep 1", "read 406D"]
    assert device.events_around(USER_MODE) == [
        "read 3371",
        "disconnect",
        "sleep 1.5",
        "connect",
        "read 3371",
    ]


async def test_the_exception_code_is_logged_next_to_the_address_byte(
    client: SajAs1Client, device: FakeDevice, caplog: pytest.LogCaptureFixture
) -> None:
    device.script(BMS, ModbusResponseError(0xA0))
    with caplog.at_level(logging.DEBUG, logger=api.__name__):
        await client.poll()

    assert "code 0xA0 (high address byte 0xA0)" in caplog.text


# Connection failures


@pytest.mark.parametrize(
    "reply",
    [
        pytest.param(SajConnectionError("no response"), id="no-response"),
        pytest.param(SajConnectionError("could not connect"), id="connect-failed"),
        pytest.param(TimeoutError(), id="timeout"),
        pytest.param(ConnectionRefusedError("refused"), id="refused"),
        pytest.param([1, 2], id="wrong-register-count"),
    ],
)
async def test_no_usable_answer_aborts_the_poll_without_retrying(
    client: SajAs1Client, device: FakeDevice, reply: Sequence[int] | Exception
) -> None:
    device.script(BATTERY_SOC, reply)

    with pytest.raises(PollAbortedError, match="battery_soc") as caught:
        await client.poll()

    assert device.timeline == [
        "connect",
        "read 406D",
        "sleep 0.3",
        "read 406F",
        "disconnect",
    ]
    assert caught.value.retry_in == 8
    assert client.consecutive_connection_failures == 1
    assert client.data.high is None


async def test_a_connection_failure_during_the_retry_also_aborts(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.script(BATTERY_POWER, ModbusResponseError(0x40), TimeoutError())

    with pytest.raises(PollAbortedError):
        await client.poll()

    assert device.reads == ["406D", "406D"]


async def test_an_abort_keeps_the_buckets_already_read(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.script(BMS, TimeoutError())
    with pytest.raises(PollAbortedError):
        await client.poll()
    assert client.data.high is not None
    assert client.data.medium is None

    device.now += client.seconds_until_next_poll()
    result = await client.poll()

    # HIGH was read a few seconds ago. The rest was still owed.
    assert result.refreshed == (Bucket.MEDIUM, Bucket.CONFIG, Bucket.LOW)


async def test_the_device_is_left_alone_during_the_backoff(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.script(BATTERY_POWER, TimeoutError())
    with pytest.raises(PollAbortedError):
        await client.poll()
    device.timeline.clear()
    device.now += 5

    with pytest.raises(BackoffActiveError) as caught:
        await client.poll()

    assert caught.value.retry_in == 3
    assert client.seconds_until_next_poll() == 3
    assert device.timeline == []
    assert client.consecutive_connection_failures == 1


@pytest.mark.parametrize(("early", "links"), [(0.1, 1), (1.0, 1), (1.1, 0)])
async def test_a_slightly_early_poll_is_not_lost_to_the_backoff(
    client: SajAs1Client, device: FakeDevice, early: float, links: int
) -> None:
    """A timer of 30 s misses the end of a 60 s delay by the time that a poll takes."""
    device.script(BATTERY_POWER, TimeoutError())
    with pytest.raises(PollAbortedError):
        await client.poll()
    device.now += client.seconds_until_next_poll() - early
    device.timeline.clear()

    with contextlib.suppress(BackoffActiveError):
        await client.poll()
    assert device.timeline.count("connect") == links


async def test_backoff_grows_while_the_device_is_down_and_resets_after(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.fail_always(SajConnectionError("could not connect"))
    delays = []
    for _ in range(6):
        with pytest.raises(PollAbortedError) as caught:
            await client.poll()
        delays.append(caught.value.retry_in)
        device.now += client.seconds_until_next_poll()
    assert delays == [8, 16, 32, 60, 60, 60]

    device.fail_always(None)
    assert len((await client.poll()).refreshed) == 4
    assert client.consecutive_connection_failures == 0

    device.now += 30
    device.fail_always(TimeoutError())
    with pytest.raises(PollAbortedError) as caught:
        await client.poll()
    assert caught.value.retry_in == 8


async def test_a_one_minute_outage_is_over_by_the_third_regular_poll(
    client: SajAs1Client, device: FakeDevice
) -> None:
    """Same shape as ticks 20 to 22 of run 4: two polls lost, the next one works."""
    start = device.now
    device.fail_always(SajConnectionError("could not connect"))
    for tick in (0, 1):
        device.now = start + 30 * tick
        with pytest.raises(PollAbortedError):
            await client.poll()

    device.fail_always(None)
    device.now = start + 60
    assert len((await client.poll()).refreshed) == 4


# Sensitive registers


@pytest.mark.parametrize("address", [USER_MODE, SLOTS])
@pytest.mark.parametrize(
    "error",
    [ModbusResponseError(0x33), SajConnectionError("no response"), TimeoutError()],
)
async def test_sensitive_register_recovers_on_the_third_attempt(
    client: SajAs1Client, device: FakeDevice, address: int, error: Exception
) -> None:
    device.script(address, error, error)

    result = await client.poll()

    read = f"read {address:04X}"
    retry = ["disconnect", "sleep 1.5", "connect", read]
    assert device.events_around(address) == [read, *retry, *retry]
    assert Bucket.CONFIG in result.refreshed
    assert client.consecutive_connection_failures == 0


async def test_sensitive_register_with_three_exceptions_fails_only_config(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.script(SLOTS, *[ModbusResponseError(0x36)] * 3)

    result = await client.poll()

    assert device.reads.count("3604") == 3
    assert result.refreshed == (Bucket.HIGH, Bucket.MEDIUM, Bucket.LOW)
    assert result.failed[Bucket.CONFIG].block.address == SLOTS


async def test_sensitive_register_with_three_connection_failures_aborts(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.script(USER_MODE, *[TimeoutError()] * 3)

    with pytest.raises(PollAbortedError):
        await client.poll()

    assert device.reads[-3:] == ["3371"] * 3
    assert not device.connected


# Link handling


async def test_the_link_can_be_kept_between_polls_but_not_after_a_failure(
    device: FakeDevice,
) -> None:
    client = SajAs1Client(
        device,
        read_policy=ReadPolicy(disconnect_after_poll=False),
        clock=device.clock,
        sleep=device.sleep,
    )
    start = device.now
    await client.poll()
    device.now = start + 30
    await client.poll()
    assert device.timeline.count("connect") == 1
    assert "disconnect" not in device.timeline

    device.now = start + 60
    device.script(BATTERY_POWER, TimeoutError())
    with pytest.raises(PollAbortedError):
        await client.poll()
    assert not device.connected


async def test_an_error_while_disconnecting_does_not_lose_the_poll(
    client: SajAs1Client, device: FakeDevice, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken_disconnect() -> None:
        raise SajConnectionError("teardown failed")

    monkeypatch.setattr(device, "disconnect", broken_disconnect)

    assert len((await client.poll()).refreshed) == 4


async def test_cancelling_a_poll_drops_the_link_and_is_not_a_failure(
    device: FakeDevice,
) -> None:
    paused = asyncio.Event()

    async def endless_sleep(_seconds: float) -> None:
        paused.set()
        await asyncio.Event().wait()

    client = SajAs1Client(device, clock=device.clock, sleep=endless_sleep)
    task = asyncio.create_task(client.poll())
    await paused.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert device.timeline == ["connect", "read 406D", "disconnect"]
    assert client.consecutive_connection_failures == 0


@pytest.mark.parametrize(
    "build",
    [
        lambda: ReadPolicy(sensitive_attempts=0),
        lambda: ReadPolicy(block_pause=-1),
        lambda: ReadPolicy(exception_retry_delay=-1),
        lambda: ReadPolicy(sensitive_retry_delay=-1),
    ],
)
def test_invalid_read_policies_are_rejected(build: Callable[[], ReadPolicy]) -> None:
    with pytest.raises(ValueError, match=r"must be|cannot be"):
        build()
