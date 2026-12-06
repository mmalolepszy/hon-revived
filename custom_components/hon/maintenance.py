"""Maintenance data of an appliance (cleaning counters, tablets, filters).

pyhon reads it from the hOn cloud at startup, after each finished cycle and
every 12 hours (``HonAppliance.maintenance``). Only read here, never requested.
"""

from collections.abc import Callable
from datetime import datetime
from typing import Any

from homeassistant.util import dt as dt_util
from pyhon.appliance import HonAppliance


def _counter_data(device: HonAppliance, key: str) -> dict[str, Any] | None:
    """A cycle counter: {"tot", "count", "remaining", "percentage"}."""
    data = device.maintenance.get(key)
    return data if isinstance(data, dict) and "remaining" in data else None


def has_counter(key: str) -> Callable[[HonAppliance], bool]:
    return lambda device: _counter_data(device, key) is not None


def counter_remaining(key: str) -> Callable[[HonAppliance], int | None]:
    """Cycles left until the cleaning (negative: overdue)."""

    def value(device: HonAppliance) -> int | None:
        if (data := _counter_data(device, key)) is None:
            return None
        return int(data["remaining"])

    return value


def counter_attributes(key: str) -> Callable[[HonAppliance], dict[str, Any]]:
    def attributes(device: HonAppliance) -> dict[str, Any]:
        data = _counter_data(device, key) or {}
        return {
            name: data[name] for name in ("tot", "count", "percentage") if name in data
        }

    return attributes


def has_tablets(device: HonAppliance) -> bool:
    return isinstance(device.maintenance.get("tabs"), int)


def tablets(device: HonAppliance) -> int | None:
    value = device.maintenance.get("tabs")
    return value if isinstance(value, int) else None


def has_last_checkup(device: HonAppliance) -> bool:
    return "lastCheckup" in device.maintenance


def last_checkup(device: HonAppliance) -> datetime | None:
    if not isinstance(value := device.maintenance.get("lastCheckup"), str):
        return None
    return dt_util.parse_datetime(value)


def _water_filter(device: HonAppliance) -> dict[str, Any] | None:
    data = device.maintenance.get("waterFilter")
    return data if isinstance(data, dict) and "remainingDays" in data else None


def has_water_filter(device: HonAppliance) -> bool:
    return _water_filter(device) is not None


def water_filter_days(device: HonAppliance) -> int | None:
    """Days left until the water filter replacement (negative: overdue).

    The cloud counts them at the time of the read; the days since then are
    taken off here, so the value stays right between reads.
    """
    if (data := _water_filter(device)) is None:
        return None
    days = int(data["remainingDays"])
    if (read_at := device.maintenance_read_at) is not None:
        days -= (dt_util.utcnow() - read_at).days
    return days
