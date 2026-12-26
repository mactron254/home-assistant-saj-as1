"""Device identity, with made-up serial numbers and codes."""

import asyncio

import pytest

from custom_components.saj_as1.api import (
    BackoffActiveError,
    BlockReadError,
    DeviceIdentity,
    ModbusResponseError,
    PollAbortedError,
    ReadPolicy,
    SajAs1Client,
    SajConnectionError,
    SajData,
)
from custom_components.saj_as1.api.models import decode_identity

from .fakes import READ_ORDER, FakeDevice, identity_registers

IDENTITY = 0x8F00
BATTERY_POWER = 0x406D


def decode(registers: tuple[int, ...]) -> DeviceIdentity:
    """Decode an identity block."""
    return decode_identity(dict(enumerate(registers, IDENTITY)))


# Decoding


def test_every_field_comes_from_its_register() -> None:
    assert decode(identity_registers()) == DeviceIdentity(
        device_type=0x0052,
        serial_number="TST0000X1111Y22222",
        product_code="1234567890AB123456",
        display_software_version="1.234",
        master_software_version="2.001",
        slave_software_version="2.050",
        display_hardware_version="1.000",
        control_hardware_version="1.100",
        power_hardware_version=None,
    )


def test_text_is_high_byte_first() -> None:
    registers = dict.fromkeys(range(IDENTITY, IDENTITY + 29), 0)
    registers |= {0x8F03: 0x4142, 0x8F04: 0x4300, 0x8F0D: 0x5859}
    identity = decode_identity(registers)
    assert (identity.serial_number, identity.product_code) == ("ABC", "XY")


def test_text_may_fill_its_registers() -> None:
    assert decode(identity_registers(serial=b"A" * 20)).serial_number == "A" * 20


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(b"", id="all-zero-registers"),
        pytest.param(b"0" * 18, id="all-zero-digits"),
        pytest.param(b" " * 20, id="blank"),
        pytest.param(b"\xff" * 20, id="not-ascii"),
        pytest.param(b"TST\n0000X1111Y2222", id="control-character"),
        pytest.param(b"TST0000\0X1111Y2222", id="zero-in-the-middle"),
    ],
)
def test_unusable_text_is_reported_as_missing(text: bytes) -> None:
    identity = decode(identity_registers(serial=text, product=text))
    assert identity.serial_number is None
    assert identity.product_code is None
    assert identity.is_as1


def test_another_device_type_is_still_decoded_but_is_not_an_as1() -> None:
    identity = decode(identity_registers(device_type=0x0051))
    assert not identity.is_as1
    assert identity.device_type == 0x0051
    assert identity.serial_number == "TST0000X1111Y22222"


# Reading


async def test_identity_is_one_request_on_its_own_connection(
    client: SajAs1Client, device: FakeDevice
) -> None:
    identity = await client.read_identity()

    assert identity == decode(identity_registers())
    assert device.timeline == ["connect", "read 8F00", "disconnect"]


async def test_an_exception_response_is_retried_once_on_the_same_connection(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.script(IDENTITY, ModbusResponseError(0x8F))

    assert (await client.read_identity()).is_as1
    assert device.timeline == [
        "connect",
        "read 8F00",
        "sleep 1",
        "read 8F00",
        "disconnect",
    ]


async def test_two_exception_responses_are_an_error_but_not_a_connection_failure(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.script(BATTERY_POWER, TimeoutError())
    with pytest.raises(PollAbortedError):
        await client.poll()
    device.now += client.seconds_until_next_poll()
    device.script(IDENTITY, ModbusResponseError(0x8F), ModbusResponseError(0x8F))

    with pytest.raises(BlockReadError) as caught:
        await client.read_identity()

    assert (caught.value.block.address, caught.value.code) == (IDENTITY, 0x8F)
    assert device.reads.count("8F00") == 2
    assert not device.connected
    # The device answered, so the earlier failure is forgotten and nothing has to wait.
    assert client.consecutive_connection_failures == 0
    assert (await client.read_identity()).is_as1


@pytest.mark.parametrize(
    "reply",
    [SajConnectionError("no response"), TimeoutError(), identity_registers()[:-1]],
)
async def test_a_connection_failure_is_not_retried_and_makes_polls_wait(
    client: SajAs1Client, device: FakeDevice, reply: tuple[int, ...] | Exception
) -> None:
    device.script(IDENTITY, reply)

    with pytest.raises(PollAbortedError, match="identity") as caught:
        await client.read_identity()

    assert caught.value.retry_in == 8
    assert client.consecutive_connection_failures == 1
    assert client.seconds_until_next_poll() == 8
    assert device.timeline == ["connect", "read 8F00", "disconnect"]
    with pytest.raises(BackoffActiveError):
        await client.poll()


async def test_identity_waits_for_the_backoff_of_a_failed_poll(
    client: SajAs1Client, device: FakeDevice
) -> None:
    device.script(BATTERY_POWER, TimeoutError())
    with pytest.raises(PollAbortedError):
        await client.poll()
    device.timeline.clear()
    device.now += 5

    with pytest.raises(BackoffActiveError) as caught:
        await client.read_identity()
    assert caught.value.retry_in == 3
    assert device.timeline == []
    assert client.consecutive_connection_failures == 1

    device.now += 3
    assert (await client.read_identity()).is_as1
    assert client.consecutive_connection_failures == 0


async def test_identity_is_not_part_of_polling(
    client: SajAs1Client, device: FakeDevice
) -> None:
    await client.read_identity()
    assert client.data == SajData()
    device.timeline.clear()

    assert len((await client.poll()).refreshed) == 4
    assert device.reads == READ_ORDER


async def test_identity_does_not_interleave_with_a_poll(
    client: SajAs1Client, device: FakeDevice
) -> None:
    await asyncio.gather(client.poll(), client.read_identity())

    assert device.reads == [*READ_ORDER, "8F00"]


async def test_identity_follows_the_link_policy(device: FakeDevice) -> None:
    client = SajAs1Client(
        device,
        read_policy=ReadPolicy(disconnect_after_poll=False),
        clock=device.clock,
        sleep=device.sleep,
    )
    await client.read_identity()
    await client.poll()

    assert device.timeline.count("connect") == 1
    assert "disconnect" not in device.timeline
