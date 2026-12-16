import logging
from collections.abc import Iterable
from copy import copy
from typing import Any

from pyhon.appliance import HonAppliance
from pyhon.parameter.base import HonParameter
from homeassistant.components.sensor import SensorEntity, SensorEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.core import HomeAssistant

from . import wine_cellar
from .const import DOMAIN
from .entity_descriptions import (
    HonConfigSensorEntityDescription,
    HonSensorEntityDescription,
)
from .const import MACH_MODE
from .entity import HonEntity
from .sensor_descriptions import MAINTENANCE_SENSORS, SENSORS, wine_cellar_sensors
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
            descriptions = (
                *SENSORS.get(device.appliance_type, []),
                *MAINTENANCE_SENSORS,
            )
        for description in descriptions:
            if isinstance(description, HonSensorEntityDescription):
                if not _has_sensor(device, zone, description):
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


def _has_sensor(
    device: HonAppliance, zone: int | None, description: HonSensorEntityDescription
) -> bool:
    if zone:
        parameter = wine_cellar.zone_parameter(zone, description.key)
        return wine_cellar.reported(device, parameter) is not None
    if description.exists_fn is not None:
        return description.exists_fn(device)
    return device.get(description.key) is not None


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
        if description.translation_key == "programs_wm":
            attributes = self._attr_extra_state_attributes or {}
            self._attr_extra_state_attributes = {
                **attributes,
                "program_name_ambiguous": self._program_name_ambiguous(
                    attributes.get("raw_program_code")
                ),
            }
        if update:
            self.schedule_update_ha_state()

    def _program_name_ambiguous(self, raw_code: Any) -> bool:
        code = self._integer_code(raw_code)
        mode = MACH_MODE.get(self._integer_code(self._device.get("machMode")) or 0)
        if (
            code is None
            or code <= 0
            or self._integer_code(self._device.get("prCode")) != code
            or mode not in {"running", "pause", "scheduled"}
            or not self.available
        ):
            return False

        commands = getattr(self._device, "commands", None)
        start = commands.get("startProgram") if isinstance(commands, dict) else None
        categories = getattr(start, "categories", None)
        name = self._attr_native_value
        if (
            start is None
            or not isinstance(categories, dict)
            or not isinstance(name, str)
            or self._catalogue_code(categories.get(name)) != code
        ):
            return False
        try:
            if start.parameters["program"].ids.get(code) != name:
                return False
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
            return False

        return any(
            self._catalogue_code(command) == code
            for key, command in categories.items()
            if isinstance(key, str) and key.startswith("iot_")
        )

    @classmethod
    def _catalogue_code(cls, command: Any) -> int | None:
        parameters = getattr(command, "parameters", None)
        if not isinstance(parameters, dict):
            return None
        if str(getattr(parameters.get("favourite"), "value", "0")) != "0":
            return None
        parameter = parameters.get("prCode")
        if parameter is None or getattr(parameter, "typology", None) != "fixed":
            return None
        # pyhOn restores command history into even fixed parameters.
        # Reset only a copy to read the model's original code.
        try:
            original = copy(parameter)
            original.reset()
            return cls._integer_code(original.value)
        except (AttributeError, TypeError, ValueError):
            return None

    @staticmethod
    def _integer_code(value: Any) -> int | None:
        text = str(value)
        if not text.isascii() or not text.isdecimal():
            return None
        try:
            return int(text)
        except ValueError:
            return None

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
