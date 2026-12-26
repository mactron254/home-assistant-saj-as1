"""Nothing outside the closed list can be written, whatever the caller does."""

import ast
import asyncio
from pathlib import Path

import pytest

from custom_components.saj_as1 import api
from custom_components.saj_as1.api import (
    ForbiddenWriteError,
    ReadPolicy,
    UserMode,
    WritePolicy,
)
from custom_components.saj_as1.api.reader import BlockReader
from custom_components.saj_as1.api.registers import WRITABLE_REGISTERS
from custom_components.saj_as1.api.writer import RegisterWriter, may_write

from .fakes import FakeDevice

VALUES = (0, 1, 2, 3, 4, 0x0100, 0x7F64, 0xFFFF)


@pytest.fixture
def writer(device: FakeDevice) -> RegisterWriter:
    """Return a writer on the fake device."""
    reader = BlockReader(device, ReadPolicy(), device.sleep)
    return RegisterWriter(device, reader, WritePolicy(), device.sleep)


async def test_no_other_register_can_be_written(
    writer: RegisterWriter, device: FakeDevice
) -> None:
    """Every address there is, with values that would be good somewhere."""
    allowed = {0x3371, *range(0x3604, 0x3630)}
    assert allowed == WRITABLE_REGISTERS
    for address in range(0x10000):
        if address in allowed:
            continue
        for value in VALUES:
            assert not may_write(address, value)
        with pytest.raises(ForbiddenWriteError):
            await writer.write(address, 1)
    assert device.timeline == []


@pytest.mark.parametrize(
    ("address", "value"),
    [
        (0x3371, 0),
        (0x3371, UserMode.MANUAL),
        (0x3371, 5),
        (0x3606, 0x1800),
        (0x3607, 0x003C),
        (0x362E, 0xFFFF),
        (0x3608, 0x0065),
        (0x361D, 0x8001),
        (0x3604, -1),
        (0x3605, 0x10000),
        (0x3608, -1),
        (0x3606, 0x10000),
    ],
)
async def test_a_value_that_the_register_cannot_have(
    writer: RegisterWriter, device: FakeDevice, address: int, value: int
) -> None:
    with pytest.raises(ForbiddenWriteError):
        await writer.write(address, value)
    assert device.timeline == []


@pytest.mark.parametrize(
    ("address", "value"),
    [
        (0x3371, UserMode.SELF_USE),
        (0x3371, UserMode.TIME_OF_USE),
        (0x3371, UserMode.BACKUP),
        (0x3604, 0x7F),
        (0x3606, 0x173B),
        (0x362F, 0x7F64),
    ],
)
async def test_the_rest_is_sent_over_a_link_of_its_own(
    writer: RegisterWriter, device: FakeDevice, address: int, value: int
) -> None:
    await writer.write(address, value)
    assert device.timeline == [
        "sleep 1",
        "connect",
        f"write {address:04X}={value:04X}",
        "disconnect",
    ]
    assert device.memory[address] == value


def test_nobody_else_writes() -> None:
    """``RegisterWriter`` is the only one that calls the transport to write."""
    package = Path(api.__file__).parents[1]
    callers = {
        path.relative_to(package).as_posix()
        for path in package.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Attribute) and node.attr.startswith("write_register")
    }
    # The second one is the transport itself, which passes it on.
    assert callers == {"api/writer.py", "transport.py"}


async def test_the_check_comes_before_the_first_pause(writer: RegisterWriter) -> None:
    async with asyncio.timeout(0):
        with pytest.raises(ForbiddenWriteError):
            await writer.write(0x3303, 1)
