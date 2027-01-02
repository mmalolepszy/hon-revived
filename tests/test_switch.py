from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch

import pytest
from homeassistant.core import HomeAssistant
from pyhon.parameter.base import HonParameter
from pyhon.parameter.enum import HonParameterEnum
from pyhon.parameter.fixed import HonParameterFixed
from pyhon.parameter.range import HonParameterRange

from custom_components.hon.const import DOMAIN
from custom_components.hon.switch import (
    SWITCHES,
    HonConfigSwitchEntity,
    HonConfigSwitchEntityDescription,
    HonControlSwitchEntity,
    HonControlSwitchEntityDescription,
    async_program_label,
)

APPLIANCE_TYPES = ["WM", "TD", "WD", "DW"]
NOW = datetime(2026, 10, 25, 0, 30, tzinfo=UTC)


def cycle_switch(
    appliance_type: str, data: dict[str, Any], key: str = "active"
) -> HonControlSwitchEntity:
    """Create the cycle switch of an appliance reporting the given data."""
    description = next(
        description
        for description in SWITCHES[appliance_type]
        if isinstance(description, HonControlSwitchEntityDescription)
        and description.key == key
    )
    device = SimpleNamespace(unique_id="test", get=data.get, connection=True)
    coordinator = SimpleNamespace(last_update_success=True)
    hass = SimpleNamespace(
        data={DOMAIN: {"test": {"coordinator": coordinator, "hon": None}}}
    )
    entry = SimpleNamespace(unique_id="test")
    return HonControlSwitchEntity(hass, entry, device, description)


@pytest.mark.parametrize("appliance_type", APPLIANCE_TYPES)
@pytest.mark.parametrize("mach_mode", [2, 3, 4, 5, 9])
def test_on_during_cycle(appliance_type: str, mach_mode: int) -> None:
    switch = cycle_switch(appliance_type, {"machMode": mach_mode, "active": False})
    assert switch.is_on is True


@pytest.mark.parametrize("appliance_type", APPLIANCE_TYPES)
@pytest.mark.parametrize("mach_mode", [1, 7])
def test_off_outside_cycle_despite_active_flag(
    appliance_type: str, mach_mode: int
) -> None:
    switch = cycle_switch(appliance_type, {"machMode": mach_mode, "active": True})
    assert switch.is_on is False


@pytest.mark.parametrize("appliance_type", APPLIANCE_TYPES)
@pytest.mark.parametrize("active", [True, False])
def test_follows_active_flag_without_mach_mode(
    appliance_type: str, active: bool
) -> None:
    assert cycle_switch(appliance_type, {"active": active}).is_on is active


def program_times_after_update(switch: HonControlSwitchEntity) -> dict[str, datetime]:
    switch._handle_coordinator_update(update=False)  # pylint: disable=protected-access
    return switch.extra_state_attributes


@pytest.mark.parametrize("key", ["active", "pause"])
@patch("custom_components.hon.switch.dt_util.utcnow", return_value=NOW)
def test_program_times_stay_stable_until_timing_changes(clock: Mock, key: str) -> None:
    data = {"machMode": 5, "remainingTimeMM": "60", "delayTime": 30}
    switch = cycle_switch("WM", data, key)
    first = {
        "start_time": NOW + timedelta(minutes=30),
        "end_time": NOW + timedelta(minutes=90),
    }
    assert switch.extra_state_attributes == first

    clock.return_value += timedelta(minutes=1)
    assert switch.extra_state_attributes == first
    data.update(prCode=9, prPhase=2, active=True, pause=True)
    assert program_times_after_update(switch) == first
    clock.assert_called_once_with()

    data["delayTime"] = 29
    assert program_times_after_update(switch) == first

    clock.return_value += timedelta(minutes=5)
    data["remainingTimeMM"] = "70"
    assert program_times_after_update(switch) == {
        "start_time": NOW + timedelta(minutes=35),
        "end_time": NOW + timedelta(minutes=105),
    }


