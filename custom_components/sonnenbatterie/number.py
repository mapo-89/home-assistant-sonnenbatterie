"""Store the watts selected for the grid charging button."""

from homeassistant.components.number import NumberDeviceClass, NumberMode, RestoreNumber
from homeassistant.const import UnitOfPower
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.restore_state import RestoredExtraData

from .energy import number
from .entity import SonnenEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    if entry.runtime_data.write_enabled:
        async_add_entities(
            [SonnenGridChargingSetpoint(entry, "grid_charging_setpoint")]
        )


class SonnenGridChargingSetpoint(SonnenEntity, RestoreNumber):
    """Expose the next grid charging setpoint without sending a device command."""

    _attr_device_class = NumberDeviceClass.POWER
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 1
    _attr_native_step = 1

    @property
    def native_max_value(self) -> int:
        return self.coordinator.grid_charging_max_watts

    @property
    def native_value(self) -> int:
        return self.coordinator.grid_charging_watts

    @property
    def extra_restore_state_data(self) -> RestoredExtraData:
        return RestoredExtraData(
            {
                **super().extra_restore_state_data.as_dict(),
                "manual_watts": self.coordinator.grid_charging_override,
            }
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (previous := await self.async_get_last_extra_data()) is None:
            return
        stored = previous.as_dict()
        if "manual_watts" in stored:
            watts = number(stored["manual_watts"])
        else:
            # Values at the old default follow the new automatic default.
            watts = number(stored.get("native_value"))
            old_limit = number(stored.get("native_max_value"))
            if old_limit is not None and watts == min(500, old_limit):
                return
        if watts is not None and watts >= 1:
            self.coordinator.grid_charging_override = int(watts)

    async def async_set_native_value(self, value: float) -> None:
        limit = self.native_max_value
        if not 1 <= value <= limit or int(value) != value:
            raise HomeAssistantError(f"Enter a whole number between 1 and {limit} W.")
        self.coordinator.grid_charging_override = int(value)
        self.async_write_ha_state()
