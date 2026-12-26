"""Read one block, applying the retry policy found for the AIO3."""

from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING

from .exceptions import BlockReadError, ModbusResponseError, SajConnectionError

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Iterable, Sequence

    from .registers import Block
    from .transport import ModbusTransport

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, kw_only=True)
class ReadPolicy:
    """Timing and retry limits. The defaults are the ones validated on the device.

    Attributes:
        block_pause: Seconds between two blocks of the same poll.
        exception_retry_delay: Seconds before the single retry of a regular block that
            got an exception response.
        sensitive_attempts: Total attempts for a sensitive block.
        sensitive_retry_delay: Seconds between attempts of a sensitive block.
        disconnect_after_poll: Drop the link at the end of each poll and identity read.
            All the device tests ran this way.

    """

    block_pause: float = 0.3
    exception_retry_delay: float = 1.0
    sensitive_attempts: int = 3
    sensitive_retry_delay: float = 1.5
    disconnect_after_poll: bool = True

    def __post_init__(self) -> None:
        """Reject negative pauses and policies that would never read."""
        if (
            min(
                self.block_pause, self.exception_retry_delay, self.sensitive_retry_delay
            )
            < 0
        ):
            raise ValueError("pauses cannot be negative")
        if self.sensitive_attempts < 1:
            raise ValueError("sensitive_attempts must be at least 1")


class BlockReader:
    """Read blocks through a transport."""

    def __init__(
        self,
        transport: ModbusTransport,
        policy: ReadPolicy,
        sleep: Callable[[float], Awaitable[object]],
    ) -> None:
        """Keep the collaborators."""
        self._transport = transport
        self._policy = policy
        self._sleep = sleep

    async def read(self, block: Block) -> Sequence[int]:
        """Read a block, retrying as its kind allows.

        Raises:
            BlockReadError: The last attempt got an exception response.
            SajConnectionError: The last attempt got no usable answer.

        """
        try:
            if block.sensitive:
                return await self._read_sensitive(block)
            return await self._read_regular(block)
        except ModbusResponseError as err:
            # The device keeps refusing this block: start the next one on a new link.
            await self.disconnect()
            raise BlockReadError(block, err.code) from err

    async def read_all(self, blocks: Iterable[Block]) -> dict[int, int]:
        """Read several blocks, with a pause between them. All of them, or none.

        Raises the same as ``read``.
        """
        registers: dict[int, int] = {}
        for index, block in enumerate(blocks):
            if index:
                await self.pause()
            registers.update(enumerate(await self.read(block), block.address))
        return registers

    async def pause(self) -> None:
        """Wait between two blocks."""
        await self._sleep(self._policy.block_pause)

    async def disconnect(self) -> None:
        """Drop the link. A failed teardown is not worth losing a poll over."""
        try:
            await self._transport.disconnect()
        except (SajConnectionError, OSError) as err:
            _LOGGER.debug("Ignoring an error while dropping the link: %s", err)

    async def _read_regular(self, block: Block) -> Sequence[int]:
        """Allow one retry, on the same link, and only after an exception response."""
        try:
            return await self._read_once(block, attempt=1)
        except ModbusResponseError:
            await self._sleep(self._policy.exception_retry_delay)
        return await self._read_once(block, attempt=2)

    async def _read_sensitive(self, block: Block) -> Sequence[int]:
        """Retry after any failure, on a new link each time."""
        for attempt in range(1, self._policy.sensitive_attempts):
            try:
                return await self._read_once(block, attempt)
            except ModbusResponseError, SajConnectionError:
                await self.disconnect()
                await self._sleep(self._policy.sensitive_retry_delay)
        return await self._read_once(block, self._policy.sensitive_attempts)

    async def _read_once(self, block: Block, attempt: int) -> Sequence[int]:
        try:
            registers = await self._transport.read_holding_registers(
                block.address, block.count
            )
        except ModbusResponseError as err:
            _LOGGER.debug(
                "%s: exception response on attempt %d, code %s"
                " (high address byte 0x%02X)",
                block,
                attempt,
                "unknown" if err.code is None else f"0x{err.code:02X}",
                block.address >> 8,
            )
            raise
        except (SajConnectionError, OSError) as err:
            reason = str(err) or type(err).__name__
            _LOGGER.debug(
                "%s: no usable answer on attempt %d: %s", block, attempt, reason
            )
            raise SajConnectionError(f"{block}: {reason}") from err
        if len(registers) != block.count:
            raise SajConnectionError(f"{block}: got {len(registers)} registers")
        return registers
