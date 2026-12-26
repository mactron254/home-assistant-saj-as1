"""Scripted stand-ins for the device, the clock and the pauses.

``FakeDevice`` records everything that happens in one timeline, for example
``["connect", "read 406D", "sleep 1", "read 406D", "disconnect"]``, or
``"write 3371=0002"``. Tests compare that timeline, so the order of retries, pauses and
disconnections is checked too.
"""

import asyncio
from collections import defaultdict, deque
import struct
from typing import TYPE_CHECKING

from custom_components.saj_as1.api.registers import BLOCKS

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

type Reply = Sequence[int] | Exception


def identity_registers(
    *,
    device_type: int = 0x0052,
    serial: bytes = b"TST0000X1111Y22222",
    product: bytes = b"1234567890AB123456",
    versions: Sequence[int] = (1234, 2001, 2050, 1000, 1100, 0xFFFF),
) -> tuple[int, ...]:
    """Return the identity block of a made-up device."""
    text = struct.unpack(">20H", serial.ljust(20, b"\0") + product.ljust(20, b"\0"))
    return (device_type, 1, 1000, *text, *versions)


GOOD_REGISTERS: dict[int, tuple[int, ...]] = {
    0x406D: (300,),
    0x406F: (5500,),
    0x4099: (0, 200, 0, 0, 300, 0, 0, 500, 200, 250, 0, 10, 0),
    0x4004: (2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 7, 300),
    0x4031: (2300, 125, 5000),
    0xA000: (1, 100, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 5500, 9700, 500, 600, 250, 300),
    0x3371: (1, 0, 80, 20),
    # Two charge slots and a discharge one, and the rest are empty.
    0x3604: (
        *(0b11, 0b1),
        *(0x0100, 0x0600, 0x3E50),
        *(0x0D00, 0x101E, 0x4032),
        *(0,) * 15,
        *(0x1300, 0x1600, 0x4146),
        *(0,) * 18,
    ),
    0x40BF: (0,) * 80,
    0x8F00: identity_registers(),
}
"""What each block answers unless a test scripts or writes something else."""

READ_ORDER = [f"{block.address:04X}" for blocks in BLOCKS.values() for block in blocks]


class FakeDevice:
    """Transport, clock and sleep that share one timeline."""

    def __init__(self) -> None:
        """Start disconnected, answering every block normally."""
        self.now = 1000.0
        self.connected = False
        self.timeline: list[str] = []
        self.memory = {
            address + index: value
            for address, values in GOOD_REGISTERS.items()
            for index, value in enumerate(values)
        }
        self.on_write: Callable[[int, int], None] = self.memory.__setitem__
        self._script: defaultdict[int, deque[Reply]] = defaultdict(deque)
        self._write_script: defaultdict[int, deque[Exception]] = defaultdict(deque)
        self._always: Exception | None = None

    def script(self, address: int, *replies: Reply) -> None:
        """Queue replies for a block. Once used up, it answers normally again."""
        self._script[address].extend(replies)

    def script_write(self, address: int, *errors: Exception) -> None:
        """Queue failures for the writes of a register. The value does not get there."""
        self._write_script[address].extend(errors)

    def scripted(self, address: int) -> int:
        """Return how many replies of a block are left."""
        return len(self._script[address])

    def fail_always(self, error: Exception | None) -> None:
        """Make every read fail with ``error``, or stop doing so with None."""
        self._always = error

    def clock(self) -> float:
        """Return the fake monotonic time."""
        return self.now

    async def sleep(self, seconds: float) -> None:
        """Advance the clock without waiting, but let other tasks run meanwhile."""
        self.timeline.append(f"sleep {seconds:g}")
        self.now += seconds
        await asyncio.sleep(0)

    async def read_holding_registers(self, address: int, count: int) -> Sequence[int]:
        """Return or raise the next scripted reply."""
        self._connect()
        self.timeline.append(f"read {address:04X}")
        queue = self._script[address]
        good = [self.memory[a] for a in range(address, address + count)]
        reply = self._always or (queue.popleft() if queue else good)
        if isinstance(reply, Exception):
            raise reply
        return reply

    async def write_register(self, address: int, value: int) -> None:
        """Take the value, unless a test has scripted a failure.

        ``on_write`` stores it. A test can replace it to store something else, or to
        change other registers too, as SAJ's app may do.
        """
        self._connect()
        self.timeline.append(f"write {address:04X}={value:04X}")
        queue = self._write_script[address]
        if error := self._always or (queue.popleft() if queue else None):
            raise error
        self.on_write(address, value)

    def _connect(self) -> None:
        if not self.connected:
            self.connected = True
            self.timeline.append("connect")

    async def disconnect(self) -> None:
        """Drop the link, if there is one."""
        if self.connected:
            self.connected = False
            self.timeline.append("disconnect")

    @property
    def writes(self) -> list[str]:
        """Writes sent, in order, like "3371=0002"."""
        return [
            event.removeprefix("write ")
            for event in self.timeline
            if event.startswith("write")
        ]

    @property
    def reads(self) -> list[str]:
        """Addresses read, in order."""
        return [
            event.removeprefix("read ")
            for event in self.timeline
            if event.startswith("read")
        ]

    def events_around(self, address: int) -> list[str]:
        """Timeline between the first and last read of a block, both included."""
        event = f"read {address:04X}"
        first = self.timeline.index(event)
        last = len(self.timeline) - 1 - self.timeline[::-1].index(event)
        return self.timeline[first : last + 1]
