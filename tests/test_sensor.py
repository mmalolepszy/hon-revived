from dataclasses import replace
from types import SimpleNamespace
from typing import Any

from pyhon.parameter.fixed import HonParameterFixed

from custom_components.hon.const import DOMAIN
from custom_components.hon.sensor import HonConfigSensorEntity, HonSensorEntity
from custom_components.hon.sensor_descriptions import (
    SENSORS,
    HonConfigSensorEntityDescription,
    HonSensorEntityDescription,
)


def description(cls: type, key: str, **changes: Any) -> Any:
    """A washing machine sensor description with the given fields changed."""
    found = next(
        description
        for description in SENSORS["WM"]
        if isinstance(description, cls) and description.key == key
    )
    return replace(found, **changes)


def device(**attributes: Any) -> Any:
    return SimpleNamespace(unique_id="test", get=attributes.get, settings={})


def entity(cls: type, appliance: Any, entity_description: Any) -> Any:
    hass = SimpleNamespace(data={DOMAIN: {"test": {"coordinator": None, "hon": None}}})
    return cls(hass, SimpleNamespace(unique_id="test"), appliance, entity_description)


def test_sensor_reports_the_attribute_without_value_fn() -> None:
    sensor_description = description(HonSensorEntityDescription, "totalWashCycle")
    sensor = entity(HonSensorEntity, device(totalWashCycle=42), sensor_description)
    assert sensor.native_value == 42


def test_sensor_value_fn_replaces_the_attribute() -> None:
    sensor_description = description(
        HonSensorEntityDescription,
        "totalWashCycle",
        value_fn=lambda appliance: appliance.get("totalWashCycle") * 2,
    )
    sensor = entity(HonSensorEntity, device(totalWashCycle=42), sensor_description)
    assert sensor.native_value == 84


def test_sensor_attributes_fn_sets_state_attributes() -> None:
    sensor_description = description(
        HonSensorEntityDescription,
        "totalWashCycle",
        attributes_fn=lambda appliance: {"raw": appliance.get("prCode")},
    )
    sensor = entity(
        HonSensorEntity, device(totalWashCycle=42, prCode=7), sensor_description
    )
    assert sensor.native_value == 42
    assert sensor.extra_state_attributes == {"raw": 7}


def config_sensor(value_fn: Any = None) -> HonConfigSensorEntity:
    key = "startProgram.liquidDetergentDose"
    appliance = device()
    appliance.settings[key] = HonParameterFixed(
        "liquidDetergentDose", {"typology": "fixed", "fixedValue": "3"}, "x"
    )
    changes = {} if value_fn is None else {"value_fn": value_fn}
    sensor_description = description(HonConfigSensorEntityDescription, key, **changes)
    return entity(HonConfigSensorEntity, appliance, sensor_description)


def test_config_sensor_reports_the_setting_without_value_fn() -> None:
    assert config_sensor().native_value == "3"


def test_config_sensor_value_fn_gets_the_setting() -> None:
    sensor = config_sensor(lambda setting: int(setting.value) * 25)
    assert sensor.native_value == 75
