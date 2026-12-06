"""Tests for botreact.send HTTP behaviour."""

from __future__ import annotations

from collections.abc import Generator
from unittest.mock import MagicMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
import pytest

from custom_components.botreact.const import DOMAIN, SERVICE_SEND
from custom_components.botreact.intake import redact_secrets

from .conftest import TEST_TOKEN, TEST_URL


class _FakeContent:
    def __init__(self, raw: bytes) -> None:
        self._raw = raw

    async def read(self, n: int = -1) -> bytes:
        if not self._raw:
            return b""
        if n < 0:
            block, self._raw = self._raw, b""
            return block
        block, self._raw = self._raw[:n], self._raw[n:]
        return block


class _FakeResponse:
    def __init__(
        self,
        status: int,
        body: bytes,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status = status
        self.content = _FakeContent(body)
        self.headers = headers or {"Content-Type": "application/json"}

    async def __aenter__(self) -> _FakeResponse:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


def _session(response: _FakeResponse) -> Generator[MagicMock]:
    session = MagicMock()
    session.post.return_value = response
    return session


@pytest.fixture
def post_success() -> Generator[MagicMock]:
    """A successful intake POST."""
    session = _session(
        _FakeResponse(202, b'{"id":"alert-1","ok":true}', {"Content-Type": "application/json"})
    )
    with patch(
        "custom_components.botreact.intake.async_get_clientsession",
        return_value=session,
    ):
        yield session


async def test_send_posts_native_payload(
    hass: HomeAssistant, setup_integration, post_success: MagicMock
) -> None:
    """The action posts the native intake JSON and returns the HTTP result."""
    result = await hass.services.async_call(
        DOMAIN,
        SERVICE_SEND,
        {
            "title": "Casa-Rob BotReact test",
            "route_key": "home-ha/test/onboarding",
            "severity_hint": "Info",
            "state": "firing",
            "summary": "End-to-end test alert from home-ha via botreact.send",
            "event_id": "casa-onboarding-test-20261129",
            "owner_hint": "casa-rob",
        },
        blocking=True,
        return_response=True,
    )
    assert result["status"] == 202
    assert result["ok"] is True
    assert result["body"] == {"id": "alert-1", "ok": True}

    kwargs = post_success.post.call_args
    assert kwargs.args[0] == TEST_URL
    assert kwargs.kwargs["headers"]["Authorization"] == f"Bearer {TEST_TOKEN}"
    assert kwargs.kwargs["headers"]["Content-Type"] == "application/json"
    assert kwargs.kwargs["json"] == {
        "title": "Casa-Rob BotReact test",
        "route_key": "home-ha/test/onboarding",
        "severity_hint": "Info",
        "state": "firing",
        "owner_hint": "casa-rob",
        "summary": "End-to-end test alert from home-ha via botreact.send",
        "event_id": "casa-onboarding-test-20261129",
    }


async def test_send_posts_subject_at_top_level(
    hass: HomeAssistant, setup_integration, post_success: MagicMock
) -> None:
    """botreact.send posts subject at the top level, not inside data."""
    result = await hass.services.async_call(
        DOMAIN,
        SERVICE_SEND,
        {
            "title": "Host error: shop-box",
            "route_key": "shop-ha/hosts/error",
            "severity_hint": "Warning",
            "state": "firing",
            "event_id": "shop-ha-host-shop-box-error",
            "subject": "shop-box",
            "data": {"host": "shop-box", "instance": "shop-ha"},
        },
        blocking=True,
        return_response=True,
    )
    assert result["ok"] is True
    body = post_success.post.call_args.kwargs["json"]
    assert body["subject"] == "shop-box"
    assert body["data"] == {"host": "shop-box", "instance": "shop-ha"}
    assert "subject" not in body["data"]


async def test_send_without_response_returns_none_on_success(
    hass: HomeAssistant, setup_integration, post_success: MagicMock
) -> None:
    """A successful call with no response variable returns nothing."""
    result = await hass.services.async_call(
        DOMAIN,
        SERVICE_SEND,
        {
            "title": "Shop maglock offline",
            "route_key": "shop-ha/alarm/maglock",
            "severity_hint": "Warning",
            "state": "firing",
        },
        blocking=True,
    )
    assert result is None
    post_success.post.assert_called_once()


async def test_send_http_error_raises(hass: HomeAssistant, setup_integration) -> None:
    """A non-2xx response raises unless a response was requested."""
    session = _session(
        _FakeResponse(401, b'{"error":"unauthorized"}', {"Content-Type": "application/json"})
    )
    with (
        patch(
            "custom_components.botreact.intake.async_get_clientsession",
            return_value=session,
        ),
        pytest.raises(HomeAssistantError, match="HTTP 401") as err,
    ):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEND,
            {
                "title": "Shop maglock offline",
                "route_key": "shop-ha/alarm/maglock",
            },
            blocking=True,
        )
    assert TEST_TOKEN not in str(err.value)


async def test_send_http_error_returns_when_response_requested(
    hass: HomeAssistant, setup_integration
) -> None:
    """A non-2xx response is returned when the caller asked for one."""
    session = _session(
        _FakeResponse(503, b'{"error":"unavailable"}', {"Content-Type": "application/json"})
    )
    with patch(
        "custom_components.botreact.intake.async_get_clientsession",
        return_value=session,
    ):
        result = await hass.services.async_call(
            DOMAIN,
            SERVICE_SEND,
            {
                "title": "Shop maglock offline",
                "route_key": "shop-ha/alarm/maglock",
            },
            blocking=True,
            return_response=True,
        )
    assert result["status"] == 503
    assert result["ok"] is False
    assert result["body"] == {"error": "unavailable"}


async def test_redact_secrets_strips_token() -> None:
    """Error text does not include the intake token."""
    text = redact_secrets(
        f"Authorization: Bearer {TEST_TOKEN} failed for {TEST_TOKEN}",
        TEST_TOKEN,
        f"Bearer {TEST_TOKEN}",
    )
    assert TEST_TOKEN not in text
    assert "***" in text


async def test_timeout_raises(hass: HomeAssistant, setup_integration) -> None:
    """A timeout raises HomeAssistantError and does not leak the token."""
    session = MagicMock()
    session.post.side_effect = TimeoutError()
    with (
        patch(
            "custom_components.botreact.intake.async_get_clientsession",
            return_value=session,
        ),
        pytest.raises(HomeAssistantError, match="Timed out") as err,
    ):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEND,
            {
                "title": "Shop maglock offline",
                "route_key": "shop-ha/alarm/maglock",
            },
            blocking=True,
        )
    assert TEST_TOKEN not in str(err.value)
