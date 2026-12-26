"""Runs the automations of the README that change the battery, as they are written."""

from datetime import datetime, timedelta
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from homeassistant.components.automation import DOMAIN as AUTOMATION
from homeassistant.const import ATTR_ENTITY_ID, ENTITY_MATCH_ALL, SERVICE_TURN_OFF
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import parse_yaml

from .aio3 import FakeAio3
from .common import setup_entry

README = Path(__file__).parent.parent / "README.md"
EXAMPLES = {
    match["alias"]: match[0].removeprefix("```yaml\n")
    for match in re.finditer(
        r"^```yaml\nalias: (?P<alias>.+?)\n.*?(?=^```$)",
        README.read_text(encoding="utf-8"),
        re.MULTILINE | re.DOTALL,
    )
    if "action: saj_as1." in match[0] or "action: select." in match[0]
}


@pytest.mark.parametrize(
    ("alias", "moment", "expected"),
    [
        ("Batería por horario de madrugada", "2026-12-26 00:00", {0x3371: 2}),
        ("Batería por horario de madrugada", "2026-12-26 08:00", {0x3371: 1}),
        # The fake battery is more than 40 % full, so it charges at 1500 W: 50 %.
        ("Ajustar la carga de esta noche", "2026-12-26 23:30", {0x3608: 0x7F32}),
        (
            "Horario de invierno de la batería",
            "2026-11-01 12:00",
            {0x3604: 1, 0x3606: 0x0100, 0x3607: 0x0700, 0x3608: 0x1F5A}
            | {0x3605: 1, 0x361B: 0x1200, 0x361C: 0x1600, 0x361D: 0x1F50},
        ),
        ("Quitar la segunda franja de carga", "2026-12-26 09:00", {0x3604: 1}),
    ],
)
async def test_an_example(
    hass: HomeAssistant,
    aio3: FakeAio3,
    freezer: FrozenDateTimeFactory,
    config_entry: MockConfigEntry,
    tmp_path: Path,
    alias: str,
    moment: str,
    expected: dict[int, int],
) -> None:
    # Home Assistant copies its example blueprints there.
    hass.config.config_dir = str(tmp_path)
    # The names of the entities in the README are the ones in Spanish.
    hass.config.language = "es"
    await hass.config.async_set_time_zone("Europe/Madrid")
    at = datetime.fromisoformat(moment).replace(tzinfo=ZoneInfo("Europe/Madrid"))
    freezer.move_to(at - timedelta(seconds=10))

    aio3.registers[0x3371] = 3
    if "Quitar" in alias:
        aio3.registers |= {0x3604: 0b11, 0x3609: 0x0800, 0x360A: 0x0900, 0x360B: 0x7F0A}
    await setup_entry(hass, config_entry)
    messages = async_mock_service(hass, "notify", "mobile_app_mi_movil")
    example = parse_yaml(EXAMPLES[alias])
    assert await async_setup_component(hass, AUTOMATION, {AUTOMATION: example})
    await hass.async_block_till_done()
    assert aio3.writes == []

    freezer.move_to(at)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert aio3.writes
    assert {address: aio3.registers[address] for address in expected} == expected
    assert [call.data["message"] for call in messages] == (
        ["Franjas de carga en uso: 1."] if "Quitar" in alias else []
    )
    # This stops its timer.
    await hass.services.async_call(
        AUTOMATION, SERVICE_TURN_OFF, {ATTR_ENTITY_ID: ENTITY_MATCH_ALL}, blocking=True
    )


def test_every_example_is_tried() -> None:
    """The other examples of the README do not change anything in the battery."""
    assert len(EXAMPLES) == 4
