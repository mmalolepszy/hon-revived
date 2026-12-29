from types import SimpleNamespace

import pytest
from pyhon.parameter.base import HonParameter
from pyhon.parameter.fixed import HonParameterFixed
from homeassistant.const import PERCENTAGE

from custom_components.hon.appliances.wm import detergent_dose_percent
from custom_components.hon.const import DOMAIN
from custom_components.hon.sensor import HonConfigSensorEntity
from custom_components.hon.sensor_descriptions import SENSORS

DOSE_KEYS = ["startProgram.liquidDetergentDose", "startProgram.powderDetergentDose"]


def dose(level: str) -> HonParameterFixed:
    """A program's dose as in wm_960 (e.g. carpets: fixed 3)."""
    return HonParameterFixed(
        "liquidDetergentDose", {"typology": "fixed", "fixedValue": level}, "x"
    )


@pytest.mark.parametrize(
    ("level", "percent"), [("0", 0), ("1", 25), ("2", 50), ("3", 75), ("4", 100)]
)
def test_dose_level_is_a_quarter_of_the_maximum(level: str, percent: int) -> None:
    assert detergent_dose_percent(dose(level)) == percent


def test_program_without_dose_is_unknown() -> None:
    # What pyhon returns for a setting the selected program lacks (e.g. spin).
    assert detergent_dose_percent(HonParameter("", {}, "")) is None
    assert detergent_dose_percent(None) is None


def test_unknown_level_is_unknown() -> None:
    assert detergent_dose_percent(dose("5")) is None


@pytest.mark.parametrize("appliance_type", ["WM", "WD"])
@pytest.mark.parametrize("key", DOSE_KEYS)
def test_dose_sensor_shows_percent(appliance_type: str, key: str) -> None:
    description = next(d for d in SENSORS[appliance_type] if d.key == key)
    device = SimpleNamespace(unique_id="test", settings={key: dose("3")})
    hass = SimpleNamespace(data={DOMAIN: {"test": {"coordinator": None, "hon": None}}})
    sensor = HonConfigSensorEntity(
        hass, SimpleNamespace(unique_id="test"), device, description
    )
    assert sensor.native_value == 75
    assert sensor.native_unit_of_measurement == PERCENTAGE
