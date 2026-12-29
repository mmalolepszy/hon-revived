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
# Synthetic wine-cellar payload (fake MAC 00-00-00-00-00-01).
# remainingTime "-PT15981H20M32.23S" ≈ 665 days overdue at the cloud read time.
WC = {
    "carbonFilter": {
        "lastReplacement": "2024-01-05T10:00:00.000Z",
        "percentage": 282,
        "remainingTime": "-PT15981H20M32.23S",
    },
}


def device(
    data: dict[str, Any],
    read_days_ago: int = 0,
    kind: str = "DW",
    info: dict[str, Any] | None = None,
    zone: int = 0,
) -> Any:
    return SimpleNamespace(
        unique_id="test",
        appliance_type=kind,
        info=info if info is not None else {},
        zone=zone,
        maintenance=data,
        maintenance_read_at=dt_util.utcnow() - timedelta(days=read_days_ago),
        get=lambda key, default=None: default,
        available_settings=[],
        settings={},
        attributes={"parameters": {}},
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


# ---------------------------------------------------------------------------
# Carbon filter
# ---------------------------------------------------------------------------


async def test_wine_cellar_gets_carbon_filter_sensors() -> None:
    found = await sensors(device(WC, kind="WC"))
    assert "maintenance.carbonFilter" in found
    assert "maintenance.carbonFilter.lastReplacement" in found
    assert {sensor.entity_category for sensor in found.values()} == {
        EntityCategory.DIAGNOSTIC
    }
    assert {sensor.state_class for sensor in found.values()} == {None}
    # overdue at read time
    assert found["maintenance.carbonFilter"].native_value is not None
    assert found["maintenance.carbonFilter"].native_value < 0
    assert found[
        "maintenance.carbonFilter.lastReplacement"
    ].native_value == dt_util.parse_datetime("2024-01-05T10:00:00.000Z")


async def test_appliance_without_carbon_filter_gets_no_carbon_sensor() -> None:
    found = await sensors(device({}, kind="AC"))
    assert "maintenance.carbonFilter" not in found
    assert "maintenance.carbonFilter.lastReplacement" not in found


def test_carbon_filter_days_count_down_from_the_read() -> None:
    base = maintenance.carbon_filter_days(device(WC, read_days_ago=0))
    assert base is not None and base < 0  # overdue
    assert maintenance.carbon_filter_days(device(WC, read_days_ago=3)) == base - 3


def test_carbon_filter_days_negative_means_overdue() -> None:
    # "-PT24H" = 1 day overdue at read time; 2 days later = 3 days overdue
    d = device(
        {"carbonFilter": {"remainingTime": "-PT24H", "percentage": 110}},
        read_days_ago=2,
        kind="WC",
    )
    assert maintenance.carbon_filter_days(d) == -3


def test_carbon_filter_last_replaced_parses_datetime() -> None:
    result = maintenance.carbon_filter_last_replaced(device(WC))
    assert result == dt_util.parse_datetime("2024-01-05T10:00:00.000Z")


# ---------------------------------------------------------------------------
# Last check-up: wine cellar fallback from device.info
# ---------------------------------------------------------------------------


def test_last_checkup_falls_back_to_info_when_not_in_maintenance() -> None:
    info = {"lastCheckUp": "2024-02-15T12:00:00.000Z"}
    d = device({}, kind="WC", info=info)
    assert maintenance.has_last_checkup(d)
    assert maintenance.last_checkup(d) == dt_util.parse_datetime(
        "2024-02-15T12:00:00.000Z"
    )


async def test_last_checkup_sensor_created_from_info_fallback() -> None:
    info = {"lastCheckUp": "2024-02-15T12:00:00.000Z"}
    found = await sensors(device({}, kind="WC", info=info))
    assert "maintenance.lastCheckup" in found
    assert found["maintenance.lastCheckup"].native_value == dt_util.parse_datetime(
        "2024-02-15T12:00:00.000Z"
    )


def test_last_checkup_1970_placeholder_returns_none() -> None:
    d = device({"lastCheckup": "1970-01-01T00:00:00.0Z"})
    assert maintenance.last_checkup(d) is None


# ---------------------------------------------------------------------------
# Two-zone cellar: maintenance sensors on base device only
# ---------------------------------------------------------------------------

# Maintenance data for a two-zone cellar (synthetic, no real identifiers).
_WC_TWO_ZONE_MAINT = {
    "carbonFilter": {
        "lastReplacement": "2024-01-05T10:00:00.000Z",
        "percentage": 282,
        "remainingTime": "-PT15981H20M32.23S",
    },
    "lastCheckup": "2026-11-20T18:30:00.0Z",
}


async def test_two_zone_cellar_maintenance_on_base_not_zone_children() -> None:
    """MAINTENANCE_SENSORS must appear on the base device (zone 0) of a two-zone
    cellar and not on the zone 1 / zone 2 child devices."""
    two_zone_info = {"zone": "2"}

    # Base device (zone 0) must get carbon-filter + check-up sensors.
    base = device(_WC_TWO_ZONE_MAINT, kind="WC", info=two_zone_info, zone=0)
    base_sensors = await sensors(base)
    assert "maintenance.carbonFilter" in base_sensors, "carbon filter missing on base"
    assert "maintenance.carbonFilter.lastReplacement" in base_sensors
    assert "maintenance.lastCheckup" in base_sensors, "last check-up missing on base"

    # Zone 1 and zone 2 child devices must NOT get maintenance sensors.
    for zone_num in (1, 2):
        zone_dev = device(
            _WC_TWO_ZONE_MAINT, kind="WC", info=two_zone_info, zone=zone_num
        )
        zone_sensors = await sensors(zone_dev)
        assert "maintenance.carbonFilter" not in zone_sensors, (
            f"carbon filter on zone {zone_num}"
        )
        assert "maintenance.carbonFilter.lastReplacement" not in zone_sensors, (
            f"zone {zone_num}"
        )
        assert "maintenance.lastCheckup" not in zone_sensors, (
            f"last check-up on zone {zone_num}"
        )


# ---------------------------------------------------------------------------
# Duration parsing: dt_util.parse_duration behaviour
# ---------------------------------------------------------------------------


def test_duration_truncates_toward_zero_not_floor() -> None:
    """-PT15981H20M32.23S is 665.something days overdue.

    parse_duration returns timedelta(-666 days, ...) (floor), but we truncate
    toward zero so the caller sees -665, matching the old regex behaviour.
    At read_days_ago=0 the offset is not applied, so the raw truncated value is
    returned unchanged.
    """
    d = device(WC, read_days_ago=0, kind="WC")
    assert maintenance.carbon_filter_days(d) == -665


def test_duration_empty_string_returns_none() -> None:
    d = device(
        {"carbonFilter": {"remainingTime": "", "percentage": 0}},
        kind="WC",
    )
    assert maintenance.carbon_filter_days(d) is None


# ---------------------------------------------------------------------------
# Shared _parse_date helper: 1970 epoch in carbon_filter_last_replaced
# ---------------------------------------------------------------------------


def test_carbon_filter_last_replaced_1970_returns_none() -> None:
    """carbon_filter_last_replaced must treat year-1970 as a missing date."""
    d = device(
        {
            "carbonFilter": {
                "lastReplacement": "1970-01-01T00:00:00.000Z",
                "remainingTime": "P1D",
                "percentage": 0,
            }
        },
        kind="WC",
    )
    assert maintenance.carbon_filter_last_replaced(d) is None
