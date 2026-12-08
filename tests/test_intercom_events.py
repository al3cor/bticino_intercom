"""The intercom keeps its own events, not a Netatmo camera's in the same home."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

from custom_components.bticino_intercom.coordinator import EVENTS_FETCHED, intercom_events

from .conftest import BRIDGE_MAC, EXTERNAL_UNIT_ID, HOME_ID

CAMERA_MAC = "70:ee:50:00:00:01"
MODULES = {
    BRIDGE_MAC: {"id": BRIDGE_MAC, "type": "BNCX"},
    EXTERNAL_UNIT_ID: {"id": EXTERNAL_UNIT_ID, "type": "BNEU", "bridge": BRIDGE_MAC},
    CAMERA_MAC: {"id": CAMERA_MAC, "type": "NOC"},
}
CAMERA_EVENT = {"id": "e1", "type": "outdoor", "module_id": CAMERA_MAC, "subevents": [{"type": "vehicle"}]}
CALL_EVENT = {"id": "e2", "type": "outdoor", "module_id": BRIDGE_MAC, "subevents": [{"type": "missed_call"}]}
UNIT_EVENT = {"id": "e3", "type": "incoming_call", "module_id": EXTERNAL_UNIT_ID}
BARE_EVENT = {"id": "e4", "type": "connection"}


def test_camera_events_are_dropped() -> None:
    kept = intercom_events([CAMERA_EVENT, CALL_EVENT, UNIT_EVENT, BARE_EVENT], BRIDGE_MAC, MODULES)
    assert [e["id"] for e in kept] == ["e2", "e3", "e4"]


def test_without_a_bridge_nothing_is_dropped() -> None:
    assert intercom_events([CAMERA_EVENT, CALL_EVENT], None, MODULES) == [CAMERA_EVENT, CALL_EVENT]


async def test_the_poll_keeps_only_the_intercom_events(coordinator) -> None:
    acct = coordinator.account
    acct.homes = {
        HOME_ID: MagicMock(
            id=HOME_ID,
            raw_data={"name": "Test Home", "id": HOME_ID},
            modules=[MagicMock(id=mid, raw_data=data) for mid, data in MODULES.items()],
        )
    }
    acct.async_update_topology = AsyncMock()
    acct.async_get_home_status = AsyncMock(return_value={"body": {"home": {"modules": []}}})
    acct.async_get_events = AsyncMock(return_value={"body": {"home": {"events": [CAMERA_EVENT, CALL_EVENT]}}})
    coordinator.data = {"homes": {}, "modules": {}, "last_event": {}, "events_history": {}}

    result = await coordinator._async_update_data()

    assert [e["id"] for e in result["events_history"][HOME_ID]] == ["e2"]
    acct.async_get_events.assert_awaited_with(HOME_ID, size=EVENTS_FETCHED)
