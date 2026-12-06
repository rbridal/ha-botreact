"""The BotReact integration.

Configured in YAML so the intake token can live in secrets.yaml and is
never copied into a config entry. The Send action is registered when the
YAML block loads.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.discovery import async_load_platform
import probatio

from .const import (
    CONF_DEFAULT_OWNER_HINT,
    CONF_ENABLED,
    CONF_HEARTBEAT,
    CONF_INSTANCE,
    CONF_INTERVAL,
    CONF_ROUTE_KEY_PREFIX,
    CONF_TIMEOUT,
    CONF_TOKEN,
    CONF_URL,
    CONF_VERIFY_SSL,
    DEFAULT_HEARTBEAT_INTERVAL,
    DEFAULT_OWNER_HINT,
    DEFAULT_TIMEOUT,
    DEFAULT_URL,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
    KEY_HEARTBEAT,
    MAX_HEARTBEAT_INTERVAL,
    MIN_HEARTBEAT_INTERVAL,
    SERVICE_SEND,
)
from .heartbeat import HeartbeatClient, derive_heartbeat_url
from .intake import SEND_SCHEMA, async_handle_send

_LOGGER = logging.getLogger(__name__)


def _token(value: Any) -> str:
    """Require a non-empty intake token with no newlines."""
    text = str(value).strip()
    if not text:
        raise probatio.Invalid("token is required")
    if any(char in text for char in "\r\n\x00"):
        raise probatio.Invalid("token cannot contain newlines")
    return text


def _optional_text(value: Any) -> str:
    """Normalize optional text. Blank means unset."""
    if value is None:
        return ""
    text = str(value).strip()
    if any(char in text for char in "\r\n\x00"):
        raise probatio.Invalid("value cannot contain newlines")
    return text


_INSTANCE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


def _instance(value: Any) -> str:
    """Require a source id such as shop-ha or home-ha."""
    text = str(value).strip().lower()
    if not _INSTANCE_RE.match(text):
        raise probatio.Invalid(
            "instance must be the intake source id, such as shop-ha or home-ha "
            "(lowercase letters, digits and hyphens)"
        )
    return text


HEARTBEAT_SCHEMA = probatio.Schema(
    {
        probatio.Optional(CONF_ENABLED, default=True): cv.boolean,
        probatio.Required(CONF_INSTANCE): _instance,
        probatio.Optional(CONF_INTERVAL, default=DEFAULT_HEARTBEAT_INTERVAL): probatio.All(
            probatio.Coerce(float),
            probatio.Range(min=MIN_HEARTBEAT_INTERVAL, max=MAX_HEARTBEAT_INTERVAL),
        ),
        # Defaults to /v1/heartbeat on the same origin as the intake url.
        probatio.Optional(CONF_URL): cv.url,
    }
)

CONFIG_SCHEMA = probatio.Schema(
    {
        DOMAIN: {
            probatio.Required(CONF_TOKEN): _token,
            probatio.Optional(CONF_URL, default=DEFAULT_URL): cv.url,
            probatio.Optional(
                CONF_DEFAULT_OWNER_HINT, default=DEFAULT_OWNER_HINT
            ): _optional_text,
            probatio.Optional(CONF_ROUTE_KEY_PREFIX, default=""): _optional_text,
            probatio.Optional(CONF_TIMEOUT, default=DEFAULT_TIMEOUT): probatio.All(
                probatio.Coerce(float),
                probatio.Range(min=1, max=300),
            ),
            probatio.Optional(CONF_VERIFY_SSL, default=DEFAULT_VERIFY_SSL): cv.boolean,
            probatio.Optional(CONF_HEARTBEAT): HEARTBEAT_SCHEMA,
        }
    },
    extra=probatio.ALLOW_EXTRA,
)


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    """Set up BotReact from configuration.yaml."""
    conf = config.get(DOMAIN)
    if not conf:
        return True

    owner_hint = conf.get(CONF_DEFAULT_OWNER_HINT) or DEFAULT_OWNER_HINT
    hass.data[DOMAIN] = {
        CONF_TOKEN: conf[CONF_TOKEN],
        CONF_URL: conf.get(CONF_URL, DEFAULT_URL),
        CONF_DEFAULT_OWNER_HINT: owner_hint,
        CONF_ROUTE_KEY_PREFIX: conf.get(CONF_ROUTE_KEY_PREFIX) or "",
        CONF_TIMEOUT: float(conf.get(CONF_TIMEOUT, DEFAULT_TIMEOUT)),
        CONF_VERIFY_SSL: bool(conf.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)),
    }
    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND,
        async_handle_send,
        schema=SEND_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    heartbeat = conf.get(CONF_HEARTBEAT)
    if heartbeat and heartbeat.get(CONF_ENABLED, True):
        client = HeartbeatClient(
            hass,
            token=conf[CONF_TOKEN],
            instance=heartbeat[CONF_INSTANCE],
            url=heartbeat.get(CONF_URL) or derive_heartbeat_url(hass.data[DOMAIN][CONF_URL]),
            interval=float(heartbeat.get(CONF_INTERVAL, DEFAULT_HEARTBEAT_INTERVAL)),
            verify_ssl=hass.data[DOMAIN][CONF_VERIFY_SSL],
        )
        hass.data[DOMAIN][KEY_HEARTBEAT] = client
        for platform in (Platform.SENSOR, Platform.BINARY_SENSOR):
            hass.async_create_task(async_load_platform(hass, platform, DOMAIN, {}, config))
        client.async_start()
        _LOGGER.debug("BotReact heartbeat started for %s", client.instance)
    _LOGGER.debug("BotReact is set up; botreact.send is registered")
    return True
