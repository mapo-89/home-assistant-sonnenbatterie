"""Home Assistant integration for the local sonnenBatterie API."""

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import SonnenClient
from .const import (
    AUTOMATIC_MODES,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    OPERATING_MODES,
    PLATFORMS,
)
from .coordinator import SonnenCoordinator

type SonnenEntry = ConfigEntry[SonnenCoordinator]

_ENTRY = {vol.Optional("config_entry_id"): cv.string}
_RESUME_SCHEMA = vol.Schema(
    {
        **_ENTRY,
        vol.Optional("mode"): vol.In(tuple(AUTOMATIC_MODES)),
    }
)

_SCHEMAS = {
    "refresh": vol.Schema(_ENTRY),
    "set_operating_mode": vol.Schema(
        {
            **_ENTRY,
            vol.Required("mode"): vol.In(tuple(OPERATING_MODES.values())),
        }
    ),
    "set_power": vol.Schema(
        {
            **_ENTRY,
            vol.Required("direction"): vol.In(("charge", "discharge")),
            vol.Required("watts"): vol.All(
                vol.Any(int, vol.Match(r"^[0-9]+$")),
                vol.Coerce(int),
                vol.Range(min=0),
            ),
        }
    ),
    "stop": vol.Schema(_ENTRY),
    "start_grid_charging": vol.Schema(
        {
            **_ENTRY,
            vol.Required("watts"): vol.All(
                vol.Any(int, vol.Match(r"^[0-9]+$")),
                vol.Coerce(int),
                vol.Range(min=1),
            ),
        }
    ),
    "stop_grid_charging": _RESUME_SCHEMA,
    "stop_grid_charging_keep_hold": vol.Schema(_ENTRY),
    "start_discharge": _RESUME_SCHEMA,
    "stop_discharge": vol.Schema(_ENTRY),
}


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register actions independently of which batteries are loaded."""

    async def perform(call: ServiceCall) -> None:
        if call.service != "refresh" and call.context.user_id:
            user = await hass.auth.async_get_user(call.context.user_id)
            if user is None or not user.is_admin:
                raise Unauthorized(context=call.context)

        entry_id = call.data.get("config_entry_id")
        coordinators = [
            entry.runtime_data
            for entry in hass.config_entries.async_loaded_entries(DOMAIN)
            if entry_id is None or entry.entry_id == entry_id
        ]
        if len(coordinators) != 1:
            raise HomeAssistantError(
                "Select exactly one loaded sonnenBatterie config entry."
            )
        coordinator = coordinators[0]
        if call.service == "refresh":
            await coordinator.async_request_refresh()
        elif call.service == "set_operating_mode":
            mode = next(
                key
                for key, value in OPERATING_MODES.items()
                if value == call.data["mode"]
            )
            await coordinator.set_mode(mode)
        elif call.service == "set_power":
            await coordinator.set_power(call.data["direction"], call.data["watts"])
        elif call.service == "stop":
            await coordinator.stop()
        elif call.service == "start_grid_charging":
            await coordinator.start_grid_charging(call.data["watts"])
        elif call.service in ("stop_grid_charging", "start_discharge"):
            await coordinator.resume_automatic(call.data.get("mode"))
        elif call.service == "stop_grid_charging_keep_hold":
            await coordinator.stop_grid_charging_keep_hold()
        elif call.service == "stop_discharge":
            await coordinator.stop_discharge()

    for action, schema in _SCHEMAS.items():
        hass.services.async_register(DOMAIN, action, perform, schema=schema)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SonnenEntry) -> bool:
    """Set up a battery and forward all entity platforms."""
    coordinator = SonnenCoordinator(
        hass,
        entry,
        SonnenClient(
            async_get_clientsession(hass),
            entry.data[CONF_HOST],
            entry.data[CONF_TOKEN],
        ),
        entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
    )
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_reload))

    async def save_on_stop(_event) -> None:
        await coordinator.save_energy()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, save_on_stop)
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _reload(hass: HomeAssistant, entry: SonnenEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: SonnenEntry) -> bool:
    """Unload platforms and save energy totals before reloading."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.save_energy()
    return True
