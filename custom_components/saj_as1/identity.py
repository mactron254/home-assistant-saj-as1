"""Reads which device answers, before anything else is read from it."""

import asyncio
from typing import Final

from modbus_connection import ModbusUnit

from homeassistant.config_entries import ConfigEntry

from .api import BlockReadError, DeviceIdentity, ReadPolicy, SajAs1Client
from .const import LOGGER
from .transport import UnitTransport

RECONNECT_PAUSE: Final = 1.5
"""Seconds to leave the device alone before a new link.

The shortest gap between two links in the device tests was 1 to 2 seconds.
"""


async def async_read_identity(unit: ModbusUnit) -> DeviceIdentity | None:
    """Return what the device says about itself, or None if it rejects the question.

    A poll is meant to follow. The library drops the link after each poll, because all
    the device tests ran that way, but doing it here would make that poll reconnect at
    once, which was never tested. So this client keeps the link, and the poll goes on
    over it as if the identity were its first block.

    A rejection is the exception. The library drops the link after it, so the poll has
    to open another one.

    Raises:
        SajConnectionError: There was no usable answer.

    """
    policy = ReadPolicy(disconnect_after_poll=False)
    client = SajAs1Client(UnitTransport(unit), read_policy=policy)
    try:
        identity = await client.read_identity()
    except BlockReadError as err:
        LOGGER.debug("The device does not say which one it is: %s", err)
        await asyncio.sleep(RECONNECT_PAUSE)
        return None
    await asyncio.sleep(policy.block_pause)
    return identity


def is_battery_of(entry: ConfigEntry, identity: DeviceIdentity) -> bool:
    """Return whether this can be the battery of the entry.

    Without both serial numbers there is nothing to compare, so it can.
    """
    return identity.is_as1 and (
        entry.unique_id is None or identity.serial_number in (None, entry.unique_id)
    )
