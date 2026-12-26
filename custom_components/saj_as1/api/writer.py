"""Write one register at a time, and only the ones that may be written."""

from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING

from .exceptions import ForbiddenWriteError, ModbusResponseError, SajConnectionError
from .registers import USER_MODE_BLOCK, WRITABLE_REGISTERS
from .slots import SLOT_COUNT, SlotKind, slot_ids, slot_registers

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from .reader import BlockReader
    from .transport import ModbusTransport

_LOGGER = logging.getLogger(__name__)

WRITABLE_MODES = frozenset({1, 2, 3})
"""Self-consumption, time of use and backup. Never 4, the manual maintenance."""

_ENABLE_REGISTERS = frozenset(kind.enable_register for kind in SlotKind)
_TIME_REGISTERS = frozenset(a for i in slot_ids() for a in slot_registers(i)[:2])
_HOURS = 24
_MINUTES = 60
_PERCENT = 100
_WORD = 0xFFFF


@dataclass(frozen=True, slots=True, kw_only=True)
class WritePolicy:
    """Timing and retry limits of the writes.

    They are the ones that ``saj_as1_modbus`` arrived at with the same device, for the
    mode and the power limits.

    Attributes:
        pause: Seconds that the device is left alone, without a link, before each write.
        settle: Seconds to wait, also without a link, before reading what was written.
        attempts: Total attempts for each register.
        retry_delay: Seconds before another attempt.

    """

    pause: float = 1.0
    settle: float = 5.0
    attempts: int = 3
    retry_delay: float = 12.0


def may_write(address: int, value: int) -> bool:
    """Return whether this value may be written to this register."""
    if address not in WRITABLE_REGISTERS:
        return False
    if address == USER_MODE_BLOCK.address:
        return value in WRITABLE_MODES
    if address in _ENABLE_REGISTERS:
        return 0 <= value <= _WORD
    high, low = divmod(value, 0x100)
    if address in _TIME_REGISTERS:
        return 0 <= high < _HOURS and low < _MINUTES
    return 0 <= high < 1 << SLOT_COUNT and low <= _PERCENT


class RegisterWriter:
    """The only place that writes to the device."""

    def __init__(
        self,
        transport: ModbusTransport,
        reader: BlockReader,
        policy: WritePolicy,
        sleep: Callable[[float], Awaitable[object]],
    ) -> None:
        """Keep the collaborators."""
        self._transport = transport
        self._reader = reader
        self._policy = policy
        self._sleep = sleep

    async def write(self, address: int, value: int) -> None:
        """Write a register over a link of its own.

        It may be sent more than once, which is harmless: it is always the same value.
        The caller has to read it back, because a good answer does not mean that the
        device kept it.

        Raises:
            ForbiddenWriteError: It may not be written. The device was not contacted.
            ModbusResponseError: The last attempt got an exception response.
            SajConnectionError: The last attempt got no usable answer.

        """
        if not may_write(address, value):
            raise ForbiddenWriteError(address, value)
        delay = self._policy.pause
        for attempt in range(1, self._policy.attempts + 1):
            await self._reader.disconnect()
            await self._sleep(delay)
            delay = self._policy.retry_delay
            try:
                await self._transport.write_register(address, value)
            except (ModbusResponseError, SajConnectionError, OSError) as err:
                _LOGGER.debug(
                    "Writing 0x%04X to 0x%04X failed on attempt %d: %s",
                    value,
                    address,
                    attempt,
                    str(err) or type(err).__name__,
                )
                failure = err
            else:
                _LOGGER.debug("Wrote 0x%04X to 0x%04X", value, address)
                await self._reader.disconnect()
                return
        if isinstance(failure, OSError):
            raise SajConnectionError(str(failure) or type(failure).__name__) from (
                failure
            )
        raise failure

    async def settle(self) -> None:
        """Give the device time to take what was written, before reading it."""
        await self._reader.disconnect()
        await self._sleep(self._policy.settle)
