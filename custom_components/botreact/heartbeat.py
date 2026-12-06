"""Heartbeat client for DELROBCO React.

Home Assistant cannot report its own outage, so this posts a small beat to
``/v1/heartbeat`` on react-intake. The Worker keeps the clock. When beats stop
for longer than its grace it raises ``<instance>/heartbeat/offline``. Contract:
``docs/ha-heartbeat.md`` in rbridal/botreact (decision D18).

Design:

* One background task, started in ``async_setup``. It only ever has one request
  in flight: it posts, waits, posts again.
* First beat right away, then every ``interval`` seconds with +/-10 % jitter.
  No backoff. A 429 ``Retry-After`` pushes the next beat out (capped).
* On ``EVENT_HOMEASSISTANT_STOP`` the loop is cancelled and one best-effort
  ``going_down`` beat is sent with a 3 second ceiling, so shutdown is never held.
* The intake token is the one ``botreact.send`` already uses. It is only ever
  put in the Authorization header. It never appears in a log line, an exception
  message, an entity attribute or a Repair issue.
* A 4xx or 5xx never raises out of the loop. 401 and 403 are logged once, with a
  Repair issue, until a beat succeeds again.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
import logging
import random
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import aiohttp
from homeassistant.const import (
    CONTENT_TYPE_JSON,
    EVENT_HOMEASSISTANT_STOP,
    __version__ as HA_VERSION,
)
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util
from homeassistant.util.json import JSON_DECODE_EXCEPTIONS, json_loads

from .const import (
    DOMAIN,
    HEARTBEAT_GOING_DOWN_TIMEOUT,
    HEARTBEAT_JITTER,
    HEARTBEAT_MAX_RESPONSE_BYTES,
    HEARTBEAT_MAX_RETRY_AFTER,
    HEARTBEAT_PATH,
    HEARTBEAT_STATES,
    HEARTBEAT_TIMEOUT,
    ISSUE_HEARTBEAT_AUTH,
    ISSUE_HEARTBEAT_INSTANCE,
    SIGNAL_HEARTBEAT_UPDATE,
)
from .intake import redact_secrets

_LOGGER = logging.getLogger(__name__)

MAX_BODY_BYTES = 4096  # Worker body cap. Our body is ~80 bytes.


def derive_heartbeat_url(intake_url: str) -> str:
    """Return the heartbeat URL on the same origin as the intake URL."""
    parts = urlsplit(intake_url)
    return urlunsplit((parts.scheme, parts.netloc, HEARTBEAT_PATH, "", ""))


def jittered(interval: float, *, rng: Callable[[float, float], float] = random.uniform) -> float:
    """Return ``interval`` with +/-10 % jitter."""
    return interval * rng(1 - HEARTBEAT_JITTER, 1 + HEARTBEAT_JITTER)


def parse_retry_after(value: str | None) -> float | None:
    """Parse a Retry-After in seconds. HTTP-date forms are ignored."""
    if not value:
        return None
    try:
        seconds = float(value.strip())
    except ValueError:
        return None
    if seconds <= 0 or seconds != seconds:  # noqa: PLR0124 (NaN guard)
        return None
    return min(seconds, HEARTBEAT_MAX_RETRY_AFTER)


@dataclass
class HeartbeatSnapshot:
    """What the entities show."""

    #: ``None`` until the first beat finishes. Then True when the last POST got a 200.
    reachable: bool | None = None
    last_status: int | None = None
    last_error: str | None = None
    last_attempt: datetime | None = None
    last_success: datetime | None = None
    #: The Worker's last 200 body. ``None`` when the last beat did not get one.
    data: dict[str, Any] | None = None


class HeartbeatClient:
    """Posts heartbeats and holds the Worker's last answer."""

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        token: str,
        instance: str,
        url: str,
        interval: float,
        verify_ssl: bool = True,
    ) -> None:
        self.hass = hass
        self.instance = instance
        self.url = url
        self.interval = interval
        self.snapshot = HeartbeatSnapshot()
        self._token = token
        self._verify_ssl = verify_ssl
        self._task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self._unsub_stop: Callable[[], None] | None = None
        self._stopped = False
        self._logged_failure: str | None = None

    # ------------------------------------------------------------------ lifecycle

    @callback
    def async_start(self) -> None:
        """Start the loop and listen for shutdown. Safe to call once."""
        if self._task is not None:
            return
        self._stopped = False
        self._unsub_stop = self.hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STOP, self._async_handle_stop
        )
        self._task = self.hass.async_create_background_task(
            self._async_run(), name=f"{DOMAIN} heartbeat {self.instance}"
        )

    async def async_stop(self) -> None:
        """Cancel the loop and wait for it. Used on unload and before the going_down beat."""
        self._stopped = True
        if self._unsub_stop is not None:
            self._unsub_stop()
            self._unsub_stop = None
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _async_handle_stop(self, event: Event) -> None:
        """Home Assistant is stopping: one best-effort going_down beat."""
        self._unsub_stop = None
        await self.async_stop()
        try:
            async with asyncio.timeout(HEARTBEAT_GOING_DOWN_TIMEOUT):
                await self._async_beat(going_down=True, timeout=HEARTBEAT_GOING_DOWN_TIMEOUT)
        except TimeoutError:
            _LOGGER.debug("Shutdown heartbeat did not finish in time; continuing shutdown")
        except Exception:
            _LOGGER.debug("Shutdown heartbeat failed", exc_info=False)

    # ----------------------------------------------------------------------- loop

    async def _async_run(self) -> None:
        while True:
            retry_after = await self._async_beat()
            delay = jittered(self.interval)
            if retry_after:
                delay = max(delay, retry_after)
            await self._async_sleep(delay)

    async def _async_sleep(self, delay: float) -> None:
        await asyncio.sleep(delay)

    # ----------------------------------------------------------------------- beat

    async def _async_beat(
        self, *, going_down: bool = False, timeout: float = HEARTBEAT_TIMEOUT
    ) -> float | None:
        """Send one beat. Never raises except for cancellation. Returns a Retry-After."""
        async with self._lock:
            try:
                return await self._async_post(going_down=going_down, timeout=timeout)
            except asyncio.CancelledError:
                raise
            except Exception as err:
                self._record_failure("error", None, f"unexpected {type(err).__name__}", going_down)
                return None

    async def _async_post(self, *, going_down: bool, timeout: float) -> float | None:
        payload: dict[str, Any] = {"instance": self.instance, "ha_version": HA_VERSION}
        if going_down:
            payload["going_down"] = True
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Content-Type": CONTENT_TYPE_JSON,
        }
        secrets = (self._token, f"Bearer {self._token}")
        session = async_get_clientsession(self.hass, verify_ssl=self._verify_ssl)
        _LOGGER.debug(
            "Sending BotReact heartbeat instance=%s going_down=%s timeout=%s",
            self.instance,
            going_down,
            timeout,
        )
        self.snapshot.last_attempt = dt_util.utcnow()
        try:
            async with session.post(
                self.url,
                headers=headers,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=timeout),
                allow_redirects=False,
            ) as response:
                status = response.status
                raw = await response.content.read(HEARTBEAT_MAX_RESPONSE_BYTES)
                retry_after = parse_retry_after(response.headers.get("Retry-After"))
        except TimeoutError:
            self._record_failure("timeout", None, f"timed out after {timeout:g}s", going_down)
            return None
        except aiohttp.ClientError as err:
            reason = redact_secrets(str(err), *secrets) or type(err).__name__
            self._record_failure("network", None, reason, going_down)
            return None

        if status == 200:
            self._record_success(raw, going_down)
            return None
        kind = {
            400: "bad_request",
            401: "auth",
            403: "instance",
            413: "too_large",
            429: "rate_limited",
        }.get(status, "unavailable" if status >= 500 else "http")
        self._record_failure(kind, status, f"HTTP {status}", going_down)
        return retry_after if status == 429 else None

    # ---------------------------------------------------------------- bookkeeping

    def _record_success(self, raw: bytes, going_down: bool) -> None:
        data: dict[str, Any] | None = None
        try:
            parsed = json_loads(raw.decode("utf-8", errors="replace"))
        except JSON_DECODE_EXCEPTIONS:
            parsed = None
        if isinstance(parsed, dict):
            data = parsed
        self.snapshot.reachable = True
        self.snapshot.last_status = 200
        self.snapshot.last_error = None
        self.snapshot.last_success = dt_util.utcnow()
        self.snapshot.data = data
        if data is None:
            self._log_once("bad_response", "BotReact heartbeat got a 200 with an unreadable body")
        elif data.get("state") not in HEARTBEAT_STATES:
            self._log_once(
                "unknown_state", "BotReact heartbeat got an unexpected state from the Worker"
            )
        else:
            if self._logged_failure is not None:
                _LOGGER.info("BotReact heartbeat is accepted again")
            self._logged_failure = None
        if data is not None:
            # The Worker accepted the token and the instance, so clear stale issues.
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE_HEARTBEAT_AUTH)
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE_HEARTBEAT_INSTANCE)
        if not going_down:
            self._notify()

    def _record_failure(self, kind: str, status: int | None, reason: str, going_down: bool) -> None:
        self.snapshot.reachable = False
        self.snapshot.last_status = status
        self.snapshot.last_error = kind
        self.snapshot.data = None
        if kind == "auth":
            self._log_once(
                kind,
                "BotReact heartbeat was rejected with HTTP 401. The intake token is "
                "revoked or wrong. Check botreact_intake_token in secrets.yaml. "
                "Retrying every interval.",
                error=True,
            )
            self._create_issue(ISSUE_HEARTBEAT_AUTH)
        elif kind == "instance":
            self._log_once(
                kind,
                "BotReact heartbeat was rejected with HTTP 403. heartbeat.instance "
                f"({self.instance}) does not match the source the intake token belongs to. "
                "Retrying every interval.",
                error=True,
            )
            self._create_issue(ISSUE_HEARTBEAT_INSTANCE)
        elif kind in ("bad_request", "too_large"):
            self._log_once(kind, f"BotReact heartbeat was rejected: {reason}", error=True)
        elif going_down:
            _LOGGER.debug("BotReact shutdown heartbeat failed: %s", reason)
        else:
            self._log_once(kind, f"BotReact heartbeat failed: {reason}. Will keep trying.")
        if not going_down:
            self._notify()

    def _log_once(self, kind: str, message: str, *, error: bool = False) -> None:
        if self._logged_failure == kind:
            _LOGGER.debug("%s (repeat)", message)
            return
        self._logged_failure = kind
        _LOGGER.log(logging.ERROR if error else logging.WARNING, "%s", message)

    def _create_issue(self, issue_id: str) -> None:
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key=issue_id,
            translation_placeholders={"instance": self.instance},
        )

    @callback
    def _notify(self) -> None:
        if not self._stopped:
            async_dispatcher_send(self.hass, SIGNAL_HEARTBEAT_UPDATE)
