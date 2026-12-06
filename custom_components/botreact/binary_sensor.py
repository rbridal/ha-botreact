"""BotReact heartbeat binary sensor."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType

from .const import DOMAIN, KEY_HEARTBEAT, SIGNAL_HEARTBEAT_UPDATE
from .heartbeat import HeartbeatClient


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Add the endpoint reachable sensor. Loaded by async_setup when heartbeat is on."""
    client: HeartbeatClient | None = hass.data.get(DOMAIN, {}).get(KEY_HEARTBEAT)
    if client is not None:
        async_add_entities([EndpointReachableSensor(client)])


class EndpointReachableSensor(BinarySensorEntity):
    """On when the last heartbeat POST got a 200 from the Worker."""

    _attr_should_poll = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_name = "BotReact endpoint reachable"

    def __init__(self, client: HeartbeatClient) -> None:
        self._client = client
        self._attr_unique_id = f"{DOMAIN}_{client.instance}_endpoint_reachable"

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_HEARTBEAT_UPDATE, self._handle_update)
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()

    @property
    def is_on(self) -> bool | None:
        return self._client.snapshot.reachable

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        snap = self._client.snapshot
        return {
            "instance": self._client.instance,
            "last_status": snap.last_status,
            "last_error": snap.last_error,
            "last_attempt": snap.last_attempt.isoformat() if snap.last_attempt else None,
            "last_success": snap.last_success.isoformat() if snap.last_success else None,
        }
