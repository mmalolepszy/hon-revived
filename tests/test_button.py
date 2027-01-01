from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.exceptions import HomeAssistantError
from pyhon.exceptions import ApiError

from custom_components.hon.button import (
    HonResetCounterButtonEntity,
    async_setup_entry,
)
from custom_components.hon.const import DOMAIN


def device(**extra: Any) -> Any:
    return SimpleNamespace(
        unique_id="test", appliance_type="WD", commands={}, settings={}, **extra
    )


async def reset_buttons(appliance: Any) -> dict[str, HonResetCounterButtonEntity]:
    hon = SimpleNamespace(appliances=[appliance])
    hass = SimpleNamespace(
        data={DOMAIN: {"test": {"coordinator": MagicMock(), "hon": hon}}}
    )
    added: list[Any] = []
    await async_setup_entry(
        hass,  # type: ignore[arg-type]
        SimpleNamespace(unique_id="test"),  # type: ignore[arg-type]
        added.extend,  # type: ignore[arg-type]
    )
    return {
        entity.entity_description.key: entity
        for entity in added
        if isinstance(entity, HonResetCounterButtonEntity)
    }


async def test_button_for_each_resettable_counter() -> None:
    found = await reset_buttons(
        device(resettable_counters=["drawerCleaning", "filterCleaning"])
    )
    assert set(found) == {
        "maintenance.drawerCleaning.reset",
        "maintenance.filterCleaning.reset",
    }


async def test_no_button_without_library_support() -> None:
    assert not await reset_buttons(device())


async def test_press_resets_the_counter() -> None:
    reset = AsyncMock()
    appliance = device(
        resettable_counters=["drawerCleaning"], reset_maintenance_counter=reset
    )
    (button,) = (await reset_buttons(appliance)).values()
    await button.async_press()
    reset.assert_awaited_once_with("drawerCleaning")


async def test_press_reports_a_refused_reset() -> None:
    appliance = device(
        resettable_counters=["drawerCleaning"],
        reset_maintenance_counter=AsyncMock(side_effect=ApiError("HTTP 500")),
    )
    (button,) = (await reset_buttons(appliance)).values()
    with pytest.raises(HomeAssistantError):
        await button.async_press()
