"""Two-zone wine cellar devices: a base device plus one child device per zone.

pyhon's zone devices read ``device.get(key + "Z<zone>")``, which a cellar's
zone 1 (``temp``, ``tempSel``, ``prCode`` without suffix) does not match, so
zone entities read the zone's reported parameters directly.
"""

from __future__ import annotations

# pytest fixtures are injected by parameter name
# pylint: disable=redefined-outer-name

from typing import AsyncGenerator
from unittest.mock import patch

import pytest
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.hon.const import DOMAIN
from tests.conftest import FakeHon, climate_id, entity_id, zone_entity_id
from tests.wine_cellar_data import APPLIANCE, STATE, FakeApi

MAC = APPLIANCE["macAddress"]

# What a WC666 reports, zone 1 without suffix (but humidityZ1)
CELLAR_STATE = {
    **STATE,
    "temp": "16.4",
    "tempZ2": "7.6",
    "humidityZ1": "72",
    "humidityZ2": "65",
    "tempEnv": "21.5",
    "errors": "00",
}


@pytest.fixture
async def api() -> FakeApi:
    return FakeApi(state=CELLAR_STATE)


def _entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="test@example.invalid",
        data={CONF_EMAIL: "test@example.invalid", CONF_PASSWORD: "x"},
    )
    entry.add_to_hass(hass)
    return entry


async def _setup(hass: HomeAssistant, entry: MockConfigEntry, hon: FakeHon) -> None:
    with patch("custom_components.hon.Hon", lambda **_: hon):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()


@pytest.fixture
async def upgraded(
    hass: HomeAssistant, hon: FakeHon
) -> AsyncGenerator[MockConfigEntry, None]:
    """Set up over the registry of the earlier layout: three plain devices,
    zone entities on the base device and both climates on every device."""
    entry = _entry(hass)
    devices = dr.async_get(hass)
    entities = er.async_get(hass)
    for suffix in ("", "_z1", "_z2"):
        device = devices.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, f"{MAC}{suffix}")},
            name=f"Wine Cellar{suffix}",
        )
        for key in ("settings.tempSel", "settings.tempSelZ2"):
            entities.async_get_or_create(
                "climate",
                DOMAIN,
                f"{MAC}{suffix}{key}",
                config_entry=entry,
                device_id=device.id,
            )
    for key in ("temp", "tempSel", "tempZ2", "humidityZ1", "programName"):
        entities.async_get_or_create(
            "sensor", DOMAIN, f"{MAC}{key}", config_entry=entry
        )
    entities.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{MAC}_z2temp",
        config_entry=entry,
        suggested_object_id="lower_zone_temperature",
    )
    # As after a restart: the old devices are stored, not registered this run
    devices.async_config_entry_unloaded(entry.entry_id)
    await _setup(hass, entry, hon)
    yield entry
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


def _state(hass: HomeAssistant, entity: str) -> str:
    state = hass.states.get(entity)
    assert state, entity
    return state.state


async def test_zone_devices_read_their_zone(hass: HomeAssistant, setup) -> None:
    for zone, temp, target, humidity, program in (
        (1, "16.4", "16.1", "72", "red"),
        (2, "7.6", "7.8", "65", "sparkling"),
    ):
        for key, expected in (
            ("temp", temp),
            ("tempSel", target),
            ("humidity", humidity),
            ("prCode", program),
        ):
            sensor = zone_entity_id(hass, "sensor", zone, key)
            assert _state(hass, sensor) == expected, sensor
    zone_1 = hass.states.get(climate_id(hass, "settings.tempSel"))
    zone_2 = hass.states.get(climate_id(hass, "settings.tempSelZ2"))
    assert zone_1.attributes["current_temperature"] == 16.4
    assert zone_2.attributes["current_temperature"] == 7.6


