"""The signaling resubscribe waits for the server's ack (pybticino#37, not yet released)."""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from pybticino.exceptions import PyBticinoException

from custom_components.bticino_intercom.signaling import SignalingClient


def _client():
    auth = MagicMock()
    auth.get_access_token = AsyncMock(return_value="fresh")
    client = SignalingClient(auth_handler=auth)
    client._websocket = MagicMock()
    client._websocket.send = AsyncMock()
    client._is_connected = True
    return client


async def _ack_after_send(client, ack):
    while not client._websocket.send.await_count:
        await asyncio.sleep(0)
    await client._handle_message(ack)


async def test_returns_after_the_ack():
    client = _client()
    acker = asyncio.create_task(_ack_after_send(client, {"type": "ack", "status": "ok", "correlation_id": 0}))
    await asyncio.wait_for(client.resubscribe(), timeout=2)
    await acker
    sent = json.loads(client._websocket.send.await_args[0][0])
    assert sent["action"] == "subscribe"
    assert sent["access_token"] == "fresh"
    assert client._pending_subscribe_ack is None


async def test_an_error_ack_raises():
    client = _client()
    acker = asyncio.create_task(_ack_after_send(client, {"type": "ack", "status": "error", "correlation_id": "0"}))
    with pytest.raises(PyBticinoException, match="resubscription failed"):
        await asyncio.wait_for(client.resubscribe(), timeout=2)
    await acker


async def test_no_ack_times_out():
    client = _client()
    with pytest.raises(PyBticinoException, match="Timeout"):
        await client.resubscribe(timeout=0.01)
    assert client._pending_subscribe_ack is None


async def test_not_connected_raises():
    client = _client()
    client._is_connected = False
    with pytest.raises(PyBticinoException, match="no active signaling connection"):
        await client.resubscribe()


async def test_other_acks_still_reach_pybticino():
    """An offer ack (with a session) while a resubscribe waits is not taken for the subscribe ack."""
    client = _client()
    client._handle_ack = AsyncMock()
    task = asyncio.create_task(client.resubscribe(timeout=1))
    while not client._websocket.send.await_count:
        await asyncio.sleep(0)
    offer_ack = {"type": "ack", "status": "ok", "session_id": "s1", "tag_id": "t", "correlation_id": "42"}
    await client._handle_message(offer_ack)
    client._handle_ack.assert_awaited_once_with(offer_ack)
    assert not task.done()
    await client._handle_message({"type": "ack", "status": "ok", "correlation_id": 0})
    await task


async def test_disconnect_fails_a_waiting_resubscribe():
    client = _client()
    task = asyncio.create_task(client.resubscribe(timeout=5))
    while not client._websocket.send.await_count:
        await asyncio.sleep(0)
    client._fail_pending_subscribe_ack("Signaling disconnected before resubscribe ack")
    with pytest.raises(PyBticinoException, match="disconnected"):
        await task
