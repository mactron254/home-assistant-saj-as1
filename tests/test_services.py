"""Tests for the actions that automations use."""

from datetime import time
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from modbus_connection import ModbusExceptionError
import probatio
import pytest
from pytest_homeassistant.common import MockConfigEntry, MockUser

from custom_components.saj_as1.api import Bucket
from custom_components.saj_as1.const import (
    CONF_ALLOW_CHANGES,
    CONF_UNIT_ID,
    DOMAIN,
    SajAs1Service,
)
from custom_components.saj_as1.const import (
    SajAs1ServiceArgument as Argument,
)
from homeassistant.const import ATTR_DEVICE_ID, CONF_HOST, CONF_PORT
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceValidationError,
    Unauthorized,
)
from homeassistant.helpers import device_registry as dr

from .aio3 import OTHER_SERIAL, PORT, UNIT_ID, FakeAio3
from .common import pass_polls, setup_entry

EVERY_DAY = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
CHARGE_1 = {
    "slot": 1,
    "start": "01:00",
    "end": "06:30",
    "days": EVERY_DAY,
    "power": 2700,
}
DISCHARGE_1 = {
    "slot": 1,
    "start": "19:00",
    "end": "22:00",
    "days": EVERY_DAY,
    "power": 2400,
}
NEW: dict[str, Any] = {
    Argument.START: "13:00:00",
    Argument.END: "15:45:00",
    Argument.DAYS: ["sat", "sun"],
    Argument.POWER: 1500,
}
NEW_REGISTERS = [0x0D00, 0x0F2D, 0x6032]


async def set_slot(hass: HomeAssistant, **data: Any) -> None:
    """Call the action that changes a slot."""
    await hass.services.async_call(DOMAIN, SajAs1Service.SET_SLOT, data, blocking=True)


async def set_slots(hass: HomeAssistant, **data: Any) -> None:
    """Call the action that replaces the slots."""
    await hass.services.async_call(DOMAIN, SajAs1Service.SET_SLOTS, data, blocking=True)


async def get_slots(hass: HomeAssistant, **data: Any) -> dict[str, Any]:
    """Call the action that returns the slots."""
    response = await hass.services.async_call(
        DOMAIN, SajAs1Service.GET_SLOTS, data, blocking=True, return_response=True
    )
    assert response
    return dict(response)


async def test_reading_the_slots(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, config_entry)
    requests = aio3.requests
    assert await get_slots(hass) == {
        "mode": "self_use",
        "charge": [CHARGE_1],
        "discharge": [DISCHARGE_1],
    }
    # It asks nothing of the battery.
    assert aio3.requests == requests


async def test_what_is_not_given_stays(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, config_entry)
    await set_slot(hass, type="discharge", slot=1, power=900)
    assert aio3.writes == [(0x361D, 0x7F1E)]
    slots = await get_slots(hass)
    assert slots["discharge"] == [DISCHARGE_1 | {"power": 900}]
    assert slots["charge"] == [CHARGE_1]


async def test_a_new_slot(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, config_entry)
    await set_slot(hass, type="charge", slot=7, enabled=True, **NEW)
    assert [aio3.registers[a] for a in (0x3618, 0x3619, 0x361A)] == NEW_REGISTERS
    # It is the last thing to be written, and it does not move the others.
    assert aio3.writes[-1] == (0x3604, 0b1000001)
    assert (await get_slots(hass))["charge"] == [
        CHARGE_1,
        {
            "slot": 7,
            "start": "13:00",
            "end": "15:45",
            "days": ["sat", "sun"],
            "power": 1500,
        },
    ]


async def test_a_slot_is_not_put_in_use_unless_told_so(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, config_entry)
    await set_slot(hass, type="charge", slot=7, **NEW)
    assert aio3.registers[0x3604] == 1
    assert (await get_slots(hass))["charge"] == [CHARGE_1]
    # Its hours are there for later.
    await set_slot(hass, type="charge", slot=7, enabled=True)
    assert aio3.registers[0x3604] == 0b1000001


async def test_removing_a_slot(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, config_entry)
    await set_slot(hass, type="charge", slot=1, enabled=False)
    assert aio3.writes == [(0x3604, 0)]
    assert (await get_slots(hass))["charge"] == []


@pytest.mark.parametrize(
    ("power", "stored"),
    [(0, 0), (14, 0), (15, 30), (1000, 990), ("1010", 1020), (2999.9, 3000)],
)
async def test_the_power_is_rounded(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    power: float | str,
    stored: int,
) -> None:
    """The battery keeps a percentage, and each 1 % is 30 W."""
    await setup_entry(hass, config_entry)
    await set_slot(hass, type="charge", slot=1, power=power)
    assert (await get_slots(hass))["charge"][0]["power"] == stored


