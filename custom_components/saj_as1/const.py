"""Constants for the SAJ AS1 integration."""

from datetime import timedelta
from enum import StrEnum
import logging
from typing import Final

from .api import DEFAULT_INTERVALS, Bucket

DOMAIN: Final = "saj_as1"
LEGACY_DOMAIN: Final = "saj_as1_modbus"
"""The earlier integration for the same battery."""

LOGGER: Final = logging.getLogger(__package__)

CONF_UNIT_ID: Final = "unit_id"
CONF_ALLOW_CHANGES: Final = "allow_changes"
"""Option of the entry, off unless the user turns the switch of this name on."""
DEFAULT_PORT: Final = 502
DEFAULT_UNIT_ID: Final = 1

SCAN_INTERVAL: Final = timedelta(seconds=30)
"""How often the library is asked to poll. It decides what is due each time."""

MAX_AGE: Final = {bucket: 2.5 * every for bucket, every in DEFAULT_INTERVALS.items()}
"""Seconds that the last good values of each bucket are still shown.

The AIO3 rejects single reads and stops accepting connections for about a minute
now and then. In the device tests, two good reads of the power values were never
more than three intervals apart, with two failed polls in between. Two and a half
intervals ride that out, and the third failed poll in a row counts. The age is the one
at the start of the poll.
"""

MAX_SILENCE: Final = MAX_AGE[Bucket.HIGH]
"""Seconds without a good read after which an unreachable device counts as lost."""


class SajAs1Service(StrEnum):
    """Actions of the integration."""

    GET_SLOTS = "get_slots"
    SET_SLOT = "set_slot"
    SET_SLOTS = "set_slots"


class SajAs1ServiceArgument(StrEnum):
    """Fields of the actions. The card and the answers use the same names."""

    CHARGE = "charge"
    DISCHARGE = "discharge"
    TYPE = "type"
    SLOT = "slot"
    ENABLED = "enabled"
    START = "start"
    END = "end"
    DAYS = "days"
    POWER = "power"
