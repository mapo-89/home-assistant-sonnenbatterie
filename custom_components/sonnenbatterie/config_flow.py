"""UI setup, reconfiguration, reauthentication and options."""

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_HOST
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import SonnenAuthError, SonnenClient, SonnenError, parse_address
from .const import (
    AUTOMATIC_MODES,
    CONF_AUTOMATIC_MODE,
    CONF_ENABLE_WRITE,
    CONF_POWER_LIMIT,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    DEFAULT_AUTOMATIC_MODE,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)

_TOKEN = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


class SonnenConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Connect to a local sonnenBatterie."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        return SonnenOptionsFlow()

    async def _validate(self, data: dict) -> str:
        host = str(parse_address(data[CONF_HOST]))
        client = SonnenClient(
            async_get_clientsession(self.hass),
            host,
            data[CONF_TOKEN].strip(),
        )
        await client.latest()
        return host

    async def _connection_form(
        self,
        step: str,
        user_input: dict[str, Any] | None,
        entry: config_entries.ConfigEntry | None = None,
    ):
        errors = {}
        if user_input is not None:
            data = {**(entry.data if entry else {}), **user_input}
            data[CONF_TOKEN] = data[CONF_TOKEN].strip()
            try:
                if not data[CONF_TOKEN] or any(c in data[CONF_TOKEN] for c in "\r\n"):
                    raise SonnenAuthError("Invalid token format")
                data[CONF_HOST] = await self._validate(data)
            except ValueError:
                errors[CONF_HOST] = "invalid_host"
            except SonnenAuthError:
                errors[CONF_TOKEN] = "invalid_auth"
            except SonnenError:
                errors["base"] = "cannot_connect"
            else:
                if any(
                    existing.data.get(CONF_HOST) == data[CONF_HOST]
                    and (entry is None or existing.entry_id != entry.entry_id)
                    for existing in self._async_current_entries()
                ):
                    return self.async_abort(reason="already_configured")
                if entry:
                    # Changed entries are reloaded by the registered listener.
                    # Reauth with an unchanged token still needs to resume polling.
                    needs_reload = not entry.update_listeners or entry.data == data
                    result = self.async_update_and_abort(entry, data_updates=data)
                    if needs_reload:
                        self.hass.config_entries.async_schedule_reload(entry.entry_id)
                    return result
                return self.async_create_entry(
                    title=f"sonnenBatterie ({parse_address(data[CONF_HOST]).host})",
                    data=data,
                )

        fields = {}
        if step != "reauth_confirm":
            host = (user_input or {}).get(
                CONF_HOST, entry.data[CONF_HOST] if entry else None
            )
            marker = (
                vol.Required(CONF_HOST, description={"suggested_value": host})
                if host
                else vol.Required(CONF_HOST)
            )
            fields[marker] = str
        fields[vol.Required(CONF_TOKEN)] = _TOKEN
        return self.async_show_form(
            step_id=step, data_schema=vol.Schema(fields), errors=errors
        )

    async def async_step_user(self, user_input=None):
        return await self._connection_form("user", user_input)

    async def async_step_reconfigure(self, user_input=None):
        return await self._connection_form(
            "reconfigure",
            user_input,
            self._get_reconfigure_entry(),
        )

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        return await self._connection_form(
            "reauth_confirm",
            user_input,
            self._get_reauth_entry(),
        )


class SonnenOptionsFlow(config_entries.OptionsFlow):
    """Configure polling and opt in to bounded device control."""

    async def async_step_init(self, user_input=None):
        errors = {}
        if user_input is not None:
            if user_input[CONF_ENABLE_WRITE] and not user_input[CONF_POWER_LIMIT]:
                errors[CONF_POWER_LIMIT] = "power_limit_required"
            else:
                return self.async_create_entry(title="", data=user_input)
        options = self.config_entry.options if user_input is None else user_input
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                ): vol.All(vol.Coerce(int), vol.Range(min=5, max=300)),
                vol.Required(
                    CONF_ENABLE_WRITE, default=options.get(CONF_ENABLE_WRITE, False)
                ): bool,
                vol.Required(
                    CONF_AUTOMATIC_MODE,
                    default=options.get(CONF_AUTOMATIC_MODE, DEFAULT_AUTOMATIC_MODE),
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=list(AUTOMATIC_MODES), translation_key="automatic_mode"
                    )
                ),
                vol.Required(
                    CONF_POWER_LIMIT, default=options.get(CONF_POWER_LIMIT, 0)
                ): vol.All(vol.Coerce(int), vol.Range(min=0, max=100_000)),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
