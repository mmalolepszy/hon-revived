from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from pyhon.appliance import HonAppliance
from pyhon.parameter.base import HonParameter
from pyhon.parameter.fixed import HonParameterFixed
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.translation import async_get_translations
from pytest_homeassistant.common import MockConfigEntry

from custom_components.hon.appliances.wm import detergent_dose_percent
from custom_components.hon.const import DOMAIN
from custom_components.hon.sensor import HonConfigSensorEntity
from custom_components.hon.sensor_descriptions import SENSORS
from tests.conftest import FakeHon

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


@pytest.mark.parametrize(
    ("appliance_type", "language", "title", "program"),
    [
        ("WM", "it", "Programma più usato", "Eco 40-60"),
        ("WD", "en", "Most used program", "Eco 40-60"),
    ],
)
async def test_most_used_program_from_startup_statistics(
    hass: HomeAssistant, appliance_type: str, language: str, title: str, program: str
) -> None:
    rows = [
        (None, 42, 0),
        ("COTTONS", None, 1),
        ("PROGRAMS.WM_WD.undefined", 12, 0),
        ("COTTONS", 7, 1),
        ("PROGRAMS.WM_WD.ECO_40_60_NEW_ENERGY_LABEL", 6, 2),
        ("PROGRAMS.WM_WD.IOT_DRY_RAPID_60_MIN_DELICATES", 5, 17),
        ("PROGRAMS.WM_WD.LOW_DRY", 4, 17),
        ("PROGRAMS.WD.ECO_40_60_NEW_ENERGY_LABEL", 3, 2),
        ("PROGRAMS.WM_WD.DRAIN_SPIN", 3, 3),
        ("CARE_14", 2, 4),
    ]
    api = SimpleNamespace(
        load_statistics=AsyncMock(
            return_value={
                "mostUsedPrograms": [
                    {
                        "programName": name,
                        "count": count,
                        "prCode": code,
                        "prPosition": 14,
                    }
                    for name, count, code in rows
                ],
                "programsCounter": 167,
            }
        ),
        load_maintenance=AsyncMock(return_value={}),
    )
    appliance = HonAppliance(
        api,
        {
            "applianceTypeName": appliance_type,
            "brand": "haier",
            "macAddress": "00-00-00-00-00-01",
            "nickName": "Washer",
        },
    )
    await appliance.load_statistics()

    hass.config.language = language
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="test@example.invalid",
        data={CONF_EMAIL: "test@example.invalid", CONF_PASSWORD: "x"},
    )
    entry.add_to_hass(hass)
    hon = FakeHon([appliance])
    with patch("custom_components.hon.Hon", return_value=hon):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{appliance.unique_id}statistics.mostUsedPrograms"
    )
    assert entity_id is not None
    registered = registry.async_get(entity_id)
    assert registered is not None
    assert registered.translation_key == "programs_wm"
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == "eco_40_60_new_energy_label"
    assert state.attributes["friendly_name"] == f"Washer {title}"
    assert state.attributes["ranking"] == [
        {"program": "eco_40_60_new_energy_label", "count": 9},
        {"program": "cottons", "count": 7},
        {"program": "iot_dry_rapid_60_min_delicates", "count": 5},
        {"program": "low_dry", "count": 4},
        {"program": "drain_spin", "count": 3},
    ]
    translations = await async_get_translations(hass, language, "entity", {DOMAIN})
    assert (
        translations[f"component.hon.entity.sensor.programs_wm.state.{state.state}"]
        == program
    )
    api.load_statistics.assert_awaited_once_with(appliance)
    api.load_maintenance.assert_awaited_once_with(appliance)
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("rows", [[], [{"programName": "undefined", "count": 2}], 0])
def test_unusable_program_statistics_skip_sensor(rows: object) -> None:
    description = next(
        d for d in SENSORS["WM"] if d.key == "statistics.mostUsedPrograms"
    )
    assert description.exists_fn is not None
    assert not description.exists_fn({"statistics.mostUsedPrograms": rows})
