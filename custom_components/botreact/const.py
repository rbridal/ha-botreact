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
CONF_HEARTBEAT: Final = "heartbeat"
CONF_ENABLED: Final = "enabled"
CONF_INSTANCE: Final = "instance"
CONF_INTERVAL: Final = "interval"

ATTR_TITLE: Final = "title"
ATTR_ROUTE_KEY: Final = "route_key"
ATTR_SEVERITY_HINT: Final = "severity_hint"
ATTR_STATE: Final = "state"
ATTR_SUMMARY: Final = "summary"
ATTR_EVENT_ID: Final = "event_id"
ATTR_SUBJECT: Final = "subject"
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
# Intake LIMITS.subjectMax in rbridal/botreact (docs/alert-subject.md).
MAX_SUBJECT_CHARS: Final = 80

RESP_STATUS: Final = "status"
RESP_OK: Final = "ok"
RESP_HEADERS: Final = "headers"
RESP_BODY: Final = "body"
RESP_BODY_TRUNCATED: Final = "body_truncated"

# Heartbeat (docs/ha-heartbeat.md in rbridal/botreact, decision D18).
HEARTBEAT_PATH: Final = "/v1/heartbeat"
DEFAULT_HEARTBEAT_URL: Final = "https://react-intake.delrobco.com/v1/heartbeat"
DEFAULT_HEARTBEAT_INTERVAL: Final = 60
MIN_HEARTBEAT_INTERVAL: Final = 10
# The interval must stay well under the Worker's missed-beat grace (12 minutes on prod
# as of 20261213), so cap it at 10 minutes.
MAX_HEARTBEAT_INTERVAL: Final = 600
HEARTBEAT_TIMEOUT: Final = 10
HEARTBEAT_GOING_DOWN_TIMEOUT: Final = 3
HEARTBEAT_JITTER: Final = 0.10
# Longest Retry-After we honour. It is under the Worker's grace so one 429 cannot
# silence the heartbeat for long.
HEARTBEAT_MAX_RETRY_AFTER: Final = 120
HEARTBEAT_MAX_RESPONSE_BYTES: Final = 16_384
HEARTBEAT_STATES: Final = ("unknown", "ok", "overdue")

ISSUE_HEARTBEAT_AUTH: Final = "heartbeat_auth_failed"
ISSUE_HEARTBEAT_INSTANCE: Final = "heartbeat_instance_mismatch"

SIGNAL_HEARTBEAT_UPDATE: Final = f"{DOMAIN}_heartbeat_update"
KEY_HEARTBEAT: Final = "heartbeat_client"
