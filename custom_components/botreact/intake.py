"""Send one BotReact intake request and build a response automations can use.

A network error or a timeout always raises ``HomeAssistantError``. An HTTP
status outside 2xx does too, unless the caller asked for a response
(``response_variable`` / ``return_response``). In that case the action returns
``status``, ``ok``, ``headers``, and ``body`` and the automation decides what
to do.

The intake token and the Authorization header are redacted in debug logs and
in error messages. The request itself still sends them.
"""

from __future__ import annotations

from collections.abc import Mapping
import logging
import re
from typing import Any

import aiohttp
from homeassistant.const import CONTENT_TYPE_JSON
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.json import json_dumps
from homeassistant.util.json import JSON_DECODE_EXCEPTIONS, json_loads
import probatio

from .const import (
    ATTR_DATA,
    ATTR_EVENT_ID,
    ATTR_OWNER_HINT,
    ATTR_ROUTE_KEY,
    ATTR_SEVERITY_HINT,
    ATTR_STATE,
    ATTR_SUBJECT,
    ATTR_SUMMARY,
    ATTR_TITLE,
    CONF_DEFAULT_OWNER_HINT,
    CONF_ROUTE_KEY_PREFIX,
    CONF_TIMEOUT,
    CONF_TOKEN,
    CONF_URL,
    CONF_VERIFY_SSL,
    DEFAULT_OWNER_HINT,
    DEFAULT_SEVERITY,
    DEFAULT_STATE,
    DOMAIN,
    MAX_BODY_BYTES,
    MAX_ERROR_BODY_CHARS,
    MAX_SUBJECT_CHARS,
    RESP_BODY,
    RESP_BODY_TRUNCATED,
    RESP_HEADERS,
    RESP_OK,
    RESP_STATUS,
    SEVERITY_HINTS,
    STATES,
)

_LOGGER = logging.getLogger(__name__)

_AUTH_HEADER = "authorization"
_PROXY_AUTH_HEADER = "proxy-authorization"
_REDACTED_HEADER_NAMES = frozenset({_AUTH_HEADER, _PROXY_AUTH_HEADER})

_AUTH_PATTERNS = (
    re.compile(
        r"(?i)(\b(?:proxy-)?authorization['\"]?\s*[:=]\s*['\"]?(?:bearer\s+)?)([^\s'\",}]+)"
    ),
    re.compile(r"(?i)(\bBearer\s+)(\S+)"),
)
_MIN_BLIND_REDACT = 4

_HOP_BY_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "te",
        "trailer",
        "trailers",
        "transfer-encoding",
        "upgrade",
    }
)


def redact_secrets(text: str, *secrets: str | None) -> str:
    """Remove intake tokens and Authorization values from text."""
    redacted = text
    for secret in secrets:
        if secret and len(secret) >= _MIN_BLIND_REDACT:
            redacted = redacted.replace(secret, "***")
    for pattern in _AUTH_PATTERNS:
        redacted = pattern.sub(r"\1***", redacted)
    return redacted


def _required_text(value: Any) -> str:
    """Require non-empty text with no newlines."""
    text = str(value).strip()
    if not text:
        raise probatio.Invalid("value is required")
    if any(char in text for char in "\r\n\x00"):
        raise probatio.Invalid("value cannot contain newlines")
    return text


def _optional_text(value: Any) -> str:
    """Normalize optional text. Blank means unset."""
    if value is None:
        return ""
    text = str(value).strip()
    if any(char in text for char in "\r\n\x00"):
        raise probatio.Invalid("value cannot contain newlines")
    return text


def _subject(value: Any) -> str:
    """Normalize a top-level intake subject.

    Matches docs/alert-subject.md: trim, treat blank as absent, collapse
    interior whitespace to a single space, clip to 80 characters, and do
    not slug the value. Null bytes are rejected.
    """
    if value is None:
        return ""
    text = str(value)
    if "\x00" in text:
        raise probatio.Invalid("subject cannot contain null bytes")
    text = " ".join(text.split())
    if len(text) > MAX_SUBJECT_CHARS:
        raise probatio.Invalid(f"subject cannot be longer than {MAX_SUBJECT_CHARS} characters")
    return text


def _severity(value: Any) -> str:
    """Normalize a severity hint."""
    text = str(value).strip()
    for option in SEVERITY_HINTS:
        if text.lower() == option.lower():
            return option
    raise probatio.Invalid(f"severity_hint must be one of {', '.join(SEVERITY_HINTS)}")


def _state(value: Any) -> str:
    """Normalize a state value."""
    text = str(value).strip().lower()
    if text not in STATES:
        raise probatio.Invalid(f"state must be one of {', '.join(STATES)}")
    return text


