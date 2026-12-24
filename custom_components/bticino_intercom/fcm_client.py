"""Call pushes through Firebase Cloud Messaging, the way the Android app gets them.

A Classe 300 EOS (BNCX) never puts its call offer on the push WebSocket: the
``BNCX-rtc`` push (the device SDP with session_id and tag_id) only reaches FCM
push contexts registered as the Netatmo Android app, and the WebSocket gets
``BNCX-incoming_call`` alone. This module registers an FCM client as that app,
adds its token to the account with ``/api/addpushcontext`` and hands every push
to a callback in the same shape as a WebSocket push.

No key and no file from the user: the registration checks in to Google as an
Android device and asks c2dm/register3 for a token with the app's public
identifiers only (package, signing certificate fingerprint, sender id). Google
gives an Android-type check-in a token without a Firebase Installations token,
so no Firebase API key is needed (k-the-hidden-hero/bticino_intercom 0bb04c5).

Ported from fedem95/pybticino ``fcm.py`` (eos-fcm-main 8f86abd, MIT), the code
tested on a Classe 300 EOS, so the integration needs only released packages.
It belongs in pybticino and goes back there when pybticino ships FCM.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import logging
from collections.abc import Callable
from typing import Any

import aiohttp
from firebase_messaging import FcmPushClient, FcmPushClientConfig, FcmRegisterConfig
from firebase_messaging.const import GCM_REGISTER_URL
from firebase_messaging.fcmregister import FcmRegister
from firebase_messaging.proto.android_checkin_pb2 import DEVICE_ANDROID_OS, AndroidCheckinProto
from firebase_messaging.proto.checkin_pb2 import AndroidCheckinRequest
from pybticino import AsyncAccount
from pybticino.const import DEFAULT_ANDROID_VERSION, DEFAULT_APP_VERSION, DEFAULT_BUILD_NUMBER, DEFAULT_DEVICE_INFO
from pybticino.exceptions import PyBticinoException

_LOGGER = logging.getLogger(__name__)

# The Netatmo Home + Security app (com.netatmo.camera 4.1.1.3). All public: the
# package name, its signing certificate's SHA-1 and its Firebase ids.
APP_PACKAGE = "com.netatmo.camera"
APP_CERT_SHA1 = "CDAF5D982A79B76743546599A87F7C45BAC269D8"
FIREBASE_PROJECT_ID = "security-7228d"
FIREBASE_APP_ID = "1:514810499773:android:ed5e6854097137cb"
FIREBASE_SENDER_ID = FIREBASE_APP_ID.split(":")[1]
# firebase-messaging requires an api_key field; nothing on this path sends it.
FIREBASE_CONFIG = FcmRegisterConfig(
    project_id=FIREBASE_PROJECT_ID,
    app_id=FIREBASE_APP_ID,
    api_key="unused",
    messaging_sender_id=FIREBASE_SENDER_ID,
)

PUSH_TYPE = "Android"
PUSH_APP_TYPE = "app_camera"

# What an Android 13 device with recent Play services sends to c2dm/register3.
_GMS_VERSION = "243930038"
_ANDROID_SDK = "33"
_FCM_CLIENT_VERSION = "fcm-24.0.0"
_FIREBASE_APP_NAME_HASH = (
    base64.urlsafe_b64encode(hashlib.sha1(b"[DEFAULT]", usedforsecurity=False).digest()).decode().rstrip("=")
)
# PHONE_REGISTRATION_ERROR is common right after a new checkin; a retry clears it.
_REGISTER_ATTEMPTS = 5

# A dropped FCM connection is reopened by a new client after these waits,
# doubling from the first to the last; a connection that stayed up for
# RECONNECT_STABLE_SECONDS starts the waits over.
RECONNECT_DELAY_INITIAL = 5.0
RECONNECT_DELAY_MAX = 300.0
RECONNECT_STABLE_SECONDS = 300.0
_sleep = asyncio.sleep  # the reconnect wait; tests replace it

OnPushCallback = Callable[[dict[str, Any]], None]
OnCredentialsCallback = Callable[[dict[str, Any]], None]


class _AndroidCheckinRegister(FcmRegister):
    """FcmRegister that checks in as an Android device instead of Chrome.

    c2dm/register3 gives a token without a Firebase Installations token only to
    an Android-type device; a Chrome check-in gets PHONE_REGISTRATION_ERROR.
    """

    def _get_checkin_payload(self, android_id: int | None = None, security_token: int | None = None) -> Any:
        checkin = AndroidCheckinProto()
        checkin.type = DEVICE_ANDROID_OS
        payload = AndroidCheckinRequest()
        payload.user_serial_number = 0
        payload.checkin.CopyFrom(checkin)
        payload.version = 3
        if android_id and security_token:
            payload.id = int(android_id)
            payload.security_token = int(security_token)
        return payload


async def async_add_push_context(account: AsyncAccount, context: dict[str, Any]) -> dict[str, Any]:
    """Register a push token so the account's pushes are delivered to it."""
    return await account._async_post_api_request("/api/addpushcontext", json_data=context)


