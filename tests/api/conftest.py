"""Fixtures for the tests of the library."""

import pytest

from custom_components.saj_as1.api import SajAs1Client

from .fakes import FakeDevice


@pytest.fixture
def no_pauses() -> None:
    """Keep the pauses, unlike in the other tests. Here they are what is tested."""


@pytest.fixture
def stored_files() -> None:
    """Leave the storage of Home Assistant alone too."""


@pytest.fixture
def aio3() -> None:
    """Leave the Modbus connection of Home Assistant alone. Nothing here uses it."""


@pytest.fixture
def device() -> FakeDevice:
    """Return a device that answers every block normally."""
    return FakeDevice()


@pytest.fixture
def client(device: FakeDevice) -> SajAs1Client:
    """Return a client with default settings on the fake device."""
    return SajAs1Client(device, clock=device.clock, sleep=device.sleep)
