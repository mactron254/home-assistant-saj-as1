"""Fixtures for the SAJ AS1 tests."""

from collections.abc import Generator
from functools import partial
from typing import Any
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
from modbus_connection import ModbusTcpParams
from modbus_connection.mock import MockModbusConnection
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.saj_as1.api import ReadPolicy, WritePolicy
from custom_components.saj_as1.const import CONF_ALLOW_CHANGES, CONF_UNIT_ID, DOMAIN
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant

from .aio3 import HOST, PORT, SERIAL, UNIT_ID, FakeAio3
from .simulated_time import SimulatedTime, simulated_time


@pytest.fixture(autouse=True)
def no_pauses() -> Generator[None]:
    """Remove the pauses the real device needs between requests."""
    policy = partial(
        ReadPolicy, block_pause=0, exception_retry_delay=0, sensitive_retry_delay=0
    )
    write_policy = partial(WritePolicy, pause=0, settle=0, retry_delay=0)
    with (
        patch("custom_components.saj_as1.api.client.ReadPolicy", policy),
        patch("custom_components.saj_as1.api.client.WritePolicy", write_policy),
        patch("custom_components.saj_as1.identity.ReadPolicy", policy),
        patch("custom_components.saj_as1.identity.RECONNECT_PAUSE", 0),
    ):
        yield


@pytest.fixture(autouse=True)
def stored_files(hass_storage: dict[str, Any]) -> dict[str, Any]:
    """Keep what is stored in memory, so that no test finds the files of another."""
    return hass_storage


@pytest.fixture
def network() -> dict[str, FakeAio3]:
    """Return the fake AIO3 of each host, for tests that need more than one."""
    return {}


@pytest.fixture(autouse=True)
def aio3(network: dict[str, FakeAio3]) -> Generator[FakeAio3]:
    """Put a fake AIO3 behind every Modbus connection Home Assistant opens.

    It answers at every host that ``network`` does not give to another one.
    """
    device = FakeAio3()

    def connect(params: ModbusTcpParams) -> MockModbusConnection:
        return network.get(params.host, device).open_connection(params)

    with patch(
        "homeassistant.components.modbus.connection.ModbusConnection",
        side_effect=connect,
    ):
        yield device


@pytest.fixture
def time(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, aio3: FakeAio3
) -> Generator[SimulatedTime]:
    """Make the device as slow as the real one, on a clock that it moves."""
    with simulated_time(hass, freezer, aio3) as simulated:
        yield simulated


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """Return the config entry of the fake AIO3, with changes allowed."""
    return MockConfigEntry(
        domain=DOMAIN,
        entry_id="saj_as1_entry",
        title="SAJ AS1",
        unique_id=SERIAL,
        data={CONF_HOST: HOST, CONF_PORT: PORT, CONF_UNIT_ID: UNIT_ID},
        options={CONF_ALLOW_CHANGES: True},
    )


@pytest.fixture
def unidentified_entry() -> MockConfigEntry:
    """Return the entry of a battery that had no serial number when it was added."""
    return MockConfigEntry(
        domain=DOMAIN,
        entry_id="saj_as1_entry",
        title="SAJ AS1",
        data={CONF_HOST: HOST, CONF_PORT: PORT, CONF_UNIT_ID: UNIT_ID},
    )
