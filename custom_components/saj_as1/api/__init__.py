"""Async client for the SAJ AS1 battery behind an AIO3 Modbus TCP stick.

This is a library that lives inside the integration. It only imports the standard
library, never Home Assistant or the rest of the integration.
"""

from .backoff import BackoffPolicy
from .capacity import CapacityMemory, LearnedCapacity, LevelReading
from .client import PollResult, SajAs1Client
from .counters import CounterMemory
from .day import DayMemory
from .exceptions import (
    BackoffActiveError,
    BlockReadError,
    ChangeFailedError,
    ChangeFailure,
    ForbiddenWriteError,
    InvalidSlotError,
    ModbusResponseError,
    PollAbortedError,
    SajConnectionError,
    SajError,
    SlotProblem,
    SlotsNotReadableError,
    WrongDeviceError,
)
from .models import (
    ConfigData,
    DayEnergy,
    DeviceIdentity,
    HighData,
    LowData,
    MediumData,
    SajData,
    Settings,
    UserMode,
    WorkingMode,
)
from .reader import ReadPolicy
from .registers import Block, Bucket
from .schedule import DEFAULT_INTERVALS
from .slots import (
    POWER_STEP,
    RATED_POWER,
    SLOT_COUNT,
    Slot,
    SlotId,
    SlotKind,
    Slots,
    slot_ids,
)
from .time_left import BatteryState, TimeLeft, battery_state, estimate_time_left
from .transport import ModbusTransport
from .writer import WritePolicy

__all__ = [
    "DEFAULT_INTERVALS",
    "POWER_STEP",
    "RATED_POWER",
    "SLOT_COUNT",
    "BackoffActiveError",
    "BackoffPolicy",
    "BatteryState",
    "Block",
    "BlockReadError",
    "Bucket",
    "CapacityMemory",
    "ChangeFailedError",
    "ChangeFailure",
    "ConfigData",
    "CounterMemory",
    "DayEnergy",
    "DayMemory",
    "DeviceIdentity",
    "ForbiddenWriteError",
    "HighData",
    "InvalidSlotError",
    "LearnedCapacity",
    "LevelReading",
    "LowData",
    "MediumData",
    "ModbusResponseError",
    "ModbusTransport",
    "PollAbortedError",
    "PollResult",
    "ReadPolicy",
    "SajAs1Client",
    "SajConnectionError",
    "SajData",
    "SajError",
    "Settings",
    "Slot",
    "SlotId",
    "SlotKind",
    "SlotProblem",
    "Slots",
    "SlotsNotReadableError",
    "TimeLeft",
    "UserMode",
    "WorkingMode",
    "WritePolicy",
    "WrongDeviceError",
    "battery_state",
    "estimate_time_left",
    "slot_ids",
]
