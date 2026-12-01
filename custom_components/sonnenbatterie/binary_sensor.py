"""Battery charge and discharge indicators."""

from homeassistant.components.binary_sensor import BinarySensorEntity

from .const import AUTOMATIC_MODES
from .energy import number
from .entity import SonnenEntity

_FIELDS = {
    "charging": "BatteryCharging",
    "discharging": "BatteryDischarging",
    "discharge_blocked": "dischargeNotAllowed",
}


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities(
        [
            *(SonnenBinarySensor(entry, key, field) for key, field in _FIELDS.items()),
            SonnenControlFeedback(entry, "grid_charge_requested"),
            SonnenControlFeedback(entry, "discharge_hold_requested"),
        ]
    )


class SonnenBinarySensor(SonnenEntity, BinarySensorEntity):
    """Use the battery's reported flags."""

    def __init__(self, entry, key: str, field: str) -> None:
        super().__init__(entry, key)
        self._field = field

    @property
    def is_on(self) -> bool | None:
        value = self.coordinator.data["telemetry"].get(self._field)
        if isinstance(value, (bool, int, str)):
            normalized = str(value).lower()
            if normalized in ("true", "1", "false", "0"):
                return normalized in ("true", "1")
        return None

    @property
    def available(self) -> bool:
        return super().available and self.is_on is not None


class SonnenControlFeedback(SonnenEntity, BinarySensorEntity):
    """Report the active control request rather than measured battery flow."""

    @property
    def is_on(self) -> bool | None:
        telemetry = self.coordinator.data["telemetry"]
        mode = str(telemetry.get("OperatingMode"))
        if mode in AUTOMATIC_MODES.values():
            return False
        if mode != "1":
            return None
        watts = number(telemetry.get("SetPoint_W"))
        if watts is None or watts > 0:
            # Unknown or forced discharge is outside the automatic control profile.
            return None
        return watts < 0 if self.translation_key == "grid_charge_requested" else True

    @property
    def available(self) -> bool:
        return super().available and self.is_on is not None
