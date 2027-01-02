import logging
from importlib.metadata import version
from pathlib import Path
from typing import Any

import awscrt
import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv, aiohttp_client
from homeassistant.helpers import issue_registry as ir
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    APPLIANCES,
    CONF_INTEGRATION,
    CONF_REFRESH_TOKEN,
    DOMAIN,
    INTEGRATION,
    MOBILE_ID,
    PLATFORMS,
)

_LOGGER = logging.getLogger(__name__)

# A failed pyhon import is raised from async_setup_entry, so that the awscrt
# version check runs first: with the old awscrt still loaded, importing the
# new awscrt.mqtt5 fails already here.
_pyhon_import_error: ImportError | None = None
try:
    from pyhon import Hon

    from . import wine_cellar
    from .sensor_descriptions import SENSORS
except ImportError as err:
    _pyhon_import_error = err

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
        is_fixable=True,
        severity=ir.IssueSeverity.ERROR,
        translation_key=ISSUE_RESTART_REQUIRED,
        translation_placeholders={"loaded": loaded, "installed": installed},
    )
    raise ConfigEntryError(
        f"awscrt {installed} was installed while {loaded} was already loaded, "
        "restart Home Assistant"
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    await check_awscrt_version(hass)
    if _pyhon_import_error is not None:
        raise _pyhon_import_error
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

    # pyhon loads the state parameters after an empty command response, but
    # skips them on a command parsing error that a retry may never resolve.
    for device in hon.appliances:
        if (
            device.appliance_type in SENSORS
            and not device.commands
            and device.attributes.get("parameters")
        ):
            await hon.close()
            raise ConfigEntryNotReady(
                f"No hOn commands available for {APPLIANCES[device.appliance_type]}"
            )

    coordinator: DataUpdateCoordinator[dict[str, Any]] = DataUpdateCoordinator(
        hass, _LOGGER, name=DOMAIN
    )
    hon.subscribe_updates(coordinator.async_set_updated_data)

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.unique_id] = {"hon": hon, "coordinator": coordinator}

    wine_cellar.async_prepare_devices(hass, entry, hon.appliances)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    refresh_token = hass.data[DOMAIN][entry.unique_id]["hon"].api.auth.refresh_token

    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_REFRESH_TOKEN: refresh_token}
    )
    unload = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload:
        # Stops MQTT and the maintenance refresh; a reload would leave them running
        await hass.data[DOMAIN].pop(entry.unique_id)["hon"].close()
        if not hass.data[DOMAIN]:
            hass.data.pop(DOMAIN, None)
    return unload
