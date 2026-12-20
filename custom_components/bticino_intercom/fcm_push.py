"""Classe 300 EOS call offers through Firebase Cloud Messaging.

A Classe 300 EOS (bridge type BNCX) never sends its call offer on the push
WebSocket: the ``BNCX-rtc`` push with the device SDP only reaches FCM push
contexts registered as the Netatmo Android app. Without that offer the
camera cannot answer a ring (answer mode in camera.py needs the device SDP).

It starts by itself: the registration needs no key and no file from the user
(see fcm_client.py). If it fails, the integration works as before: status
pushes only, no answering.

Only ``-rtc`` pushes are forwarded to the coordinator: the status pushes
(incoming_call, missed_call...) already arrive on the WebSocket.
"""

from __future__ import annotations

import importlib
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store
from pybticino import AsyncAccount

from .const import DOMAIN

if TYPE_CHECKING:
    from .coordinator import BticinoIntercomCoordinator
    from .fcm_client import FcmCallListener

_LOGGER = logging.getLogger(__name__)

FCM_STORAGE_VERSION = 1
FCM_BRIDGE_TYPES = ("BNCX",)


def fcm_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Return the store holding this entry's FCM identity (private: it receives the pushes)."""
    return Store(hass, FCM_STORAGE_VERSION, f"{DOMAIN}.fcm.{entry_id}", private=True)


def _bridge_type(coordinator: BticinoIntercomCoordinator) -> str | None:
    bridge_id = coordinator.main_device_id
    modules = (coordinator.data or {}).get("modules", {})
    return modules.get(bridge_id, {}).get("type") if bridge_id else None


async def async_start_fcm_listener(
    hass: HomeAssistant,
    entry: ConfigEntry,
    account: AsyncAccount,
    coordinator: BticinoIntercomCoordinator,
) -> FcmCallListener | None:
    """Start receiving call offers through FCM, when this bridge needs it.

    Never raises: without FCM the integration keeps working on status pushes.
    """
    bridge_type = _bridge_type(coordinator)
    if bridge_type not in FCM_BRIDGE_TYPES:
        return None

    try:
        # firebase-messaging imports protobuf and cryptography: slow, and a blocking
        # import inside the event loop is reported by Home Assistant as a warning.
        fcm = await hass.async_add_import_executor_job(importlib.import_module, f"{__package__}.fcm_client")
    except ImportError as err:
        _LOGGER.warning("FCM support is not installed (%s); incoming calls cannot be answered", err)
        return None

    store = fcm_store(hass, entry.entry_id)
    credentials = await store.async_load()

    @callback
    def _on_push(push: dict[str, Any]) -> None:
        if not str(push.get("push_type", "")).endswith("-rtc"):
            return
        rtc_type = push.get("extra_params", {}).get("data", {}).get("type")
        _LOGGER.debug("FCM %s push (%s)", push.get("push_type"), rtc_type)
        hass.async_create_task(
            coordinator._handle_websocket_message(push),
            f"{DOMAIN} FCM push - {entry.entry_id}",
        )

    @callback
    def _on_credentials(new_credentials: dict[str, Any]) -> None:
        hass.async_create_task(store.async_save(new_credentials), f"{DOMAIN} FCM credentials save")

    listener = fcm.FcmCallListener(
        account,
        _on_push,
        credentials=credentials,
        on_credentials_updated=_on_credentials,
    )
    try:
        await listener.async_start()
    except Exception as err:
        _LOGGER.warning("Could not start FCM call offers: %s; incoming calls cannot be answered", err)
        return None
    _LOGGER.info("Receiving call offers through FCM for bridge %s", coordinator.main_device_id)
    return listener
