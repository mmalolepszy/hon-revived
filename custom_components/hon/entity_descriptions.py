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


def raw_code(key: str, name: str) -> Callable[[HonAppliance], dict[str, Any]]:
    """attributes_fn exposing the appliance's raw code next to the mapped state."""
    return lambda device: {name: device.get(key)}


raw_machine_mode = raw_code("machMode", "raw_machine_mode")
raw_program_code = raw_code("prCode", "raw_program_code")
raw_program_phase = raw_code("prPhase", "raw_program_phase")
