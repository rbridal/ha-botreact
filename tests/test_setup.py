"""Tests for YAML setup and payload helpers."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from probatio import Invalid
import pytest

from custom_components.botreact.const import (
    CONF_ROUTE_KEY_PREFIX,
    CONF_TOKEN,
    DOMAIN,
    SERVICE_SEND,
)
from custom_components.botreact.intake import (
    SEND_SCHEMA,
    _subject,
    apply_route_key_prefix,
    build_payload,
)

from .conftest import TEST_TOKEN


async def test_setup_registers_service(hass: HomeAssistant, setup_integration) -> None:
    """The YAML block registers botreact.send."""
    assert hass.services.has_service(DOMAIN, SERVICE_SEND)
    assert hass.data[DOMAIN][CONF_TOKEN] == TEST_TOKEN


async def test_setup_without_block_skips_service(hass: HomeAssistant) -> None:
    """No YAML block means the action is not registered."""
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    assert not hass.services.has_service(DOMAIN, SERVICE_SEND)


async def test_setup_rejects_blank_token(hass: HomeAssistant) -> None:
    """A blank token is invalid YAML."""
    assert not await async_setup_component(hass, DOMAIN, {DOMAIN: {CONF_TOKEN: "   "}})


@pytest.mark.parametrize(
    ("route_key", "prefix", "expected"),
    [
        ("shop-ha/alarm/maglock", "", "shop-ha/alarm/maglock"),
        ("alarm/maglock", "shop-ha", "shop-ha/alarm/maglock"),
        ("shop-ha/alarm/maglock", "shop-ha", "shop-ha/alarm/maglock"),
        ("shop-ha", "shop-ha", "shop-ha"),
        ("/alarm/maglock", "shop-ha", "shop-ha/alarm/maglock"),
    ],
)
def test_apply_route_key_prefix(route_key: str, prefix: str, expected: str) -> None:
    """Prefix is added only when missing."""
    assert apply_route_key_prefix(route_key, prefix) == expected


def test_build_payload_omits_optional_fields() -> None:
    """Empty optional fields are left off the intake body."""
    payload = build_payload(
        {
            "title": "Shop maglock offline",
            "route_key": "alarm/maglock",
            "severity_hint": "Warning",
            "state": "firing",
            "summary": "",
            "event_id": "",
            "subject": "",
            "owner_hint": "",
        },
        default_owner_hint="casa-rob",
        route_key_prefix="shop-ha",
    )
    assert payload == {
        "title": "Shop maglock offline",
        "route_key": "shop-ha/alarm/maglock",
        "severity_hint": "Warning",
        "state": "firing",
        "owner_hint": "casa-rob",
    }


def test_build_payload_includes_optional_fields() -> None:
    """Provided optional fields are included."""
    payload = build_payload(
        {
            "title": "Casa-Rob BotReact test",
            "route_key": "home-ha/test/onboarding",
            "severity_hint": "Info",
            "state": "firing",
            "summary": "End-to-end test alert from home-ha via botreact.send",
            "event_id": "casa-onboarding-test-20261129",
            "subject": "shop-box",
            "owner_hint": "casa-rob",
            "data": {"source": "test"},
        },
        default_owner_hint="casa-rob",
        route_key_prefix="home-ha",
    )
    assert payload == {
        "title": "Casa-Rob BotReact test",
        "route_key": "home-ha/test/onboarding",
        "severity_hint": "Info",
        "state": "firing",
        "owner_hint": "casa-rob",
        "summary": "End-to-end test alert from home-ha via botreact.send",
        "event_id": "casa-onboarding-test-20261129",
        "subject": "shop-box",
        "data": {"source": "test"},
    }


async def test_setup_stores_route_key_prefix(
    hass: HomeAssistant,
) -> None:
    """route_key_prefix is stored from YAML."""
    assert await async_setup_component(
        hass,
        DOMAIN,
        {
            DOMAIN: {
                CONF_TOKEN: TEST_TOKEN,
                CONF_ROUTE_KEY_PREFIX: "home-ha",
            }
        },
    )
    await hass.async_block_till_done()
    assert hass.data[DOMAIN][CONF_ROUTE_KEY_PREFIX] == "home-ha"


def test_build_payload_subject_is_top_level_not_in_data() -> None:
    """subject is a top-level intake field, never nested under data."""
    payload = build_payload(
        {
            "title": "Host error: shop-box",
            "route_key": "shop-ha/hosts/error",
            "severity_hint": "Warning",
            "state": "firing",
            "event_id": "shop-ha-host-shop-box-error",
            "subject": "shop-box",
            "data": {"host": "shop-box", "instance": "shop-ha"},
        },
        default_owner_hint="casa-rob",
        route_key_prefix="",
    )
    assert payload["subject"] == "shop-box"
    assert "subject" not in payload["data"]
    assert payload["data"] == {"host": "shop-box", "instance": "shop-ha"}


def test_build_payload_omits_blank_subject() -> None:
    """A blank subject is left off the intake body."""
    payload = build_payload(
        {
            "title": "Shop maglock offline",
            "route_key": "shop-ha/alarm/maglock",
            "subject": "   ",
        },
        default_owner_hint="casa-rob",
        route_key_prefix="",
    )
    assert "subject" not in payload


def test_send_schema_accepts_and_normalizes_subject() -> None:
    """Schema trims and collapses whitespace, keeps hyphens, and caps length at 80."""
    data = SEND_SCHEMA(
        {
            "title": "Host offline: shop-box",
            "route_key": "shop-ha/hosts/offline",
            "subject": "  shop-box  ",
        }
    )
    assert data["subject"] == "shop-box"

    assert _subject("shop-box") == "shop-box"
    assert _subject("  home-dino\n") == "home-dino"
    assert _subject("shop   box") == "shop box"
    assert _subject(None) == ""
    assert _subject("  \n\t  ") == ""
    assert _subject("x" * 80) == "x" * 80
    with pytest.raises(Invalid, match="80"):
        _subject("x" * 81)
    with pytest.raises(Invalid, match="null"):
        _subject("shop\x00box")


def test_send_schema_does_not_take_subject_from_data() -> None:
    """A subject only inside data stays in data and is not promoted."""
    data = SEND_SCHEMA(
        {
            "title": "Host error: shop-box",
            "route_key": "shop-ha/hosts/error",
            "data": {"subject": "shop-box", "host": "shop-box"},
        }
    )
    payload = build_payload(data, default_owner_hint="casa-rob", route_key_prefix="")
    assert "subject" not in payload
    assert payload["data"]["subject"] == "shop-box"
