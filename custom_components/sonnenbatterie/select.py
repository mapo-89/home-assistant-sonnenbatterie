"""Operating mode control for write-enabled batteries."""

from homeassistant.components.select import SelectEntity
from homeassistant.exceptions import HomeAssistantError

from .const import OPERATING_MODES
from .entity import SonnenEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    if entry.runtime_data.write_enabled:
        async_add_entities([SonnenOperatingMode(entry, "operating_mode")])


class SonnenOperatingMode(SonnenEntity, SelectEntity):
    """Allow explicit mode changes from the device page."""

    def __init__(self, entry, key: str) -> None:
        super().__init__(entry, key)
        self._attr_options = list(OPERATING_MODES.values())

    @property
    def current_option(self) -> str | None:
        code = self.coordinator.data["telemetry"].get("OperatingMode")
        return OPERATING_MODES.get(str(code))

    async def async_select_option(self, option: str) -> None:
        for code, name in OPERATING_MODES.items():
            if name == option:
                await self.coordinator.set_mode(code)
                return
        raise HomeAssistantError("Unsupported operating mode.")