@patch("custom_components.hon.switch.dt_util.utcnow", return_value=NOW)
def test_program_times_follow_start_pause_resume_and_end(clock: Mock) -> None:
    data = {"machMode": 1, "remainingTimeMM": 60, "delayTime": 30}
    switch = cycle_switch("WM", data)
    assert switch.extra_state_attributes == {}

    data["machMode"] = 5
    assert program_times_after_update(switch)["start_time"] == NOW + timedelta(
        minutes=30
    )

    clock.return_value += timedelta(minutes=30)
    data["machMode"] = 2
    assert program_times_after_update(switch) == {
        "end_time": NOW + timedelta(minutes=90)
    }

    data.update(machMode="3", pause=False)
    assert program_times_after_update(switch) == {}

    clock.return_value += timedelta(minutes=10)
    data.update(machMode=2, pause=True)
    assert program_times_after_update(switch) == {
        "end_time": NOW + timedelta(minutes=100)
    }

    data.update(machMode=7, active=True)
    assert program_times_after_update(switch) == {}


@patch("custom_components.hon.switch.dt_util.utcnow", return_value=NOW)
def test_program_times_reanchor_when_availability_returns(clock: Mock) -> None:
    data = {"remainingTimeMM": 60}
    switch = cycle_switch("DW", data)
    assert switch.extra_state_attributes == {"end_time": NOW + timedelta(minutes=60)}

    data["remoteCtrValid"] = 0
    assert program_times_after_update(switch) == {}

    clock.return_value += timedelta(minutes=5)
    data["remoteCtrValid"] = 1
    assert program_times_after_update(switch) == {
        "end_time": NOW + timedelta(minutes=65)
    }


@pytest.mark.parametrize(
    ("remaining", "delay"), [(0, 30), (True, 30), (60, -1), (60, "nan"), ("inf", 30)]
)
def test_program_times_are_unknown_for_invalid_durations(
    remaining: Any, delay: Any
) -> None:
    switch = cycle_switch("WM", {"remainingTimeMM": remaining, "delayTime": delay})
    assert switch.extra_state_attributes == {}


def config_switch(
    setting: HonParameter, only_when_adjustable: bool = True
) -> HonConfigSwitchEntity:
    """Create a config switch whose setting in the selected program is given."""
    key = "startProgram.prewash"
    description = next(
        description
        for description in SWITCHES["WM"]
        if isinstance(description, HonConfigSwitchEntityDescription)
        and description.key == key
    )
    description = replace(description, only_when_adjustable=only_when_adjustable)
    device = SimpleNamespace(unique_id="test", settings={key: setting})
    coordinator = SimpleNamespace(
        last_update_success=True, async_set_updated_data=lambda data: None
    )
    hass = SimpleNamespace(
        data={DOMAIN: {"test": {"coordinator": coordinator, "hon": None}}}
    )
    entity = HonConfigSwitchEntity(
        hass, SimpleNamespace(unique_id="test"), device, description
    )
    entity.schedule_update_ha_state = lambda *args, **kwargs: None  # type: ignore[method-assign]
    return entity


def adjustable_setting() -> HonParameterRange:
    return HonParameterRange(
        "prewash",
        {
            "typology": "range",
            "minimumValue": "0",
            "maximumValue": "1",
            "incrementValue": "1",
            "defaultValue": "0",
        },
        "parameters",
    )


def fixed_settings() -> list[HonParameter]:
    """Settings the selected program does not let the user change."""
    return [
        HonParameterFixed("prewash", {"typology": "fixed", "fixedValue": "0"}, "x"),
        HonParameterFixed("prewash", {"typology": "fixed", "fixedValue": "1"}, "x"),
        HonParameter("prewash", {}, "x"),
        HonParameterEnum(
            "prewash", {"typology": "enum", "enumValues": "1", "defaultValue": "1"}, "x"
        ),
        HonParameterRange(
            "prewash",
            {"typology": "range", "minimumValue": "1", "maximumValue": "1"},
            "x",
        ),
    ]


