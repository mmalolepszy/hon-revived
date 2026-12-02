"""Wine cellar (WC) helpers: per-zone commands for two-zone wine cellars.

A two-zone Haier wine cellar has two independent temperature zones. A zone
change sends ``startProgram`` with only that zone's ``{prCode, tempSel}`` or
``{prCodeZ2, tempSelZ2}`` (recipes: only the temperature), the program name
and its ancillary parameters.
A target outside the current program's range switches to a program whose
range fits; targets no program accepts are rejected before sending.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from pyhon.appliance import HonAppliance
from pyhon.commands import HonCommand
from pyhon.parameter.fixed import HonParameterFixed
from pyhon.parameter.range import HonParameterRange

from .appliances.base import appliance_device_info
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

WINE_CELLAR = "WC"

# Climate entity key -> (program code parameter, target temperature parameter)
ZONES: dict[str, tuple[str, str]] = {
    "settings.tempSel": ("prCode", "tempSel"),
    "settings.tempSelZ2": ("prCodeZ2", "tempSelZ2"),
}


def is_wine_cellar(device: HonAppliance) -> bool:
    return getattr(device, "appliance_type", None) == WINE_CELLAR


def cellar_zone(device: HonAppliance) -> int | None:
    """0 for a two-zone cellar's base device, 1 or 2 for its zone devices.

    pyhon adds a device per zone (``device.zone``) next to the base one. Its
    ``device.get()`` appends ``Z<zone>`` to every key, which suits hobs but not
    wine cellars: zone 1 parameters have no suffix (``temp``, ``tempSel``,
    ``prCode``) except ``humidityZ1``. Zone entities read the reported values
    directly instead (``zone_parameter``). None for any other appliance.
    """
    if not is_wine_cellar(device):
        return None
    try:
        zones = int(device.info.get("zone", 0))
    except (TypeError, ValueError):
        return None
    if zones < 2:
        return None
    return int(device.zone)


def zone_parameter(zone: int, key: str) -> str:
    """The cellar parameter of a zone: tempSel -> tempSel (zone 1), tempSelZ2."""
    if key == "humidity":
        return f"humidityZ{zone}"
    return key if zone == 1 else f"{key}Z{zone}"


def zone_climate_key(zone: int) -> str:
    return f"settings.{zone_parameter(zone, 'tempSel')}"


def zone_value(zone: int, key: str) -> Callable[[HonAppliance], float | str | None]:
    """value_fn for a zone device sensor: the zone's reported parameter."""

    def value(device: HonAppliance) -> float | str | None:
        return reported(device, zone_parameter(zone, key))

    return value


def zone_program_value(zone: int) -> Callable[[HonAppliance], str | None]:
    """value_fn for a zone device program sensor."""

    def value(device: HonAppliance) -> str | None:
        return zone_program(device, zone_climate_key(zone))

    return value


def program_names(device: HonAppliance) -> list[str]:
    return list(_programs(device))


# Entities a two-zone cellar no longer creates, by unique ID suffix: on the
# base device the per-zone ones (now on the zone devices), on the zone devices
# what belongs to the base device or the other zone.
_STALE_BASE = (
    "settings.tempSel",
    "settings.tempSelZ2",
    "temp",
    "tempSel",
    "tempZ2",
    "tempSelZ2",
    "humidityZ1",
    "humidityZ2",
    "programName",
)
_STALE_ZONE = ("settings.lightStatus", "sabbathStatus")


def stale_unique_ids(device: HonAppliance) -> list[str]:
    """Unique IDs of entities this two-zone cellar device no longer creates."""
    if (zone := cellar_zone(device)) is None:
        return []
    if zone == 0:
        suffixes: tuple[str, ...] = _STALE_BASE
    else:
        other = [zone_climate_key(z) for z in (1, 2) if z != zone]
        suffixes = (*_STALE_ZONE, *other)
    return [f"{device.unique_id}{suffix}" for suffix in suffixes]


