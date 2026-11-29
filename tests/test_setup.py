"""Tests for YAML setup and payload helpers."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
import pytest

from custom_components.botreact.const import (
    CONF_ROUTE_KEY_PREFIX,
    CONF_TOKEN,
    DOMAIN,
    SERVICE_SEND,
)
from custom_components.botreact.intake import apply_route_key_prefix, build_payload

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
