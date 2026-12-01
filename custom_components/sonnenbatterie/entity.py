"""Shared device identity for sonnenBatterie entities."""

from homeassistant.const import CONF_HOST
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SonnenEntry
from .const import DOMAIN
from .coordinator import SonnenCoordinator


class SonnenEntity(CoordinatorEntity[SonnenCoordinator]):
    """Associate all entities of one config entry with one battery."""

    _attr_has_entity_name = True

    def __init__(self, entry: SonnenEntry, key: str) -> None:
        super().__init__(entry.runtime_data)
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            manufacturer="sonnen",
            name=entry.title,
            configuration_url=entry.data[CONF_HOST],
        )
