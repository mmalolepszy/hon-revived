from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from homeassistant.components.sensor import SensorStateClass
from pyhon.attributes import HonAttribute
from pyhon.commands import HonCommand
from pyhon.parameter.fixed import HonParameterFixed
from pyhon.troubleshooting import decode_errors

from custom_components.hon.const import DOMAIN
from custom_components.hon.entity_descriptions import (
    HonConfigSensorEntityDescription,
    HonSensorEntityDescription,
    error_attributes,
    error_value,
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
    expected: dict[str, int | bool] = {attribute: 1}
    if key == "programName" and profile in {"WM", "WD"}:
        expected["program_name_ambiguous"] = False
    assert sensor.extra_state_attributes == expected
    attributes[code] = 7
    sensor._handle_coordinator_update(update=False)  # pylint: disable=protected-access
    expected[attribute] = 7
    assert sensor.extra_state_attributes == expected


@pytest.mark.parametrize(
    ("profile", "name", "code", "app_code", "favourite", "ambiguous"),
    [
        ("WM", "care_44", "214", 214, "0", True),
        ("WD", "care_44", 214, "2_14", "0", False),
        ("WD", "care_44", "2_14", 214, "0", False),
        ("WD", "care_44", 0, "0", "0", False),
        ("WD", "cottons", 201, "201", "0", True),
        ("WM", "care_44", 214, "215", "0", False),
        ("WD", "care_44", 214, "214", "1", False),
        ("WM", "iot_wash_super_saving", 214, "214", "0", False),
    ],
)
def test_washer_program_shared_code(
    profile: str,
    name: str,
    code: str | int,
    app_code: str | int,
    favourite: str,
    ambiguous: bool,
) -> None:
    sensor_description = next(d for d in SENSORS[profile] if d.key == "programName")
    reported = {"programName": name, "prCode": code, "machMode": 2}
    appliance = device()
    appliance.get = reported.get
    base = "cottons" if code == 201 else "care_44"
    categories: dict[str, HonCommand] = {}
    standard = HonCommand(
        "startProgram",
        {"parameters": {"prCode": {"typology": "fixed", "fixedValue": code}}},
        appliance,
        categories=categories,
        category_name=f"PROGRAMS.WM_WD.{base.upper()}",
    )
    app = HonCommand(
        "startProgram",
        {
            "parameters": {
                "prCode": {"typology": "fixed", "fixedValue": app_code},
                "favourite": {"typology": "fixed", "fixedValue": favourite},
            }
        },
        appliance,
    )
    categories.update({base: standard, "iot_wash_super_saving": app})
    appliance.settings["startProgram.program"] = standard.parameters["program"]
    appliance.commands = {"startProgram": standard}
    sensor = entity(HonSensorEntity, appliance, sensor_description)
    assert sensor.native_value == name
    assert sensor.extra_state_attributes == {
        "raw_program_code": code,
        "program_name_ambiguous": ambiguous,
    }
    # pyhOn restores the previous command into the selected category.
    restored = "225" if ambiguous else "214"
    app.parameters["prCode"].value = restored
    sensor._handle_coordinator_update(update=False)  # pylint: disable=protected-access
    assert sensor.extra_state_attributes["program_name_ambiguous"] is ambiguous
    assert app.parameters["prCode"].value == restored
    reported["machMode"] = 7
    sensor._handle_coordinator_update(update=False)  # pylint: disable=protected-access
    assert sensor.extra_state_attributes["program_name_ambiguous"] is False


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


@pytest.mark.parametrize(
    ("reported", "expected"), [("12", 12), ("1.5", 1.5), ("", 0), ("TBD", None)]
)
def test_config_sensor_with_state_class_reports_a_number(
    reported: str, expected: float | None
) -> None:
    key = "startProgram.liquidDetergentDose"
    appliance = device()
    appliance.settings[key] = SimpleNamespace(value=reported)
    sensor_description = description(
        HonConfigSensorEntityDescription,
        key,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=None,
    )
    sensor = entity(HonConfigSensorEntity, appliance, sensor_description)
    assert sensor.native_value == expected


# Troubleshooting entries as the hOn cloud lists them for a Haier washer
TROUBLESHOOTING = [
    {"errorCode": "8", "title": "TROUBLESHOOTING:HAIER:WM.959.F7:TITLE"},
    {"errorCode": "8000000000000", "title": "TROUBLESHOOTING:HAIER:WM.959.E4:TITLE"},
]


def error_sensor(raw: str) -> HonSensorEntity:
    """The washer's error sensor for an errors attribute with this text."""
    attribute = HonAttribute(raw)
    appliance = device(errors=attribute.value)
    appliance.attributes = {"parameters": {"errors": attribute}}
    appliance.errors = decode_errors(raw, TROUBLESHOOTING)
    sensor_description = description(HonSensorEntityDescription, "errors")
    return entity(HonSensorEntity, appliance, sensor_description)


def test_error_sensor_without_error_keeps_the_reported_value() -> None:
    sensor = error_sensor("00")
    assert sensor.native_value == 0
    assert sensor.extra_state_attributes == {"codes": [], "raw_errors": "00"}


def test_error_sensor_shows_the_display_code() -> None:
    sensor = error_sensor("8000000000000")
    assert sensor.native_value == "E4"
    assert sensor.extra_state_attributes == {
        "codes": ["E4"],
        "raw_errors": "8000000000000",
    }


def test_error_sensor_joins_several_errors() -> None:
    sensor = error_sensor("8000000000008")
    assert sensor.native_value == "F7, E4"
    assert sensor.extra_state_attributes == {
        "codes": ["F7", "E4"],
        "raw_errors": "8000000000008",
    }


def test_error_sensor_names_a_bit_without_entry() -> None:
    sensor = error_sensor("8000000000010")
    assert sensor.native_value == "bit4, E4"
    assert sensor.extra_state_attributes == {
        "codes": ["bit4", "E4"],
        "raw_errors": "8000000000010",
    }


def test_error_sensor_raw_errors_is_the_attribute_text() -> None:
    # HonAttribute.value reads the hex bit field 3e8 as the float 300000000.0
    sensor = error_sensor("3e8")
    assert sensor.extra_state_attributes["raw_errors"] == "3e8"


ERROR_PROFILES = [
    profile
    for profile, descriptions in SENSORS.items()
    if any(description.key == "errors" for description in descriptions)
]


@pytest.mark.parametrize("profile", ERROR_PROFILES)
def test_every_error_sensor_decodes_the_errors(profile: str) -> None:
    for sensor_description in SENSORS[profile]:
        if sensor_description.key == "errors":
            assert isinstance(sensor_description, HonSensorEntityDescription)
            assert sensor_description.value_fn is error_value
            assert sensor_description.attributes_fn is error_attributes


@pytest.mark.parametrize(
    ("level", "expected"), [(0, "no_dry"), ("11", "no_dry"), (6, None), ("6", None)]
)
def test_reported_dry_level(level: int | str, expected: str | None) -> None:
    dry_level = next(item for item in SENSORS["WD"] if item.key == "dryLevel")
    sensor = entity(HonSensorEntity, device(dryLevel=level), dry_level)
    assert sensor.native_value == expected
