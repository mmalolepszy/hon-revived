import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pyhon.appliance import HonAppliance
from pyhon.parameter.base import HonParameter
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import callback
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.core import HomeAssistant

from . import maintenance, wine_cellar
from .const import DOMAIN
from .entity import HonEntity
from .sensor_descriptions import (
    SENSORS,
    wine_cellar_sensors,
    HonConfigSensorEntityDescription,
    HonSensorEntityDescription,
)
from .util import get_readable

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class HonMaintenanceSensorEntityDescription(SensorEntityDescription):
    """Sensor fed from maintenance data (statistics / appliance info)."""

    exists_fn: Callable[[HonAppliance], bool]
    value_fn: Callable[[HonAppliance], datetime | float | None]
    attributes_fn: Callable[[HonAppliance], dict[str, Any]] | None = None


def _filter_has(*keys: str) -> Callable[[HonAppliance], bool]:
    def exists(device: HonAppliance) -> bool:
        block = maintenance.carbon_filter(device)
        return block is not None and any(key in block for key in keys)

    return exists


MAINTENANCE_SENSORS: tuple[HonMaintenanceSensorEntityDescription, ...] = (
    HonMaintenanceSensorEntityDescription(
        key="carbonFilter.lastReplacement",
        name="Carbon filter last replaced",
        icon="mdi:air-filter",
        device_class=SensorDeviceClass.TIMESTAMP,
        exists_fn=_filter_has(maintenance.LAST_REPLACEMENT),
        value_fn=maintenance.filter_last_replaced,
    ),
    HonMaintenanceSensorEntityDescription(
        key="carbonFilter.age",
        name="Carbon filter age",
        icon="mdi:air-filter",
        native_unit_of_measurement="months",
        suggested_display_precision=0,
        state_class=SensorStateClass.MEASUREMENT,
        exists_fn=_filter_has(maintenance.LAST_REPLACEMENT, maintenance.PERCENTAGE),
        value_fn=maintenance.filter_age_months,
        attributes_fn=maintenance.filter_attributes,
    ),
    HonMaintenanceSensorEntityDescription(
        key="lastCheckUp",
        name="Smart check-up last run",
        icon="mdi:clipboard-check-outline",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        exists_fn=maintenance.has_check_up,
        value_fn=maintenance.last_check_up,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    entities: list[SensorEntity] = []
    entity: HonSensorEntity | HonConfigSensorEntity
    for device in hass.data[DOMAIN][entry.unique_id]["hon"].appliances:
        descriptions: Iterable[SensorEntityDescription]
        if (zone := wine_cellar.cellar_zone(device)) is not None:
            descriptions = wine_cellar_sensors(zone)
        else:
            descriptions = SENSORS.get(device.appliance_type, [])
        for description in descriptions:
            if isinstance(description, HonSensorEntityDescription):
                if zone:
                    parameter = wine_cellar.zone_parameter(zone, description.key)
                    if wine_cellar.reported(device, parameter) is None:
                        continue
                elif device.get(description.key) is None:
                    continue
                entity = HonSensorEntity(hass, entry, device, description)
            elif isinstance(description, HonConfigSensorEntityDescription):
                if description.key not in device.available_settings:
                    continue
                entity = HonConfigSensorEntity(hass, entry, device, description)
            else:
                continue
            entities.append(entity)
        entities.extend(_maintenance_entities(hass, entry, device))

    async_add_entities(entities)


def _maintenance_entities(
    hass: HomeAssistant, entry: ConfigEntry, device: HonAppliance
) -> list[SensorEntity]:
    """Maintenance belongs to the appliance itself (a two-zone cellar's base
    device, zone 0), never to its zone devices."""
    if device.zone:
        return []
    return [
        HonMaintenanceSensorEntity(hass, entry, device, description)
        for description in MAINTENANCE_SENSORS
        if description.exists_fn(device)
    ]


class HonMaintenanceSensorEntity(HonEntity, SensorEntity):
    entity_description: HonMaintenanceSensorEntityDescription

    @callback
    def _handle_coordinator_update(self, update: bool = True) -> None:
        description = self.entity_description
        self._attr_native_value = description.value_fn(self._device)
        if description.attributes_fn is not None:
            self._attr_extra_state_attributes = description.attributes_fn(self._device)
        if update:
            self.schedule_update_ha_state()


class HonSensorEntity(HonEntity, SensorEntity):
    entity_description: HonSensorEntityDescription

    @callback
    def _handle_coordinator_update(self, update: bool = True) -> None:
        description = self.entity_description
        if description.options_fn is not None:
            self._attr_options = description.options_fn(self._device)
        if description.value_fn is not None:
            self._attr_native_value = description.value_fn(self._device)
        else:
            self._attr_native_value = self._reported_value()
        if description.attributes_fn is not None:
            self._attr_extra_state_attributes = description.attributes_fn(self._device)
        if update:
            self.schedule_update_ha_state()

    def _reported_value(self) -> Any:
        value = self._device.get(self.entity_description.key, "")
        if self.entity_description.key == "programName":
            if not (options := self._device.settings.get("startProgram.program")):
                raise ValueError
            self._attr_options = options.values + ["No Program"]
        elif self.entity_description.option_list is not None:
            self._attr_options = list(self.entity_description.option_list.values())
            value = str(get_readable(self.entity_description, value))
        return value


class HonConfigSensorEntity(HonEntity, SensorEntity):
    entity_description: HonConfigSensorEntityDescription

    @callback
    def _handle_coordinator_update(self, update: bool = True) -> None:
        sensor = self._device.settings.get(self.entity_description.key, None)
        if self.entity_description.value_fn is not None:
            self._attr_native_value = self.entity_description.value_fn(sensor)
        else:
            self._attr_native_value = self._setting_value(sensor)
        if update:
            self.schedule_update_ha_state()

    def _setting_value(self, sensor: HonParameter | None) -> Any:
        value: float | str
        if self.entity_description.state_class is not None:
            if sensor and sensor.value:
                value = (
                    float(sensor.value)
                    if "." in str(sensor.value)
                    else int(sensor.value)
                )
            else:
                value = 0
        elif sensor is not None:
            value = sensor.value
        else:
            value = 0
        if self.entity_description.option_list is not None and not value == 0:
            self._attr_options = list(self.entity_description.option_list.values())
            value = get_readable(self.entity_description, value)
        return value