@callback
def async_prepare_devices(
    hass: HomeAssistant, entry: ConfigEntry, appliances: list[HonAppliance]
) -> None:
    """Two-zone cellars: register the base devices before their zone devices
    (child devices need their parent registered) and remove the entities each
    device no longer creates."""
    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)
    for device in appliances:
        if (zone := cellar_zone(device)) is None:
            continue
        if zone == 0:
            device_registry.async_get_or_create(
                config_entry_id=entry.entry_id, **appliance_device_info(device)
            )
        for unique_id in stale_unique_ids(device):
            for platform in ("climate", "sensor", "light", "switch"):
                if entity_id := entity_registry.async_get_entity_id(
                    platform, DOMAIN, unique_id
                ):
                    entity_registry.async_remove(entity_id)


def reported(device: HonAppliance, key: str) -> float | str | None:
    """Value the appliance reported (never a command default)."""
    attribute = device.attributes.get("parameters", {}).get(key)
    if attribute is None or str(attribute) == "":
        return None
    value: float | str = attribute.value
    return value


def measured(device: HonAppliance, key: str) -> float | None:
    """Reported value as a float (temperatures keep their decimal)."""
    try:
        return float(str(reported(device, key)).replace(",", "."))
    except (TypeError, ValueError):
        return None


def whole(value: Any) -> int | None:
    """Whole °C: undoes the °F round trip (16.1 -> 16, 7.8 -> 8)."""
    try:
        return round(float(str(value).replace(",", ".")))
    except (TypeError, ValueError):
        return None


def target_temperature(device: HonAppliance, key: str) -> float | None:
    """Reported zone target in whole °C, for a climate key like settings.tempSel."""
    temp_key = key.split(".")[-1]
    if (value := whole(reported(device, temp_key))) is None:
        return None
    return float(value)


def _apply_optimistic(device: HonAppliance, parameters: dict[str, Any]) -> None:
    """Show the sent values until the cloud confirms (pyhon locks them ~10 s)."""
    attributes = device.attributes.setdefault("parameters", {})
    for key, value in parameters.items():
        if (attribute := attributes.get(key)) is not None:
            attribute.update(str(value), shield=True)


async def _async_send(
    device: HonAppliance,
    parameters: dict[str, Any],
    ancillary: dict[str, Any] | None = None,
    program_name: str = "",
) -> None:
    _LOGGER.debug("WC startProgram %s %s %s", program_name, parameters, ancillary or {})
    if not await device.api.send_command(
        device, "startProgram", parameters, ancillary or {}, program_name
    ):
        raise HomeAssistantError("hOn refused the wine cellar command")
    _apply_optimistic(device, parameters)


def _programs(device: HonAppliance) -> dict[str, HonCommand]:
    """startProgram categories, without user favourites (copies of programs)."""
    if not (command := device.commands.get("startProgram")):
        return {}
    return {
        name: category
        for name, category in command.categories.items()
        if "favourite" not in category.parameters
    }


def _fixed(command: HonCommand, *keys: str) -> str | None:
    for key in keys:
        if isinstance(parameter := command.parameters.get(key), HonParameterFixed):
            return str(parameter.value)
    return None


def _fits(command: HonCommand, temp_key: str, temperature: int) -> bool:
    parameter = command.parameters.get(temp_key)
    if isinstance(parameter, HonParameterRange):
        return parameter.min <= temperature <= parameter.max
    if isinstance(parameter, HonParameterFixed):
        return whole(parameter.value) == temperature
    return False


def _ancillary(command: HonCommand) -> dict[str, Any]:
    ancillary = dict(command.parameter_groups.get("ancillaryParameters", {}))
    ancillary.pop("programRules", None)
    return ancillary


