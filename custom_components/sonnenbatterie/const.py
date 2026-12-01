"""Constants for the sonnenBatterie integration."""

from homeassistant.const import Platform

DOMAIN = "sonnenbatterie"
CONF_TOKEN = "token"
CONF_AUTOMATIC_MODE = "automatic_mode"
CONF_ENABLE_WRITE = "enable_write"
CONF_POWER_LIMIT = "power_limit"
CONF_SCAN_INTERVAL = "scan_interval"
DEFAULT_SCAN_INTERVAL = 15
DEFAULT_AUTOMATIC_MODE = "self_consumption"
AUTOMATIC_MODES = {"self_consumption": "2", "automatic_optimization": "11"}
PLATFORMS = (
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SELECT,
    Platform.BUTTON,
    Platform.NUMBER,
)
OPERATING_MODES = {
    "1": "manual",
    "2": "self_consumption",
    "6": "extension",
    "10": "time_of_use",
    "11": "automatic_optimization",
}
