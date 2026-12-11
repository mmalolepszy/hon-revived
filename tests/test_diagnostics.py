"""Tests for the diagnostics platform: redaction and maintenance payload."""

from __future__ import annotations

# pytest fixtures are injected by parameter name
# pylint: disable=redefined-outer-name

import json
from datetime import datetime
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from custom_components.hon.const import CONF_REFRESH_TOKEN, DOMAIN
from custom_components.hon.diagnostics import (
    TO_REDACT,
    async_get_config_entry_diagnostics,
)
from tests.conftest import FakeHon, make_appliance
from tests.wine_cellar_data import APPLIANCE, FakeApi

REDACTED = "**REDACTED**"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_SENSITIVE_APPLIANCE: dict[str, Any] = {
    **APPLIANCE,
    "serialNumber": "SN123456789",
    "nickName": "My Cellar",
    "brand": "FakeBrand",
    "modelName": "FakeModel",
}


async def _diag(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    maintenance_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Call diagnostics; optionally inject maintenance data into every appliance."""
    result = await async_get_config_entry_diagnostics(hass, entry)
    if maintenance_data is not None:
        # Inject via update_maintenance so maintenance_read_at is also set
        runtime = hass.data[DOMAIN][entry.unique_id]
        for device in runtime["hon"].appliances:
            device.update_maintenance(maintenance_data)
        result = await async_get_config_entry_diagnostics(hass, entry)
    return result


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
async def setup_sensitive(hass: HomeAssistant) -> MockConfigEntry:
    """Config entry with email, password, refresh token; appliance has serial+nick."""
    api = FakeApi(appliance=_SENSITIVE_APPLIANCE)
    appliances = [
        await make_appliance(api, zone=1),
        await make_appliance(api, zone=2),
        await make_appliance(api),
    ]
    hon = FakeHon(appliances, api)
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="user@example.invalid",
        data={
            CONF_EMAIL: "user@example.invalid",
            CONF_PASSWORD: "s3cr3t",
            CONF_REFRESH_TOKEN: "tok_refresh_xyz",
        },
    )
    entry.add_to_hass(hass)
    with patch("custom_components.hon.Hon", lambda **_: hon):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry


# ---------------------------------------------------------------------------
# Tests: redaction
# ---------------------------------------------------------------------------


async def test_email_is_redacted(
    hass: HomeAssistant, setup_sensitive: MockConfigEntry
) -> None:
    diag = await async_get_config_entry_diagnostics(hass, setup_sensitive)
    assert diag["entry"]["data"][CONF_EMAIL] == REDACTED


async def test_password_is_redacted(
    hass: HomeAssistant, setup_sensitive: MockConfigEntry
) -> None:
    diag = await async_get_config_entry_diagnostics(hass, setup_sensitive)
    assert diag["entry"]["data"][CONF_PASSWORD] == REDACTED


async def test_refresh_token_is_redacted(
    hass: HomeAssistant, setup_sensitive: MockConfigEntry
) -> None:
    diag = await async_get_config_entry_diagnostics(hass, setup_sensitive)
    assert diag["entry"]["data"][CONF_REFRESH_TOKEN] == REDACTED


async def test_mac_in_info_is_redacted(
    hass: HomeAssistant, setup_sensitive: MockConfigEntry
) -> None:
    diag = await async_get_config_entry_diagnostics(hass, setup_sensitive)
    for appliance in diag["appliances"]:
        assert appliance["info"].get("macAddress") == REDACTED, (
            "macAddress must be redacted in info"
        )


async def test_serial_in_info_is_redacted(
    hass: HomeAssistant, setup_sensitive: MockConfigEntry
) -> None:
    diag = await async_get_config_entry_diagnostics(hass, setup_sensitive)
    for appliance in diag["appliances"]:
        assert appliance["info"].get("serialNumber") == REDACTED, (
            "serialNumber must be redacted in info"
        )


async def test_nick_name_in_info_is_redacted(
    hass: HomeAssistant, setup_sensitive: MockConfigEntry
) -> None:
    diag = await async_get_config_entry_diagnostics(hass, setup_sensitive)
    for appliance in diag["appliances"]:
        assert appliance["info"].get("nickName") == REDACTED, (
            "nickName must be redacted in info"
        )


async def test_mac_address_pattern_in_string_is_masked(
    hass: HomeAssistant, setup_sensitive: MockConfigEntry
) -> None:
    """MAC-shaped strings embedded inside other values must also be masked."""
    diag = await async_get_config_entry_diagnostics(hass, setup_sensitive)
    text = json.dumps(diag)
    # The raw MAC "aa-bb-cc-dd-ee-ff" must not appear in the output
    assert "aa-bb-cc-dd-ee-ff" not in text
    assert "SN123456789" not in text


# ---------------------------------------------------------------------------
# Tests: maintenance data appears
# ---------------------------------------------------------------------------


async def test_maintenance_dict_present(
    hass: HomeAssistant, setup_sensitive: MockConfigEntry
) -> None:
    """maintenance key is always present (empty dict when nothing loaded)."""
    diag = await async_get_config_entry_diagnostics(hass, setup_sensitive)
    for appliance in diag["appliances"]:
        assert "maintenance" in appliance


async def test_maintenance_read_at_present(
    hass: HomeAssistant, setup_sensitive: MockConfigEntry
) -> None:
    """maintenance_read_at is set after load_statistics (called in make_appliance)."""
    diag = await async_get_config_entry_diagnostics(hass, setup_sensitive)
    for appliance in diag["appliances"]:
        assert "maintenance_read_at" in appliance
        # pyhon sets it in load_statistics; must be an ISO string or None
        value = appliance["maintenance_read_at"]
        assert value is None or isinstance(value, str)


async def test_maintenance_data_survives_redaction(
    hass: HomeAssistant, setup_sensitive: MockConfigEntry
) -> None:
    """Non-sensitive maintenance values are not erased."""
    maintenance_payload: dict[str, Any] = {
        "filterCleaning": {"tot": 15, "count": 3, "remaining": 12, "percentage": 20},
        "tabs": 8,
    }
    diag = await _diag(hass, setup_sensitive, maintenance_payload)
    for appliance in diag["appliances"]:
        m = appliance["maintenance"]
        assert m.get("tabs") == 8
        fc = m.get("filterCleaning", {})
        assert fc.get("remaining") == 12


async def test_maintenance_read_at_is_isoformat(
    hass: HomeAssistant, setup_sensitive: MockConfigEntry
) -> None:
    """After injecting maintenance, read_at must be an ISO-8601 string."""
    diag = await _diag(hass, setup_sensitive, {"tabs": 5})
    for appliance in diag["appliances"]:
        value = appliance["maintenance_read_at"]
        assert isinstance(value, str)
        # Must parse without error
        datetime.fromisoformat(value)


# ---------------------------------------------------------------------------
# Tests: structure
# ---------------------------------------------------------------------------


async def test_appliance_type_present(
    hass: HomeAssistant, setup_sensitive: MockConfigEntry
) -> None:
    diag = await async_get_config_entry_diagnostics(hass, setup_sensitive)
    for appliance in diag["appliances"]:
        assert appliance.get("appliance_type") == "WC"


async def test_to_redact_set_covers_known_secrets() -> None:
    """Smoke-check that known sensitive keys are in TO_REDACT."""
    for key in (
        CONF_EMAIL,
        CONF_PASSWORD,
        CONF_REFRESH_TOKEN,
        "macAddress",
        "serialNumber",
        "nickName",
        "mobileId",
        "userId",
    ):
        assert key in TO_REDACT, f"{key!r} missing from TO_REDACT"
