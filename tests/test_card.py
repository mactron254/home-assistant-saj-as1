"""Tests of the dashboard card, as far as they go without a browser."""

from http import HTTPStatus
import json
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any

import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import ClientSessionGenerator, WebSocketGenerator

from custom_components.saj_as1.card import CARD
from custom_components.saj_as1.const import DOMAIN
from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL, UrlManager
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from .aio3 import FakeAio3
from .common import setup_entry

RULES = Path(__file__).parent / "fixtures" / "slot_rules.json"
CASES: list[dict[str, Any]] = json.loads(RULES.read_text(encoding="utf-8"))

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="needs node")

PROBLEMS = {
    "times": ("problem_order",),
    "days": ("problem_days",),
    "overlap": ("problem_charge_overlap", "problem_discharge_overlap"),
}
"""The texts of the card for each problem of the integration."""


def run_card(script: str, tmp_path: Path) -> Any:
    """Run some JavaScript that has the module of the card as ``card``."""
    assert NODE
    # Only the name tells node that it is a module.
    module = tmp_path / "card.mjs"
    module.write_bytes(CARD.read_bytes())
    done = subprocess.run(  # noqa: S603 - it only runs the card and these tests
        [NODE, "--input-type=module"],
        input=f"import * as card from {json.dumps(module.as_uri())};\n{script}",
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


async def test_every_dashboard_loads_the_card(
    hass: HomeAssistant, hass_client: ClientSessionGenerator
) -> None:
    """There is nothing for the user to install."""
    assert await async_setup_component(hass, "http", {})
    hass.config.components.add("frontend")
    manager = UrlManager(lambda *_: None, [])
    hass.data[DATA_EXTRA_MODULE_URL] = manager
    assert await async_setup_component(hass, DOMAIN, {})

    (url,) = manager.urls
    assert re.fullmatch(r"/saj_as1/saj-as1-card-[0-9a-f]{12}\.js", url)
    response = await (await hass_client()).get(url)
    assert response.status == HTTPStatus.OK
    assert "javascript" in response.headers["Content-Type"]
    assert await response.read() == CARD.read_bytes()


async def test_without_dashboards(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Home Assistant can run without its frontend."""
    await setup_entry(hass, config_entry)
    assert DATA_EXTRA_MODULE_URL not in hass.data
    assert hass.states.get("select.saj_as1_battery_mode")


def test_both_languages_have_the_same_texts() -> None:
    source = CARD.read_text(encoding="utf-8")
    english, spanish = (
        dict(
            re.findall(
                r'^    (\w+): "(.*)",$',
                source.split(f"\n  {language}: {{\n")[1].split("\n  },\n")[0],
                re.MULTILINE,
            )
        )
        for language in ("en", "es")
    )
    assert english.keys() == spanish.keys()
    assert len(english) > 50
    for key, text in english.items():
        placeholders = re.findall(r"{\w+}", text)
        assert re.findall(r"{\w+}", spanish[key]) == placeholders, key


def test_only_the_colors_of_the_theme() -> None:
    source = CARD.read_text(encoding="utf-8")
    styles = source.split("const STYLES = `")[1].split("`;")[0]
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgb|hsl)a?\(", styles)


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["about"])
async def test_the_rules_of_the_integration(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
    case: dict[str, Any],
) -> None:
    """The card has the same rules, which the next test checks."""
    aio3.registers |= {0x3604: 0, 0x3605: 0}
    await setup_entry(hass, config_entry)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {
            "type": "saj_as1/save",
            "base": {"mode": "self_use", "charge": [], "discharge": []},
            "charge": case["charge"],
            "discharge": case["discharge"],
        }
    )
    answer = await client.receive_json()
    assert answer["success"] is (case["wrong"] is None)
    if case["wrong"]:
        assert answer["error"]["translation_key"].endswith(case["wrong"])


@needs_node
def test_the_rules_of_the_card(tmp_path: Path) -> None:
    script = f"""
        const cases = {json.dumps(CASES)};
        const base = {{ mode: "self_use", charge: [], discharge: [] }};
        console.log(JSON.stringify(cases.map((it) =>
          [...card.findProblems({{ mode: "self_use", ...it }}, base).values()]
            .map((problem) => problem.key))));
    """
    for case, found in zip(CASES, run_card(script, tmp_path), strict=True):
        if case["wrong"] is None:
            assert found == [], case["about"]
        else:
            assert found, case["about"]
            assert set(found) <= set(PROBLEMS[case["wrong"]]), case["about"]


@needs_node
def test_slots_that_the_user_has_not_touched(tmp_path: Path) -> None:
    """The ones of SAJ's app may be odd, and are not a reason to stop the user."""
    script = """
        const days = ["mon"];
        const night = { slot: 1, start: "23:00", end: "02:00", days, power: 300 };
        const odd = { slot: 1, start: null, end: null, days, power: 300 };
        const good = { slot: 2, start: "10:00", end: "11:00", days, power: 300 };
        const settings = (charge, discharge = []) => ({ charge, discharge });
        const keys = (draft, base) =>
          [...card.findProblems(draft, base)]
            .map(([id, { field, key }]) => [id, field, key]);
        console.log(JSON.stringify([
          keys(settings([night, good]), settings([night])),
          keys(settings([odd], [good]), settings([odd])),
          keys(settings([odd, good]), settings([odd])),
          keys(settings([{ ...good, power: null }]), settings([])),
          keys(settings([{ ...good, power: 3030 }]), settings([])),
        ]));
    """
    assert run_card(script, tmp_path) == [
        [],
        [],
        [["charge-1", "start", "problem_start"]],
        [["charge-2", "power", "problem_power"]],
        [["charge-2", "power", "problem_power"]],
    ]


@needs_node
def test_numbers_of_the_card(tmp_path: Path) -> None:
    """A slot keeps its number, and the power is one the battery can store."""
    script = """
        const slots = (...numbers) => numbers.map((slot) => ({ slot }));
        console.log(JSON.stringify([
          [0, 14, 15, 1000, 2999].map(card.roundPower),
          [slots(), slots(1, 3), slots(2), slots(1, 2, 3, 4, 5, 6, 7)]
            .map(card.freeNumber),
        ]));
    """
    assert run_card(script, tmp_path) == [[0, 0, 30, 990, 3000], [1, 2, 1, None]]


@needs_node
def test_the_drawing_of_the_week(tmp_path: Path) -> None:
    """Each day has its slots, and one without its hours right is left out."""
    script = """
        const slot = (slot, start, end, days) =>
          ({ slot, start, end, days, power: 300 });
        console.log(JSON.stringify([
          card.weekBars({ charge: null, discharge: null }),
          card.weekBars({
            charge: [
              slot(1, "00:00", "06:00", ["mon", "sun"]),
              slot(2, "23:00", "02:00", ["mon"]),
              slot(3, null, null, ["mon"]),
              slot(4, "10:00", "11:00", []),
            ],
            discharge: [slot(1, "18:00", "19:12", ["sun"])],
          }),
        ]));
    """
    nothing: list[Any] = [[] for _ in range(7)]
    night = {"kind": "charge", "slot": 1, "start": 0, "length": 25}
    evening = {"kind": "discharge", "slot": 1, "start": 75, "length": 5}
    assert run_card(script, tmp_path) == [
        nothing,
        [[night], *nothing[1:6], [night, evening]],
    ]