async def async_drop_push_context(account: AsyncAccount, credentials: str, push_type: str) -> dict[str, Any]:
    """Remove a push token registered with async_add_push_context."""
    return await account._async_post_api_request(
        "/api/droppushcontext", json_data={"credentials": credentials, "type": push_type}
    )


def push_context(token: str) -> dict[str, Any]:
    """Return the /api/addpushcontext body the Android app sends for a token."""
    manufacturer, _, model = DEFAULT_DEVICE_INFO.partition("/")
    return {
        "credentials": json.dumps({"device_token": token}, separators=(",", ":")),
        "device_version": f"{manufacturer}+{model}".replace(" ", "+"),
        "os_version": DEFAULT_ANDROID_VERSION,
        "type": PUSH_TYPE,
        "app_version": DEFAULT_BUILD_NUMBER,
        "app_type": PUSH_APP_TYPE,
        "extra_param": "{}",
    }


def parse_push(data: dict[str, Any]) -> dict[str, Any] | None:
    """Turn an FCM push into the shape of a WebSocket push.

    FCM delivers every value as a string, so ``extra_params`` arrives as JSON
    text where the WebSocket has an object. Returns None for a message that is
    not a Netatmo event (no push_type).
    """
    if not data.get("push_type"):
        return None
    push = {key: value for key, value in data.items() if not key.startswith("_")}
    extra: Any = push.get("extra_params")
    if isinstance(extra, str):
        try:
            extra = json.loads(extra)
        except json.JSONDecodeError:
            _LOGGER.debug("FCM push %s has extra_params that are not JSON", push["push_type"])
    push["extra_params"] = extra if isinstance(extra, dict) else {}
    return push


async def _register_android(register: FcmRegister, session: aiohttp.ClientSession) -> dict[str, Any]:
    """Check in to GCM as an Android device and get an FCM token for the app."""
    options = await register.gcm_check_in()
    if not options:
        err_msg = "GCM checkin failed"
        raise PyBticinoException(err_msg)
    android_id, security_token = options["androidId"], options["securityToken"]
    headers = {
        "Authorization": f"AidLogin {android_id}:{security_token}",
        "app": APP_PACKAGE,
        "gcm_ver": _GMS_VERSION,
        "User-Agent": f"Android-GCM/1.5 ({DEFAULT_DEVICE_INFO.partition('/')[2]})",
    }
    form = {
        "X-subtype": FIREBASE_SENDER_ID,
        "sender": FIREBASE_SENDER_ID,
        "X-app_ver": DEFAULT_BUILD_NUMBER,
        "X-osv": _ANDROID_SDK,
        "X-cliv": _FCM_CLIENT_VERSION,
        "X-gmsv": _GMS_VERSION,
        "X-scope": "*",
        "X-gmp_app_id": FIREBASE_APP_ID,
        "X-firebase-app-name-hash": _FIREBASE_APP_NAME_HASH,
        "X-app_ver_name": DEFAULT_APP_VERSION,
        "app": APP_PACKAGE,
        "device": android_id,
        "app_ver": DEFAULT_BUILD_NUMBER,
        "gcm_ver": _GMS_VERSION,
        "plat": "0",
        "cert": APP_CERT_SHA1.lower(),
        "target_ver": "34",
    }
    last = ""
    for attempt in range(_REGISTER_ATTEMPTS):
        async with session.post(GCM_REGISTER_URL, headers=headers, data=form) as resp:
            last = (await resp.text()).strip()
        if last.startswith("token="):
            return {
                "android": True,
                "gcm": {"android_id": android_id, "security_token": security_token, "app_id": APP_PACKAGE},
                "fcm": {"registration": {"token": last.removeprefix("token=")}},
                "keys": {},
            }
        _LOGGER.debug("FCM register attempt %d failed: %s", attempt + 1, last)
        await _sleep(2 + 2 * attempt)
    err_msg = f"FCM registration failed: {last}"
    raise PyBticinoException(err_msg)


