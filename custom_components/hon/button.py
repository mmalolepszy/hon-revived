import logging
from pathlib import Path

from homeassistant.components import persistent_notification
from homeassistant.components.button import ButtonEntityDescription, ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from pyhon.appliance import HonAppliance
from pyhon.exceptions import ApiError
from pyhon.parameter.fixed import HonParameterFixed

from .const import DOMAIN
from .entity import HonEntity
from .typedefs import HonButtonType

_LOGGER = logging.getLogger(__name__)

BUTTONS: dict[str, tuple[ButtonEntityDescription, ...]] = {
    "IH": (
        ButtonEntityDescription(
            key="startProgram",
            name="Start Program",
            icon="mdi:pot-steam",
            translation_key="induction_hob",
        ),
    ),
    "REF": (
        ButtonEntityDescription(
            key="startProgram",
            name="Program Start",
            icon="mdi:play",
            translation_key="start_program",
        ),
        ButtonEntityDescription(
            key="stopProgram",
            name="Program Stop",
            icon="mdi:stop",
            translation_key="stop_program",
        ),
    ),
    "FRE": (
        ButtonEntityDescription(
            key="startProgram",
            name="Program Start",
            icon="mdi:play",
            translation_key="start_program",
        ),
        ButtonEntityDescription(
            key="stopProgram",
            name="Program Stop",
            icon="mdi:stop",
            translation_key="stop_program",
        ),
    ),
}

# Settings with a fixed value that trigger an action on the appliance when sent.
SETTING_BUTTONS: dict[str, tuple[ButtonEntityDescription, ...]] = {
    "DW": (
        ButtonEntityDescription(
            key="openDoor",
            name="Open Door Now",
            icon="mdi:door-open",
            translation_key="open_door",
        ),
    ),
}

# Reset of the maintenance counters the appliance lets the user reset by hand
RESET_BUTTONS: dict[str, ButtonEntityDescription] = {
    "drawerCleaning": ButtonEntityDescription(
        key="maintenance.drawerCleaning.reset",
        name="Reset drawer cleaning counter",
        icon="mdi:tray",
        entity_category=EntityCategory.CONFIG,
        translation_key="reset_drawer_cleaning",
    ),
    "filterCleaning": ButtonEntityDescription(
        key="maintenance.filterCleaning.reset",
        name="Reset filter cleaning counter",
        icon="mdi:air-filter",
        entity_category=EntityCategory.CONFIG,
        translation_key="reset_filter_cleaning",
    ),
}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    entities: list[HonButtonType] = []
    for device in hass.data[DOMAIN][entry.unique_id]["hon"].appliances:
        for description in BUTTONS.get(device.appliance_type, []):
            if not device.commands.get(description.key):
                continue
            entity = HonButtonEntity(hass, entry, device, description)
            entities.append(entity)
        for description in SETTING_BUTTONS.get(device.appliance_type, []):
            setting = device.settings.get(f"settings.{description.key}")
            if not isinstance(setting, HonParameterFixed):
                continue
            entities.append(HonSettingButtonEntity(hass, entry, device, description))
        # Empty with pyhon-revived releases that can't reset the counters
        for counter in getattr(device, "resettable_counters", []):
            if reset := RESET_BUTTONS.get(counter):
                entities.append(HonResetCounterButtonEntity(hass, entry, device, reset))
        entities.append(HonDeviceInfo(hass, entry, device))
        entities.append(HonDataArchive(hass, entry, device))
    async_add_entities(entities)


class HonButtonEntity(HonEntity, ButtonEntity):
    entity_description: ButtonEntityDescription

    async def async_press(self) -> None:
        await self._device.commands[self.entity_description.key].send()

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        return (
            super().available
            and int(self._device.get("remoteCtrValid", "1")) == 1
            and self._device.connection
        )


class HonSettingButtonEntity(HonButtonEntity):
    async def async_press(self) -> None:
        await self._device.commands["settings"].send_specific(
            [self.entity_description.key]
        )


class HonResetCounterButtonEntity(HonEntity, ButtonEntity):
    """Reset a maintenance counter in the hOn cloud, appliance on or off."""

    entity_description: ButtonEntityDescription

    async def async_press(self) -> None:
        counter = self.entity_description.key.split(".")[1]
        try:
            # Only created when the library has it, see async_setup_entry
            await self._device.reset_maintenance_counter(  # type: ignore[attr-defined,unused-ignore]
                counter
            )
        except ApiError as error:
            raise HomeAssistantError(
                f"hOn did not reset the counter: {error}"
            ) from error
        self.coordinator.async_set_updated_data({})


class HonDeviceInfo(HonEntity, ButtonEntity):
    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, device: HonAppliance
    ) -> None:
        super().__init__(hass, entry, device)

        self._attr_unique_id = f"{super().unique_id}_show_device_info"
        self._attr_icon = "mdi:information"
        self._attr_name = "Show Device Info"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self._attr_entity_registry_enabled_default = False

    async def async_press(self) -> None:
        title = f"{self._device.nick_name} Device Info"
        persistent_notification.create(
            self._hass, f"````\n```\n{self._device.diagnose}\n```\n````", title
        )
        _LOGGER.info(self._device.diagnose.replace(" ", "\u200b "))


class HonDataArchive(HonEntity, ButtonEntity):
    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, device: HonAppliance
    ) -> None:
        super().__init__(hass, entry, device)

        self._attr_unique_id = f"{super().unique_id}_create_data_archive"
        self._attr_icon = "mdi:archive-arrow-down"
        self._attr_name = "Create Data Archive"
        self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self._attr_entity_registry_enabled_default = False

    async def async_press(self) -> None:
        if (config_dir := self._hass.config.config_dir) is None:
            raise ValueError("Missing Config Dir")
        path = Path(config_dir) / "www"
        data = await self._device.data_archive(path)
        title = f"{self._device.nick_name} Data Archive"
        text = (
            f'<a href="/local/{data}" target="_blank">{data}</a> <br/><br/> '
            f"Use this data for [GitHub Issues of Haier hOn Revived](https://github.com/mmalolepszy/hon-revived).<br/>"
            f"Or add it to the [hon-test-data collection](https://github.com/mmalolepszy/hon-test-data)."
        )
        persistent_notification.create(self._hass, text, title)
