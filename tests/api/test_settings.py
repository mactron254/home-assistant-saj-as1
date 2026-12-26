"""Changing the mode and the slots: what is written, in which order, and what fails."""

import asyncio
from collections.abc import Callable
import contextlib
from dataclasses import replace
from datetime import time
import logging

import pytest

from custom_components.saj_as1.api import (
    BackoffActiveError,
    BlockReadError,
    Bucket,
    ChangeFailedError,
    ChangeFailure,
    DeviceIdentity,
    ForbiddenWriteError,
    InvalidSlotError,
    ModbusResponseError,
    PollAbortedError,
    SajAs1Client,
    SajConnectionError,
    Settings,
    Slot,
    SlotKind,
    Slots,
    SlotsNotReadableError,
    UserMode,
    WrongDeviceError,
)

from .fakes import FakeDevice

CHARGE_1 = (SlotKind.CHARGE, 1)
CHARGE_2 = (SlotKind.CHARGE, 2)
CHARGE_3 = (SlotKind.CHARGE, 3)
DISCHARGE_1 = (SlotKind.DISCHARGE, 1)

NEW = Slot(
    enabled=True, start=time(20), end=time(22, 30), days=frozenset({2, 4}), power=1500
)

LOST = SajConnectionError("connection lost")
REFUSED = ModbusResponseError(0x36)

READ_ALL = ["read 3371", "sleep 0.3", "read 3604"]
CONFIRMED = ["sleep 5", "connect", *READ_ALL]


def written(*writes: str) -> list[str]:
    """Return what happens for each write, each one over its own link."""
    return [e for w in writes for e in ("sleep 1", "connect", f"write {w}", DROP)]


DROP = "disconnect"


async def change_slots(
    client: SajAs1Client, change: Callable[[Slots], Slots], mode: int | None = None
) -> None:
    """Change the slots, and the mode if one is given."""

    def plan(current: Settings) -> Settings:
        assert current.slots
        return Settings(
            user_mode=mode or current.user_mode, slots=change(current.slots)
        )

    await client.change_settings(
        plan, with_slots=True, is_right_device=lambda _identity: True
    )


async def change_mode(client: SajAs1Client, mode: int) -> None:
    """Change only the mode."""
    await client.change_settings(
        lambda current: replace(current, user_mode=mode),
        with_slots=False,
        is_right_device=lambda _identity: True,
    )


def slots_in(client: SajAs1Client) -> Slots:
    """Return the slots that the client shows."""
    assert client.data.config
    assert client.data.config.slots
    return client.data.config.slots


@pytest.fixture
async def ready(client: SajAs1Client, device: FakeDevice) -> SajAs1Client:
    """Return a client that has polled once, with its timeline cleared."""
    await client.poll()
    device.timeline.clear()
    return client


# What is written


async def test_only_the_mode(ready: SajAs1Client, device: FakeDevice) -> None:
    await change_mode(ready, UserMode.TIME_OF_USE)

    assert device.timeline == [
        "connect",
        "read 8F00",
        "sleep 0.3",
        "read 3371",
        DROP,
        *written("3371=0002"),
        "sleep 5",
        "connect",
        "read 3371",
        DROP,
    ]
    assert ready.data.config
    assert ready.data.config.user_mode == UserMode.TIME_OF_USE
    # The rest is still there.
    assert ready.data.config.minimum_soc == 20
    assert slots_in(ready)[CHARGE_1].enabled


