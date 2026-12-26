"""The registers of the SAJ AS1 that are read, by how often, and the ones written.

All of them are holding registers. Addresses are the ones in SAJ's
"AS1 main control board and display board communication protocol", used as they are,
without any offset.
"""

from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import TYPE_CHECKING, override

if TYPE_CHECKING:
    from collections.abc import Mapping


class Bucket(Enum):
    """Group of blocks polled together. Members are declared in read order."""

    HIGH = "high"
    MEDIUM = "medium"
    CONFIG = "config"
    LOW = "low"


@dataclass(frozen=True, slots=True)
class Block:
    """A contiguous range of holding registers read with one request.

    Attributes:
        name: Short name for logs and diagnostics.
        address: First register.
        count: Number of registers.
        sensitive: Whether the AIO3 needs the slower retry path for it.

    """

    name: str
    address: int
    count: int
    sensitive: bool = False

    @override
    def __str__(self) -> str:
        """Return the name, address and length."""
        return f"{self.name} (0x{self.address:04X}, {self.count} reg.)"


USER_MODE_BLOCK = Block("user_mode", 0x3371, 4, sensitive=True)
"""The user mode, and up to the minimum charge in 0x3374."""

SLOT_LAYOUTS: tuple[tuple[Block, ...], ...] = (
    (Block("slots", 0x3604, 44, sensitive=True),),
    (
        Block("slots_in_use", 0x3604, 2, sensitive=True),
        Block("charge_slots", 0x3606, 21, sensitive=True),
        Block("discharge_slots", 0x361B, 21, sensitive=True),
    ),
    (
        Block("charge_power", 0x3608, 1, sensitive=True),
        Block("discharge_power", 0x361D, 1, sensitive=True),
    ),
)
"""Ways to read the slots, from the best to the one that surely works.

The first is one request. The client goes on to the next if the device does not answer
it. The last one is what was read before the slots were added. It only has the power of
the first slot of each kind, so the slots cannot be shown or changed.
"""

BLOCKS: Mapping[Bucket, tuple[Block, ...]] = MappingProxyType(
    {
        Bucket.HIGH: (
            Block("battery_power", 0x406D, 1),
            Block("battery_soc", 0x406F, 1),
            Block("power_flow", 0x4099, 13),
        ),
        Bucket.MEDIUM: (
            Block("inverter_status", 0x4004, 13),
            Block("grid_status", 0x4031, 3),
            Block("bms", 0xA000, 18),
        ),
        Bucket.CONFIG: (USER_MODE_BLOCK, *SLOT_LAYOUTS[0]),
        # The daily counters are between the lifetime ones, and the first of all.
        Bucket.LOW: (Block("energy", 0x40BF, 80),),
    }
)
"""Blocks of each bucket, in the order they are read."""

IDENTITY_BLOCK = Block("identity", 0x8F00, 29)
"""Device type, serial number, product code and versions.

Read on demand, never polled.
"""

WRITABLE_REGISTERS = frozenset({USER_MODE_BLOCK.address, *range(0x3604, 0x3630)})
"""The only registers that may ever be written: the user mode and the slots.

Do not add any. The rest of 0x33xx has the settings that protect the grid, and what
0x3600 to 0x3603 do is not known.
"""
