from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.hon.binary_sensor import (
    BINARY_SENSORS,
    HonBinarySensorEntity,
    async_setup_entry,
)
from custom_components.hon.const import DOMAIN


def dryer_sensor(key: str, value: int) -> Any:
    description = next(item for item in BINARY_SENSORS["TD"] if item.key == key)
    hass = SimpleNamespace(data={DOMAIN: {"test": {"coordinator": None, "hon": None}}})
    device = SimpleNamespace(unique_id="test", get={key: value}.get)
    entry = SimpleNamespace(unique_id="test")
    return HonBinarySensorEntity(hass, entry, device, description)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("key", "value", "is_on"),
    [
        ("buzzerDisabled", 1, True),
        ("buzzerDisabled", 0, False),
        # Device class lock: on means unlocked
        ("lockStatus", 0, True),
        ("lockStatus", 1, False),
    ],
)
def test_dryer_buzzer_and_child_lock(key: str, value: int, is_on: bool) -> None:
    assert dryer_sensor(key, value).is_on is is_on


@pytest.mark.parametrize("key", ["buzzerDisabled", "lockStatus"])
def test_washer_dryer_has_no_duplicates(key: str) -> None:
    assert [item.key for item in BINARY_SENSORS["WD"]].count(key) == 1


@pytest.mark.parametrize(
    ("settings", "created"),
    [(["startProgram.nightWashStatus"], ["nightWashStatus"]), ([], [])],
)
async def test_option_status_needs_the_option_in_a_program(
    settings: list[str], created: list[str]
) -> None:
    device = SimpleNamespace(
        unique_id="test",
        appliance_type="WM",
        get={"nightWashStatus": 0, "silentMode": 0}.get,
        available_settings=settings,
    )
    hon = SimpleNamespace(appliances=[device])
    hass = SimpleNamespace(data={DOMAIN: {"test": {"coordinator": None, "hon": hon}}})
    entities: list[HonBinarySensorEntity] = []
    entry = SimpleNamespace(unique_id="test")
    await async_setup_entry(hass, entry, entities.extend)  # type: ignore[arg-type]
    assert [entity.entity_description.key for entity in entities] == created
