"""The signaling client, with a resubscribe that waits for the server's ack.

pybticino 1.10.1 sends the resubscribe and returns at once, so an answer sent
right after it can reach the server before the fresh token does. The fix is
merged in pybticino (k-the-hidden-hero/pybticino#37, by fabioscarparo) but not
released yet; this subclass carries it until a release does, and then goes.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from pybticino import SignalingClient as _PybticinoSignalingClient
from pybticino.exceptions import PyBticinoException

_LOGGER = logging.getLogger(__name__)

RESUBSCRIBE_ACK_TIMEOUT = 10.0


class SignalingClient(_PybticinoSignalingClient):
    """pybticino's SignalingClient whose resubscribe() returns once the server has acked it."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Initialize the client."""
        super().__init__(*args, **kwargs)
        self._resubscribe_lock = asyncio.Lock()
        self._pending_subscribe_ack: asyncio.Future[dict[str, Any]] | None = None

    def _fail_pending_subscribe_ack(self, reason: str) -> None:
        fut, self._pending_subscribe_ack = self._pending_subscribe_ack, None
        if fut is not None and not fut.done():
            fut.set_exception(PyBticinoException(reason))

    async def disconnect(self) -> None:
        """Disconnect, failing a resubscribe that is still waiting for its ack."""
        self._fail_pending_subscribe_ack("Signaling disconnected before resubscribe ack")
        await super().disconnect()

    async def _handle_message(self, message: dict[str, Any]) -> None:
        # The subscribe ack has no session and correlation id 0.
        fut = self._pending_subscribe_ack
        if (
            fut is not None
            and not fut.done()
            and message.get("type") == "ack"
            and message.get("session_id") is None
            and message.get("correlation_id") in (0, "0")
        ):
            fut.set_result(message)
            return
        await super()._handle_message(message)

    async def resubscribe(self, timeout: float = RESUBSCRIBE_ACK_TIMEOUT) -> None:
        """Subscribe again with a fresh token on the open connection and wait for the ack.

        Raises:
            PyBticinoException: If not connected, if the ack reports an error,
                or if no ack arrives in time.

        """
        async with self._resubscribe_lock:
            if not self._websocket or not self._is_connected:
                raise PyBticinoException("Cannot resubscribe: no active signaling connection")
            access_token = await self._auth_handler.get_access_token()
            subscribe_msg = {
                "action": "subscribe",
                "access_token": access_token,
                "app_type": "app_security",
                "version": "1.0",
                "platform": "android",
            }
            ack_future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
            self._pending_subscribe_ack = ack_future
            _LOGGER.info("Re-subscribing signaling with fresh token")
            try:
                await self._websocket.send(json.dumps(subscribe_msg))
                ack = await asyncio.wait_for(ack_future, timeout=timeout)
            except TimeoutError as err:
                raise PyBticinoException("Timeout waiting for signaling resubscribe ack") from err
            finally:
                if self._pending_subscribe_ack is ack_future:
                    self._pending_subscribe_ack = None
            if ack.get("status") != "ok":
                raise PyBticinoException(f"Signaling resubscription failed: {ack}")