def zone_program(device: HonAppliance, key: str) -> str | None:
    """Name of the base program a zone runs, from its reported program code."""
    if key not in ZONES:
        return None
    code_key, _ = ZONES[key]
    if (code := whole(reported(device, code_key))) is None:
        return None
    return next(
        (
            name
            for name, command in _programs(device).items()
            if isinstance(command.parameters.get(code_key), HonParameterFixed)
            and whole(_fixed(command, code_key)) == code
        ),
        None,
    )


def _program_target(
    device: HonAppliance, command: HonCommand, temp_key: str
) -> int | None:
    """Target for a chosen program: the current one if it fits, else its default."""
    current_target = whole(reported(device, temp_key))
    if current_target is not None and _fits(command, temp_key, current_target):
        return current_target
    parameter = command.parameters.get(temp_key)
    if isinstance(parameter, (HonParameterFixed, HonParameterRange)):
        # defaultValue, or what pyhon restored from the command history
        return whole(parameter.value)
    return None


def _program_path(
    device: HonAppliance, temp_key: str, program: str, target: int | None
) -> tuple[HonCommand, int | None]:
    """The chosen program, with the requested or a fitting target."""
    if (command := _programs(device).get(program)) is None:
        raise ServiceValidationError(f"Unknown wine cellar program {program}")
    if target is None:
        target = _program_target(device, command, temp_key)
    return command, target


def _temperature_path(
    device: HonAppliance, code_key: str, temp_key: str, target: int
) -> HonCommand:
    """The current base program if the target fits, else the first that does."""
    base = [
        command
        for command in _programs(device).values()
        if _fixed(command, code_key, "prCode") is not None
        and isinstance(command.parameters.get(temp_key), HonParameterRange)
    ]
    current_code = whole(reported(device, code_key))
    current = [c for c in base if whole(_fixed(c, code_key, "prCode")) == current_code]
    if not (fitting := [c for c in current + base if _fits(c, temp_key, target)]):
        raise ServiceValidationError(
            f"{target} °C is outside every wine cellar program range"
        )
    return fitting[0]


def _zone_parameters(
    command: HonCommand, code_key: str, temp_key: str, target: int
) -> dict[str, str]:
    """Only this zone's program code (base programs) and target."""
    parameters: dict[str, str] = {}
    if (code := _fixed(command, code_key, "prCode")) is not None:
        parameters[code_key] = code
    parameters[temp_key] = str(target)
    return parameters


def zone_command(
    device: HonAppliance,
    key: str,
    temperature: float | None = None,
    program: str | None = None,
) -> tuple[str, dict[str, str], dict[str, Any]]:
    """Build (programName, parameters, ancillary) for one zone, as the app does."""
    if key not in ZONES:
        raise ServiceValidationError(f"Unknown wine cellar zone {key}")
    code_key, temp_key = ZONES[key]
    target = whole(temperature) if temperature is not None else None
    if program is not None:
        command, target = _program_path(device, temp_key, program, target)
    elif target is None:
        raise ServiceValidationError("Missing target temperature")
    else:
        command = _temperature_path(device, code_key, temp_key, target)
    if target is None or not _fits(command, temp_key, target):
        raise ServiceValidationError(
            f"{target} °C does not fit program {command.category}"
        )
    parameters = _zone_parameters(command, code_key, temp_key, target)
    return command.category, parameters, _ancillary(command)


async def async_set_zone(
    device: HonAppliance,
    key: str,
    temperature: float | None = None,
    program: str | None = None,
) -> None:
    program_name, parameters, ancillary = zone_command(
        device, key, temperature, program
    )
    await _async_send(device, parameters, ancillary, program_name)


def push_optimistic(coordinator: DataUpdateCoordinator[dict[str, Any]]) -> None:
    """Show the sent values now; the appliance confirms them over MQTT.

    No REST re-read after a command: polling the hOn cloud is what led to
    Haier's takedown request in 2024 (takedown_faq.md).
    """
    coordinator.async_set_updated_data({})
