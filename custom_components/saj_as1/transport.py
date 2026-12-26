"""Lets the library work through the unit shared by the ``modbus`` integration."""

import asyncio
from collections.abc import Mapping, Sequence
from contextlib import suppress
from typing import Any
from weakref import WeakValueDictionary

from modbus_connection import (
    ModbusDesyncError,
    ModbusError,
    ModbusExceptionError,
    ModbusProtocolError,
    ModbusTcpParams,
    ModbusUnit,
)

from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant, callback
from homeassistant.util.hass_dict import HassKey

from .api import ModbusResponseError, SajConnectionError
from .const import DOMAIN, LOGGER

DATA_LOCKS: HassKey[WeakValueDictionary[tuple[Any, ...], asyncio.Lock]] = HassKey(
    f"{DOMAIN}_locks"
)


def modbus_params(data: Mapping[str, Any]) -> ModbusTcpParams:
    """Build the Modbus link parameters from config entry data."""
    return ModbusTcpParams(host=data[CONF_HOST], port=data[CONF_PORT])


@callback
def async_get_device_lock(hass: HomeAssistant, params: ModbusTcpParams) -> asyncio.Lock:
    """Return the lock to hold while talking to the device at an address.

    Home Assistant gives everyone the same link, and whoever reads closes it at the
    end. An entry that polls, the config flow, and another entry for the same address
    would close it on each other, and the next read would connect again at once. The
    AIO3 was never tested with that.
    """
    locks = hass.data.setdefault(DATA_LOCKS, WeakValueDictionary())
    return locks.setdefault(params.endpoint, asyncio.Lock())


async def async_close_link(unit: ModbusUnit) -> None:
    """Close the link that an identity read leaves open for a poll that will not come.

    Giving the unit back is not enough while an entry holds the same connection.
    """
    with suppress(ModbusError):
        await unit.disconnect()


def error_text(err: SajConnectionError) -> str:
    """Return what went wrong, without when the library would try again.

    Home Assistant decides that, so the library's number would be wrong here.
    """
    return str(err.__cause__ or err)


class UnitTransport:
    """Present a ``ModbusUnit`` as the transport the library expects.

    Only the exceptions differ. The library retries an answer that is an exception
    response, and backs off when there is no answer, so the two must stay apart.
    """

    def __init__(self, unit: ModbusUnit) -> None:
        """Keep the shared unit."""
        self._unit = unit

    async def read_holding_registers(self, address: int, count: int) -> Sequence[int]:
        """Read holding registers."""
        try:
            return await self._unit.read_holding_registers(address, count)
        except ModbusExceptionError as err:
            raise ModbusResponseError(err.exception_code) from err
        except ModbusError as err:
            raise SajConnectionError(str(err)) from err

    async def write_register(self, address: int, value: int) -> None:
        """Write one holding register."""
        try:
            await self._unit.write_register(address, value)
        except ModbusExceptionError as err:
            raise ModbusResponseError(err.exception_code) from err
        except ModbusProtocolError as err:
            if isinstance(err, ModbusDesyncError):
                raise SajConnectionError(str(err)) from err
            # The device answered, but not with an exact copy of the request. The
            # library reads the register afterwards, and that decides.
            LOGGER.debug("Odd answer to a write: %s", err)
        except ModbusError as err:
            raise SajConnectionError(str(err)) from err

    async def disconnect(self) -> None:
        """Drop the link. The next request opens a new one."""
        try:
            await self._unit.disconnect()
        except ModbusError as err:
            raise SajConnectionError(str(err)) from err
