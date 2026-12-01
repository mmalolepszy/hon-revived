"""The program and phase sensors expose the cached provider codes."""

# pylint: disable=protected-access

from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.hon.const import DOMAIN
from custom_components.hon.sensor import HonSensorEntity
from custom_components.hon.sensor_descriptions import SENSORS


def make_sensor(profile: str, key: str, data: dict[str, Any]) -> HonSensorEntity:
    device = SimpleNamespace(
        unique_id="device",
        get=data.get,
        settings={"startProgram.program": SimpleNamespace(values=["cotton"])},
    )
    hass = SimpleNamespace(data={DOMAIN: {"entry": {"coordinator": None, "hon": None}}})
    description = next(item for item in SENSORS[profile] if item.key == key)
    return HonSensorEntity(
        hass, SimpleNamespace(unique_id="entry"), device, description
    )


@pytest.mark.parametrize("profile", ["WM", "WD", "TD", "OV", "IH", "DW", "WC"])
def test_program_code_updates_independently_of_program_name(profile: str) -> None:
    data: dict[str, Any] = {"programName": "cotton", "prCode": 0}
    sensor = make_sensor(profile, "programName", data)
    assert sensor.native_value == "cotton"
    assert sensor.unique_id == "deviceprogramName"
    assert sensor.extra_state_attributes == {"raw_program_code": 0}

    data["prCode"] = 225
    sensor._handle_coordinator_update(False)
    assert sensor.native_value == "cotton"
    assert sensor.extra_state_attributes == {"raw_program_code": 225}


@pytest.mark.parametrize(
    ("profile", "first_state", "updated_state"),
    [
        ("WM", "washing", "washing"),
        ("WD", "washing", "washing"),
        ("TD", "heat_stroke", "drying"),
        ("DW", "prewash", "washing"),
    ],
)
def test_phase_code_and_mapped_state_on_update(
    profile: str, first_state: str, updated_state: str
) -> None:
    data = {"prPhase": 1}
    sensor = make_sensor(profile, "prPhase", data)
    assert sensor.native_value == first_state
    assert sensor.unique_id == "deviceprPhase"
    assert sensor.extra_state_attributes == {"raw_program_phase": 1}

    data["prPhase"] = 2
    sensor._handle_coordinator_update(False)
    assert sensor.native_value == updated_state
    assert sensor.extra_state_attributes == {"raw_program_phase": 2}


def test_air_conditioner_program_has_no_raw_code() -> None:
    sensor = make_sensor("AC", "programName", {"programName": "cotton", "prCode": 1})
    assert sensor.native_value == "cotton"
    assert sensor.entity_description.attributes_fn is None
    assert sensor.extra_state_attributes is None
