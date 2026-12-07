"""Diagnostics for Haier hOn: what pyhon loaded per appliance, secrets redacted."""

from __future__ import annotations

import re
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from pyhon.appliance import HonAppliance

from .const import CONF_REFRESH_TOKEN, DOMAIN

REDACTED = "**REDACTED**"
TO_REDACT: set[str] = {
    CONF_EMAIL,
    CONF_PASSWORD,
    CONF_REFRESH_TOKEN,
    "access_token",
    "accessToken",
    "id_token",
    "idToken",
    "cognitoToken",
    "token",
    "tokenSigned",
    "unique_id",
    "macAddress",
    "mac",
    "serialNumber",
    "serial",
    "code",
    "coords",
    "lat",
    "lng",
    "latitude",
    "longitude",
    "PK",
    "SK",
    "SK_Secondary",
    "id",
    "applianceId",
    "eepromId",
    "mobileId",
    "nickName",
    "topics",
    "userId",
}

_MAC_RE = re.compile(r"[0-9A-Fa-f]{2}([-:])[0-9A-Fa-f]{2}(\1[0-9A-Fa-f]{2}){4}")


def _plain(value: Any) -> Any:
    """JSON-safe copy; pyhon attribute objects become their values, MACs are masked."""
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_plain(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return _MAC_RE.sub(REDACTED, value) if isinstance(value, str) else value
    if hasattr(value, "value"):
        return _plain(value.value)
    return _MAC_RE.sub(REDACTED, str(value))


def _brand(device: HonAppliance) -> str:
    """Return brand, guarding against pyhon raising IndexError for empty brand."""
    try:
        return device.brand
    except (IndexError, AttributeError):
        return ""


def _settings(device: HonAppliance) -> dict[str, Any]:
    try:
        return {
            name: _plain(setting.value) for name, setting in device.settings.items()
        }
    except Exception as error:  # pylint: disable=broad-except
        return {"error": str(error)}


def _appliance_diag(device: HonAppliance) -> dict[str, Any]:
    read_at = device.maintenance_read_at
    data: dict[str, Any] = {
        "appliance_type": device.appliance_type,
        "model_name": device.model_name,
        "brand": _brand(device),
        "model_id": device.model_id,
        "zone": device.zone,
        "connection": device.connection,
        "info": _plain(device.info),
        "attributes": _plain(device.attributes),
        "settings": _settings(device),
        "maintenance": _plain(device.maintenance),
        "maintenance_read_at": read_at.isoformat() if read_at is not None else None,
    }
    return async_redact_data(data, TO_REDACT)


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry (no cloud requests)."""
    runtime = hass.data.get(DOMAIN, {}).get(entry.unique_id, {})
    appliances: list[HonAppliance] = (
        runtime["hon"].appliances if "hon" in runtime else []
    )
    return {
        "entry": {
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "appliances": [_appliance_diag(device) for device in appliances],
    }
