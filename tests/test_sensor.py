from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from pyhon.parameter.fixed import HonParameterFixed

from custom_components.hon.const import DOMAIN
from custom_components.hon.entity_descriptions import (
    HonConfigSensorEntityDescription,
    HonSensorEntityDescription,
)
from custom_components.hon.sensor import HonConfigSensorEntity, HonSensorEntity
from custom_components.hon.sensor_descriptions import SENSORS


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


RAW_CODES = [
    *(
        (profile, "machMode", "machMode", "raw_machine_mode")
        for profile in ("WM", "WD", "TD", "DW", "AC", "HO")
    ),
    *(
        (profile, "programName", "prCode", "raw_program_code")
        for profile in ("WM", "WD", "TD", "OV", "IH", "DW", "WC")
    ),
    *(
        (profile, "prPhase", "prPhase", "raw_program_phase")
        for profile in ("WM", "WD", "TD", "DW")
    ),
]


@pytest.mark.parametrize(("profile", "key", "code", "attribute"), RAW_CODES)
def test_sensor_raw_code_attribute_follows_updates(
    profile: str, key: str, code: str, attribute: str
) -> None:
    sensor_description = next(
        description
        for description in SENSORS[profile]
        if isinstance(description, HonSensorEntityDescription)
        and description.key == key
    )
    attributes = {key: 1, code: 1}
    appliance = device()
    appliance.get = attributes.get
    appliance.settings["startProgram.program"] = SimpleNamespace(values=["cotton"])
    sensor = entity(HonSensorEntity, appliance, sensor_description)
    assert sensor.extra_state_attributes == {attribute: 1}
    attributes[code] = 7
    sensor._handle_coordinator_update(update=False)  # pylint: disable=protected-access
    assert sensor.extra_state_attributes == {attribute: 7}


def test_air_conditioner_program_sensor_has_no_raw_code() -> None:
    # None of the air conditioners in hon-test-data reports prCode
    sensor_description = next(
        description for description in SENSORS["AC"] if description.key == "programName"
    )
    assert sensor_description.attributes_fn is None


def config_sensor(value_fn: Any = None) -> HonConfigSensorEntity:
    key = "startProgram.liquidDetergentDose"
    appliance = device()
    appliance.settings[key] = HonParameterFixed(
        "liquidDetergentDose", {"typology": "fixed", "fixedValue": "3"}, "x"
    )
    sensor_description = description(
        HonConfigSensorEntityDescription, key, value_fn=value_fn
    )
    return entity(HonConfigSensorEntity, appliance, sensor_description)


def test_config_sensor_reports_the_setting_without_value_fn() -> None:
    assert config_sensor().native_value == "3"


def test_config_sensor_value_fn_gets_the_setting() -> None:
    sensor = config_sensor(lambda setting: int(setting.value) * 25)
    assert sensor.native_value == 75
