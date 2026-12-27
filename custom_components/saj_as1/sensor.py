"""Sensors for the SAJ AS1 integration."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import IntEnum
from typing import override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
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
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.util import dt as dt_util

from .api import (
    BatteryState,
    ConfigData,
    DayEnergy,
    HighData,
    LearnedCapacity,
    LowData,
    MediumData,
    TimeLeft,
    UserMode,
    WorkingMode,
    battery_state,
)
from .coordinator import SajAs1ConfigEntry
from .entity import SajAs1Entity

# The coordinator does all the reading.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class SajAs1SensorEntityDescription[ValuesT](SensorEntityDescription):
    """Describes a sensor that shows a value from one part of the data."""

    value_fn: Callable[[ValuesT], StateType]


@dataclass(frozen=True, kw_only=True)
class SajAs1PowerSensorEntityDescription(SajAs1SensorEntityDescription[HighData]):
    """Describes a power sensor."""

    device_class: SensorDeviceClass = SensorDeviceClass.POWER
    native_unit_of_measurement: str = UnitOfPower.WATT
    state_class: SensorStateClass = SensorStateClass.MEASUREMENT


@dataclass(frozen=True, kw_only=True)
class SajAs1EnergySensorEntityDescription(SajAs1SensorEntityDescription[LowData]):
    """Describes a lifetime energy counter."""

    device_class: SensorDeviceClass = SensorDeviceClass.ENERGY
    native_unit_of_measurement: str = UnitOfEnergy.KILO_WATT_HOUR
    state_class: SensorStateClass = SensorStateClass.TOTAL_INCREASING


@dataclass(frozen=True, kw_only=True)
class SajAs1DayEnergySensorEntityDescription(SajAs1SensorEntityDescription[DayEnergy]):
    """Describes the energy of the current day.

    The state class goes with ``last_reset``, which tells the statistics when each day
    starts. Otherwise they have to guess it from a lower value, and miss it if Home
    Assistant was off at midnight and more has been used since than on the day before.
    """

    device_class: SensorDeviceClass = SensorDeviceClass.ENERGY
    native_unit_of_measurement: str = UnitOfEnergy.KILO_WATT_HOUR
    state_class: SensorStateClass = SensorStateClass.TOTAL


@dataclass(frozen=True, kw_only=True)
class SajAs1TimeLeftSensorEntityDescription(SajAs1SensorEntityDescription[TimeLeft]):
    """Describes how long the battery takes to fill up or to run out."""

    device_class: SensorDeviceClass = SensorDeviceClass.DURATION
    native_unit_of_measurement: str = UnitOfTime.HOURS
    suggested_display_precision: int = 1


@dataclass(frozen=True, kw_only=True)
class SajAs1DiagnosticSensorEntityDescription[ValuesT](
    SajAs1SensorEntityDescription[ValuesT]
):
    """Describes a diagnostic sensor, disabled until the user wants it."""

    entity_category: EntityCategory = EntityCategory.DIAGNOSTIC
    entity_registry_enabled_default: bool = False


def _name_in(modes: type[IntEnum], value: int) -> str | None:
    """Return the name of a mode, or None for one the library does not know."""
    return modes(value).name.lower() if value in modes else None


# The signs are the ones the Energy dashboard expects. Do not invert any.
HIGH_SENSORS: tuple[SajAs1SensorEntityDescription[HighData], ...] = (
    # Positive while discharging.
    SajAs1PowerSensorEntityDescription(
        key="battery_power",
        translation_key="battery_power",
        value_fn=lambda values: values.battery_power,
    ),
    # The same in words.
    SajAs1SensorEntityDescription(
        key="battery_state",
        translation_key="battery_state",
        device_class=SensorDeviceClass.ENUM,
        options=[state.value for state in BatteryState],
        value_fn=lambda values: battery_state(values.battery_power).value,
    ),
    SajAs1SensorEntityDescription(
        key="battery_soc",
        translation_key="battery_soc",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda values: values.battery_soc,
    ),
    # Positive while importing.
    SajAs1PowerSensorEntityDescription(
        key="grid_power",
        translation_key="grid_power",
        value_fn=lambda values: values.grid_power,
    ),
    SajAs1PowerSensorEntityDescription(
        key="pv_power",
        translation_key="pv_power",
        value_fn=lambda values: values.pv_power,
    ),
    SajAs1PowerSensorEntityDescription(
        key="load_power",
        translation_key="load_power",
        value_fn=lambda values: values.load_power,
    ),
    # The same as the two signed ones, one direction at a time.
    SajAs1PowerSensorEntityDescription(
        key="battery_charge_power",
        translation_key="battery_charge_power",
        value_fn=lambda values: max(0, -values.battery_power),
    ),
    SajAs1PowerSensorEntityDescription(
        key="battery_discharge_power",
        translation_key="battery_discharge_power",
        value_fn=lambda values: max(0, values.battery_power),
    ),
    SajAs1PowerSensorEntityDescription(
        key="grid_import_power",
        translation_key="grid_import_power",
        value_fn=lambda values: max(0, values.grid_power),
    ),
    SajAs1PowerSensorEntityDescription(
        key="grid_export_power",
        translation_key="grid_export_power",
        value_fn=lambda values: max(0, -values.grid_power),
    ),
    # Partial flows: they leave out what goes from the grid to the battery and from
    # the battery to the grid.
    SajAs1PowerSensorEntityDescription(
        key="grid_to_load_power",
        translation_key="grid_to_load_power",
        entity_registry_enabled_default=False,
        value_fn=lambda values: values.grid_to_load_power,
    ),
    SajAs1PowerSensorEntityDescription(
        key="pv_to_grid_power",
        translation_key="pv_to_grid_power",
        entity_registry_enabled_default=False,
        value_fn=lambda values: values.pv_to_grid_power,
    ),
    SajAs1PowerSensorEntityDescription(
        key="battery_to_load_power",
        translation_key="battery_to_load_power",
        entity_registry_enabled_default=False,
        value_fn=lambda values: values.battery_to_load_power,
    ),
)

LOW_SENSORS: tuple[SajAs1SensorEntityDescription[LowData], ...] = (
    SajAs1EnergySensorEntityDescription(
        key="total_grid_import_energy",
        translation_key="total_grid_import_energy",
        value_fn=lambda values: values.total_grid_import_energy,
    ),
    SajAs1EnergySensorEntityDescription(
        key="total_grid_export_energy",
        translation_key="total_grid_export_energy",
        value_fn=lambda values: values.total_grid_export_energy,
    ),
    SajAs1EnergySensorEntityDescription(
        key="total_pv_energy",
        translation_key="total_pv_energy",
        value_fn=lambda values: values.total_pv_energy,
    ),
    SajAs1EnergySensorEntityDescription(
        key="total_battery_charge_energy",
        translation_key="total_battery_charge_energy",
        value_fn=lambda values: values.total_battery_charge_energy,
    ),
    SajAs1EnergySensorEntityDescription(
        key="total_battery_discharge_energy",
        translation_key="total_battery_discharge_energy",
        value_fn=lambda values: values.total_battery_discharge_energy,
    ),
    SajAs1EnergySensorEntityDescription(
        key="total_load_energy",
        translation_key="total_load_energy",
        value_fn=lambda values: values.total_load_energy,
    ),
    # Not the import counter: it stays below it.
    SajAs1EnergySensorEntityDescription(
        key="total_grid_consumption_energy",
        translation_key="total_grid_consumption_energy",
        entity_registry_enabled_default=False,
        value_fn=lambda values: values.total_grid_consumption_energy,
    ),
)

DAY_SENSORS: tuple[SajAs1SensorEntityDescription[DayEnergy], ...] = (
    SajAs1DayEnergySensorEntityDescription(
        key="today_grid_import_energy",
        translation_key="today_grid_import_energy",
        value_fn=lambda values: values.grid_import_energy,
    ),
    SajAs1DayEnergySensorEntityDescription(
        key="today_grid_export_energy",
        translation_key="today_grid_export_energy",
        value_fn=lambda values: values.grid_export_energy,
    ),
    SajAs1DayEnergySensorEntityDescription(
        key="today_pv_energy",
        translation_key="today_pv_energy",
        value_fn=lambda values: values.pv_energy,
    ),
    SajAs1DayEnergySensorEntityDescription(
        key="today_battery_charge_energy",
        translation_key="today_battery_charge_energy",
        value_fn=lambda values: values.battery_charge_energy,
    ),
    SajAs1DayEnergySensorEntityDescription(
        key="today_battery_discharge_energy",
        translation_key="today_battery_discharge_energy",
        value_fn=lambda values: values.battery_discharge_energy,
    ),
    SajAs1DayEnergySensorEntityDescription(
        key="today_load_energy",
        translation_key="today_load_energy",
        value_fn=lambda values: values.load_energy,
    ),
)

TIME_LEFT_SENSORS: tuple[SajAs1SensorEntityDescription[TimeLeft], ...] = (
    SajAs1TimeLeftSensorEntityDescription(
        key="charge_time_left",
        translation_key="charge_time_left",
        value_fn=lambda values: values.charge,
    ),
    SajAs1TimeLeftSensorEntityDescription(
        key="discharge_time_left",
        translation_key="discharge_time_left",
        value_fn=lambda values: values.discharge,
    ),
)

CAPACITY_SENSORS: tuple[SajAs1SensorEntityDescription[LearnedCapacity], ...] = (
    # Unknown until the battery has been through a long discharge.
    SajAs1SensorEntityDescription(
        key="learned_capacity",
        translation_key="learned_capacity",
        device_class=SensorDeviceClass.ENERGY_STORAGE,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=2,
        value_fn=lambda values: values.discharge,
    ),
)

MEDIUM_SENSORS: tuple[SajAs1SensorEntityDescription[MediumData], ...] = (
    SajAs1DiagnosticSensorEntityDescription(
        key="working_mode",
        translation_key="working_mode",
        device_class=SensorDeviceClass.ENUM,
        options=[mode.name.lower() for mode in WorkingMode],
        value_fn=lambda values: _name_in(WorkingMode, values.working_mode),
    ),
    SajAs1DiagnosticSensorEntityDescription(
        key="radiator_temperature",
        translation_key="radiator_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda values: values.radiator_temperature,
    ),
    SajAs1DiagnosticSensorEntityDescription(
        key="grid_voltage",
        translation_key="grid_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda values: values.grid_voltage,
    ),
    SajAs1DiagnosticSensorEntityDescription(
        key="grid_current",
        translation_key="grid_current",
        device_class=SensorDeviceClass.CURRENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda values: values.grid_current,
    ),
    SajAs1DiagnosticSensorEntityDescription(
        key="grid_frequency",
        translation_key="grid_frequency",
        device_class=SensorDeviceClass.FREQUENCY,
        native_unit_of_measurement=UnitOfFrequency.HERTZ,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda values: values.grid_frequency,
    ),
    SajAs1DiagnosticSensorEntityDescription(
        key="battery_count",
        translation_key="battery_count",
        value_fn=lambda values: values.battery_count,
    ),
    SajAs1DiagnosticSensorEntityDescription(
        key="battery_soh",
        translation_key="battery_soh",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda values: values.battery_soh,
    ),
    SajAs1DiagnosticSensorEntityDescription(
        key="battery_voltage",
        translation_key="battery_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda values: values.battery_voltage,
    ),
    SajAs1DiagnosticSensorEntityDescription(
        key="battery_current",
        translation_key="battery_current",
        device_class=SensorDeviceClass.CURRENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda values: values.battery_current,
    ),
    SajAs1DiagnosticSensorEntityDescription(
        key="battery_temperature",
        translation_key="battery_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda values: values.battery_temperature,
    ),
    SajAs1DiagnosticSensorEntityDescription(
        key="battery_cycles",
        translation_key="battery_cycles",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda values: values.battery_cycles,
    ),
)

CONFIG_SENSORS: tuple[SajAs1SensorEntityDescription[ConfigData], ...] = (
    SajAs1DiagnosticSensorEntityDescription(
        key="user_mode",
        translation_key="user_mode",
        device_class=SensorDeviceClass.ENUM,
        options=[mode.name.lower() for mode in UserMode],
        value_fn=lambda values: _name_in(UserMode, values.user_mode),
    ),
    SajAs1DiagnosticSensorEntityDescription(
        key="charge_power_percent",
        translation_key="charge_power_percent",
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda values: values.charge_power_percent,
    ),
    SajAs1DiagnosticSensorEntityDescription(
        key="discharge_power_percent",
        translation_key="discharge_power_percent",
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda values: values.discharge_power_percent,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SajAs1ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors of a config entry."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            *(
                SajAs1Sensor(coordinator, d, lambda data: data.high)
                for d in HIGH_SENSORS
            ),
            *(SajAs1Sensor(coordinator, d, lambda data: data.low) for d in LOW_SENSORS),
            *(
                SajAs1DayEnergySensor(coordinator, d, lambda data: data.energy_today)
                for d in DAY_SENSORS
            ),
            *(
                SajAs1Sensor(coordinator, d, lambda data: data.time_left)
                for d in TIME_LEFT_SENSORS
            ),
            *(
                SajAs1Sensor(coordinator, d, lambda data: data.capacity)
                for d in CAPACITY_SENSORS
            ),
            *(
                SajAs1Sensor(coordinator, d, lambda data: data.medium)
                for d in MEDIUM_SENSORS
            ),
            *(
                SajAs1Sensor(coordinator, d, lambda data: data.config)
                for d in CONFIG_SENSORS
            ),
        ]
    )


class SajAs1Sensor[ValuesT](SajAs1Entity[ValuesT], SensorEntity):
    """Sensor that shows a value from one part of the coordinator's data."""

    entity_description: SajAs1SensorEntityDescription[ValuesT]

    @property
    @override
    def native_value(self) -> StateType:
        """Return the value, or None if there is none. Never a made-up 0."""
        if (values := self._values_fn(self.coordinator.data)) is None:
            return None
        return self.entity_description.value_fn(values)


class SajAs1DayEnergySensor(SajAs1Sensor[DayEnergy]):
    """Sensor that starts again every day."""

    @property
    @override
    def last_reset(self) -> datetime:
        """Return when the day of the value started."""
        return dt_util.start_of_local_day(self.coordinator.data.day)
