"""Tests for the repair issue about the earlier integration."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from modbus_connection import ModbusConnectionError
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_test_home_assistant
from pytest_homeassistant.typing import WebSocketGenerator

from custom_components.saj_as1.const import DOMAIN
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.loader import DATA_CUSTOM_COMPONENTS
from homeassistant.setup import async_setup_component

from .aio3 import HOST, FakeAio3
from .common import setup_entry

ISSUE = (DOMAIN, "legacy_integration_saj_as1_entry")


def new_legacy_entry(state: ConfigEntryState) -> MockConfigEntry:
    """Return an entry of the earlier integration for the same AIO3."""
    return MockConfigEntry(
        domain="saj_as1_modbus",
        title="Old battery",
        data={CONF_HOST: HOST.upper()},
        state=state,
    )


@pytest.fixture
def legacy_entry(hass: HomeAssistant) -> MockConfigEntry:
    """Return a running entry of the earlier integration for the same AIO3."""
    entry = new_legacy_entry(ConfigEntryState.LOADED)
    entry.add_to_hass(hass)
    return entry


async def disable(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Do what disabling an entry does, without its code being installed."""
    entry.disabled_by = ConfigEntryDisabler.USER
    entry.mock_state(hass, ConfigEntryState.NOT_LOADED)
    await hass.async_block_till_done()


async def test_issue_while_both_run(
    hass: HomeAssistant,
    issue_registry: ir.IssueRegistry,
    config_entry: MockConfigEntry,
    legacy_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, config_entry)
    issue = issue_registry.async_get_issue(*ISSUE)
    assert issue is not None
    assert issue.translation_key == "legacy_integration"
    assert issue.translation_placeholders == {"legacy_title": "Old battery"}
    assert not issue.is_fixable

    await disable(hass, legacy_entry)
    assert issue_registry.async_get_issue(*ISSUE) is None

    # Back, and then given the address of another device.
    legacy_entry.disabled_by = None
    legacy_entry.mock_state(hass, ConfigEntryState.LOADED)
    await hass.async_block_till_done()
    assert issue_registry.async_get_issue(*ISSUE) is not None
    hass.config_entries.async_update_entry(
        legacy_entry, data={CONF_HOST: "other.example"}
    )
    await hass.async_block_till_done()
    assert issue_registry.async_get_issue(*ISSUE) is None

    hass.config_entries.async_update_entry(legacy_entry, data={CONF_HOST: HOST})
    legacy_entry.mock_state(hass, ConfigEntryState.LOADED)
    await hass.async_block_till_done()
    assert issue_registry.async_get_issue(*ISSUE) is not None

    assert await hass.config_entries.async_remove(legacy_entry.entry_id)
    await hass.async_block_till_done()
    assert issue_registry.async_get_issue(*ISSUE) is None


async def test_the_issue_closes_if_the_other_one_was_disabled_meanwhile(
    hass: HomeAssistant,
    issue_registry: ir.IssueRegistry,
    config_entry: MockConfigEntry,
    legacy_entry: MockConfigEntry,
) -> None:
    await setup_entry(hass, config_entry)
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await disable(hass, legacy_entry)
    assert issue_registry.async_get_issue(*ISSUE) is not None

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    assert issue_registry.async_get_issue(*ISSUE) is None


def is_ignored(issue_registry: ir.IssueRegistry) -> bool:
    """Return whether the issue is there, and the user does not want to see it."""
    issue = issue_registry.async_get_issue(*ISSUE)
    return issue is not None and issue.active and issue.dismissed_version is not None


async def test_an_ignored_issue_stays_ignored(
    hass: HomeAssistant,
    issue_registry: ir.IssueRegistry,
    config_entry: MockConfigEntry,
    legacy_entry: MockConfigEntry,
) -> None:
    """Home Assistant forgets that the user ignored an issue if it is deleted."""
    await setup_entry(hass, config_entry)
    issue_registry.async_ignore(*ISSUE, ignore=True)

    assert await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert is_ignored(issue_registry)

    # What reloading the other one does.
    for state in (
        ConfigEntryState.UNLOAD_IN_PROGRESS,
        ConfigEntryState.NOT_LOADED,
        ConfigEntryState.SETUP_IN_PROGRESS,
        ConfigEntryState.SETUP_ERROR,
        ConfigEntryState.LOADED,
    ):
        legacy_entry.mock_state(hass, state)
        await hass.async_block_till_done()
        assert is_ignored(issue_registry), state