@pytest.mark.parametrize("only_when_adjustable", [True, False])
async def test_adjustable_setting_is_available_and_toggles(
    only_when_adjustable: bool,
) -> None:
    switch = config_switch(adjustable_setting(), only_when_adjustable)
    assert switch.available is True
    await switch.async_turn_on()
    assert switch.is_on is True
    await switch.async_turn_off()
    assert switch.is_on is False


@pytest.mark.parametrize("setting", fixed_settings())
async def test_fixed_setting_is_unavailable_and_unchanged(
    setting: HonParameter,
) -> None:
    value = setting.value
    switch = config_switch(setting)
    assert switch.available is False
    await switch.async_turn_on()
    await switch.async_turn_off()
    assert setting.value == value


async def test_fixed_setting_changes_without_opt_in() -> None:
    # The hOn app sends autoDetergentStatus 1 although every program of a
    # Hoover H7W (wm_1301) has it fixed at 0.
    setting = HonParameterFixed("x", {"typology": "fixed", "fixedValue": "0"}, "x")
    switch = config_switch(setting, only_when_adjustable=False)
    assert switch.available is True
    await switch.async_turn_on()
    assert setting.value == "1"


def test_washer_dryer_offers_dry_after_wash_only_when_adjustable() -> None:
    by_type = {
        appliance_type: {
            description.key: description
            for description in SWITCHES[appliance_type]
            if isinstance(description, HonConfigSwitchEntityDescription)
        }
        for appliance_type in ("WM", "WD")
    }
    dry_after_wash = by_type["WD"]["startProgram.dryProgFlag"]
    assert dry_after_wash.translation_key == "dry_after_wash"
    # fixed 1 in drying programs and 0 in wool/silk/delicates: never override
    assert dry_after_wash.only_when_adjustable is True
    assert "startProgram.dryProgFlag" not in by_type["WM"]


def program_device(
    appliance_type: str, program: str, favourite: bool = False
) -> SimpleNamespace:
    setting = SimpleNamespace(value=program)
    parameters = {"favourite": SimpleNamespace(value="1")} if favourite else {}
    return SimpleNamespace(
        appliance_type=appliance_type,
        settings={"startProgram.program": setting},
        commands={"startProgram": SimpleNamespace(parameters=parameters)},
    )


@pytest.mark.parametrize(
    "language,appliance_type,program,label",
    [
        ("en", "WD", "hqd_cottons", "Cotton"),
        ("it", "WD", "hqd_cottons", "Cotone"),
        ("it", "WM", "hqd_spin", "Centrifuga"),
        ("en", "WD", "no_such_program", ""),
    ],
)
async def test_program_label(
    hass: HomeAssistant, language: str, appliance_type: str, program: str, label: str
) -> None:
    hass.config.language = language
    device = program_device(appliance_type, program)
    assert await async_program_label(hass, device) == label


@pytest.mark.parametrize("name", ["My towels", "hqd_cottons"])
async def test_program_label_of_favourite(hass: HomeAssistant, name: str) -> None:
    device = program_device("WD", name, favourite=True)
    assert await async_program_label(hass, device) == name


async def test_start_sets_program_label(hass: HomeAssistant) -> None:
    # pylint: disable=protected-access
    sent: list[str] = []

    async def send() -> bool:
        sent.append(command.program_label)
        return True

    command = SimpleNamespace(program_label="", parameters={}, send=send)
    switch = cycle_switch("WD", {"machMode": 1})
    switch._device.commands = {"startProgram": command}
    switch._device.settings = program_device("WD", "hqd_cottons").settings
    switch._device.appliance_type = "WD"
    switch._device.sync_command = lambda *_: None
    switch.coordinator = SimpleNamespace(async_set_updated_data=lambda data: None)
    switch.schedule_update_ha_state = lambda: None  # type: ignore[method-assign]
    switch._hass = hass

    await switch.async_turn_on()

    assert sent == ["Cotton"]
