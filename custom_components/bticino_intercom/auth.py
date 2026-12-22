"""Recover rejected tokens, with the password login as the last resort."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.storage import Store
from pybticino import AuthHandler
from pybticino.exceptions import ApiError, AuthError, PyBticinoException

from .const import DOMAIN, TOKEN_STORAGE_VERSION

_LOGGER = logging.getLogger(__name__)


class SerializedAuthHandler(AuthHandler):
    """An AuthHandler that renews its token one caller at a time.

    pybticino has no lock around the renewal: requests that find the token
    expired at the same moment each send a refresh, and the cloud may drop the
    token of the first one. Netatmo also emails the user at every password
    login, so a rejected token is renewed with the refresh token first.

    pybticino's get_access_token calls authenticate and _refresh_access_token
    on self: those two must stay without the lock, which is not reentrant.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Initialize the handler and its lock."""
        super().__init__(*args, **kwargs)
        self._renewal_lock = asyncio.Lock()

    @property
    def current_access_token(self) -> str | None:
        """Return the token in use, without renewing it."""
        return self._access_token

    async def get_access_token(self) -> str:
        """Return a valid token; concurrent callers share a single renewal."""
        async with self._renewal_lock:
            return await super().get_access_token()

    def _replaced(self, rejected: str | None) -> bool:
        """Tell whether another caller already replaced the rejected token."""
        return self._access_token is not None and self._access_token != rejected

    async def async_renew(self, rejected: str | None) -> bool:
        """Replace a rejected token without the password; False if impossible."""
        async with self._renewal_lock:
            if self._replaced(rejected):
                return True
            if not self._refresh_token:
                return False
            try:
                await self._refresh_access_token()
            except (ApiError, AuthError) as err:
                _LOGGER.warning("Could not renew a rejected token (%s)", err)
                return False
            return True

    async def async_login(self, rejected: str | None) -> None:
        """Replace a rejected token with a password login."""
        async with self._renewal_lock:
            if self._replaced(rejected):
                return
            _LOGGER.warning("Logging in with the password: Netatmo will email a new login notice")
            await self.authenticate()


def is_invalid_token_error(err: ApiError) -> bool:
    """Recognize rejected credentials, without treating every 403 as expiry."""
    cause: BaseException | None = err
    seen: set[int] = set()
    while isinstance(cause, ApiError) and id(cause) not in seen:
        seen.add(id(cause))
        if cause.status_code == 401 or any(
            message in str(cause.error_message).lower() for message in ("invalid access token", "access token expired")
        ):
            return True
        # AsyncAccount can wrap an HTTP ApiError in ApiError(0, ...).
        cause = cause.__cause__
    return False


async def async_clear_tokens(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove persisted credentials before reauth or a forced password login."""
    await Store(hass, TOKEN_STORAGE_VERSION, f"{DOMAIN}.tokens.{entry.entry_id}").async_remove()


def is_credential_rejection(err: AuthError) -> bool:
    """Require evidence of rejected credentials, not just pybticino's AuthError.

    pybticino also wraps transport errors, server responses and unexpected
    exceptions in AuthError. Follow explicit causes, not exception context:
    a failed refresh can be followed by an unrelated password-login failure.
    Unknown failures remain retryable until the library exposes typed errors.
    """
    cause: BaseException | None = err
    seen: set[int] = set()
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if isinstance(cause, ApiError):
            return cause.status_code in (400, 401)
        if isinstance(cause, (aiohttp.ClientError, TimeoutError, OSError)):
            return False
        if isinstance(cause, AuthError) and cause.__cause__ is None:
            return any(
                message in str(cause).lower() for message in ("invalid credentials", "bad credentials", "invalid_grant")
            )
        cause = cause.__cause__
    return False


def _authentication_error(err: PyBticinoException) -> AuthError | ApiError | None:
    """Unwrap typed causes: WebsocketClient wraps subscription auth errors."""
    cause: BaseException | None = err
    seen: set[int] = set()
    while isinstance(cause, PyBticinoException) and id(cause) not in seen:
        seen.add(id(cause))
        if isinstance(cause, AuthError):
            return cause if is_credential_rejection(cause) else None
        if isinstance(cause, ApiError):
            return cause if is_invalid_token_error(cause) else None
        cause = cause.__cause__
    return None


async def async_with_auth_retry[T](
    hass: HomeAssistant,
    entry: ConfigEntry,
    auth_handler: SerializedAuthHandler,
    operation: Callable[[], Awaitable[T]],
) -> T:
    """Retry an API-rejected token; let HA handle failed password auth.

    An API can reject a locally unexpired token. Each step runs at most once:
    retry with the token another request obtained meanwhile, renew with the
    refresh token, log in with the password. get_access_token already falls
    back from refresh to password authentication, so an AuthError must not
    cause another password login here. Only a credential rejection requests
    reauth; transient and unknown failures retry normally.
    """
    token = auth_handler.current_access_token
    retried = renewed = logged_in = False
    while True:
        try:
            return await operation()
        except PyBticinoException as err:
            auth_error = _authentication_error(err)
            if auth_error is None:
                raise
            if logged_in or isinstance(auth_error, AuthError):
                await async_clear_tokens(hass, entry)
                raise ConfigEntryAuthFailed from err

        current = auth_handler.current_access_token
        replaced = current is not None and current != token
        token = current
        if replaced and not retried and not renewed:
            retried = True
            continue

        if not renewed:
            renewed = True
            if await auth_handler.async_renew(token):
                token = auth_handler.current_access_token
                continue

        logged_in = True
        await async_clear_tokens(hass, entry)
        try:
            await auth_handler.async_login(token)
        except PyBticinoException as err:
            if _authentication_error(err) is not None:
                raise ConfigEntryAuthFailed from err
            raise
