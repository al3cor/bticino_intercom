"""Settings of the intercom bridge kept in the cloud configs: voicemail and welcome message.

The Classe 300 EOS (BNCX) keeps two settings of the official app in the module
configs (``/syncapi/v1/getconfigs``) of its bridge:

- ``voicemail``: the answering machine that records a message after an
  unanswered call;
- ``welcome_message``: the message the user recorded in the app, played to the
  visitor when the call is not answered (e.g. "leave the parcel on the porch").

They are read every 15 minutes and right after each change. A change made in the
app shows up here at the next read. The configs endpoint counts against the
cloud's per-user rate limit (k-the-hidden-hero/bticino_intercom#134), hence the
long interval.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator, UpdateFailed
from pybticino.exceptions import PyBticinoException

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

BRIDGE_CONFIG_INTERVAL = timedelta(minutes=15)

# Config key -> entity translation key and icon.
BRIDGE_CONFIG_SWITCHES: dict[str, tuple[str, str]] = {
    "voicemail": ("voicemail", "mdi:voicemail"),
    "welcome_message": ("welcome_message", "mdi:account-voice"),
}

# Bridges known to keep these keys; others get the switches only if their
# configs carry the key.
BRIDGES_WITH_CONFIG_SWITCHES = ("BNCX",)


class BridgeConfigCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Reads the bridge's module configs; the data is that module's config dict."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, account: Any, home_id: str, bridge_id: str) -> None:
        """Initialize the coordinator for one bridge."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} bridge configs",
            update_interval=BRIDGE_CONFIG_INTERVAL,
        )
        self.account = account
        self.home_id = home_id
        self.bridge_id = bridge_id

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            response = await self.account.async_get_module_configs(self.home_id, [self.bridge_id])
        except PyBticinoException as err:
            raise UpdateFailed(f"Could not read the bridge configs: {err}") from err
        modules = (response or {}).get("body", {}).get("home", {}).get("modules", [])
        for module in modules:
            if module.get("id") == self.bridge_id:
                return module
        raise UpdateFailed(f"The configs carry no bridge {self.bridge_id}")


async def async_bridge_config_switches(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: Any
) -> list[BridgeConfigSwitch]:
    """Return the voicemail and welcome message switches of this entry's bridge, if it has them."""
    bridge_id = coordinator.main_device_id
    if not bridge_id:
        return []
    bridge_type = str((coordinator.data or {}).get("modules", {}).get(bridge_id, {}).get("type") or "")
    if not bridge_type.startswith(("BNC", "BDI")):
        return []

    configs = BridgeConfigCoordinator(hass, entry, coordinator.account, coordinator.home_id, bridge_id)
    await configs.async_refresh()
    known = bridge_type in BRIDGES_WITH_CONFIG_SWITCHES
    keys = [key for key in BRIDGE_CONFIG_SWITCHES if known or key in (configs.data or {})]
    return [BridgeConfigSwitch(configs, coordinator, bridge_type, key) for key in keys]


class BridgeConfigSwitch(CoordinatorEntity[BridgeConfigCoordinator], SwitchEntity):
    """A boolean setting of the bridge, written with setconfigs and confirmed by reading it back."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, configs: BridgeConfigCoordinator, coordinator: Any, bridge_type: str, key: str) -> None:
        """Initialize the switch for one config key."""
        super().__init__(configs)
        self._coordinator = coordinator
        self._bridge_type = bridge_type
        self._key = key
        self._attr_translation_key, self._attr_icon = BRIDGE_CONFIG_SWITCHES[key]
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{configs.bridge_id}_{key}"

    @property
    def device_info(self) -> DeviceInfo:
        """Attach the switch to the bridge device."""
        return DeviceInfo(identifiers={(DOMAIN, self.coordinator.bridge_id)})

    @property
    def available(self) -> bool:
        """Available while the last read succeeded and carried the key."""
        return super().available and isinstance((self.coordinator.data or {}).get(self._key), bool)

    @property
    def is_on(self) -> bool | None:
        """Return the value last read from the cloud."""
        value = (self.coordinator.data or {}).get(self._key)
        return value if isinstance(value, bool) else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Switch the setting on."""
        await self._async_set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Switch the setting off."""
        await self._async_set(False)

    async def _async_set(self, value: bool) -> None:
        configs = self.coordinator
        try:
            await configs.account.async_set_module_configs(
                configs.home_id, configs.bridge_id, self._bridge_type, {self._key: value}
            )
        except PyBticinoException as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="config_change_failed",
                translation_placeholders={"setting": self._key, "error": str(err)},
            ) from err
        # The value read back is what counts: an automation relying on the
        # switch learns when the change did not take.
        await configs.async_refresh()
        if (configs.data or {}).get(self._key) is not value:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="config_not_confirmed",
                translation_placeholders={"setting": self._key, "value": str(value).lower()},
            )