def _data_object(value: Any) -> dict[str, Any]:
    """Require a JSON object. Templates have already been rendered."""
    if not isinstance(value, dict):
        raise probatio.Invalid("data must be a JSON object")
    if any(not isinstance(key, str) for key in value):
        raise probatio.Invalid("data keys must be strings")
    return value


SEND_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_TITLE): _required_text,
        probatio.Required(ATTR_ROUTE_KEY): _required_text,
        probatio.Optional(ATTR_SEVERITY_HINT, default=DEFAULT_SEVERITY): _severity,
        probatio.Optional(ATTR_STATE, default=DEFAULT_STATE): _state,
        probatio.Optional(ATTR_SUMMARY): _optional_text,
        probatio.Optional(ATTR_EVENT_ID): _optional_text,
        probatio.Optional(ATTR_SUBJECT): _subject,
        probatio.Optional(ATTR_OWNER_HINT): _optional_text,
        probatio.Optional(ATTR_DATA): _data_object,
    }
)


def apply_route_key_prefix(route_key: str, prefix: str) -> str:
    """Join a configured prefix when the route key does not already have it."""
    key = route_key.strip()
    cleaned = prefix.strip().strip("/")
    if not cleaned:
        return key
    if key == cleaned or key.startswith(f"{cleaned}/"):
        return key
    return f"{cleaned}/{key.lstrip('/')}"


def build_payload(
    data: Mapping[str, Any],
    *,
    default_owner_hint: str,
    route_key_prefix: str,
) -> dict[str, Any]:
    """Build the native intake JSON object."""
    owner = data.get(ATTR_OWNER_HINT) or default_owner_hint or DEFAULT_OWNER_HINT
    payload: dict[str, Any] = {
        ATTR_TITLE: data[ATTR_TITLE],
        ATTR_ROUTE_KEY: apply_route_key_prefix(data[ATTR_ROUTE_KEY], route_key_prefix),
        ATTR_SEVERITY_HINT: data.get(ATTR_SEVERITY_HINT, DEFAULT_SEVERITY),
        ATTR_STATE: data.get(ATTR_STATE, DEFAULT_STATE),
        ATTR_OWNER_HINT: owner,
    }
    summary = data.get(ATTR_SUMMARY) or ""
    if summary:
        payload[ATTR_SUMMARY] = summary
    event_id = data.get(ATTR_EVENT_ID) or ""
    if event_id:
        payload[ATTR_EVENT_ID] = event_id
    subject = " ".join(str(data.get(ATTR_SUBJECT) or "").split())
    if subject:
        payload[ATTR_SUBJECT] = subject
    extra = data.get(ATTR_DATA)
    if extra:
        payload[ATTR_DATA] = extra
    return payload


def _logged_headers(headers: Mapping[str, str], *secrets: str | None) -> dict[str, str]:
    """Copy headers with Authorization removed."""
    safe: dict[str, str] = {}
    for key, value in headers.items():
        if key.lower() in _REDACTED_HEADER_NAMES:
            safe[key] = "***"
        else:
            safe[key] = redact_secrets(value, *secrets)
    return safe


def _response_headers(headers: Mapping[str, str], *secrets: str | None) -> dict[str, str]:
    """Return response headers, dropping hop-by-hop fields and redacting auth."""
    safe: dict[str, str] = {}
    for key, value in headers.items():
        lowered = key.lower()
        if lowered in _HOP_BY_HOP:
            continue
        if lowered in _REDACTED_HEADER_NAMES:
            safe[key] = "***"
        else:
            safe[key] = redact_secrets(str(value), *secrets)
    return safe


def _parse_body(raw: bytes, content_type: str | None, truncated: bool) -> Any:
    """Parse JSON when the body looks like JSON, otherwise return text."""
    if not raw:
        return None
    text = raw.decode("utf-8", errors="replace")
    if truncated:
        text = f"{text}…[truncated]"
    media = (content_type or "").lower()
    looks_like_json = "json" in media or text.lstrip()[:1] in {"{", "["}
    if looks_like_json and not truncated:
        try:
            return json_loads(text)
        except JSON_DECODE_EXCEPTIONS:
            return text
    return text


def _snippet(body: Any, *secrets: str | None) -> str:
    """Short redacted body for an error message."""
    if body is None:
        text = "no response body"
    elif isinstance(body, str):
        text = body
    else:
        text = json_dumps(body)
    text = redact_secrets(text, *secrets)
    if len(text) > MAX_ERROR_BODY_CHARS:
        return f"{text[:MAX_ERROR_BODY_CHARS]}…"
    return text