class _AndroidFcmPushClient(FcmPushClient):
    """FcmPushClient for an Android-app registration.

    Messages for an Android app arrive as plain key/value ``app_data``; the base
    class only knows the encrypted web-push form, which needs ``crypto-key``.
    """

    async def _reset(self) -> None:
        """End the connection instead of reconnecting in place.

        firebase-messaging (0.4.5) reconnects in place: while ``_reset`` holds
        its lock and connects again, ``_listen`` keeps reading the old stream.
        Once that stream has failed, ``readexactly`` raises its stored
        exception at once, without yielding, and the nested ``_reset`` returns
        at once because the lock is taken: the listen loop spins without ever
        letting the event loop run, so the reconnect it waits for never
        happens. In Home Assistant that is tens of thousands of log lines a
        second until the process dies.

        Here any error that would reset the connection closes it and stops
        this client; FcmCallListener opens a new one after a growing wait.
        """
        if not self.do_listen:
            return
        _LOGGER.debug("FCM connection failed; closing it")
        # Stops the listen loop (do_listen) and cancels the client's other task.
        self._terminate()
        await self._do_writer_close()

    async def checkin_or_register(self) -> str:
        register = _AndroidCheckinRegister(self.fcm_config, http_client_session=self._http_client_session)
        if self.credentials and self.credentials.get("android"):
            gcm = self.credentials["gcm"]
            if await register.gcm_check_in(gcm["android_id"], gcm["security_token"]):
                return self.credentials["fcm"]["registration"]["token"]
            _LOGGER.info("Saved FCM identity refused at checkin; registering a new one")
        if self._http_client_session is None:
            err_msg = "FCM client needs an HTTP session"
            raise PyBticinoException(err_msg)
        self.credentials = await _register_android(register, self._http_client_session)
        if self.credentials_updated_callback:
            self.credentials_updated_callback(self.credentials)
        return self.credentials["fcm"]["registration"]["token"]

    def _handle_data_message(self, msg: Any) -> None:
        values = {item.key: item.value for item in msg.app_data}
        if values.get("message_type") == "deleted_messages":
            return
        if "crypto-key" in values:
            super()._handle_data_message(msg)
            return
        try:
            self.callback(values, msg.persistent_id, self.callback_context)
        except Exception:
            _LOGGER.exception("Error handling an FCM push")


