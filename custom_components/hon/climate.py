import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityDescription,
)
from homeassistant.components.climate.const import (
    SWING_OFF,
    SWING_BOTH,
    SWING_VERTICAL,
    SWING_HORIZONTAL,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_TEMPERATURE,
    UnitOfTemperature,
)
from homeassistant.core import callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.core import HomeAssistant
from pyhon.appliance import HonAppliance
from pyhon.commands import HonCommand
from pyhon.parameter.enum import HonParameterEnum
from pyhon.parameter.range import HonParameterRange

from . import wine_cellar
from .const import HON_HVAC_MODE, HON_FAN, DOMAIN, HON_HVAC_PROGRAM
from .entity import HonEntity

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class HonACClimateEntityDescription(ClimateEntityDescription):
    pass


@dataclass(frozen=True)
class HonClimateEntityDescription(ClimateEntityDescription):
    mode: HVACMode = HVACMode.AUTO


CLIMATES: dict[
    str, tuple[HonACClimateEntityDescription | HonClimateEntityDescription, ...]
] = {
    "AC": (
        HonACClimateEntityDescription(
            key="settings",
            name="Air Conditioner",
            icon="mdi:air-conditioner",
            translation_key="air_conditioner",
        ),
    ),
    "REF": (
        HonClimateEntityDescription(
            key="settings.tempSelZ1",
            mode=HVACMode.COOL,
            name="Fridge",
            icon="mdi:thermometer",
            translation_key="fridge",
        ),
        HonClimateEntityDescription(
            key="settings.tempSelZ2",
            mode=HVACMode.COOL,
            name="Freezer",
            icon="mdi:snowflake-thermometer",
            translation_key="freezer",
        ),
        HonClimateEntityDescription(
            key="settings.tempSelZ3",
            mode=HVACMode.COOL,
            name="MyZone",
            icon="mdi:thermometer",
            translation_key="my_zone",
        ),
    ),
    "OV": (
        HonClimateEntityDescription(
            key="settings.tempSel",
            mode=HVACMode.HEAT,
            name="Oven",
            icon="mdi:thermometer",
            translation_key="oven",
        ),
    ),
    "WC": (
        HonClimateEntityDescription(
            key="settings.tempSel",
            mode=HVACMode.COOL,
            name="Wine Cellar",
            icon="mdi:thermometer",
            translation_key="wine",
        ),
        HonClimateEntityDescription(
            key="settings.tempSelZ2",
            mode=HVACMode.COOL,
            name="Wine Cellar",
            icon="mdi:thermometer",
            translation_key="wine",
        ),
    ),
}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    entities = []
    entity: HonClimateEntity | HonACClimateEntity
    for device in hass.data[DOMAIN][entry.unique_id]["hon"].appliances:
        zone = wine_cellar.cellar_zone(device)
        for description in CLIMATES.get(device.appliance_type, []):
            # Two-zone cellar: each zone device gets its own zone's climate
            if zone is not None and (
                not zone or description.key != wine_cellar.zone_climate_key(zone)
            ):
                continue
            if isinstance(description, HonACClimateEntityDescription):
                if description.key not in list(device.commands):
                    continue
                entity = HonACClimateEntity(hass, entry, device, description)
            elif isinstance(description, HonClimateEntityDescription):
                if description.key not in device.available_settings:
                    continue
                if device.appliance_type == "REF":
                    entity = HonFridgeClimateEntity(hass, entry, device, description)
                else:
                    entity = HonClimateEntity(hass, entry, device, description)
            else:
                continue  # type: ignore[unreachable]
            entities.append(entity)
    async_add_entities(entities)


