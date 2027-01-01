"""Air conditioner (AC) helpers."""

from pyhon.appliance import HonAppliance
from pyhon.commands import HonCommand
from pyhon.parameter.enum import HonParameterEnum
from pyhon.parameter.range import HonParameterRange

# Chosen by the user for the appliance, not a part of a program
USER_PREFERENCES = ("echoStatus", "screenDisplayStatus")


def set_allowed(
    target: HonCommand, values: dict[str, str | float], limits: HonCommand
) -> None:
    """Set the values which the limits allow, skip the others."""
    for name, value in values.items():
        limit = limits.parameters.get(name)
        if isinstance(limit, HonParameterEnum):
            allowed = str(value) in limit.values
        elif isinstance(limit, HonParameterRange):
            allowed = limit.min <= float(value) <= limit.max
        else:
            allowed = False
        if allowed and name in target.parameters:
            target.parameters[name].value = value


def keep_user_preferences(device: HonAppliance) -> None:
    """Put the current preferences in the program to start, instead of its defaults."""
    values = {
        name: setting.value
        for name in USER_PREFERENCES
        if (setting := device.settings.get(f"settings.{name}")) is not None
    }
    program = device.commands["startProgram"]
    set_allowed(program, values, program)
