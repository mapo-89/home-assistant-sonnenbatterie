"""Device-page controls for grid charging and discharge."""

from homeassistant.components.button import ButtonEntity

from .entity import SonnenEntity

BUTTONS = (
    "start_grid_charging",
    "stop_grid_charging",
    "stop_grid_charging_keep_hold",
    "start_discharge",
    "stop_discharge",
)


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    if entry.runtime_data.write_enabled:
        async_add_entities(SonnenButton(entry, action) for action in BUTTONS)


class SonnenButton(SonnenEntity, ButtonEntity):
    """Run the same control sequence as the corresponding integration action."""

    async def async_press(self) -> None:
        if self.translation_key == "start_grid_charging":
            await self.coordinator.start_grid_charging(
                self.coordinator.grid_charging_watts
            )
        elif self.translation_key == "stop_discharge":
            await self.coordinator.stop_discharge()
        elif self.translation_key == "stop_grid_charging_keep_hold":
            await self.coordinator.stop_grid_charging_keep_hold()
        else:
            await self.coordinator.resume_automatic()