class HonACClimateEntity(HonEntity, ClimateEntity):
    entity_description: HonACClimateEntityDescription
    _enable_turn_on_off_backwards_compatibility = False
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device: HonAppliance,
        description: HonACClimateEntityDescription,
    ) -> None:
        super().__init__(hass, entry, device, description)

        self._set_temperature_bound()

        self._attr_hvac_modes = [HVACMode.OFF]
        for mode in device.settings["settings.machMode"].values:
            self._attr_hvac_modes.append(HON_HVAC_MODE[int(mode)])
        self._attr_preset_modes = []
        for mode in device.settings["startProgram.program"].values:
            self._attr_preset_modes.append(mode)
        self._attr_swing_modes = [
            SWING_OFF,
            SWING_VERTICAL,
            SWING_HORIZONTAL,
            SWING_BOTH,
        ]
        self._attr_supported_features = (
            ClimateEntityFeature.TURN_ON
            | ClimateEntityFeature.TURN_OFF
            | ClimateEntityFeature.TARGET_TEMPERATURE
            | ClimateEntityFeature.FAN_MODE
            | ClimateEntityFeature.SWING_MODE
            | ClimateEntityFeature.PRESET_MODE
        )

        self._handle_coordinator_update(update=False)

    def _set_temperature_bound(self) -> None:
        temperature = self._device.settings["settings.tempSel"]
        if not isinstance(temperature, HonParameterRange):
            raise ValueError
        self._attr_max_temp = temperature.max
        self._attr_target_temperature_step = temperature.step
        self._attr_min_temp = temperature.min

    @property
    def native_target_temperature(self) -> float | None:
        """Return the temperature we try to reach."""
        return self._device.get("tempSel", 0.0)

    @property
    def native_current_temperature(self) -> float | None:
        """Return the current temperature."""
        return self._device.get("tempIndoor", 0.0)

    if not TYPE_CHECKING and not hasattr(ClimateEntity, "native_temperature_unit"):
        _attr_temperature_unit = _attr_native_temperature_unit
        target_temperature = native_target_temperature
        current_temperature = native_current_temperature

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is None:
            return

        if "settings.machMode" in self._device.settings:
            current_mach = self._device.get("machMode")
            if current_mach is not None:
                self._device.settings["settings.machMode"].value = str(
                    int(current_mach)
                )
        if "settings.onOffStatus" in self._device.settings:
            current_onoff = self._device.get("onOffStatus")
            if current_onoff is not None:
                self._device.settings["settings.onOffStatus"].value = str(
                    int(current_onoff)
                )

        self._device.settings["settings.tempSel"].value = str(int(temperature))
        await self._device.commands["settings"].send()
        self.schedule_update_ha_state()

    @property
    def hvac_mode(self) -> HVACMode:
        on_off = self._device.get("onOffStatus")
        mach = self._device.get("machMode")

        if on_off == 0:
            return HVACMode.OFF

        if mach not in HON_HVAC_MODE:
            return getattr(self, "_attr_hvac_mode", HVACMode.AUTO)

        mode = HON_HVAC_MODE[mach]

        current = getattr(self, "_attr_hvac_mode", None)
        if (
            mode == HVACMode.AUTO
            and isinstance(current, HVACMode)
            and current not in (HVACMode.OFF, HVACMode.AUTO)
        ):
            return current

        return mode

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        self._attr_hvac_mode = hvac_mode
        if hvac_mode == HVACMode.OFF:
            await self._stop()
            return
        self._limit_settings(HON_HVAC_PROGRAM[hvac_mode])
        await self._start()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._start()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._stop()

    async def _start(self) -> None:
        """Turn on with the current settings."""
        self._device.settings["settings.onOffStatus"].value = "1"
        await self._device.commands["settings"].send()
        self.coordinator.async_set_updated_data({})

    async def _stop(self) -> None:
        """Turn off with the current settings instead of the stopProgram defaults."""
        command = self._device.commands["stopProgram"]
        values = self._device.commands["settings"].parameter_value
        self._set_allowed(command, values, command)
        await command.send()
        self._device.settings["settings.onOffStatus"].value = "0"
        self.coordinator.async_set_updated_data({})

    def _limit_settings(self, program: str) -> None:
        """Apply the limits of a program and keep the settings it allows."""
        settings = self._device.commands["settings"]
        values = settings.parameter_value
        self._device.settings["startProgram.program"].value = program
        self._device.sync_command("startProgram", "settings")
        self._set_allowed(settings, values, self._device.commands["startProgram"])
        self._set_temperature_bound()

    @staticmethod
    def _set_allowed(
        target: HonCommand, values: dict[str, str | float], limits: HonCommand
    ) -> None:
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

    @property
    def preset_mode(self) -> str | None:
        """Return the current Preset for this channel."""
        return None

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set the new preset mode."""
        if program := self._device.settings.get("startProgram.program"):
            program.value = preset_mode
        self._device.sync_command("startProgram", "settings")
        self._set_temperature_bound()
        self._handle_coordinator_update(update=False)
        self.coordinator.async_set_updated_data({})
        self._attr_preset_mode = preset_mode
        await self._device.commands["startProgram"].send()
        self.schedule_update_ha_state()

    @property
    def fan_modes(self) -> list[str]:
        """Return the list of available fan modes."""
        fan_modes = []
        for mode in reversed(self._device.settings["settings.windSpeed"].values):
            fan_modes.append(HON_FAN[int(mode)])
        return fan_modes

    @property
    def fan_mode(self) -> str | None:
        """Return the fan setting."""
        return HON_FAN[self._device.get("windSpeed")]

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        if "settings.machMode" in self._device.settings:
            current_mach = self._device.get("machMode")
            if current_mach is not None:
                self._device.settings["settings.machMode"].value = str(
                    int(current_mach)
                )
        if "settings.onOffStatus" in self._device.settings:
            current_onoff = self._device.get("onOffStatus")
            if current_onoff is not None:
                self._device.settings["settings.onOffStatus"].value = str(
                    int(current_onoff)
                )

        fan_modes: dict[str, str] = {}
        for mode in reversed(self._device.settings["settings.windSpeed"].values):
            fan_modes[HON_FAN[int(mode)]] = mode
        self._device.settings["settings.windSpeed"].value = str(fan_modes[fan_mode])
        self._attr_fan_mode = fan_mode
        await self._device.commands["settings"].send()
        self.schedule_update_ha_state()

    @property
    def swing_mode(self) -> str | None:
        """Return the swing setting."""
        horizontal = self._device.get("windDirectionHorizontal")
        vertical = self._device.get("windDirectionVertical")
        if horizontal == 7 and vertical == 8:
            return SWING_BOTH
        if horizontal == 7:
            return SWING_HORIZONTAL
        if vertical == 8:
            return SWING_VERTICAL
        return SWING_OFF

    async def async_set_swing_mode(self, swing_mode: str) -> None:
        if "settings.machMode" in self._device.settings:
            current_mach = self._device.get("machMode")
            if current_mach is not None:
                self._device.settings["settings.machMode"].value = str(
                    int(current_mach)
                )
        if "settings.onOffStatus" in self._device.settings:
            current_onoff = self._device.get("onOffStatus")
            if current_onoff is not None:
                self._device.settings["settings.onOffStatus"].value = str(
                    int(current_onoff)
                )

        horizontal = self._device.settings["settings.windDirectionHorizontal"]
        vertical = self._device.settings["settings.windDirectionVertical"]
        if swing_mode in [SWING_BOTH, SWING_HORIZONTAL]:
            horizontal.value = "7"
        if swing_mode in [SWING_BOTH, SWING_VERTICAL]:
            vertical.value = "8"
        if swing_mode in [SWING_OFF, SWING_HORIZONTAL] and vertical.value == "8":
            vertical.value = "5"
        if swing_mode in [SWING_OFF, SWING_VERTICAL] and horizontal.value == "7":
            horizontal.value = "0"
        self._attr_swing_mode = swing_mode
        await self._device.commands["settings"].send()
        self.schedule_update_ha_state()

    @callback
    def _handle_coordinator_update(self, update: bool = True) -> None:
        if update:
            self.schedule_update_ha_state()


class HonClimateEntity(HonEntity, ClimateEntity):
    entity_description: HonClimateEntityDescription
    _enable_turn_on_off_backwards_compatibility = False
    _wine_cellar = False
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device: HonAppliance,
        description: HonClimateEntityDescription,
    ) -> None:
        super().__init__(hass, entry, device, description)

        self._attr_supported_features = (
            ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TARGET_TEMPERATURE
        )

        self._set_temperature_bound()

        self._attr_hvac_modes = [description.mode]
        self._wine_cellar = wine_cellar.is_wine_cellar(device)
        modes: list[str] = []
        if self._wine_cellar:
            # Zones have no on/off of their own: start/stopProgram would carry
            # the other zone's (default) target too. hvac_mode still reports
            # off (onOffStatus 0), but OFF is not offered in hvac_modes
            self._attr_supported_features = ClimateEntityFeature.TARGET_TEMPERATURE
        elif "stopProgram" in device.commands:
            self._attr_supported_features |= ClimateEntityFeature.TURN_OFF
            self._attr_hvac_modes += [HVACMode.OFF]
        else:
            modes = ["no_mode"]

        for mode, data in device.commands["startProgram"].categories.items():
            if mode not in data.parameters["program"].values:
                continue
            if (zone := data.parameters.get("zone")) and isinstance(
                self.entity_description.name, str
            ):
                if self.entity_description.name.lower() in zone.values:
                    modes.append(mode)
            else:
                modes.append(mode)

        if modes:
            self._attr_supported_features |= ClimateEntityFeature.PRESET_MODE
            self._attr_preset_modes = modes

        self._handle_coordinator_update(update=False)

    @property
    def native_target_temperature(self) -> float | None:
        """Return the temperature we try to reach."""
        if self._wine_cellar:
            # The reported target, in whole °C (the cellar reports whole °F)
            return wine_cellar.target_temperature(
                self._device, self.entity_description.key
            )
        return self._device.get(self.entity_description.key, 0.0)

    @property
    def native_current_temperature(self) -> float | None:
        """Return the current temperature."""
        temp_key = self.entity_description.key.split(".")[-1].replace("Sel", "")
        if self._wine_cellar:
            # Not device.get(): it adds a zone suffix the cellar's zone 1 lacks
            return wine_cellar.measured(self._device, temp_key)
        return self._device.get(temp_key, 0.0)

    if not TYPE_CHECKING and not hasattr(ClimateEntity, "native_temperature_unit"):
        _attr_temperature_unit = _attr_native_temperature_unit
        target_temperature = native_target_temperature
        current_temperature = native_current_temperature

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is None:
            return
        if self._wine_cellar:
            await wine_cellar.async_set_zone(
                self._device, self.entity_description.key, temperature=temperature
            )
            wine_cellar.push_optimistic(self.coordinator)
            self.schedule_update_ha_state()
            return
        self._device.settings[self.entity_description.key].value = str(int(temperature))
        command, parameter = self.entity_description.key.split(".")
        await self._device.commands[command].send_specific([parameter])
        self.schedule_update_ha_state()

    @property
    def hvac_mode(self) -> HVACMode:
        if self._wine_cellar:
            on_off = wine_cellar.whole(
                wine_cellar.reported(self._device, "onOffStatus")
            )
        else:
            on_off = self._device.get("onOffStatus")
        return HVACMode.OFF if on_off == 0 else self.entity_description.mode

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if len(self.hvac_modes) <= 1 or self._wine_cellar:
            return
        if hvac_mode == HVACMode.OFF:
            await self._device.commands["stopProgram"].send()
        else:
            await self._device.commands["startProgram"].send()
        self._attr_hvac_mode = hvac_mode
        self.schedule_update_ha_state()

    async def async_turn_on(self) -> None:
        """Set the HVAC State to on."""
        if self._wine_cellar:
            return
        await self._device.commands["startProgram"].send()

    async def async_turn_off(self) -> None:
        """Set the HVAC State to off."""
        if self._wine_cellar:
            return
        await self._device.commands["stopProgram"].send()

    @property
    def preset_mode(self) -> str | None:
        """Return the current Preset for this channel."""
        if self._wine_cellar:
            return wine_cellar.zone_program(self._device, self.entity_description.key)
        if self._device.get("onOffStatus") is not None:
            return self._device.get("programName", "")
        return self._device.get(f"mode{self.entity_description.key[-2:]}", "no_mode")

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set the new preset mode."""
        if self._wine_cellar:
            await wine_cellar.async_set_zone(
                self._device, self.entity_description.key, program=preset_mode
            )
            wine_cellar.push_optimistic(self.coordinator)
            self.schedule_update_ha_state()
            return
        if preset_mode == "no_mode" and HVACMode.OFF in self.hvac_modes:
            command = "stopProgram"
        elif preset_mode == "no_mode":
            command = "settings"
            self._device.commands["settings"].reset()
        else:
            command = "startProgram"
        if program := self._device.settings.get(f"{command}.program"):
            program.value = preset_mode
        zone = self._device.settings.get(f"{command}.zone")
        if zone and isinstance(self.entity_description.name, str):
            zone.value = self.entity_description.name.lower()
        self._device.sync_command(command, "settings")
        self._set_temperature_bound()
        self._attr_preset_mode = preset_mode
        self.coordinator.async_set_updated_data({})
        await self._device.commands[command].send()
        self.schedule_update_ha_state()

    def _set_temperature_bound(self) -> None:
        temperature = self._device.settings[self.entity_description.key]
        if not isinstance(temperature, HonParameterRange):
            raise ValueError
        self._attr_max_temp = temperature.max
        self._attr_target_temperature_step = temperature.step
        self._attr_min_temp = temperature.min

    @callback
    def _handle_coordinator_update(self, update: bool = True) -> None:
        if update:
            self.schedule_update_ha_state()


class HonFridgeClimateEntity(HonClimateEntity):
    """Fridge zone: temperatures as reported by the appliance."""

    @property
    def native_target_temperature(self) -> float | None:
        return self._reported(self.entity_description.key.split(".")[-1])

    @property
    def native_current_temperature(self) -> float | None:
        key = self.entity_description.key.split(".")[-1].replace("Sel", "")
        return self._reported(key)

    def _reported(self, key: str) -> float | None:
        try:
            return float(self._device.get(key))
        except (TypeError, ValueError):
            return None

    if not TYPE_CHECKING and not hasattr(ClimateEntity, "native_temperature_unit"):
        target_temperature = native_target_temperature
        current_temperature = native_current_temperature
