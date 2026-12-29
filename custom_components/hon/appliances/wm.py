"""Washing machine (WM) helpers, also used by washer-dryers (WD)."""

from copy import copy
from typing import Any

from pyhon.appliance import HonAppliance
from pyhon.commands import HonCommand
from pyhon.parameter.base import HonParameter
from pyhon.parameter.program import HonParameterProgram

from ..const import MACH_MODE


def program_attributes(device: HonAppliance) -> dict[str, Any]:
    """Expose the reported code and flag a possible app-program collision."""
    raw_code = device.get("prCode")
    return {
        "raw_program_code": raw_code,
        "program_name_ambiguous": _program_name_ambiguous(device, raw_code),
    }


def _program_name_ambiguous(device: HonAppliance, raw_code: Any) -> bool:
    code = _integer_code(raw_code)
    mode = MACH_MODE.get(_integer_code(device.get("machMode")) or 0)
    if not code or mode not in {"running", "pause", "scheduled"}:
        return False

    name = device.get("programName")
    start = device.commands.get("startProgram")
    if start is None or not isinstance(name, str):
        return False
    categories = start.categories
    if _catalogue_code(categories.get(name)) != code:
        return False

    program = start.parameters.get("program")
    if not isinstance(program, HonParameterProgram):
        return False
    try:
        resolved_name = program.ids.get(code)
    except (TypeError, ValueError, OverflowError):
        return False

    return resolved_name == name and any(
        _catalogue_code(command) == code
        for key, command in categories.items()
        if key.startswith("iot_")
    )


def _catalogue_code(command: HonCommand | None) -> int | None:
    if command is None:
        return None
    parameters = command.parameters
    favourite = parameters.get("favourite")
    if favourite is not None and str(favourite.value) != "0":
        return None
    parameter = parameters.get("prCode")
    if parameter is None or parameter.typology != "fixed":
        return None
    # pyhOn restores command history into even fixed parameters. Reset only a
    # copy to read the model's original code.
    original = copy(parameter)
    original.reset()
    return _integer_code(original.value)


def _integer_code(value: Any) -> int | None:
    text = str(value)
    if not text.isascii() or not text.isdecimal():
        return None
    try:
        return int(text)
    except ValueError:
        return None


def detergent_dose_percent(setting: HonParameter | None) -> int | None:
    """Detergent dose of the selected program, in % of the maximum dose.

    Programs set a level from 0 to 4. The hOn app shows it as quarters of the
    maximum dose recommended by the detergent maker (level 3 is 3/4); 0 means
    no detergent (rinse, refresh). None when the program has no dose.
    """
    if setting is None or type(setting) is HonParameter:
        return None
    try:
        level = int(float(setting.value))
    except (TypeError, ValueError):
        return None
    return level * 25 if 0 <= level <= 4 else None
