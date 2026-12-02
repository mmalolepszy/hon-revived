from typing import Optional, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

try:
    from homeassistant.helpers.device_registry import ChildDeviceInfo
except ImportError:  # Home Assistant before 2026.9
    ChildDeviceInfo = None  # type: ignore[assignment,misc]

from pyhon.appliance import HonAppliance

from . import wine_cellar
from .const import DOMAIN
from .typedefs import HonEntityDescription


def appliance_device_info(device: HonAppliance) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, device.unique_id)},
        manufacturer=device.get("brand", "").capitalize(),
        name=device.nick_name,
        model=device.model_name,
        sw_version=device.get("fwVersion", ""),
        hw_version=f"{device.appliance_type}{device.model_id}",
        serial_number=device.get("serialNumber", ""),
    )


class HonEntity(CoordinatorEntity[DataUpdateCoordinator[dict[str, Any]]]):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device: HonAppliance,
        description: Optional[HonEntityDescription] = None,
    ) -> None:
        self.coordinator = hass.data[DOMAIN][entry.unique_id]["coordinator"]
        super().__init__(self.coordinator)
        self._hon = hass.data[DOMAIN][entry.unique_id]["hon"]
        self._hass = hass
        self._entry = entry
        self._device: HonAppliance = device

        if description is not None:
            self.entity_description = description
            self._attr_unique_id = f"{self._device.unique_id}{description.key}"
        else:
            self._attr_unique_id = self._device.unique_id
        self._handle_coordinator_update(update=False)

    @property
    def device_info(self) -> DeviceInfo | Any:
        if (parent_id := self._parent_device_id()) is not None:
            return ChildDeviceInfo(
                identifiers={(DOMAIN, self._device.unique_id)},
                name=self._device.nick_name,
                parent_device_id=parent_id,
            )
        return appliance_device_info(self._device)

    def _parent_device_id(self) -> str | None:
        """Registry ID of a two-zone cellar's base device, for its zone devices.

        Child devices need Home Assistant 2026.9; before that, and for every
        other appliance, each pyhon device stays a device of its own.
        """
        if ChildDeviceInfo is None or not wine_cellar.cellar_zone(self._device):
            return None
        identifier = (DOMAIN, self._device.unique_id.rsplit("_z", 1)[0])
        registry = dr.async_get(self._hass)
        if hasattr(registry, "async_get_device_by_identifier"):
            parent = registry.async_get_device_by_identifier(
                identifier, self._entry.entry_id
            )
        else:
            parent = registry.async_get_device(identifiers={identifier})
        return parent.id if parent else None

    @callback
    def _handle_coordinator_update(self, update: bool = True) -> None:
        if update:
            self.schedule_update_ha_state()
