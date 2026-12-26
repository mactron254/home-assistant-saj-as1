"""Exceptions raised by the library.

Two failures matter to the read policy, and transports must keep them apart:

* ``ModbusResponseError``: the device answered, with a Modbus exception response.
* ``SajConnectionError``: there was no usable answer at all.
"""

from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .registers import Block
    from .slots import SlotId


class SajError(Exception):
    """Base class for every error raised by this library."""


class ModbusResponseError(SajError):
    """The device answered with a Modbus exception response.

    Attributes:
        code: Exception code as received, or None if the transport does not know it.
            It is informative only. The AIO3 sends the high byte of the requested
            address here instead of a standard code.

    """

    def __init__(self, code: int | None) -> None:
        """Store the raw exception code."""
        super().__init__(
            "Modbus exception response"
            if code is None
            else f"Modbus exception response, code 0x{code:02X}"
        )
        self.code = code


class SajConnectionError(SajError):
    """No usable answer: refused or lost connection, timeout, or malformed response."""


class PollAbortedError(SajConnectionError):
    """A connection failure ended the poll, or the identity read, early.

    Attributes:
        retry_in: Seconds until the client will try the device again.

    """

    def __init__(self, reason: str, retry_in: float) -> None:
        """Store the reason and the backoff delay."""
        super().__init__(f"{reason}; next attempt in {retry_in:.1f} s")
        self.retry_in = retry_in


class BackoffActiveError(SajConnectionError):
    """The client is still backing off, so the device was not contacted.

    Attributes:
        retry_in: Seconds until the client will try the device again.

    """

    def __init__(self, retry_in: float) -> None:
        """Store the remaining delay."""
        super().__init__(
            f"backing off after a connection failure; {retry_in:.1f} s left"
        )
        self.retry_in = retry_in


class BlockReadError(SajError):
    """Every allowed attempt to read a block ended in a Modbus exception response.

    Attributes:
        block: The block that could not be read.
        code: Exception code of the last attempt. Informative only.

    """

    def __init__(self, block: Block, code: int | None) -> None:
        """Store the block and the last exception code."""
        super().__init__(f"could not read {block}")
        self.block = block
        self.code = code


class WrongDeviceError(SajError):
    """Another device answers at this address, so nothing was written to it."""


class ForbiddenWriteError(SajError):
    """The register may not be written, or not with that value. Nothing was sent."""

    def __init__(self, address: int, value: int) -> None:
        """Say what was refused."""
        super().__init__(f"refusing to write {value} to 0x{address:04X}")


class SlotProblem(Enum):
    """What can be wrong with a slot."""

    TIMES = "times"
    DAYS = "days"
    POWER = "power"
    OVERLAP = "overlap"


class InvalidSlotError(SajError):
    """A slot makes no sense. Nothing was sent.

    Attributes:
        slot_id: The slot.
        problem: What is wrong with it.
        other: The slot it overlaps with, if that is the problem.

    """

    def __init__(
        self, slot_id: SlotId, problem: SlotProblem, other: SlotId | None = None
    ) -> None:
        """Store what is wrong."""
        kind, number = slot_id
        super().__init__(f"{kind.value} slot {number}: {problem.value}")
        self.slot_id = slot_id
        self.problem = problem
        self.other = other


class SlotsNotReadableError(SajError):
    """The device does not let its slots be read, so they cannot be changed either."""


class ChangeFailure(Enum):
    """Why a change was left unfinished."""

    REJECTED = "rejected"
    NOT_CONFIRMED = "not_confirmed"
    INTERRUPTED = "interrupted"


class ChangeFailedError(SajError):
    """Something went wrong after the first write of a change.

    A slot that was being changed may have been left out of use, but never in use with
    part of its values.

    Attributes:
        reason: ``REJECTED`` if the device refused a write every time, ``NOT_CONFIRMED``
            if it holds another value when it is read again, and ``INTERRUPTED`` if it
            stopped answering.

    """

    def __init__(self, reason: ChangeFailure, detail: str) -> None:
        """Store the reason."""
        super().__init__(detail)
        self.reason = reason
