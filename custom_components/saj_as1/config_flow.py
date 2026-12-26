"""Config flow for the SAJ AS1 integration."""

from collections.abc import Mapping
from typing import Any, override

from modbus_connection import ModbusUnit
import probatio

from homeassistant.components.modbus import async_get_temporary_unit
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    SOURCE_USER,
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.data_entry_flow import AbortFlow
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
)

from .api import SajAs1Client, SajConnectionError
from .const import CONF_UNIT_ID, DEFAULT_PORT, DEFAULT_UNIT_ID, DOMAIN, LOGGER
from .identity import async_read_identity
from .transport import (
    UnitTransport,
    async_close_link,
    async_get_device_lock,
    modbus_params,
)


def _whole_number(maximum: int) -> probatio.All[int]:
    """Return a validator for a number between 1 and ``maximum``."""
    return probatio.All(
        NumberSelector(
            NumberSelectorConfig(
                min=1, max=maximum, step=1, mode=NumberSelectorMode.BOX
            )
        ),
        probatio.Coerce(int),
    )


CONNECTION_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_HOST): TextSelector(),
        probatio.Required(CONF_PORT, default=DEFAULT_PORT): _whole_number(65535),
        probatio.Required(CONF_UNIT_ID, default=DEFAULT_UNIT_ID): _whole_number(247),
    }
)


def _title(serial: str | None) -> str:
    """Return a title that tells apart the batteries of a home.

    The end of the serial number is enough to find the battery by its label. The title
    is written to the log, so the whole number must not be in it.
    """
    return f"SAJ AS1 ({serial[-4:]})" if serial else "SAJ AS1"


class SajAs1ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for a SAJ AS1."""

    VERSION = 1

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask how to reach the battery and check that it answers."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = await self._async_check(user_input)
            if not errors:
                return self.async_create_entry(title=_title(self.unique_id), data=data)
        return self._show_form("user", user_input or {}, errors)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change how the battery is reached."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = await self._async_check(user_input)
            if not errors:
                return self.async_update_reload_and_abort(entry, data_updates=data)
        return self._show_form("reconfigure", user_input or entry.data, errors)

    def _show_form(
        self, step_id: str, values: Mapping[str, Any], errors: dict[str, str]
    ) -> ConfigFlowResult:
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(CONNECTION_SCHEMA, values),
            errors=errors,
        )

    async def _async_check(
        self, user_input: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, str]]:
        """Return the entry data and the form errors, after reading the battery once.

        Aborts if the battery that answers is not one this flow can save.
        """
        params = modbus_params({**user_input, CONF_HOST: user_input[CONF_HOST].strip()})
        # Entries may be compared by host, so keep the spelling the connection uses.
        data = {**user_input, CONF_HOST: params.host}
        self._abort_if_unidentified_entry_has(data)

        error: str | None
        try:
            async with (
                async_get_device_lock(self.hass, params),
                async_get_temporary_unit(self.hass, params, data[CONF_UNIT_ID]) as unit,
            ):
                try:
                    error = await self._async_read_battery(unit, data)
                finally:
                    await async_close_link(unit)
        except AbortFlow:
            # It is a HomeAssistantError too.
            raise
        except SajConnectionError:
            error = "cannot_connect"
        except HomeAssistantError:
            error = "link_settings_in_use"
        except Exception:
            LOGGER.exception("Unexpected error while testing the connection")
            error = "unknown"
        if error is None:
            return data, {}
        # Home Assistant allows one flow per unique ID. A form left open with an error
        # must not keep the battery to itself.
        await self.async_set_unique_id(None)
        return data, {"base": error}

    async def _async_read_battery(
        self, unit: ModbusUnit, data: dict[str, Any]
    ) -> str | None:
        """Return why this battery cannot be saved, or None if it can."""
        identity = await async_read_identity(unit)
        if identity is None:
            return "no_identity"
        if not identity.is_as1:
            return "not_an_as1"
        if not await self._async_identify(identity.serial_number, data):
            return "no_identity"
        result = await SajAs1Client(UnitTransport(unit)).poll()
        # The AIO3 rejects single reads now and then, so one good bucket is enough.
        return None if result.refreshed else "no_valid_answer"

    def _abort_if_unidentified_entry_has(self, data: dict[str, Any]) -> None:
        """Abort if another entry without a serial number already uses this address.

        There is nothing to compare such an entry with later. An entry with a serial
        number does not count: its battery may have moved, and another one taken over
        the address.
        """
        for entry in self._async_current_entries(include_ignore=False):
            if (
                entry.unique_id is None
                and entry.entry_id != self.context.get("entry_id")
                and entry.data == data
            ):
                raise AbortFlow("already_configured")

    async def _async_identify(self, serial: str | None, data: dict[str, Any]) -> bool:
        """Tie the flow to the battery that answered.

        Aborts if it is already configured, or if it is not the one being
        reconfigured. Returns False if that one had a serial number and this one does
        not say it.
        """
        await self.async_set_unique_id(serial)
        if (
            self.source == SOURCE_RECONFIGURE
            and self._get_reconfigure_entry().unique_id is not None
        ):
            if serial is None:
                return False
            self._abort_if_unique_id_mismatch()
        elif serial is None:
            self._async_abort_entries_match(data)
        else:
            # Adding a battery again is a way to tell Home Assistant its new address.
            self._abort_if_unique_id_configured(
                updates=data if self.source == SOURCE_USER else None
            )
        return True
