"""The bridge is the intercom, not a Netatmo camera in the same home (#126, #135).

A Netatmo home can hold Netatmo cameras (NOC outdoor, NACamera indoor) next to
the intercom. Their module ids are MAC addresses too, and the cloud may list
them first. Taking the first MAC id as the bridge then sends live view, Call
Home and the bridge sensors to the camera.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.bticino_intercom.const import DOMAIN
from custom_components.bticino_intercom.coordinator import BticinoIntercomCoordinator, find_bridge_module

from .conftest import BRIDGE_MAC, EXTERNAL_UNIT_ID, HOME_ID, _build_account, _setup_integration

CAMERA_MAC = "70:ee:50:00:00:01"
INDOOR_CAMERA_MAC = "70:ee:50:00:00:02"

NETATMO_OUTDOOR_CAMERA = {
    "id": CAMERA_MAC,
    "type": "NOC",
    "name": "Outdoor camera",
    "firmware_name": "3.3.1",
    "wifi_strength": 60,
}
NETATMO_INDOOR_CAMERA = {"id": INDOOR_CAMERA_MAC, "type": "NACamera", "name": "Indoor camera"}


def _module(module_id: str, raw: dict[str, Any] | None) -> MagicMock:
    return MagicMock(id=module_id, raw_data=raw)


def _camera_first(modules_by_id: dict[str, Any]) -> dict[str, Any]:
    """Return the topology with a Netatmo outdoor camera listed before the intercom."""
    return {CAMERA_MAC: NETATMO_OUTDOOR_CAMERA, **modules_by_id}


class TestFindBridgeModule:
    """The choice among the modules whose id is a MAC address."""

    def test_intercom_type_wins_over_a_camera_listed_first(self, mock_modules_data_eos: dict) -> None:
        modules = [_module(mid, data) for mid, data in _camera_first(mock_modules_data_eos).items()]

        bridge, certain = find_bridge_module(modules)

        assert bridge.id == BRIDGE_MAC
        assert certain is True

    @pytest.mark.parametrize("bridge_type", ["BNC1", "BNCX", "BDIY"])
    def test_every_intercom_bridge_type_is_recognised(self, bridge_type: str) -> None:
        modules = [
            _module(INDOOR_CAMERA_MAC, NETATMO_INDOOR_CAMERA),
            _module(BRIDGE_MAC, {"id": BRIDGE_MAC, "type": bridge_type}),
        ]

        bridge, certain = find_bridge_module(modules)

        assert bridge.id == BRIDGE_MAC
        assert certain is True

    def test_unknown_bridge_type_is_found_through_the_modules_that_name_it(self) -> None:
        """A future bridge type is still found: its units name it in their ``bridge`` field."""
        modules = [
            _module(CAMERA_MAC, NETATMO_OUTDOOR_CAMERA),
            _module(BRIDGE_MAC, {"id": BRIDGE_MAC, "type": "BNZZ"}),
            _module(EXTERNAL_UNIT_ID, {"id": EXTERNAL_UNIT_ID, "type": "BNEU", "bridge": BRIDGE_MAC}),
        ]

        bridge, certain = find_bridge_module(modules)

        assert bridge.id == BRIDGE_MAC
        assert certain is True

    def test_without_any_hint_the_first_mac_is_a_guess(self) -> None:
        modules = [
            _module(CAMERA_MAC, NETATMO_OUTDOOR_CAMERA),
            _module(EXTERNAL_UNIT_ID, {"id": EXTERNAL_UNIT_ID, "type": "BNEU"}),
        ]

        bridge, certain = find_bridge_module(modules)

        assert bridge.id == CAMERA_MAC
        assert certain is False

    def test_no_mac_module_means_no_bridge(self) -> None:
        bridge, certain = find_bridge_module([_module(EXTERNAL_UNIT_ID, {"type": "BNEU"})])

        assert bridge is None
        assert certain is False

    def test_module_without_raw_data_does_not_crash(self) -> None:
        bridge, _ = find_bridge_module([_module(CAMERA_MAC, None), _module(BRIDGE_MAC, {"type": "BNCX"})])

        assert bridge.id == BRIDGE_MAC


def _arm_topology(coordinator: BticinoIntercomCoordinator, modules_by_id: dict[str, Any]) -> None:
    acct = coordinator.account
    acct.homes = {
        HOME_ID: MagicMock(
            id=HOME_ID,
            raw_data={"name": "Test Home", "id": HOME_ID},
            modules=[_module(mid, data) for mid, data in modules_by_id.items()],
        )
    }
    acct.async_update_topology = AsyncMock()
    acct.async_get_home_status = AsyncMock(return_value={"body": {"home": {"modules": []}}})
    acct.async_get_events = AsyncMock(return_value={"body": {"home": {"events": []}}})


class TestCoordinatorBridge:
    """What the coordinator keeps as the bridge across polls."""

    async def test_poll_keeps_the_intercom_as_bridge(
        self, coordinator: BticinoIntercomCoordinator, mock_modules_data_eos: dict
    ) -> None:
        coordinator.data = {"homes": {}, "modules": {}, "last_event": {}, "events_history": {}}
        coordinator._main_device_id = None
        _arm_topology(coordinator, _camera_first(mock_modules_data_eos))

        await coordinator._async_update_data()

        assert coordinator.main_device_id == BRIDGE_MAC

    async def test_partial_topology_with_only_the_camera_keeps_the_known_bridge(
        self, coordinator: BticinoIntercomCoordinator, mock_modules_data_eos: dict
    ) -> None:
        """The intercom is missing from one poll: the camera must not take its place."""
        coordinator.data = {
            "homes": {},
            "modules": _camera_first(mock_modules_data_eos),
            "last_event": {},
            "events_history": {},
        }
        coordinator._main_device_id = BRIDGE_MAC
        _arm_topology(coordinator, {CAMERA_MAC: NETATMO_OUTDOOR_CAMERA})

        result = await coordinator._async_update_data()

        assert coordinator.main_device_id == BRIDGE_MAC
        assert BRIDGE_MAC in result["modules"]


@pytest.fixture
async def setup_eos_with_camera_first(
    hass: HomeAssistant,
    mock_config_entry_eos: MockConfigEntry,
    mock_auth_handler: AsyncMock,
    mock_modules_data_eos: dict,
    mock_events_history: list,
    mock_websocket_client: AsyncMock,
    mock_signaling_client: AsyncMock,
    enable_custom_integrations: None,
) -> MockConfigEntry:
    """Set up an EOS home whose topology lists a Netatmo camera before the BNCX."""
    account = _build_account(_camera_first(mock_modules_data_eos), mock_events_history)
    return await _setup_integration(
        hass, mock_config_entry_eos, mock_auth_handler, account, mock_websocket_client, mock_signaling_client
    )


async def test_bridge_device_is_the_intercom(hass: HomeAssistant, setup_eos_with_camera_first: MockConfigEntry) -> None:
    """The bridge device in the registry is the BNCX; no device is made for the camera."""
    registry = dr.async_get(hass)
    devices = dr.async_entries_for_config_entry(registry, setup_eos_with_camera_first.entry_id)
    identifiers = {ident for device in devices for (domain, ident) in device.identifiers if domain == DOMAIN}

    assert BRIDGE_MAC in identifiers
    assert CAMERA_MAC not in identifiers
    bridge_device = next(device for device in devices if (DOMAIN, BRIDGE_MAC) in device.identifiers)
    assert bridge_device.model == "Classe 300 EOS"
    assert bridge_device.model_id == "BNCX"