class FcmCallListener:
    """Receive the account's pushes through FCM, registered as the Android app.

    ``on_push`` gets each Netatmo push in WebSocket shape (see parse_push). It
    runs on the event loop and must not block. The FCM identity is passed in
    as ``credentials`` and handed back through ``on_credentials_updated``
    whenever it changes: keep it private, it lets anyone receive the pushes.
    """

    def __init__(
        self,
        account: AsyncAccount,
        on_push: OnPushCallback,
        credentials: dict[str, Any] | None = None,
        on_credentials_updated: OnCredentialsCallback | None = None,
    ) -> None:
        """Initialize the listener; nothing is contacted until async_start()."""
        self._account = account
        self._on_push = on_push
        self._credentials = credentials
        self._on_credentials_updated = on_credentials_updated
        self._session: aiohttp.ClientSession | None = None
        self._client: _AndroidFcmPushClient | None = None
        self._context: dict[str, Any] | None = None
        self._supervisor: asyncio.Task[None] | None = None

    @property
    def is_registered(self) -> bool:
        """Return True once the token is registered with the account."""
        return self._context is not None

    def _new_client(self) -> _AndroidFcmPushClient:
        return _AndroidFcmPushClient(
            self._handle_push,
            FIREBASE_CONFIG,
            self._credentials,
            self._handle_credentials,
            http_client_session=self._session,
            # One connection attempt per client and no reconnect in place: a
            # failed connection ends the client, and _async_supervise opens a
            # new one after a growing wait (see _AndroidFcmPushClient._reset).
            config=FcmPushClientConfig(abort_on_sequential_error_count=None, connection_retry_count=1),
        )

    async def async_start(self) -> None:
        """Register with FCM, start listening and add the token to the account."""
        self._session = aiohttp.ClientSession()
        self._client = self._new_client()
        try:
            token = await self._client.checkin_or_register()
            await self._client.start()
            context = push_context(token)
            await async_add_push_context(self._account, context)
            self._context = context
        except BaseException:
            await self.async_stop(drop_context=False)
            raise
        self._supervisor = asyncio.create_task(self._async_supervise(), name="bticino_intercom FCM listener")
        _LOGGER.info("FCM push context registered")

    async def _async_supervise(self) -> None:
        """Open a new connection whenever the current one ends, waiting longer each time.

        The token stays registered with the account across reconnects: only
        the connection to FCM is new.
        """
        loop = asyncio.get_running_loop()
        delay = RECONNECT_DELAY_INITIAL
        while True:
            started = loop.time()
            client = self._client
            if client is not None and client.tasks:
                await asyncio.wait(client.tasks, return_when=asyncio.FIRST_COMPLETED)
            await self._async_close_client()
            if loop.time() - started >= RECONNECT_STABLE_SECONDS:
                delay = RECONNECT_DELAY_INITIAL
            _LOGGER.warning("FCM connection ended; reconnecting in %.0f s", delay)
            await _sleep(delay)
            delay = min(delay * 2, RECONNECT_DELAY_MAX)
            try:
                self._client = self._new_client()
                await self._client.start()
            except Exception as err:
                _LOGGER.warning("Could not restart the FCM client: %s", err)
                await self._async_close_client()

    async def _async_close_client(self) -> None:
        """Stop the current client's tasks and close its connection."""
        client, self._client = self._client, None
        if client is None:
            return
        # stop() needs the locks start() creates.
        if client.stopping_lock is not None:
            with contextlib.suppress(Exception):
                await client.stop()
        # A client that ended on its own has already set its state to stopping,
        # and stop() then does nothing: cancel what is left of it here.
        for task in list(getattr(client, "tasks", None) or []):
            if not task.done():
                task.cancel()
        with contextlib.suppress(Exception):
            # firebase-messaging has no public way to close the connection
            await client._do_writer_close()

    async def async_stop(self, drop_context: bool = True) -> None:
        """Stop listening; with drop_context, also remove the token from the account."""
        supervisor, self._supervisor = self._supervisor, None
        if supervisor is not None:
            supervisor.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await supervisor
        if drop_context and self._context:
            try:
                await async_drop_push_context(self._account, self._context["credentials"], PUSH_TYPE)
                _LOGGER.info("FCM push context removed")
            except Exception as err:
                _LOGGER.warning("Could not remove the FCM push context: %s", err)
        self._context = None
        await self._async_close_client()
        session, self._session = self._session, None
        if session:
            await session.close()

    def _handle_credentials(self, credentials: dict[str, Any]) -> None:
        self._credentials = credentials
        if self._on_credentials_updated:
            self._on_credentials_updated(credentials)

    def _handle_push(self, data: dict[str, Any], _persistent_id: str, _context: Any) -> None:
        push = parse_push(data)
        if push is None:
            _LOGGER.debug("Ignoring an FCM message without push_type")
            return
        self._on_push(push)