async def test_nothing_is_written_if_nothing_changes(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    await change_mode(ready, UserMode.SELF_USE)
    await change_slots(ready, lambda slots: slots)
    assert device.writes == []


async def test_a_new_slot_is_put_in_use_after_it_is_confirmed(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    await change_slots(ready, lambda slots: slots.with_slot(CHARGE_3, NEW))

    assert device.timeline == [
        "connect",
        "read 8F00",
        "sleep 0.3",
        *READ_ALL,
        DROP,
        *written("360C=1400", "360D=161E", "360E=1432"),
        *CONFIRMED,
        DROP,
        *written("3604=0007"),
        *CONFIRMED,
        DROP,
    ]
    assert slots_in(ready)[CHARGE_3] == NEW


async def test_a_slot_in_use_is_taken_out_while_it_changes(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    await change_slots(ready, lambda slots: slots.with_slot(CHARGE_2, NEW))

    assert device.timeline[6:] == [
        DROP,
        *written("3604=0001"),
        *CONFIRMED,
        DROP,
        *written("3609=1400", "360A=161E", "360B=1432"),
        *CONFIRMED,
        DROP,
        *written("3604=0003"),
        *CONFIRMED,
        DROP,
    ]


async def test_a_single_register_does_not_stop_the_slot(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    def less_power(slots: Slots) -> Slots:
        return slots.with_slot(CHARGE_1, replace(slots[CHARGE_1], power=300))

    await change_slots(ready, less_power)
    assert device.writes == ["3608=3E0A"]


async def test_removing_a_slot_only_clears_its_bit(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    def remove(slots: Slots) -> Slots:
        return slots.with_slot(CHARGE_1, replace(slots[CHARGE_1], enabled=False))

    before = slots_in(ready)
    await change_slots(ready, remove)

    assert device.writes == ["3604=0002"]
    # The others keep their number, and it keeps its hours.
    assert slots_in(ready)[CHARGE_2] == before[CHARGE_2]
    assert slots_in(ready)[CHARGE_1].holds_the_same_as(before[CHARGE_1])


async def test_everything_at_once_with_the_mode_last(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    def everything(slots: Slots) -> Slots:
        return (
            slots.with_slot(CHARGE_1, replace(slots[CHARGE_1], enabled=False))
            .with_slot(CHARGE_2, replace(slots[CHARGE_2], start=time(12)))
            .with_slot(DISCHARGE_1, replace(slots[DISCHARGE_1], power=900))
        )

    await change_slots(ready, everything, UserMode.BACKUP)

    assert device.writes == [
        *("3604=0000", "3605=0000"),
        *("3609=0C00", "361D=411E"),
        *("3604=0002", "3605=0001"),
        "3371=0003",
    ]


async def test_bits_that_are_not_ours_stay(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    device.memory[0x3604] = 0x8003
    await change_slots(ready, lambda slots: slots.with_slot(CHARGE_3, NEW))
    assert device.writes[-1] == "3604=8007"


async def test_the_next_poll_reads_the_settings_again(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    await change_mode(ready, UserMode.TIME_OF_USE)
    device.now += 5
    assert (await ready.poll()).refreshed == (Bucket.CONFIG,)


# What is not written


async def test_a_plan_that_makes_no_sense(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    bad = replace(NEW, end=time(1))
    with pytest.raises(InvalidSlotError):
        await change_slots(ready, lambda slots: slots.with_slot(CHARGE_3, bad), 2)
    assert device.writes == []
    assert not device.connected


@pytest.mark.parametrize("mode", [UserMode.MANUAL, 7])
async def test_a_mode_that_cannot_be_chosen(
    ready: SajAs1Client, device: FakeDevice, mode: int
) -> None:
    """Not even the slots of the same change are written."""
    with pytest.raises(ForbiddenWriteError):
        await change_slots(ready, lambda slots: slots.with_slot(CHARGE_3, NEW), mode)
    assert device.writes == []


async def test_the_battery_can_leave_the_manual_mode(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    device.memory[0x3371] = UserMode.MANUAL
    await change_slots(ready, lambda slots: slots)
    await change_mode(ready, UserMode.SELF_USE)
    assert device.writes == ["3371=0001"]


async def test_another_device_at_this_address(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    seen: list[DeviceIdentity] = []

    def not_this_one(identity: DeviceIdentity) -> bool:
        seen.append(identity)
        return False

    with pytest.raises(WrongDeviceError):
        await ready.change_settings(
            lambda current: replace(current, user_mode=2),
            with_slots=False,
            is_right_device=not_this_one,
        )
    assert seen[0].serial_number == "TST0000X1111Y22222"
    assert device.timeline == ["connect", "read 8F00", DROP]


async def test_the_plan_can_refuse(ready: SajAs1Client, device: FakeDevice) -> None:
    """It gets what the device has now, and that is kept even if it refuses."""
    device.memory[0x3371] = UserMode.BACKUP

    def refuse(current: Settings) -> Settings:
        assert current == Settings(user_mode=UserMode.BACKUP, slots=None)
        raise LookupError

    with pytest.raises(LookupError):
        await ready.change_settings(
            refuse, with_slots=False, is_right_device=lambda _: True
        )
    assert device.writes == []
    assert ready.data.config
    assert ready.data.config.user_mode == UserMode.BACKUP


# Failures before writing


async def test_no_connection_before_writing(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    before = ready.data
    device.fail_always(LOST)
    with pytest.raises(PollAbortedError):
        await change_mode(ready, 2)
    with pytest.raises(BackoffActiveError):
        await change_mode(ready, 2)
    assert ready.data is before
    assert ready.consecutive_connection_failures == 1


async def test_a_refused_read_before_writing(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    before = ready.data
    device.script(0x3604, *[REFUSED] * 3)
    with pytest.raises(BlockReadError):
        await change_slots(ready, lambda slots: slots.with_slot(CHARGE_3, NEW))
    assert device.writes == []
    assert ready.data is before


# Failures while writing


@pytest.mark.parametrize("error", [REFUSED, LOST, TimeoutError()])
async def test_a_write_that_works_the_third_time(
    ready: SajAs1Client, device: FakeDevice, error: Exception
) -> None:
    device.script_write(0x3371, error, error)
    await change_mode(ready, 2)

    attempt = ["connect", "write 3371=0002", DROP]
    start = device.timeline.index("sleep 1")
    assert device.timeline[start : start + 13] == [
        *("sleep 1", *attempt),
        *("sleep 12", *attempt),
        *("sleep 12", *attempt),
        "sleep 5",
    ]
    assert ready.consecutive_connection_failures == 0
    assert ready.data.config
    assert ready.data.config.user_mode == 2


async def test_a_write_that_is_always_refused(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    """The slot is left out of use, and that is what is shown."""
    device.script_write(0x360A, *[REFUSED] * 3)
    with pytest.raises(ChangeFailedError) as error:
        await change_slots(ready, lambda slots: slots.with_slot(CHARGE_2, NEW), 2)

    assert error.value.reason is ChangeFailure.REJECTED
    assert device.writes == ["3604=0001", "3609=1400", *["360A=161E"] * 3]
    assert device.memory[0x3604] == 0b01
    assert device.memory[0x3371] == 1
    slot = slots_in(ready)[CHARGE_2]
    assert not slot.enabled
    assert slot.start == time(20)
    assert ready.consecutive_connection_failures == 0


@pytest.mark.parametrize("error", [LOST, TimeoutError()], ids=["lost", "timeout"])
async def test_a_write_that_never_gets_an_answer(
    ready: SajAs1Client, device: FakeDevice, error: Exception
) -> None:
    device.script_write(0x3371, *[error] * 3)
    with pytest.raises(ChangeFailedError) as failure:
        await change_mode(ready, 2)
    assert failure.value.reason is ChangeFailure.INTERRUPTED
    assert device.writes == ["3371=0002"] * 3
    assert ready.data.config is None


async def test_the_same_change_again_finishes_it(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    device.script_write(0x360A, *[REFUSED] * 3)
    with pytest.raises(ChangeFailedError):
        await change_slots(ready, lambda slots: slots.with_slot(CHARGE_2, NEW), 2)
    device.timeline.clear()

    await change_slots(ready, lambda slots: slots.with_slot(CHARGE_2, NEW), 2)

    assert device.writes == ["360A=161E", "360B=1432", "3604=0003", "3371=0002"]
    assert slots_in(ready)[CHARGE_2] == NEW


async def test_the_connection_is_lost_halfway(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    """Nobody knows how the device was left, so nothing is shown until it says it."""

    def die(address: int, value: int) -> None:
        device.memory[address] = value
        if address == 0x3609:
            device.fail_always(LOST)

    device.on_write = die
    with pytest.raises(ChangeFailedError) as error:
        await change_slots(ready, lambda slots: slots.with_slot(CHARGE_2, NEW), 2)

    assert error.value.reason is ChangeFailure.INTERRUPTED
    # It was out of use when it happened.
    assert device.memory[0x3604] == 0b01
    assert device.memory[0x3371] == 1
    assert ready.data.config is None
    assert ready.data.high is not None
    assert ready.consecutive_connection_failures == 1

    device.fail_always(None)
    device.now += 30
    await ready.poll()
    assert not slots_in(ready)[CHARGE_2].enabled


@pytest.mark.parametrize("error", [REFUSED, LOST])
async def test_it_cannot_be_read_back(
    ready: SajAs1Client, device: FakeDevice, error: Exception
) -> None:
    def deaf(address: int, value: int) -> None:
        device.memory[address] = value
        device.script(0x3371, *[error] * 3)

    device.on_write = deaf
    with pytest.raises(ChangeFailedError) as failure:
        await change_mode(ready, 2)
    assert failure.value.reason is ChangeFailure.INTERRUPTED
    assert ready.data.config is None
    assert ready.consecutive_connection_failures == (error is LOST)


async def test_refused_and_then_nothing_can_be_read(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    device.script_write(0x3371, *[REFUSED] * 3)
    device.script(0x3371, [1, 0, 80, 20], *[LOST] * 3)
    with pytest.raises(ChangeFailedError) as failure:
        await change_mode(ready, 2)
    assert failure.value.reason is ChangeFailure.INTERRUPTED
    assert ready.data.config is None


async def test_a_value_that_does_not_stick(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    device.on_write = lambda _address, _value: None
    with pytest.raises(ChangeFailedError, match="0x3371") as error:
        await change_mode(ready, 2)

    assert error.value.reason is ChangeFailure.NOT_CONFIRMED
    assert device.writes == ["3371=0002"]
    # Read back twice, in case it needs longer.
    assert device.timeline.count("sleep 5") == 2
    assert ready.data.config
    assert ready.data.config.user_mode == 1


async def test_a_value_that_takes_its_time(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    device.script(0x3371, [1, 0, 80, 20], [1, 0, 80, 20])
    await change_mode(ready, 2)
    assert device.timeline.count("sleep 5") == 2
    assert ready.data.config
    assert ready.data.config.user_mode == 2


async def test_a_slot_that_does_not_go_out_of_use_is_not_touched(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    """Otherwise it would be in use with half of the new values."""

    def keep_in_use(address: int, value: int) -> None:
        if address != 0x3604:
            device.memory[address] = value

    device.on_write = keep_in_use
    with pytest.raises(ChangeFailedError):
        await change_slots(ready, lambda slots: slots.with_slot(CHARGE_2, NEW))
    assert device.writes == ["3604=0001"]


async def test_a_slot_that_was_not_kept_is_not_put_in_use(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    def lose_the_end(address: int, value: int) -> None:
        if address != 0x360D:
            device.memory[address] = value

    device.on_write = lose_the_end
    with pytest.raises(ChangeFailedError):
        await change_slots(ready, lambda slots: slots.with_slot(CHARGE_3, NEW), 2)
    assert device.memory[0x3604] == 0b11
    assert device.memory[0x3371] == 1


# Never half written, at any point


@pytest.mark.parametrize("stop_after", range(1, 13))
async def test_a_slot_in_use_is_always_a_whole_one(
    ready: SajAs1Client, device: FakeDevice, stop_after: int
) -> None:
    """Whenever the connection dies, each slot in use is the old one or the new one."""
    old = slots_in(ready)
    new = (
        old.with_slot(CHARGE_1, replace(NEW, start=time(3), end=time(4)))
        .with_slot(CHARGE_2, replace(NEW, start=time(5), end=time(7), power=300))
        .with_slot(CHARGE_3, NEW)
        .with_slot(DISCHARGE_1, replace(old[DISCHARGE_1], enabled=False))
    )

    def die(address: int, value: int) -> None:
        device.memory[address] = value
        if len(device.writes) == stop_after:
            device.fail_always(LOST)

    device.on_write = die
    with pytest.raises(ChangeFailedError):
        await change_slots(ready, lambda _slots: new)

    device.fail_always(None)
    device.now += 60
    await ready.poll()
    for slot_id in (CHARGE_1, CHARGE_2, CHARGE_3, DISCHARGE_1):
        slot = slots_in(ready)[slot_id]
        assert not slot.enabled or slot in (old[slot_id], new[slot_id])
    assert device.memory[0x3371] == 1


# At the same time


async def test_two_changes_at_once(ready: SajAs1Client, device: FakeDevice) -> None:
    """The second one starts from what the first one left."""
    await asyncio.gather(
        change_slots(ready, lambda slots: slots.with_slot(CHARGE_3, NEW)),
        change_slots(
            ready,
            lambda slots: slots.with_slot(
                (SlotKind.CHARGE, 4), replace(NEW, days=frozenset({3}))
            ),
        ),
    )
    assert device.writes == [
        *("360C=1400", "360D=161E", "360E=1432", "3604=0007"),
        *("360F=1400", "3610=161E", "3611=0832", "3604=000F"),
    ]


async def test_a_poll_waits_for_the_change(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    device.now += 30
    await asyncio.gather(change_mode(ready, 2), ready.poll())
    assert device.timeline.index("read 406D") > device.timeline.index("write 3371=0002")


async def test_the_app_puts_another_slot_in_use_meanwhile(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    """Its bit is in the same register as ours."""

    def app(address: int, value: int) -> None:
        device.memory[address] = value
        if address == 0x360E:
            device.memory[0x3604] |= 0b100_0000

    device.on_write = app
    await change_slots(ready, lambda slots: slots.with_slot(CHARGE_3, NEW))
    assert device.writes[-1] == "3604=0047"
    assert slots_in(ready)[SlotKind.CHARGE, 7].enabled


async def test_a_cancelled_change_is_not_taken_for_granted(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    def cancel(address: int, value: int) -> None:
        device.memory[address] = value
        task.cancel()

    device.on_write = cancel
    task = asyncio.create_task(change_mode(ready, 2))
    with pytest.raises(asyncio.CancelledError):
        await task
    assert ready.data.config is None
    assert not device.connected


# Slots that cannot be read in one request


@pytest.mark.parametrize("error", [REFUSED, LOST], ids=["refused", "no-answer"])
async def test_the_slots_are_read_in_parts_if_they_have_to(
    client: SajAs1Client,
    device: FakeDevice,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
) -> None:
    caplog.set_level(logging.INFO)
    device.script(0x3604, *[error] * 6)
    assert client.slot_requests == 1
    for _ in range(3):
        with contextlib.suppress(PollAbortedError):
            await client.poll()
        device.now += 60

    assert client.slot_requests == 3
    assert ["3371", "3604", "3606", "361B"] in [
        device.reads[start : start + 4] for start in range(len(device.reads))
    ]
    assert slots_in(client)[DISCHARGE_1].start == time(19)
    assert "Reading slots_in_use (0x3604, 2 reg.)" in caplog.text

    await change_slots(client, lambda slots: slots.with_slot(CHARGE_3, NEW))
    assert slots_in(client)[CHARGE_3] == NEW


async def test_the_slots_cannot_be_read_at_all(
    client: SajAs1Client, device: FakeDevice
) -> None:
    """What could be read before goes on, and the mode can be changed."""
    device.script(0x3604, *[REFUSED] * 12)
    for _ in range(5):
        await client.poll()
        device.now += 60

    assert client.slot_requests == 0
    assert device.reads[-3:] == ["3371", "3608", "361D"]
    config = client.data.config
    assert config
    assert config.slots is None
    assert (config.charge_power_percent, config.discharge_power_percent) == (80, 70)

    device.timeline.clear()
    with pytest.raises(SlotsNotReadableError):
        await change_slots(client, lambda slots: slots)
    assert device.writes == []
    await change_mode(client, 2)
    assert client.data.config
    assert client.data.config.user_mode == 2


async def test_one_bad_read_of_the_slots_changes_nothing(
    ready: SajAs1Client, device: FakeDevice
) -> None:
    for _ in range(3):
        device.now += 300
        device.script(0x3604, *[REFUSED] * 3)
        await ready.poll()
        device.now += 30
        await ready.poll()
    assert ready.slot_requests == 1


async def test_changing_the_mode_before_the_first_poll(
    client: SajAs1Client, device: FakeDevice
) -> None:
    await change_mode(client, 2)
    assert device.writes == ["3371=0002"]
    # The slots are still to be read, so there is nothing to show.
    assert client.data.config is None
