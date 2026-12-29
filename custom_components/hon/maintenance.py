"""Maintenance data of an appliance (cleaning counters, tablets, filters).

pyhon reads it from the hOn cloud at startup, after each finished cycle and
every 12 hours (``HonAppliance.maintenance``). Only read here, never requested.
"""

from collections.abc import Callable
from datetime import datetime
from typing import Any

from homeassistant.util import dt as dt_util
from pyhon.appliance import HonAppliance


def _parse_duration_days(value: Any) -> int | None:
    """Parse an ISO 8601 duration string and return the number of whole days.

    Negative durations (e.g. ``-PT15981H20M32.23S``) return a negative int
    truncated toward zero (not floor-divided).
    Returns ``None`` when the value is missing, empty, or not a valid duration.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    td = dt_util.parse_duration(value)
    if td is None:
        return None
    return int(td.total_seconds() / 86400)


def _parse_date(value: Any) -> datetime | None:
    """Parse an ISO 8601 datetime, returning ``None`` for non-str, unparsable,
    or epoch / 1970 placeholder timestamps."""
    if not isinstance(value, str):
        return None
    parsed = dt_util.parse_datetime(value)
    return None if (parsed is None or parsed.year <= 1970) else parsed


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
    # Wine cellars report lastCheckUp in device.info instead of maintenance.
    return "lastCheckup" in device.maintenance or bool(device.info.get("lastCheckUp"))


def last_checkup(device: HonAppliance) -> datetime | None:
    value = device.maintenance.get("lastCheckup") or device.info.get("lastCheckUp")
    return _parse_date(value)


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


def _carbon_filter(device: HonAppliance) -> dict[str, Any] | None:
    """Carbon filter block: ``{lastReplacement, percentage, remainingTime}``."""
    data = device.maintenance.get("carbonFilter")
    return data if isinstance(data, dict) and "remainingTime" in data else None


def has_carbon_filter(device: HonAppliance) -> bool:
    return _carbon_filter(device) is not None


def carbon_filter_last_replaced(device: HonAppliance) -> datetime | None:
    """Date the carbon filter was last replaced."""
    if (data := _carbon_filter(device)) is None:
        return None
    return _parse_date(data.get("lastReplacement"))


def carbon_filter_days(device: HonAppliance) -> int | None:
    """Days until carbon filter replacement (negative: overdue).

    ``remainingTime`` is an ISO 8601 duration from the cloud read; the days
    elapsed since ``maintenance_read_at`` are subtracted so the value drifts
    correctly between refreshes.
    """
    if (data := _carbon_filter(device)) is None:
        return None
    days = _parse_duration_days(data.get("remainingTime"))
    if days is None:
        return None
    if (read_at := device.maintenance_read_at) is not None:
        days -= (dt_util.utcnow() - read_at).days
    return days
