"""Power, energy and diagnostic sensors for one sonnenBatterie."""

from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass as DC,
)
from homeassistant.components.sensor import (
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.components.sensor import (
    SensorStateClass as SC,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfEnergy,
    UnitOfFrequency,
    UnitOfPower,
    UnitOfTemperature,
)

from .energy import number
from .entity import SonnenEntity


@dataclass(frozen=True, kw_only=True)
class Description(SensorEntityDescription):
    """Describe the endpoint, field and conversion of one measurement."""

    group: str = "telemetry"
    field: str
    factor: float = 1
    nonnegative: bool = False
    text: bool = False


def power(
    key: str, field: str, factor: float = 1, nonnegative: bool = False
) -> Description:
    return Description(
        key=key,
        field=field,
        factor=factor,
        nonnegative=nonnegative,
        device_class=DC.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        state_class=SC.MEASUREMENT,
    )


def measure(
    key: str,
    field: str,
    device_class: DC | None,
    unit: str,
    *,
    group: str = "telemetry",
    factor: float = 1,
    diagnostic: bool = False,
) -> Description:
    return Description(
        key=key,
        field=field,
        group=group,
        factor=factor,
        device_class=device_class,
        native_unit_of_measurement=unit,
        state_class=SC.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC if diagnostic else None,
        entity_registry_enabled_default=not diagnostic,
    )


def energy(key: str, field: str) -> Description:
    return Description(
        key=key,
        field=field,
        group="energy",
        factor=0.001,
        device_class=DC.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SC.TOTAL_INCREASING,
        suggested_display_precision=3,
    )


SENSORS = (
    # Only USOC represents the device's usable battery level.
    measure("state_of_charge", "USOC", DC.BATTERY, PERCENTAGE),
    measure("raw_state_of_charge", "RSOC", None, PERCENTAGE, diagnostic=True),
    measure("backup_buffer", "BackupBuffer", None, PERCENTAGE, diagnostic=True),
    power("battery_power", "Pac_total_W"),
    power("charge_power", "Pac_total_W", -1, True),
    power("discharge_power", "Pac_total_W", nonnegative=True),
    power("solar_power", "Production_W"),
    power("house_power", "Consumption_W"),
    power("grid_power", "GridFeedIn_W"),
    power("grid_import_power", "GridFeedIn_W", -1, True),
    power("grid_export_power", "GridFeedIn_W", nonnegative=True),
    energy("charged_energy", "charged_wh"),
    energy("discharged_energy", "discharged_wh"),
    measure(
        "remaining_energy",
        "RemainingCapacity_Wh",
        DC.ENERGY_STORAGE,
        UnitOfEnergy.KILO_WATT_HOUR,
        factor=0.001,
    ),
    measure(
        "full_charge_energy",
        "fullchargecapacitywh",
        DC.ENERGY_STORAGE,
        UnitOfEnergy.KILO_WATT_HOUR,
        group="battery",
        factor=0.001,
    ),
    Description(key="system_status", field="SystemStatus", text=True),
    Description(key="operating_mode_code", field="OperatingMode", text=True),
    measure(
        "grid_frequency", "Fac", DC.FREQUENCY, UnitOfFrequency.HERTZ, diagnostic=True
    ),
    measure(
        "ac_voltage", "Uac", DC.VOLTAGE, UnitOfElectricPotential.VOLT, diagnostic=True
    ),
    measure(
        "battery_voltage",
        "Ubat",
        DC.VOLTAGE,
        UnitOfElectricPotential.VOLT,
        diagnostic=True,
    ),
    measure(
        "battery_current",
        "systemcurrent",
        DC.CURRENT,
        UnitOfElectricCurrent.AMPERE,
        group="battery",
        diagnostic=True,
    ),
    measure(
        "state_of_health",
        "stateofhealth",
        None,
        PERCENTAGE,
        group="battery",
        diagnostic=True,
    ),
    measure(
        "max_cell_temperature",
        "maximumcelltemperature",
        DC.TEMPERATURE,
        UnitOfTemperature.CELSIUS,
        group="battery",
        diagnostic=True,
    ),
    measure(
        "inverter_temperature",
        "tmax",
        DC.TEMPERATURE,
        UnitOfTemperature.CELSIUS,
        group="inverter",
        diagnostic=True,
    ),
    Description(
        key="max_inverter_power",
        field="IC_InverterMaxPower_w",
        group="rating",
        device_class=DC.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    Description(
        key="inverter_ac_import_limit",
        field="p_bess_inv_max_import_limit",
        group="site_limits",
        device_class=DC.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    Description(
        key="battery_charge_current_limit",
        field="chargecurrentlimit",
        group="battery",
        device_class=DC.CURRENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    Description(
        key="battery_modules",
        field="IC_BatteryModules",
        group="device_information",
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=0,
    ),
    Description(
        key="cycle_count",
        field="cyclecount",
        group="battery",
        state_class=SC.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
    ),
)


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    """Add the battery sensors with stable entity registry keys."""
    async_add_entities(SonnenSensor(entry, description) for description in SENSORS)


class SonnenSensor(SonnenEntity, SensorEntity):
    """Present validated measurements to Home Assistant."""

    entity_description: Description

    def __init__(self, entry, description: Description) -> None:
        super().__init__(entry, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> str | float | None:
        description = self.entity_description
        value = self.coordinator.data.get(description.group, {}).get(description.field)
        if description.text:
            return str(value) if isinstance(value, (str, int)) and value != "" else None
        parsed = number(value)
        if parsed is None:
            return None
        result = parsed * description.factor
        return max(0, result) if description.nonnegative else result

    @property
    def available(self) -> bool:
        return super().available and self.native_value is not None