def _format_seconds(value: float) -> str:
    """Format a timeout without a trailing .0."""
    if value.is_integer():
        return str(int(value))
    return str(value)


def _fail(
    translation_key: str,
    message: str,
    placeholders: dict[str, str],
) -> HomeAssistantError:
    """Build an error whose text and translation placeholders are already redacted."""
    return HomeAssistantError(
        message,
        translation_domain=DOMAIN,
        translation_key=translation_key,
        translation_placeholders=placeholders,
    )


async def async_handle_send(call: ServiceCall) -> ServiceResponse:
    """Handle botreact.send."""
    conf = call.hass.data.get(DOMAIN)
    if not conf or not conf.get(CONF_TOKEN):
        raise _fail(
            "not_configured",
            "BotReact is not configured. Add a botreact: block to configuration.yaml "
            "with token: !secret botreact_intake_token and restart Home Assistant.",
            {},
        )
    payload = build_payload(
        call.data,
        default_owner_hint=conf.get(CONF_DEFAULT_OWNER_HINT) or DEFAULT_OWNER_HINT,
        route_key_prefix=conf.get(CONF_ROUTE_KEY_PREFIX) or "",
    )
    return await async_send(
        call.hass,
        url=conf[CONF_URL],
        token=conf[CONF_TOKEN],
        payload=payload,
        timeout=float(conf.get(CONF_TIMEOUT, 10)),
        verify_ssl=bool(conf.get(CONF_VERIFY_SSL, True)),
        return_response=call.return_response,
    )


async def async_send(
    hass: HomeAssistant,
    *,
    url: str,
    token: str,
    payload: dict[str, Any],
    timeout: float,
    verify_ssl: bool,
    return_response: bool,
) -> ServiceResponse:
    """POST the intake payload."""
    outgoing = {
        "Authorization": f"Bearer {token}",
        "Content-Type": CONTENT_TYPE_JSON,
    }
    secrets = (token, f"Bearer {token}")
    safe_url = redact_secrets(url, *secrets)
    _LOGGER.debug(
        "Sending BotReact POST %s verify_ssl=%s timeout=%s headers=%s route_key=%s state=%s",
        safe_url,
        verify_ssl,
        _format_seconds(timeout),
        _logged_headers(outgoing, *secrets),
        payload.get(ATTR_ROUTE_KEY),
        payload.get(ATTR_STATE),
    )

    session = async_get_clientsession(hass, verify_ssl=verify_ssl)
    try:
        async with session.post(
            url,
            headers=outgoing,
            json=payload,
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as response:
            status = response.status
            content = response.content
            chunks: list[bytes] = []
            remaining = MAX_BODY_BYTES + 1
            while remaining:
                block = await content.read(remaining)
                if not block:
                    break
                chunks.append(block)
                remaining -= len(block)
            raw = b"".join(chunks)
            content_type = response.headers.get("Content-Type")
            response_headers = _response_headers(response.headers, *secrets)
    except TimeoutError:
        message = f"Timed out calling POST {safe_url} after {_format_seconds(timeout)} seconds."
        _LOGGER.debug("%s", message)
        raise _fail(
            "timeout",
            message,
            {
                "method": "POST",
                "url": safe_url,
                "timeout": _format_seconds(timeout),
            },
        ) from None
    except aiohttp.ClientError as err:
        safe_error = redact_secrets(str(err), *secrets)
        message = f"Could not call POST {safe_url}: {safe_error}"
        _LOGGER.debug("%s", message)
        raise _fail(
            "request_failed",
            message,
            {"method": "POST", "url": safe_url, "error": safe_error},
        ) from None

    truncated = len(raw) > MAX_BODY_BYTES
    if truncated:
        raw = raw[:MAX_BODY_BYTES]
    body = _parse_body(raw, content_type, truncated)
    ok = 200 <= status < 300
    _LOGGER.debug("BotReact POST %s returned HTTP %s", safe_url, status)

    result: dict[str, Any] = {
        RESP_STATUS: status,
        RESP_OK: ok,
        RESP_HEADERS: response_headers,
        RESP_BODY: body,
    }
    if truncated:
        result[RESP_BODY_TRUNCATED] = True

    if ok or return_response:
        if return_response:
            return result
        return None

    snippet = _snippet(body, *secrets)
    message = f"POST {safe_url} returned HTTP {status}: {snippet}"
    raise _fail(
        "http_status",
        message,
        {
            "method": "POST",
            "url": safe_url,
            "status": str(status),
            "body": snippet,
        },
    )
