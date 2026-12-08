"""Voicemail and welcome message switches of the Classe 300 EOS bridge (configs voicemail / welcome_message)."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock

import pytest
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.const import ATTR_ENTITY_ID, SERVICE_TURN_OFF, SERVICE_TURN_ON, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.bticino_intercom.const import DOMAIN

from .conftest import BRIDGE_MAC, _build_account, _setup_integration


def _configs_api(account: AsyncMock, configs: dict[str, Any], *, apply_writes: bool = True) -> None:
    """Serve the bridge's configs from a dict that setconfigs updates (like the cloud does)."""

    async def get_configs(home_id: str, module_ids: list[str]) -> dict[str, Any]:
        return {"body": {"home": {"id": home_id, "modules": [{"id": BRIDGE_MAC, **configs}]}}}

    async def set_configs(home_id: str, module_id: str, module_type: str, new: dict[str, Any]) -> dict[str, Any]:
        if apply_writes:
            configs.update(new)
        return {"status": "ok"}

    account.async_get_module_configs = AsyncMock(side_effect=get_configs)
    account.async_set_module_configs = AsyncMock(side_effect=set_configs)


async def _setup(hass, entry, auth, modules, events, ws, signaling, configs, **kwargs) -> AsyncMock:
    account = _build_account(modules, events)
    _configs_api(account, configs, **kwargs)
    await _setup_integration(hass, entry, auth, account, ws, signaling)
    return account


def _switch(hass: HomeAssistant, key: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(SWITCH_DOMAIN, DOMAIN, f"{_entry_id(hass)}_{BRIDGE_MAC}_{key}")
    assert entity_id, f"no {key} switch"
    return entity_id


def _entry_id(hass: HomeAssistant) -> str:
    return hass.config_entries.async_entries(DOMAIN)[0].entry_id


@pytest.fixture
def setup_args(
    mock_config_entry_eos: MockConfigEntry,
    mock_auth_handler: AsyncMock,
    mock_modules_data_eos: dict,
    mock_events_history: list,
    mock_websocket_client: AsyncMock,
    mock_signaling_client: AsyncMock,
    enable_custom_integrations: None,
):
    return (
        mock_config_entry_eos,
        mock_auth_handler,
        mock_modules_data_eos,
        mock_events_history,
        mock_websocket_client,
        mock_signaling_client,
    )


async def test_the_eos_bridge_gets_both_switches_with_the_cloud_values(hass: HomeAssistant, setup_args) -> None:
    await _setup(hass, *setup_args, {"voicemail": True, "welcome_message": False})

    assert hass.states.get(_switch(hass, "voicemail")).state == STATE_ON
    assert hass.states.get(_switch(hass, "welcome_message")).state == STATE_OFF
    entity = er.async_get(hass).async_get(_switch(hass, "voicemail"))
    assert entity.translation_key == "voicemail"


async def test_a_change_is_written_and_confirmed_by_reading_it_back(hass: HomeAssistant, setup_args) -> None:
    configs = {"voicemail": True, "welcome_message": False}
    account = await _setup(hass, *setup_args, configs)
    switch = _switch(hass, "welcome_message")

    await hass.services.async_call(SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: switch}, blocking=True)

    account.async_set_module_configs.assert_awaited_with(
        account.homes[next(iter(account.homes))].id, BRIDGE_MAC, "BNCX", {"welcome_message": True}
    )
    assert hass.states.get(switch).state == STATE_ON
    assert configs["voicemail"] is True, "the other setting is left alone"

    await hass.services.async_call(SWITCH_DOMAIN, SERVICE_TURN_OFF, {ATTR_ENTITY_ID: switch}, blocking=True)
    assert hass.states.get(switch).state == STATE_OFF


async def test_a_change_the_cloud_does_not_confirm_is_an_error(hass: HomeAssistant, setup_args) -> None:
    await _setup(hass, *setup_args, {"voicemail": True, "welcome_message": False}, apply_writes=False)
    switch = _switch(hass, "welcome_message")

    with pytest.raises(HomeAssistantError, match="did not confirm"):
        await hass.services.async_call(SWITCH_DOMAIN, SERVICE_TURN_ON, {ATTR_ENTITY_ID: switch}, blocking=True)
    assert hass.states.get(switch).state == STATE_OFF


async def test_the_switches_are_unavailable_while_the_cloud_cannot_be_read(hass: HomeAssistant, setup_args) -> None:
    from pybticino.exceptions import ApiError

    account = _build_account(setup_args[2], setup_args[3])
    account.async_get_module_configs = AsyncMock(side_effect=ApiError(500, "cloud down"))
    account.async_set_module_configs = AsyncMock()
    await _setup_integration(hass, setup_args[0], setup_args[1], account, setup_args[4], setup_args[5])

    # an EOS bridge has the settings: the switches exist, without a made-up value
    assert hass.states.get(_switch(hass, "voicemail")).state == "unavailable"


async def test_other_bridges_get_the_switches_only_if_their_configs_have_the_keys(
    hass: HomeAssistant, setup_args, mock_config_entry, mock_modules_data
) -> None:
    _entry, auth, _modules, events, ws, signaling = setup_args
    await _setup(hass, mock_config_entry, auth, mock_modules_data, events, ws, signaling, {"dnd": "ringtone_on"})

    registry = er.async_get(hass)
    assert not [
        e for e in er.async_entries_for_config_entry(registry, mock_config_entry.entry_id) if e.domain == SWITCH_DOMAIN
    ]
