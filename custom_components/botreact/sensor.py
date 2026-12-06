"""BotReact heartbeat sensors, fed from the Worker's reply."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType
from homeassistant.util import dt as dt_util

from .const import DOMAIN, HEARTBEAT_STATES, KEY_HEARTBEAT, SIGNAL_HEARTBEAT_UPDATE
from .heartbeat import HeartbeatClient

_VIEW_ATTRS = (
    "due_at",
    "grace_seconds",
    "going_down",
    "severity",
    "alerting",
    "quiet_window_active",
)


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Add the three heartbeat sensors. Loaded by async_setup when heartbeat is on."""
    client: HeartbeatClient | None = hass.data.get(DOMAIN, {}).get(KEY_HEARTBEAT)
    if client is None:
        return
    async_add_entities(
        [
            HeartbeatStateSensor(client),
            HeartbeatLastAckSensor(client),
            PeerHeartbeatStateSensor(client),
        ]
    )


class _HeartbeatSensor(SensorEntity):
    """Common wiring. All diagnostic, none polled."""

    _attr_should_poll = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _suffix = ""

    def __init__(self, client: HeartbeatClient) -> None:
        self._client = client
        self._attr_unique_id = f"{DOMAIN}_{client.instance}_{self._suffix}"

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_HEARTBEAT_UPDATE, self._handle_update)
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Unavailable until the Worker has answered, and after a failed beat."""
        return self._view() is not None

    def _view(self) -> Mapping[str, Any] | None:
        raise NotImplementedError


def _enum_state(view: Mapping[str, Any] | None) -> str | None:
    state = view.get("state") if view else None
    return state if state in HEARTBEAT_STATES else None


def _view_attributes(view: Mapping[str, Any] | None) -> dict[str, Any]:
    return {key: view.get(key) for key in _VIEW_ATTRS} if view else {}


class HeartbeatStateSensor(_HeartbeatSensor):
    """This instance's state, from the Worker."""

    _attr_name = "BotReact heartbeat state"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(HEARTBEAT_STATES)
    _suffix = "heartbeat_state"

    def _view(self) -> Mapping[str, Any] | None:
        data = self._client.snapshot.data
        return data if _enum_state(data) else None

    @property
    def native_value(self) -> str | None:
        return _enum_state(self._view())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs = {"instance": self._client.instance}
        view = self._view()
        if view:
            attrs.update(_view_attributes(view))
            attrs["was_overdue"] = view.get("was_overdue")
        return attrs


class HeartbeatLastAckSensor(_HeartbeatSensor):
    """When the Worker last heard this instance. Disabled by default."""

    _attr_name = "BotReact heartbeat last ack"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_registry_enabled_default = False
    _suffix = "heartbeat_last_ack"

    def _view(self) -> Mapping[str, Any] | None:
        data = self._client.snapshot.data
        return data if self._parse(data) else None

    @staticmethod
    def _parse(data: Mapping[str, Any] | None) -> datetime | None:
        raw = data.get("last_ack_at") if data else None
        return dt_util.parse_datetime(raw) if isinstance(raw, str) else None

    @property
    def native_value(self) -> datetime | None:
        return self._parse(self._view())


class PeerHeartbeatStateSensor(_HeartbeatSensor):
    """The other HA instance's state, from the Worker."""

    _attr_name = "BotReact peer heartbeat state"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(HEARTBEAT_STATES)
    _suffix = "peer_heartbeat_state"

    def _view(self) -> Mapping[str, Any] | None:
        data = self._client.snapshot.data
        peer = data.get("peer") if data else None
        return peer if isinstance(peer, dict) and _enum_state(peer) else None

    @property
    def native_value(self) -> str | None:
        return _enum_state(self._view())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        view = self._view()
        attrs: dict[str, Any] = {"peer_instance": view.get("instance") if view else None}
        if view:
            attrs["last_ack_at"] = view.get("last_ack_at")
            attrs.update(_view_attributes(view))
        return attrs
