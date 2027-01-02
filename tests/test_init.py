import importlib
import logging
import sys
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from pyhon import Hon, log
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.hon import ISSUE_RESTART_REQUIRED, check_awscrt_version
from custom_components.hon.const import (
    CONF_INTEGRATION,
    CONF_REFRESH_TOKEN,
    DOMAIN,
    INTEGRATION,
)
from tests.conftest import FakeHon, entity_id, make_appliance
from tests.wine_cellar_data import FakeApi


async def test_setup_marks_existing_entry(hass: HomeAssistant) -> None:
    # An entry created before the marker existed (also the format of Andre0512/hon)
    data = {CONF_EMAIL: "test@example.com", CONF_PASSWORD: "password"}
    entry = MockConfigEntry(domain=DOMAIN, unique_id=data[CONF_EMAIL], data=data)
    entry.add_to_hass(hass)
    hon = MagicMock()
    hon.api.auth.refresh_token = "token"
    hon.close = AsyncMock()
    with (
        patch("custom_components.hon.Hon") as hon_class,
        patch.object(hass.config_entries, "async_forward_entry_setups", AsyncMock()),
        patch.object(
            hass.config_entries,
            "async_unload_platforms",
            AsyncMock(return_value=True),
        ),
    ):
        hon_class.return_value.create = AsyncMock(return_value=hon)
        assert await hass.config_entries.async_setup(entry.entry_id)
        assert entry.data == {
            **data,
            CONF_REFRESH_TOKEN: "token",
            CONF_INTEGRATION: INTEGRATION,
        }
        assert await hass.config_entries.async_unload(entry.entry_id)
    hon.close.assert_awaited_once()
    assert DOMAIN not in hass.data


@pytest.mark.parametrize("appliance_type", ["TD", "AC"])
async def test_setup_retries_on_empty_commands(
    hass: HomeAssistant, appliance_type: str
) -> None:
    api = FakeApi(
        state={"machMode": "0"},
        appliance={
            "applianceTypeName": appliance_type,
            "macAddress": "00-00-00-00-00-01",
        },
    )
    with patch.object(api, "load_commands", return_value={}):
        hon = FakeHon([await make_appliance(api)])
    data = {CONF_EMAIL: "test@example.com", CONF_PASSWORD: "password"}
    entry = MockConfigEntry(domain=DOMAIN, unique_id=data[CONF_EMAIL], data=data)
    entry.add_to_hass(hass)
    with (
        patch("custom_components.hon.Hon", return_value=hon),
        patch.object(hass.config_entries, "async_forward_entry_setups") as forward,
    ):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert entry.data[CONF_REFRESH_TOKEN] == hon.api.auth.refresh_token
    assert hon.closed
    assert DOMAIN not in hass.data
    forward.assert_not_awaited()


async def test_setup_keeps_other_appliances_after_command_parse_error(
    hass: HomeAssistant, hon: FakeHon
) -> None:
    # pyhon keeps the appliance but skips loading its attributes on a parse error.
    dryer = {"applianceTypeName": "TD", "macAddress": "00-00-00-00-00-01"}
    api = FakeApi(state={"machMode": "0"}, appliance=dryer)
    client = Hon()
    with patch.object(api, "load_commands", side_effect=ValueError):
        # pylint: disable-next=protected-access
        await client._create_appliance(dryer, api)  # type: ignore[arg-type]
    hon.appliances += client.appliances
    data = {CONF_EMAIL: "test@example.com", CONF_PASSWORD: "password"}
    entry = MockConfigEntry(domain=DOMAIN, unique_id=data[CONF_EMAIL], data=data)
    entry.add_to_hass(hass)
    with patch("custom_components.hon.Hon", return_value=hon):
        assert await hass.config_entries.async_setup(entry.entry_id)
    assert entity_id(hass, "button", "_create_data_archive")
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_awscrt_upgraded_while_loaded_needs_restart(hass: HomeAssistant) -> None:
    data = {CONF_EMAIL: "test@example.com", CONF_PASSWORD: "password"}
    entry = MockConfigEntry(domain=DOMAIN, unique_id=data[CONF_EMAIL], data=data)
    entry.add_to_hass(hass)
    with (
        patch("custom_components.hon.awscrt.__version__", "0.31.1"),
        patch("custom_components.hon.version", return_value="0.36.1"),
        patch("custom_components.hon.Hon") as hon_class,
    ):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    hon_class.assert_not_called()
    issue = ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_RESTART_REQUIRED)
    assert issue is not None
    assert issue.translation_placeholders == {"loaded": "0.31.1", "installed": "0.36.1"}

    await check_awscrt_version(hass)
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_RESTART_REQUIRED) is None


def test_failed_pyhon_import_does_not_break_integration_import(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # the import rebinds custom_components.hon, monkeypatch restores it afterwards
    package = sys.modules["custom_components"]
    monkeypatch.setattr(package, "hon", sys.modules["custom_components.hon"])
    monkeypatch.setitem(sys.modules, "pyhon", None)
    monkeypatch.delitem(sys.modules, "custom_components.hon")
    monkeypatch.delitem(sys.modules, "custom_components.hon.wine_cellar")
    module = importlib.import_module("custom_components.hon")
    error = module._pyhon_import_error  # pylint: disable=protected-access
    assert isinstance(error, ImportError)


async def test_failed_pyhon_import_after_awscrt_upgrade_needs_restart(
    hass: HomeAssistant,
) -> None:
    # Old awscrt.io still loaded, new awscrt.mqtt5 on disk (hon#130)
    data = {CONF_EMAIL: "test@example.com", CONF_PASSWORD: "password"}
    entry = MockConfigEntry(domain=DOMAIN, unique_id=data[CONF_EMAIL], data=data)
    entry.add_to_hass(hass)
    error = ImportError("cannot import name 'ExponentialBackoffJitterMode'")
    with (
        patch("custom_components.hon._pyhon_import_error", error),
        patch("custom_components.hon.awscrt.__version__", "0.36.1"),
        patch("custom_components.hon.version", return_value="0.38.3"),
    ):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    issue = ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_RESTART_REQUIRED)
    assert issue is not None
    assert issue.translation_placeholders == {"loaded": "0.36.1", "installed": "0.38.3"}


async def test_failed_pyhon_import_without_awscrt_upgrade_is_raised(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    data = {CONF_EMAIL: "test@example.com", CONF_PASSWORD: "password"}
    entry = MockConfigEntry(domain=DOMAIN, unique_id=data[CONF_EMAIL], data=data)
    entry.add_to_hass(hass)
    error = ImportError("broken pyhon")
    with patch("custom_components.hon._pyhon_import_error", error):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_RESTART_REQUIRED) is None
    assert "broken pyhon" in caplog.text


class ListHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def test_ha_log_gets_only_anonymized_pyhon_records(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # caplog also captures non-propagating loggers, so collect at the root logger
    handler = ListHandler()
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        log.get_logger("pyhon.test").warning("mac 34-94-54-c6-bc-a8")
    finally:
        root.removeHandler(handler)
    assert [(r.name, r.getMessage()) for r in handler.records] == [
        ("pyhon_ha.test", f"mac {log.mac_hash('34-94-54-c6-bc-a8')}")
    ]
    assert not capsys.readouterr().err
