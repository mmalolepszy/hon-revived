"""Entity description classes and their helpers.

Imports nothing from the integration, so platforms, description catalogues and
appliances/ can all use it.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorEntityDescription
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.typing import StateType
from pyhon.appliance import HonAppliance
from pyhon.parameter.base import HonParameter


@dataclass(frozen=True)
class HonConfigSensorEntityDescription(SensorEntityDescription):
    entity_category: EntityCategory = EntityCategory.DIAGNOSTIC
    option_list: dict[int, str] | None = None
    value_fn: Callable[[HonParameter | None], StateType] | None = None


@dataclass(frozen=True)
class HonSensorEntityDescription(SensorEntityDescription):
    option_list: dict[int, str] | None = None
    value_fn: Callable[[HonAppliance], StateType | datetime] | None = None
    attributes_fn: Callable[[HonAppliance], dict[str, Any]] | None = None
    options_fn: Callable[[HonAppliance], list[str]] | None = None
    exists_fn: Callable[[HonAppliance], bool] | None = None
    # A separate name lets the sensor reuse another entity's state translations.
    name_translation_key: str | None = None


def raw_code(key: str, name: str) -> Callable[[HonAppliance], dict[str, Any]]:
    """attributes_fn exposing the appliance's raw code next to the mapped state."""
    return lambda device: {name: device.get(key)}


raw_machine_mode = raw_code("machMode", "raw_machine_mode")
raw_program_code = raw_code("prCode", "raw_program_code")
raw_program_phase = raw_code("prPhase", "raw_program_phase")


def error_value(device: HonAppliance) -> StateType:
    """value_fn of the error sensors: the codes shown on the appliance display.

    pyhon decodes the ``errors`` bit field (``8000000000000`` is ``E4`` on a
    Haier washing machine); several errors are joined by comma. Without an
    active error the state stays the reported value.
    """
    if errors := device.errors:
        return ", ".join(error.code for error in errors)
    return device.get("errors", "")


def error_attributes(device: HonAppliance) -> dict[str, Any]:
    """attributes_fn of the error sensors: the codes and the raw bit field.

    ``raw_errors`` is the attribute's text, as ``HonAppliance.errors`` decodes
    it: ``device.get("errors")`` would read a bit field such as ``3e8`` as the
    float ``300000000.0``.
    """
    raw = device.attributes.get("parameters", {}).get("errors")
    return {
        "codes": [error.code for error in device.errors],
        "raw_errors": None if raw is None else str(raw),
    }
