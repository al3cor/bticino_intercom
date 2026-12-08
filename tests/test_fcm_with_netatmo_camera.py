"""A Classe 300 EOS home that also has a Netatmo camera still answers calls (#126)."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant

from custom_components.bticino_intercom.fcm_push import FCM_CONFIG_FILE, async_start_fcm_listener

from .conftest import BRIDGE_MAC, HOME_ID

pytest.importorskip("pybticino.fcm")

APP_CONFIG = {
    "api_key": "test-api-key",
    "app_id": "1:123456789:android:abcdef0123456789",
    "project_id": "test-project",
    "cert_sha1": "ABCDEF",
}
CAMERA_MAC = "70:ee:50:00:00:01"


@pytest.fixture(autouse=True)
def _remove_config_file(hass: HomeAssistant):
    yield
    Path(hass.config.path(FCM_CONFIG_FILE)).unlink(missing_ok=True)


async def test_fcm_starts_when_a_netatmo_camera_is_listed_first(
    hass: HomeAssistant, coordinator, mock_modules_data_eos: dict
) -> None:
    topology = {CAMERA_MAC: {"id": CAMERA_MAC, "type": "NOC", "name": "Outdoor camera"}, **mock_modules_data_eos}
    acct = coordinator.account
    acct.homes = {
        HOME_ID: MagicMock(
            id=HOME_ID,
            raw_data={"name": "Test Home", "id": HOME_ID},
            modules=[MagicMock(id=mid, raw_data=data) for mid, data in topology.items()],
        )
    }
    acct.async_update_topology = AsyncMock()
    acct.async_get_home_status = AsyncMock(return_value={"body": {"home": {"modules": []}}})
    acct.async_get_events = AsyncMock(return_value={"body": {"home": {"events": []}}})
    coordinator.data = {"homes": {}, "modules": {}, "last_event": {}, "events_history": {}}
    coordinator._main_device_id = None
    coordinator.data = await coordinator._async_update_data()

    with open(hass.config.path(FCM_CONFIG_FILE), "w", encoding="utf-8") as fh:
        fh.write(json.dumps(APP_CONFIG))
    instance = MagicMock()
    instance.async_start = AsyncMock()
    with patch("pybticino.fcm.FcmCallListener", return_value=instance):
        listener = await async_start_fcm_listener(hass, SimpleNamespace(entry_id="e1"), MagicMock(), coordinator)

    assert coordinator.main_device_id == BRIDGE_MAC
    assert listener is instance