@pytest.mark.parametrize("legacy_starts_first", [True, False])
async def test_an_ignored_issue_stays_ignored_after_a_restart(
    hass_storage: dict[str, Any],
    config_entry: MockConfigEntry,
    legacy_starts_first: bool,
) -> None:
    """Home Assistant runs twice. Each integration may be the first one to start."""

    @asynccontextmanager
    async def home_assistant() -> AsyncGenerator[HomeAssistant]:
        """Run Home Assistant with its saved issues, and stop it without unloading."""
        async with async_test_home_assistant() as hass:
            # What the hass fixture does to let custom integrations load.
            hass.data.pop(DATA_CUSTOM_COMPONENTS)
            legacy = new_legacy_entry(ConfigEntryState.NOT_LOADED)
            legacy.add_to_hass(hass)
            entry = MockConfigEntry(
                domain=DOMAIN,
                entry_id=config_entry.entry_id,
                unique_id=config_entry.unique_id,
                data=dict(config_entry.data),
            )
            entry.add_to_hass(hass)
            # The test harness gives it empty registries, whatever was saved. Loading
            # drops the issues of unknown entries, so those have to be there before.
            saved = ir.IssueRegistry(hass)
            await saved.async_load()
            ir.async_get(hass).issues.update(saved.issues)

            if legacy_starts_first:
                legacy.mock_state(hass, ConfigEntryState.LOADED)
            assert await hass.config_entries.async_setup(entry.entry_id)
            legacy.mock_state(hass, ConfigEntryState.LOADED)
            await hass.async_block_till_done()
            try:
                yield hass
            finally:
                await hass.async_stop()

    async with home_assistant() as hass:
        assert not is_ignored(ir.async_get(hass))
        ir.async_ignore_issue(hass, *ISSUE, ignore=True)
    assert hass_storage[ir.STORAGE_KEY]["data"]["issues"]

    async with home_assistant() as hass:
        assert is_ignored(ir.async_get(hass))


async def test_no_issue_for_another_battery(
    hass: HomeAssistant,
    issue_registry: ir.IssueRegistry,
    config_entry: MockConfigEntry,
    legacy_entry: MockConfigEntry,
) -> None:
    hass.config_entries.async_update_entry(
        legacy_entry, data={CONF_HOST: "other.example"}
    )
    await setup_entry(hass, config_entry)
    assert issue_registry.async_get_issue(*ISSUE) is None


@pytest.mark.usefixtures("legacy_entry")
async def test_issue_while_setup_keeps_failing(
    hass: HomeAssistant,
    issue_registry: ir.IssueRegistry,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """The other integration may be the reason, so the user has to see it."""
    aio3.go_silent(ModbusConnectionError("refused"))
    await setup_entry(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert issue_registry.async_get_issue(*ISSUE) is not None

    await hass.config_entries.async_remove(config_entry.entry_id)
    assert issue_registry.async_get_issue(*ISSUE) is None


@pytest.mark.usefixtures("legacy_entry")
async def test_no_issue_for_a_disabled_entry_that_never_set_up(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    aio3: FakeAio3,
    config_entry: MockConfigEntry,
) -> None:
    """Home Assistant does not ask the integration to unload an entry like that."""
    assert await async_setup_component(hass, "repairs", {})
    aio3.go_silent(ModbusConnectionError("refused"))
    await setup_entry(hass, config_entry)
    client = await hass_ws_client(hass)

    async def shown_issues() -> int:
        await client.send_json_auto_id({"type": "repairs/list_issues"})
        response = await client.receive_json()
        return len(response["result"]["issues"])

    assert await shown_issues() == 1
    await hass.config_entries.async_set_disabled_by(
        config_entry.entry_id, ConfigEntryDisabler.USER
    )
    assert await shown_issues() == 0
