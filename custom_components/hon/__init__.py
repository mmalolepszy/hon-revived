import logging
from importlib.metadata import version
from pathlib import Path
from typing import Any

import awscrt
import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import config_validation as cv, aiohttp_client
from homeassistant.helpers import issue_registry as ir
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from pyhon import Hon
from pyhon.appliance import HonAppliance

from . import wine_cellar
from .const import (
    CONF_INTEGRATION,
    CONF_REFRESH_TOKEN,
    DOMAIN,
    INTEGRATION,
    MOBILE_ID,
    PLATFORMS,
)
from .entity import appliance_device_info

_LOGGER = logging.getLogger(__name__)

# pyhon logs every record twice; the HA log gets only the anonymized pyhon_ha copy.
# The NullHandler stops Python's last-resort handler printing raw records to stderr.
logging.getLogger("pyhon").addHandler(logging.NullHandler())
logging.getLogger("pyhon").propagate = False
logging.getLogger("pyhon_ha").propagate = True

HON_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_EMAIL): cv.string,
        vol.Required(CONF_PASSWORD): cv.string,
    }
)

CONFIG_SCHEMA = vol.Schema(
    {DOMAIN: vol.Schema(vol.All(cv.ensure_list, [HON_SCHEMA]))},
    extra=vol.ALLOW_EXTRA,
)

ISSUE_RESTART_REQUIRED = "restart_required"


async def check_awscrt_version(hass: HomeAssistant) -> None:
    # HA upgrades awscrt when installing pyhon after another integration
    # (e.g. cloud via botocore) has already loaded the old binary
    loaded = awscrt.__version__
    installed = await hass.async_add_executor_job(version, "awscrt")
    if loaded == installed:
        ir.async_delete_issue(hass, DOMAIN, ISSUE_RESTART_REQUIRED)
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        ISSUE_RESTART_REQUIRED,
        is_fixable=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key=ISSUE_RESTART_REQUIRED,
        translation_placeholders={"loaded": loaded, "installed": installed},
    )
    raise ConfigEntryError(
        f"awscrt {installed} was installed while {loaded} was already loaded, "
        "restart Home Assistant"
    )


@callback
def _async_prepare_wine_cellars(
    hass: HomeAssistant, entry: ConfigEntry, appliances: list[HonAppliance]
) -> None:
    """Two-zone cellars: register the base devices before their zone devices
    (child devices need their parent registered) and remove the entities each
    device no longer creates."""
    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)
    for device in appliances:
        if (zone := wine_cellar.cellar_zone(device)) is None:
            continue
        if zone == 0:
            device_registry.async_get_or_create(
                config_entry_id=entry.entry_id, **appliance_device_info(device)
            )
        for unique_id in wine_cellar.stale_unique_ids(device):
            for platform in ("climate", "sensor", "light", "switch"):
                if entity_id := entity_registry.async_get_entity_id(
                    platform, DOMAIN, unique_id
                ):
                    entity_registry.async_remove(entity_id)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    await check_awscrt_version(hass)
    session = aiohttp_client.async_get_clientsession(hass)
    if (config_dir := hass.config.config_dir) is None:
        raise ValueError("Missing Config Dir")
    hon = await Hon(
        email=entry.data[CONF_EMAIL],
        password=entry.data[CONF_PASSWORD],
        mobile_id=MOBILE_ID,
        session=session,
        test_data_path=Path(config_dir),
        refresh_token=entry.data.get(CONF_REFRESH_TOKEN, ""),
    ).create()

    # Save the new refresh token; entries created before the marker get it here
    hass.config_entries.async_update_entry(
        entry,
        data={
            **entry.data,
            CONF_REFRESH_TOKEN: hon.api.auth.refresh_token,
            CONF_INTEGRATION: INTEGRATION,
        },
    )

    coordinator: DataUpdateCoordinator[dict[str, Any]] = DataUpdateCoordinator(
        hass, _LOGGER, name=DOMAIN
    )
    hon.subscribe_updates(coordinator.async_set_updated_data)

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.unique_id] = {"hon": hon, "coordinator": coordinator}

    _async_prepare_wine_cellars(hass, entry, hon.appliances)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    refresh_token = hass.data[DOMAIN][entry.unique_id]["hon"].api.auth.refresh_token

    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_REFRESH_TOKEN: refresh_token}
    )
    unload = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload:
        if not hass.data[DOMAIN]:
            hass.data.pop(DOMAIN, None)
    return unload
