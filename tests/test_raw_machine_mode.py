"""The machine-mode sensors expose the cached provider code."""

# pylint: disable=protected-access

import logging
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import pytest
from homeassistant import loader
from homeassistant.bootstrap import async_load_base_functionality
from homeassistant.config_entries import ConfigEntries
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_component import EntityComponent

from custom_components.hon.const import DOMAIN
from custom_components.hon.sensor import HonSensorEntity
from custom_components.hon.sensor_descriptions import SENSORS


def make_sensor(profile, data):
    device = SimpleNamespace(
        unique_id="device",
        appliance_type=profile,
        get=data.get,
        nick_name="washer",
        model_name="test",
        model_id="test",
    )
    coordinator = SimpleNamespace(
        last_update_success=True, async_add_listener=Mock(return_value=lambda: None)
    )
    hass = SimpleNamespace(
        data={DOMAIN: {"entry": {"coordinator": coordinator, "hon": None}}}
    )
    description = next(item for item in SENSORS[profile] if item.key == "machMode")
    return HonSensorEntity(
        hass, SimpleNamespace(unique_id="entry"), device, description
    ), coordinator


@pytest.mark.parametrize("profile", ["WM", "WD", "TD", "DW", "AC", "HO"])
def test_machine_mode_attribute_on_existing_profiles(profile):
    entity, _ = make_sensor(profile, {"machMode": 7})
    assert entity.extra_state_attributes == {"raw_machine_mode": 7}


class NativePublicationTests(unittest.IsolatedAsyncioTestCase):
    async def test_raw_code_updates_when_the_mapped_state_stays_the_same(self):
        data = {"machMode": 7}
        entity, coordinator = make_sensor("WM", data)
        with TemporaryDirectory() as directory:
            hass = HomeAssistant(directory)
            hass.data[DOMAIN] = {"entry": {"coordinator": coordinator, "hon": None}}
            hass.config.skip_pip = True
            hass.config_entries = ConfigEntries(hass, {})
            loader.async_setup(hass)
            self.assertTrue(await async_load_base_functionality(hass))
            component = EntityComponent(logging.getLogger(__name__), "sensor", hass)
            await component.async_add_entities([entity])
            state = hass.states.get(entity.entity_id)
            self.assertEqual(state.state, "ready")
            self.assertEqual(state.attributes["raw_machine_mode"], 7)

            data["machMode"] = 1
            entity._handle_coordinator_update()
            await hass.async_block_till_done()
            state = hass.states.get(entity.entity_id)
            self.assertEqual(state.state, "ready")
            self.assertEqual(state.attributes["raw_machine_mode"], 1)
            await entity.async_remove()
            await hass.async_stop(force=True)
