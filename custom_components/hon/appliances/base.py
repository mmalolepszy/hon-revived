"""Helpers shared by all appliance types."""

from homeassistant.helpers.entity import DeviceInfo
from pyhon.appliance import HonAppliance

from ..const import DOMAIN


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
