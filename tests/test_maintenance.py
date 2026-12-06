from datetime import timedelta
from types import SimpleNamespace
from typing import Any

from homeassistant.helpers.entity import EntityCategory
from homeassistant.util import dt as dt_util

from custom_components.hon import maintenance
from custom_components.hon.const import DOMAIN
from custom_components.hon.sensor import HonSensorEntity, async_setup_entry
from custom_components.hon.sensor_descriptions import MAINTENANCE_SENSORS

# Shapes as in hon-test-data maintenance.json (dw_524, td_144, ref_1454)
DW = {
    "filterCleaning": {"tot": 15, "count": 671, "remaining": -656, "percentage": 4473},
    "drawerCleaning": {"tot": 100, "count": 71, "remaining": 29, "percentage": 71},
    "drumCleaning": {"tot": 100, "count": 71, "remaining": 29, "percentage": 71},
    "sprayArmsCleaning": {"tot": 100, "count": 71, "remaining": 29, "percentage": 71},
    "tabs": 12,
    "lastCheckup": "2026-11-20T18:30:00.0Z",
}
TD = {
    "filterCleaning": {"tot": 15, "count": 0, "remaining": 15, "percentage": 0},
    "sprayArmsCleaning": 0,
    "lastCheckup": None,
}
REF = {
    "waterFilter": {
        "lastReplacement": "2026-01-01T00:00:00.0Z",
        "remainingDays": 40,
        "totalDays": 180,
        "percentage": 78,
    },
}


def device(data: dict[str, Any], read_days_ago: int = 0, kind: str = "DW") -> Any:
    return SimpleNamespace(
        unique_id="test",
        appliance_type=kind,
        info={},
        zone=0,
        maintenance=data,
        maintenance_read_at=dt_util.utcnow() - timedelta(days=read_days_ago),
        get=lambda key, default=None: default,
        available_settings=[],
        settings={},
    )


async def sensors(appliance: Any) -> dict[str, HonSensorEntity]:
    hass = SimpleNamespace(
        data={
            DOMAIN: {
                "test": {
                    "coordinator": None,
                    "hon": SimpleNamespace(appliances=[appliance]),
                }
            }
        }
    )
    added: list[HonSensorEntity] = []
    await async_setup_entry(
        hass,  # type: ignore[arg-type]
        SimpleNamespace(unique_id="test"),  # type: ignore[arg-type]
        added.extend,  # type: ignore[arg-type]
    )
    return {entity.entity_description.key: entity for entity in added}


async def test_dishwasher_gets_its_maintenance_sensors() -> None:
    found = await sensors(device(DW))
    assert set(found) == {
        "maintenance.filterCleaning",
        "maintenance.drawerCleaning",
        "maintenance.drumCleaning",
        "maintenance.sprayArmsCleaning",
        "maintenance.tabs",
        "maintenance.lastCheckup",
    }
    assert found["maintenance.filterCleaning"].native_value == -656
    assert found["maintenance.filterCleaning"].extra_state_attributes == {
        "tot": 15,
        "count": 671,
        "percentage": 4473,
    }
    assert found["maintenance.tabs"].native_value == 12
    assert found["maintenance.lastCheckup"].native_value == dt_util.parse_datetime(
        "2026-11-20T18:30:00Z"
    )
    assert {sensor.entity_category for sensor in found.values()} == {
        EntityCategory.DIAGNOSTIC
    }
    assert {sensor.state_class for sensor in found.values()} == {None}


async def test_dryer_skips_spray_arms_number_and_empty_check_up() -> None:
    found = await sensors(device(TD, kind="TD"))
    assert set(found) == {"maintenance.filterCleaning", "maintenance.lastCheckup"}
    assert found["maintenance.lastCheckup"].native_value is None


async def test_appliance_without_maintenance_data_gets_none() -> None:
    assert not await sensors(device({}, kind="AC"))


def test_water_filter_days_count_down_from_the_read() -> None:
    assert maintenance.water_filter_days(device(REF, read_days_ago=0)) == 40
    assert maintenance.water_filter_days(device(REF, read_days_ago=3)) == 37
    assert maintenance.water_filter_days(device(REF, read_days_ago=50)) == -10


def test_every_maintenance_sensor_has_a_translation_key() -> None:
    keys = [description.translation_key for description in MAINTENANCE_SENSORS]
    assert all(keys) and len(set(keys)) == len(keys)
