import logging
from collections.abc import Iterable
from typing import Any

from pyhon.parameter.base import HonParameter
from homeassistant.components.sensor import SensorEntity, SensorEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.core import HomeAssistant

from . import wine_cellar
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


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    entities = []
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

    async_add_entities(entities)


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
        if self.entity_description.key == "errors":
            value = self._error_value(value)
        elif self.entity_description.key == "programName":
            if not (options := self._device.settings.get("startProgram.program")):
                raise ValueError
            self._attr_options = options.values + ["No Program"]
        elif self.entity_description.option_list is not None:
            self._attr_options = list(self.entity_description.option_list.values())
            value = str(get_readable(self.entity_description, value))
        return value

    def _error_value(self, raw: float | str) -> float | str:
        """Show the display codes (e.g. ``E4``) instead of the raw bit field.

        The cloud reports errors as a hex bit field (``8000000000000`` is E4
        on a Haier washing machine). pyhon resolves it through the hOn
        troubleshooting list; the raw value stays available as attribute and
        is shown when the library or the cloud gives no mapping.
        """
        errors = getattr(self._device, "errors", None)
        if errors is None:
            self._attr_extra_state_attributes = {"raw": raw}
            return raw
        self._attr_extra_state_attributes = {
            "raw": raw,
            "codes": [error.code for error in errors],
            "title_keys": [
                error.title_key for error in errors if error.title_key
            ],
            "steps": [step for error in errors for step in error.steps],
        }
        if not errors:
            return raw
        return ", ".join(error.code for error in errors)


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
