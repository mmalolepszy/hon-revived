from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant.common import async_mock_service

from custom_components.hon import ISSUE_RESTART_REQUIRED
from custom_components.hon.const import DOMAIN
from custom_components.hon.repairs import async_create_fix_flow


async def test_restart_required_fix_flow_restarts_after_confirm(
    hass: HomeAssistant,
) -> None:
    restarts = async_mock_service(hass, "homeassistant", "restart")
    flow = await async_create_fix_flow(hass, ISSUE_RESTART_REQUIRED, None)
    flow.hass = hass
    flow.handler = DOMAIN
    flow.context = {"issue_id": ISSUE_RESTART_REQUIRED}

    result = await flow.async_step_init()
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "confirm"
    assert not restarts

    result = await flow.async_step_confirm({})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert len(restarts) == 1