async def test_replacing_the_slots(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    """The kind that is not given stays, and an empty list removes them all."""
    await setup_entry(hass, config_entry)
    await set_slots(
        hass,
        charge=[
            {Argument.SLOT: 3, **NEW},
            {Argument.SLOT: 2, **NEW, Argument.DAYS: "mon", Argument.END: time(14)},
        ],
    )
    slots = await get_slots(hass)
    assert [slot["slot"] for slot in slots["charge"]] == [2, 3]
    assert slots["charge"][0] | {"power": 1500} == {
        "slot": 2,
        "start": "13:00",
        "end": "14:00",
        "days": ["mon"],
        "power": 1500,
    }
    assert slots["discharge"] == [DISCHARGE_1]
    # The hours of the one that was there are still in the battery.
    assert aio3.registers[0x3606] == 0x0100

    await set_slots(hass, charge=[], discharge=[])
    assert await get_slots(hass) == {"mode": "self_use", "charge": [], "discharge": []}


async def test_the_mode_is_left_alone(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, config_entry)
    await set_slot(hass, type="charge", slot=1, enabled=False)
    await set_slots(hass, charge=[{Argument.SLOT: 1, **NEW}], discharge=[])
    assert 0x3371 not in {address for address, _ in aio3.writes}


# What is refused


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"type": "charge"},
        {"slot": 1},
        {"type": "both", "slot": 1},
        {"type": "charge", "slot": 0},
        {"type": "charge", "slot": 8},
        {"type": "charge", "slot": 1, "power": 3001},
        {"type": "charge", "slot": 1, "power": -1},
        {"type": "charge", "slot": 1, "power": "lots"},
        {"type": "charge", "slot": 1, "start": "24:00"},
        {"type": "charge", "slot": 1, "days": ["monday"]},
        {"type": "charge", "slot": 1, "mode": "backup"},
    ],
)
async def test_a_slot_that_cannot_be(
    hass: HomeAssistant,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    data: dict[str, Any],
) -> None:
    await setup_entry(hass, config_entry)
    with pytest.raises(probatio.Invalid):
        await set_slot(hass, **data)
    assert aio3.writes == []


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"charge": [NEW]},
        {"charge": [{"slot": 1}]},
        {"charge": [{"slot": 1, **NEW}, {"slot": 1, **NEW}]},
        {"discharge": [{"slot": n, **NEW} for n in range(1, 9)]},
    ],
)
async def test_slots_that_cannot_be(
    hass: HomeAssistant,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    data: dict[str, Any],
) -> None:
    await setup_entry(hass, config_entry)
    with pytest.raises(probatio.Invalid):
        await set_slots(hass, **data)
    assert aio3.writes == []


@pytest.mark.parametrize(
    ("data", "key", "placeholders"),
    [
        ({"end": "01:00"}, "charge_slot_times", {"slot": "2"}),
        ({"start": "23:00", "end": "06:00"}, "charge_slot_times", {"slot": "2"}),
        ({"days": []}, "charge_slot_days", {"slot": "2"}),
        (
            {"start": "06:00", "end": "07:00"},
            "charge_slots_overlap",
            {"slot": "2", "other": "1"},
        ),
        (
            {"start": "18:00", "end": "19:01"},
            "charge_and_discharge_overlap",
            {"charge": "2", "discharge": "1"},
        ),
        (
            {"type": "discharge", "start": "01:00", "end": "01:01"},
            "charge_and_discharge_overlap",
            {"charge": "1", "discharge": "2"},
        ),
        (
            {"type": "discharge", "start": "18:00", "end": "23:00"},
            "discharge_slots_overlap",
            {"slot": "2", "other": "1"},
        ),
        ({"type": "discharge", "end": "12:00"}, "discharge_slot_times", {"slot": "2"}),
        ({"type": "discharge", "days": []}, "discharge_slot_days", {"slot": "2"}),
    ],
)
async def test_a_slot_that_makes_no_sense(
    hass: HomeAssistant,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    data: dict[str, Any],
    key: str,
    placeholders: dict[str, str],
) -> None:
    await setup_entry(hass, config_entry)
    with pytest.raises(ServiceValidationError) as error:
        await set_slot(
            hass, **{"type": "charge", "slot": 2, "enabled": True, **NEW, **data}
        )
    assert error.value.translation_domain == DOMAIN
    assert error.value.translation_key == key
    assert error.value.translation_placeholders == placeholders
    assert aio3.writes == []


@pytest.mark.parametrize("kind", ["charge", "discharge"])
async def test_a_power_of_the_app_that_is_too_high(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry, kind: str
) -> None:
    aio3.registers |= {0x3608: 0x7FC8, 0x361D: 0x7FC8}
    await setup_entry(hass, config_entry)
    with pytest.raises(ServiceValidationError) as error:
        await set_slot(hass, type=kind, slot=1, days="mon")
    assert error.value.translation_key == f"{kind}_slot_power"
    await set_slot(hass, type=kind, slot=1, days="mon", power=3000)


# What else can go wrong


