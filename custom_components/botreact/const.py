"""Constants for the BotReact integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "botreact"
INTEGRATION_NAME: Final = "BotReact"

SERVICE_SEND: Final = "send"

CONF_TOKEN: Final = "token"
CONF_URL: Final = "url"
CONF_DEFAULT_OWNER_HINT: Final = "default_owner_hint"
CONF_ROUTE_KEY_PREFIX: Final = "route_key_prefix"
CONF_TIMEOUT: Final = "timeout"
CONF_VERIFY_SSL: Final = "verify_ssl"

ATTR_TITLE: Final = "title"
ATTR_ROUTE_KEY: Final = "route_key"
ATTR_SEVERITY_HINT: Final = "severity_hint"
ATTR_STATE: Final = "state"
ATTR_SUMMARY: Final = "summary"
ATTR_EVENT_ID: Final = "event_id"
ATTR_OWNER_HINT: Final = "owner_hint"
ATTR_DATA: Final = "data"

DEFAULT_URL: Final = "https://react-intake.delrobco.com/v1/intake"
DEFAULT_OWNER_HINT: Final = "casa-rob"
DEFAULT_SEVERITY: Final = "Warning"
DEFAULT_STATE: Final = "firing"
DEFAULT_TIMEOUT: Final = 10
DEFAULT_VERIFY_SSL: Final = True

SEVERITY_HINTS: Final = ("Info", "Warning", "Emergency")
STATES: Final = ("firing", "resolved")

# Response bodies larger than this are truncated before they are returned
# to an automation or included in an error.
MAX_BODY_BYTES: Final = 65_536
MAX_ERROR_BODY_CHARS: Final = 300

RESP_STATUS: Final = "status"
RESP_OK: Final = "ok"
RESP_HEADERS: Final = "headers"
RESP_BODY: Final = "body"
RESP_BODY_TRUNCATED: Final = "body_truncated"
