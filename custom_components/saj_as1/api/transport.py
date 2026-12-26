"""The transport interface the client works through.

The client never opens or owns a socket. It is given an object that can read and write
holding registers, and drop the link when asked. The integration supplies one over the
connection that Home Assistant shares.
"""

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Sequence


class ModbusTransport(Protocol):
    """Access to one Modbus unit.

    Implementations connect on demand: a request on a dropped link opens a new one. They
    must not retry exception responses themselves, because the client does that.
    """

    async def read_holding_registers(self, address: int, count: int) -> Sequence[int]:
        """Read ``count`` holding registers from ``address`` (function 0x03).

        Raises:
            ModbusResponseError: The device answered with an exception response. The
                link must stay open, since the retry reuses it.
            SajConnectionError: There was no usable answer. ``OSError``, and so
                ``TimeoutError`` and ``ConnectionError``, are treated the same way.

        """
        ...

    async def write_register(self, address: int, value: int) -> None:
        """Write one holding register (function 0x06).

        Only ``RegisterWriter`` calls it, because it knows which registers may be
        written. A normal return does not mean that the device took the value.

        Raises:
            ModbusResponseError: The device answered with an exception response.
            SajConnectionError: There was no usable answer, so the value may have
                arrived or not. ``OSError`` is treated the same way.

        """
        ...

    async def disconnect(self) -> None:
        """Drop the link so that the next read opens a new one.

        Does nothing if there is no link.
        """
        ...
