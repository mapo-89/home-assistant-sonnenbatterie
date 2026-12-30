"""Poll the battery, persist energy and serialize write requests."""

import asyncio
import logging
from datetime import timedelta
from time import monotonic

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import SonnenAuthError, SonnenClient, SonnenError
from .const import (
    AUTOMATIC_MODES,
    CONF_AUTOMATIC_MODE,
    CONF_ENABLE_WRITE,
    CONF_POWER_LIMIT,
    DEFAULT_AUTOMATIC_MODE,
    DOMAIN,
    OPERATING_MODES,
)
from .energy import EnergyTotals, number

_LOGGER = logging.getLogger(__name__)
_AUTH_RETRY_DELAYS = (60, 300, 600)
_DEVICE_INFO_INTERVAL = 3600


class SonnenCoordinator(DataUpdateCoordinator[dict]):
    """Coordinate all polling and controls for one battery."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: SonnenClient,
        interval: int,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=interval),
        )
        self.client = client
        self.interval = interval
        self.write_enabled = entry.options.get(CONF_ENABLE_WRITE, False)
        self.power_limit = entry.options.get(CONF_POWER_LIMIT, 0)
        self.automatic_mode = entry.options.get(
            CONF_AUTOMATIC_MODE, DEFAULT_AUTOMATIC_MODE
        )
        self._inverter_max_watts: int | None = None
        self.grid_charging_override: int | None = None
        self._write_lock = asyncio.Lock()
        self._auth_failures = 0
        self._next_device_info = 0.0
        self._device_info_task: asyncio.Task[None] | None = None
        self._device_information = {}
        self._store = Store[dict](hass, 1, f"{DOMAIN}.{entry.entry_id}.energy")
        self._totals = EnergyTotals()
        self._last_save = monotonic()
        self._dirty = False

    @property
    def grid_charging_max_watts(self) -> int:
        """Return the configured limit capped by the latest valid inverter rating."""
        if self._inverter_max_watts is None:
            return self.power_limit
        return min(self.power_limit, self._inverter_max_watts)

    @property
    def grid_charging_watts(self) -> int:
        """Return the selected power or the default for this inverter."""
        limit = self.grid_charging_max_watts
        if self.grid_charging_override is not None:
            return min(self.grid_charging_override, limit)
        return limit if self._inverter_max_watts is not None else min(500, limit)

    async def _async_setup(self) -> None:
        data = await self._store.async_load() or {}
        self._totals = EnergyTotals(
            charged_wh=max(0, number(data.get("charged_wh")) or 0),
            discharged_wh=max(0, number(data.get("discharged_wh")) or 0),
        )

    async def _async_update_data(self) -> dict:
        try:
            data = await self.client.snapshot()
        except SonnenAuthError as err:
            self._totals.previous = None
            if self.data is None:
                # At startup there is no previous successful authenticated poll.
                raise ConfigEntryAuthFailed(str(err)) from err
            self._auth_failures += 1
            if self._auth_failures <= len(_AUTH_RETRY_DELAYS):
                delay = _AUTH_RETRY_DELAYS[self._auth_failures - 1]
                if self._auth_failures == 1:
                    _LOGGER.warning(
                        "Battery API authentication rejected; retrying in %s seconds: %s",
                        delay,
                        err,
                    )
                raise UpdateFailed(str(err), retry_after=delay) from err
            _LOGGER.error("Battery API authentication repeatedly rejected: %s", err)
            raise ConfigEntryAuthFailed(str(err)) from err
        except SonnenError as err:
            self._auth_failures = 0
            self._totals.previous = None
            raise UpdateFailed(str(err)) from err
        self._auth_failures = 0

        inverter_rating = number(data["rating"].get("IC_InverterMaxPower_w"))
        if inverter_rating is not None and inverter_rating >= 1:
            self._inverter_max_watts = int(inverter_rating)

        power = number(data["telemetry"].get("Pac_total_W"))
        now = monotonic()
        before = self._totals.as_dict()
        self._totals.sample(power, now, self.interval * 2)
        totals = self._totals.as_dict()
        self._dirty |= totals != before
        if self._dirty and now - self._last_save >= 60:
            self._store.async_delay_save(self._totals.as_dict, 1)
            self._last_save = now
        data["energy"] = totals if power is not None else {}
        if now >= self._next_device_info and (
            self._device_info_task is None or self._device_info_task.done()
        ):
            self._next_device_info = now + _DEVICE_INFO_INTERVAL
            self._device_info_task = self.config_entry.async_create_background_task(
                self.hass, self._refresh_device_information(), "sonnen device information"
            )
        data["device_information"] = self._device_information.copy()
        return data

    async def _refresh_device_information(self) -> None:
        """Update static information independently of the fast telemetry polling."""
        info = await self.client.device_information()
        metadata = {}
        for field, key in (
            ("DE_Software", "sw_version"),
            ("DE_Ticket_Number", "serial_number"),
        ):
            value = info.get(field)
            if type(value) in (str, int):
                value = str(value).strip()
                if value and value.lower() not in {
                    "0",
                    "unknown",
                    "none",
                    "null",
                    "n/a",
                }:
                    metadata[key] = value
        modules = number(info.get("IC_BatteryModules"))
        if (
            modules is not None
            and modules > 0
            and modules.is_integer()
            and self._device_information.get("IC_BatteryModules") != modules
        ):
            self._device_information["IC_BatteryModules"] = int(modules)
            if self.data is not None:
                self.data["device_information"] = self._device_information.copy()
                self.async_update_listeners()
        if metadata:
            entry = self.config_entry
            dr.async_get(self.hass).async_get_or_create(
                config_entry_id=entry.entry_id,
                identifiers={(DOMAIN, entry.entry_id)},
                **metadata,
            )

    async def save_energy(self) -> None:
        """Flush the latest accumulated energy on unload or shutdown."""
        if self._dirty:
            await self._store.async_save(self._totals.as_dict())

    def _require_write(self) -> None:
        if not self.write_enabled:
            raise HomeAssistantError(
                "Write access is disabled in the integration options."
            )

    async def set_mode(self, mode: str) -> None:
        """Send a mode change and verify it against the current battery status."""
        self._require_write()
        if mode not in OPERATING_MODES:
            raise HomeAssistantError("Unsupported operating mode.")
        async with self._write_lock:
            try:
                await self._set_verified_mode(mode)
            except SonnenError as err:
                raise HomeAssistantError(str(err)) from err
        await self.async_request_refresh()

    async def _set_verified_mode(self, mode: str) -> None:
        await self.client.set_mode(mode)
        for attempt in range(3):
            if attempt:
                await asyncio.sleep(1)
            if str((await self.client.get("status")).get("OperatingMode")) == mode:
                return
        raise SonnenError("The battery did not confirm the requested operating mode.")

    async def _set_manual_power(self, direction: str, watts: int) -> None:
        """Switch mode and apply a setpoint as one serialized operation."""
        async with self._write_lock:
            if direction == "charge" and not 0 < watts <= (
                limit := self.grid_charging_max_watts
            ):
                raise HomeAssistantError(
                    f"Grid charging requires a setpoint between 1 and {limit} W."
                )
            try:
                status = await self.client.get("status")
                original_mode = str(status.get("OperatingMode"))
                if original_mode not in OPERATING_MODES:
                    raise SonnenError(
                        "The current operating mode could not be determined."
                    )
                if direction == "charge" and status.get("SystemStatus") == "OffGrid":
                    raise SonnenError("Grid charging requires a grid connection.")
                mode_changed = original_mode != "1"
                try:
                    if mode_changed:
                        await self._set_verified_mode("1")
                    await self.client.set_power(direction, watts)
                except SonnenError:
                    if mode_changed:
                        try:
                            await self._set_verified_mode(original_mode)
                        except SonnenError as rollback_error:
                            raise HomeAssistantError(
                                "The command failed and the previous operating mode "
                                "could not be restored. Check the battery operating mode."
                            ) from rollback_error
                    raise
            except SonnenError as err:
                raise HomeAssistantError(str(err)) from err
        await self.async_request_refresh()

    async def start_grid_charging(self, watts: int) -> None:
        """Enter manual mode and request battery charging."""
        self._require_write()
        await self._set_manual_power("charge", watts)

    async def stop_grid_charging_keep_hold(self) -> None:
        """Stop charging in manual mode without releasing the discharge hold."""
        self._require_write()
        async with self._write_lock:
            try:
                status = await self.client.get("status")
                mode = str(status.get("OperatingMode"))
                if mode == "1":
                    await self.client.set_power("charge", 0)
                elif mode not in AUTOMATIC_MODES.values():
                    raise SonnenError(
                        "The current operating mode does not support this action."
                    )
            except SonnenError as err:
                raise HomeAssistantError(str(err)) from err
        await self.async_request_refresh()

    async def resume_automatic(self, mode: str | None = None) -> None:
        """Resume the configured automatic mode, or use an explicit override."""
        await self.set_mode(AUTOMATIC_MODES[mode or self.automatic_mode])

    async def stop_discharge(self) -> None:
        """Enter manual mode and set discharge power to zero."""
        self._require_write()
        await self._set_manual_power("discharge", 0)

    async def set_power(self, direction: str, watts: int) -> None:
        """Apply one bounded setpoint while the battery is in manual mode."""
        self._require_write()
        if (
            direction not in {"charge", "discharge"}
            or not 0 <= watts <= self.power_limit
        ):
            raise HomeAssistantError(
                f"Setpoint must be between 0 and {self.power_limit} W."
            )
        async with self._write_lock:
            try:
                if (
                    watts
                    and str((await self.client.get("status")).get("OperatingMode"))
                    != "1"
                ):
                    raise SonnenError(
                        "Select manual operating mode before sending a power setpoint."
                    )
                await self.client.set_power(direction, watts)
            except SonnenError as err:
                raise HomeAssistantError(str(err)) from err
        await self.async_request_refresh()

    async def stop(self) -> None:
        """Clear both directions, even if the first request fails."""
        self._require_write()
        failed = []
        async with self._write_lock:
            for direction in ("charge", "discharge"):
                try:
                    await self.client.set_power(direction, 0)
                except SonnenError as err:
                    failed.append(str(err))
        if failed:
            raise HomeAssistantError(
                "Could not clear all setpoints. " + " / ".join(failed)
            )
        await self.async_request_refresh()