async def test_each_device_gets_its_own_entities(hass: HomeAssistant, setup) -> None:
    entities = er.async_get(hass)
    by_device: dict[str, set[str]] = {}
    for entry in er.async_entries_for_config_entry(entities, setup.entry_id):
        if entry.domain == "button":
            continue
        device = entry.unique_id.removeprefix(MAC)
        zone = device[:3] if device.startswith("_z") else ""
        by_device.setdefault(zone, set()).add(
            f"{entry.domain}.{device.removeprefix(zone)}"
        )
    assert by_device == {
        # Light, sabbath and maintenance stay on the base device
        "": {
            "binary_sensor.carbonFilter.due",
            "light.settings.lightStatus",
            "sensor.carbonFilter.age",
            "sensor.carbonFilter.lastReplacement",
            "sensor.errors",
            "sensor.lastCheckUp",
            "sensor.tempEnv",
            "switch.sabbathStatus",
        },
        "_z1": {
            "climate.settings.tempSel",
            "sensor.temp",
            "sensor.tempSel",
            "sensor.humidity",
            "sensor.prCode",
        },
        "_z2": {
            "climate.settings.tempSelZ2",
            "sensor.temp",
            "sensor.tempSel",
            "sensor.humidity",
            "sensor.prCode",
        },
    }
    assert _state(hass, entity_id(hass, "sensor", "tempEnv")) == "21.5"


async def test_zone_devices_are_children_of_the_base(
    hass: HomeAssistant, setup
) -> None:
    devices = dr.async_get(hass)
    base = devices.async_get_device_by_identifier((DOMAIN, MAC), setup.entry_id)
    assert base
    children = dr.async_entries_for_parent_device(devices, base.id)
    assert {next(iter(c.identifiers))[1] for c in children} == {
        f"{MAC}_z1",
        f"{MAC}_z2",
    }


async def test_upgrade_converts_devices_and_removes_stale_entities(
    hass: HomeAssistant, upgraded
) -> None:
    devices = dr.async_get(hass)
    entities = er.async_get(hass)
    base = devices.async_get_device_by_identifier((DOMAIN, MAC), upgraded.entry_id)
    assert base
    # The existing zone devices became child devices of the base device
    children = dr.async_entries_for_parent_device(devices, base.id)
    assert {next(iter(c.identifiers))[1] for c in children} == {
        f"{MAC}_z1",
        f"{MAC}_z2",
    }
    unique_ids = {
        e.unique_id
        for e in er.async_entries_for_config_entry(entities, upgraded.entry_id)
        if e.domain != "button"
    }
    # Gone: zone entities of the base device, the other zone's climate
    for stale in (
        "settings.tempSel",
        "settings.tempSelZ2",
        "temp",
        "tempSel",
        "tempZ2",
        "humidityZ1",
        "programName",
        "_z1settings.tempSelZ2",
        "_z2settings.tempSel",
    ):
        assert f"{MAC}{stale}" not in unique_ids, stale
    # Kept: entities that were already on the zone devices, entity IDs and all
    assert f"{MAC}_z1settings.tempSel" in unique_ids
    assert f"{MAC}_z2settings.tempSelZ2" in unique_ids
    assert zone_entity_id(hass, "sensor", 2, "temp") == "sensor.lower_zone_temperature"
    assert _state(hass, "sensor.lower_zone_temperature") == "7.6"


async def test_zone_devices_stay_devices_before_child_devices(
    hass: HomeAssistant, hon: FakeHon, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Home Assistant before 2026.9 has no child devices: three plain devices."""
    monkeypatch.setattr("custom_components.hon.entity.ChildDeviceInfo", None)
    entry = _entry(hass)
    await _setup(hass, entry, hon)
    devices = dr.async_get(hass)
    assert not list(dr.async_child_entries_for_config_entry(devices, entry.entry_id))
    for suffix in ("", "_z1", "_z2"):
        assert devices.async_get_device_by_identifier(
            (DOMAIN, f"{MAC}{suffix}"), entry.entry_id
        )
    assert hass.states.get(climate_id(hass, "settings.tempSelZ2"))
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