async def test_the_app_changed_the_slots_a_moment_ago(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    """The new values go on top of the ones that the battery has now."""
    await setup_entry(hass, config_entry)
    aio3.registers |= {0x3604: 0b11, 0x3609: 0x0800, 0x360A: 0x0900, 0x360B: 0x010A}
    await set_slot(hass, type="charge", slot=1, power=300)
    assert aio3.writes == [(0x3608, 0x7F0A)]
    assert [slot["slot"] for slot in (await get_slots(hass))["charge"]] == [1, 2]


async def test_a_write_is_rejected(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    """The slot is out of use, which is shown, and the same call puts it right."""

    async def reject(address: int) -> None:
        if address == 0x3607:
            raise ModbusExceptionError.from_code(address >> 8)

    await setup_entry(hass, config_entry)
    aio3.before_write = reject
    new = {"type": "charge", "slot": 1, "enabled": True, **NEW}
    with pytest.raises(HomeAssistantError) as error:
        await set_slot(hass, **new)
    assert error.value.translation_key == "change_rejected"
    assert aio3.registers[0x3604] == 0
    assert (await get_slots(hass))["charge"] == []

    aio3.before_write = None
    await set_slot(hass, **new)
    assert [aio3.registers[a] for a in (0x3606, 0x3607, 0x3608)] == NEW_REGISTERS
    assert aio3.registers[0x3604] == 1


async def test_the_slots_cannot_be_read(
    hass: HomeAssistant,
    aio3: FakeAio3,
    freezer: FrozenDateTimeFactory,
    config_entry: MockConfigEntry,
) -> None:
    async def reject(address: int) -> None:
        if address in (0x3604, 0x3606):
            raise ModbusExceptionError.from_code(address >> 8)

    aio3.before_read = reject
    await setup_entry(hass, config_entry)
    for call in (get_slots(hass), set_slot(hass, type="charge", slot=1, power=0)):
        with pytest.raises(HomeAssistantError) as error:
            await call
        assert error.value.translation_key in (
            "settings_not_read",
            "change_not_started",
        )

    await pass_polls(hass, freezer, 5)
    for call in (get_slots(hass), set_slot(hass, type="charge", slot=1, power=0)):
        with pytest.raises(HomeAssistantError) as error:
            await call
        assert error.value.translation_key == "slots_not_readable"
    # The mode is still there.
    state = hass.states.get("select.saj_as1_battery_mode")
    assert state
    assert state.state == "self_use"


async def test_the_settings_have_not_been_read(
    hass: HomeAssistant, aio3: FakeAio3, config_entry: MockConfigEntry
) -> None:
    aio3.reject(Bucket.CONFIG)
    await setup_entry(hass, config_entry)
    with pytest.raises(HomeAssistantError) as error:
        await get_slots(hass)
    assert error.value.translation_key == "settings_not_read"


# Which battery


async def test_several_batteries(
    hass: HomeAssistant,
    device_registry: dr.DeviceRegistry,
    aio3: FakeAio3,
    network: dict[str, FakeAio3],
    config_entry: MockConfigEntry,
) -> None:
    second = network["second.example"] = FakeAio3()
    second.become(OTHER_SERIAL)
    await setup_entry(hass, config_entry)
    second_entry = MockConfigEntry(
        domain=DOMAIN,
        title="Second",
        unique_id=OTHER_SERIAL,
        data={CONF_HOST: "second.example", CONF_PORT: PORT, CONF_UNIT_ID: UNIT_ID},
        options={CONF_ALLOW_CHANGES: True},
    )
    await setup_entry(hass, second_entry)
    [device] = dr.async_entries_for_config_entry(device_registry, second_entry.entry_id)

    with pytest.raises(ServiceValidationError):
        await set_slot(hass, type="charge", slot=1, enabled=False)
    with pytest.raises(ServiceValidationError):
        await set_slot(hass, device_id="?", type="charge", slot=1, enabled=False)

    chosen = {ATTR_DEVICE_ID: device.id}
    await set_slot(hass, **chosen, type="charge", slot=1, enabled=False)
    await set_slots(hass, **chosen, discharge=[])
    assert second.writes == [(0x3604, 0), (0x3605, 0)]
    assert aio3.writes == []
    assert (await get_slots(hass, **chosen))["charge"] == []


async def test_an_entry_that_is_not_loaded(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    await setup_entry(hass, config_entry)
    await hass.config_entries.async_unload(config_entry.entry_id)
    with pytest.raises(ServiceValidationError) as error:
        await get_slots(hass)
    assert error.value.translation_key == "service_config_entry_not_loaded"


async def test_a_user_who_can_only_look(
    hass: HomeAssistant,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    hass_read_only_user: MockUser,
) -> None:
    await setup_entry(hass, config_entry)
    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            DOMAIN,
            SajAs1Service.SET_SLOTS,
            {"charge": []},
            blocking=True,
            context=Context(user_id=hass_read_only_user.id),
        )
    assert aio3.writes == []
