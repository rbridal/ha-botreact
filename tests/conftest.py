"""Shared fixtures for BotReact tests."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
import pytest

from custom_components.botreact.const import (
    CONF_DEFAULT_OWNER_HINT,
    CONF_TOKEN,
    CONF_URL,
    DOMAIN,
    SERVICE_SEND,
)

TEST_TOKEN = "test-intake-token-aaaaaaaa"
TEST_URL = "https://react-intake.example.test/v1/intake"


@pytest.fixture
def yaml_config() -> dict[str, Any]:
    """Default YAML config for tests."""
    return {
        DOMAIN: {
            CONF_TOKEN: TEST_TOKEN,
            CONF_URL: TEST_URL,
            CONF_DEFAULT_OWNER_HINT: "casa-rob",
        }
    }


@pytest.fixture
async def setup_integration(
    hass: HomeAssistant, yaml_config: Mapping[str, Any]
) -> None:
    """Load BotReact from YAML so botreact.send is registered."""
    assert await async_setup_component(hass, DOMAIN, dict(yaml_config))
    await hass.async_block_till_done()
    assert hass.services.has_service(DOMAIN, SERVICE_SEND)
