"""Tests for the HA heartbeat client."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Generator
import json
import logging
from typing import Any
from unittest.mock import patch

import aiohttp
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.setup import async_setup_component
import pytest

from custom_components.botreact import HEARTBEAT_SCHEMA
from custom_components.botreact.const import (
    CONF_HEARTBEAT,
    CONF_INSTANCE,
    CONF_INTERVAL,
    CONF_TOKEN,
    CONF_URL,
    DEFAULT_HEARTBEAT_URL,
    DOMAIN,
    ISSUE_HEARTBEAT_AUTH,
    ISSUE_HEARTBEAT_INSTANCE,
    KEY_HEARTBEAT,
    SERVICE_SEND,
)
from custom_components.botreact.heartbeat import (
    HeartbeatClient,
    derive_heartbeat_url,
    jittered,
    parse_retry_after,
)

from .conftest import TEST_TOKEN, TEST_URL

HB_URL = "https://react-intake.example.test/v1/heartbeat"

BINARY = "binary_sensor.botreact_endpoint_reachable"
STATE = "sensor.botreact_heartbeat_state"
LAST_ACK = "sensor.botreact_heartbeat_last_ack"
PEER = "sensor.botreact_peer_heartbeat_state"


def worker_view(state: str = "ok", **over: Any) -> dict[str, Any]:
    """A 200 body shaped like the Worker's reply."""
    body: dict[str, Any] = {
        "instance": "shop-ha",
        "state": state,
        "last_ack_at": "2026-12-06T11:40:00Z",
        "due_at": "2026-12-06T11:45:00Z",
        "grace_seconds": 300,
        "going_down": False,
        "severity": None,
        "alerting": True,
        "quiet_window_active": False,
        "was_overdue": False,
        "peer": {
            "instance": "home-ha",
            "state": "ok",
            "last_ack_at": "2026-12-06T11:39:30Z",
            "due_at": "2026-12-06T11:44:30Z",
            "grace_seconds": 300,
            "going_down": False,
            "severity": None,
            "alerting": True,
            "quiet_window_active": False,
        },
    }
    body.update(over)
    return body


class FakeResponse:
    def __init__(
        self, session: FakeSession, status: int, body: bytes, headers: dict[str, str] | None
    ) -> None:
        self._session = session
        self.status = status
        self.headers = headers or {"Content-Type": "application/json"}
        self.content = self
        self._body = body

    async def read(self, n: int = -1) -> bytes:
        return self._body if n < 0 else self._body[:n]

    async def __aenter__(self) -> FakeResponse:
        self._session.in_flight += 1
        self._session.max_in_flight = max(self._session.max_in_flight, self._session.in_flight)
        await asyncio.sleep(0)  # let a second request overlap if the client allowed it
        return self

    async def __aexit__(self, *args: object) -> None:
        self._session.in_flight -= 1


class FakeSession:
    """Plays back a list of outcomes: a response tuple, an exception, or "hang"."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.outcomes: list[Any] = []
        self.default: Any = (200, worker_view(), None)
        self.in_flight = 0
        self.max_in_flight = 0

    def post(self, url: str, **kwargs: Any) -> Any:
        self.calls.append({"url": url, **kwargs})
        outcome = self.outcomes.pop(0) if self.outcomes else self.default
        if isinstance(outcome, BaseException):
            return _Raises(outcome)
        if outcome == "hang":
            return _Hangs()
        status, body, headers = outcome
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        return FakeResponse(self, status, raw, headers)

    def bodies(self) -> list[dict[str, Any]]:
        return [call["json"] for call in self.calls]


class _Raises:
    def __init__(self, exc: BaseException) -> None:
        self._exc = exc

    async def __aenter__(self) -> None:
        raise self._exc

    async def __aexit__(self, *args: object) -> None:
        return None


class _Hangs:
    async def __aenter__(self) -> None:
        await asyncio.Event().wait()

    async def __aexit__(self, *args: object) -> None:
        return None


@pytest.fixture(autouse=True)
def session() -> Generator[FakeSession]:
    """Fake HTTP session. Autouse so it outlives the hass fixture's own shutdown."""
    fake = FakeSession()
    with patch("custom_components.botreact.heartbeat.async_get_clientsession", return_value=fake):
        yield fake


class Sleeper:
    """Replaces the loop's sleep. Records delays. Each sleep waits for ``release``."""

    def __init__(self) -> None:
        self.delays: list[float] = []
        self._gate: asyncio.Queue[None] = asyncio.Queue()

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)
        await self._gate.get()

    def release(self) -> None:
        self._gate.put_nowait(None)


@pytest.fixture
def sleeper() -> Generator[Sleeper]:
    fake = Sleeper()
    with patch.object(HeartbeatClient, "_async_sleep", fake):
        yield fake


async def settle(cond: Callable[[], bool] = lambda: True, tries: int = 200) -> None:
    for _ in range(tries):
        if cond():
            return
        await asyncio.sleep(0)
    raise AssertionError("condition not met")


def hb_config(**heartbeat: Any) -> dict[str, Any]:
    block: dict[str, Any] = {CONF_INSTANCE: "shop-ha", **heartbeat}
    return {DOMAIN: {CONF_TOKEN: TEST_TOKEN, CONF_URL: TEST_URL, CONF_HEARTBEAT: block}}


async def setup_hb(hass: HomeAssistant, **heartbeat: Any) -> HeartbeatClient:
    assert await async_setup_component(hass, DOMAIN, hb_config(**heartbeat))
    await hass.async_block_till_done()
    return hass.data[DOMAIN][KEY_HEARTBEAT]


# ---------------------------------------------------------------------- config


def test_schema_defaults() -> None:
    conf = HEARTBEAT_SCHEMA({CONF_INSTANCE: "home-ha"})
    assert conf == {"enabled": True, "instance": "home-ha", "interval": 60.0}


@pytest.mark.parametrize("instance", ["", "Shop HA", "shop_ha", "-x", "a/b"])
def test_schema_rejects_bad_instance(instance: str) -> None:
    with pytest.raises(Exception, match="instance"):
        HEARTBEAT_SCHEMA({CONF_INSTANCE: instance})


@pytest.mark.parametrize("interval", [1, 9, 601, 9999])
def test_schema_rejects_bad_interval(interval: int) -> None:
    with pytest.raises(Exception):  # noqa: B017
        HEARTBEAT_SCHEMA({CONF_INSTANCE: "shop-ha", CONF_INTERVAL: interval})


@pytest.mark.parametrize("interval", [10, 300, 600])
def test_schema_accepts_interval_range(interval: int) -> None:
    conf = HEARTBEAT_SCHEMA({CONF_INSTANCE: "shop-ha", CONF_INTERVAL: interval})
    assert conf[CONF_INTERVAL] == float(interval)


def test_instance_is_required() -> None:
    with pytest.raises(Exception):  # noqa: B017
        HEARTBEAT_SCHEMA({})


def test_derive_url_uses_intake_origin() -> None:
    assert (
        derive_heartbeat_url("https://react-intake.delrobco.com/v1/intake") == DEFAULT_HEARTBEAT_URL
    )
    assert derive_heartbeat_url("https://stage.example.test:8443/x/y?z=1") == (
        "https://stage.example.test:8443/v1/heartbeat"
    )


def test_jitter_bounds() -> None:
    assert jittered(60, rng=lambda lo, hi: lo) == pytest.approx(54)
    assert jittered(60, rng=lambda lo, hi: hi) == pytest.approx(66)
    assert all(54 <= jittered(60) <= 66 for _ in range(200))


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("30", 30),
        (" 5 ", 5),
        ("9999", 120),
        ("0", None),
        ("-1", None),
        ("nan", None),
        ("Wed, 21 Oct 2026 07:28:00 GMT", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_retry_after(value: str | None, expected: float | None) -> None:
    assert parse_retry_after(value) == expected


async def test_not_started_without_block(hass: HomeAssistant, session: FakeSession) -> None:
    assert await async_setup_component(
        hass, DOMAIN, {DOMAIN: {CONF_TOKEN: TEST_TOKEN, CONF_URL: TEST_URL}}
    )
    await hass.async_block_till_done()
    assert KEY_HEARTBEAT not in hass.data[DOMAIN]
    assert session.calls == []
    assert hass.states.get(BINARY) is None


async def test_disabled_does_not_start(hass: HomeAssistant, session: FakeSession) -> None:
    assert await async_setup_component(hass, DOMAIN, hb_config(enabled=False))
    await hass.async_block_till_done()
    assert KEY_HEARTBEAT not in hass.data[DOMAIN]
    assert session.calls == []
    assert hass.services.has_service(DOMAIN, SERVICE_SEND)


# ----------------------------------------------------------------------- beats


async def test_first_beat_is_immediate_and_well_formed(
    hass: HomeAssistant, session: FakeSession, sleeper: Sleeper
) -> None:
    client = await setup_hb(hass)
    await settle(lambda: session.calls)
    call = session.calls[0]
    assert call["url"] == HB_URL  # derived from the intake url origin
    assert call["headers"]["Authorization"] == f"Bearer {TEST_TOKEN}"
    assert call["headers"]["Content-Type"] == "application/json"
    assert call["json"] == {"instance": "shop-ha", "ha_version": HA_VERSION}
    assert "going_down" not in call["json"]
    assert call["timeout"].total == 10
    assert call["allow_redirects"] is False
    assert len(json.dumps(call["json"])) < 4096
    assert TEST_TOKEN not in str(call["url"])
    await client.async_stop()


async def test_url_override(hass: HomeAssistant, session: FakeSession, sleeper: Sleeper) -> None:
    client = await setup_hb(hass, url="https://stage.example.test/v1/heartbeat")
    await settle(lambda: session.calls)
    assert session.calls[0]["url"] == "https://stage.example.test/v1/heartbeat"
    await client.async_stop()


async def test_beats_repeat_with_jitter_and_single_flight(
    hass: HomeAssistant, session: FakeSession, sleeper: Sleeper
) -> None:
    client = await setup_hb(hass, interval=60)
    for expected in range(1, 6):
        await settle(lambda expected=expected: len(session.calls) == expected)
        await settle(lambda expected=expected: len(sleeper.delays) == expected)
        sleeper.release()
    await settle(lambda: len(session.calls) == 6)
    assert all(54 <= d <= 66 for d in sleeper.delays)
    assert len(set(sleeper.delays)) > 1  # jittered, not fixed
    assert session.max_in_flight == 1
    await client.async_stop()


async def test_entities_follow_worker_reply(
    hass: HomeAssistant, session: FakeSession, sleeper: Sleeper
) -> None:
    client = await setup_hb(hass)
    await settle(lambda: hass.states.get(BINARY) and hass.states.get(BINARY).state == "on")
    assert hass.states.get(STATE).state == "ok"
    assert hass.states.get(PEER).state == "ok"
    attrs = hass.states.get(STATE).attributes
    assert attrs["instance"] == "shop-ha"
    assert attrs["grace_seconds"] == 300
    assert attrs["quiet_window_active"] is False
    assert hass.states.get(PEER).attributes["peer_instance"] == "home-ha"

    registry = er.async_get(hass)
    for entity_id in (BINARY, STATE, PEER, LAST_ACK):
        entry = registry.async_get(entity_id)
        assert entry is not None, entity_id
        assert entry.entity_category is er.EntityCategory.DIAGNOSTIC
    # last_ack is disabled by default, so it has no state yet.
    assert registry.async_get(LAST_ACK).disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert hass.states.get(LAST_ACK) is None

    session.default = (
        200,
        worker_view("overdue", peer={**worker_view()["peer"], "state": "unknown"}),
        None,
    )
    sleeper.release()
    await settle(lambda: hass.states.get(STATE).state == "overdue")
    assert hass.states.get(PEER).state == "unknown"
    await client.async_stop()


async def test_last_ack_sensor_when_enabled(
    hass: HomeAssistant, session: FakeSession, sleeper: Sleeper
) -> None:
    client = await setup_hb(hass)
    await settle(lambda: hass.states.get(STATE) is not None)
    registry = er.async_get(hass)
    registry.async_update_entity(LAST_ACK, disabled_by=None)
    # A reload of the platform is how HA enables it; simulate by building the entity directly.
    from custom_components.botreact.sensor import HeartbeatLastAckSensor

    entity = HeartbeatLastAckSensor(client)
    assert entity.native_value.isoformat() == "2026-12-06T11:40:00+00:00"
    assert entity.available
    client.snapshot.data = None
    assert entity.native_value is None
    assert not entity.available
    await client.async_stop()


async def test_entity_attributes_never_contain_token(
    hass: HomeAssistant, session: FakeSession, sleeper: Sleeper
) -> None:
    client = await setup_hb(hass)
    await settle(lambda: hass.states.get(BINARY) and hass.states.get(BINARY).state == "on")
    for entity_id in (BINARY, STATE, PEER):
        assert TEST_TOKEN not in str(hass.states.get(entity_id).as_dict())
    await client.async_stop()


# -------------------------------------------------------------------- failures


async def test_401_logs_once_creates_repair_then_recovers(
    hass: HomeAssistant,
    session: FakeSession,
    sleeper: Sleeper,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="custom_components.botreact")
    session.outcomes = [(401, {"error": "unauthorized"}, None)] * 3
    client = await setup_hb(hass)
    for n in range(1, 4):
        await settle(lambda n=n: len(session.calls) == n and len(sleeper.delays) == n)
        sleeper.release()
    await settle(lambda: len(session.calls) == 4)  # 4th is a 200
    await settle(lambda: hass.states.get(BINARY).state == "on")

    errors = [r for r in caplog.records if r.levelno >= logging.ERROR and "401" in r.getMessage()]
    assert len(errors) == 1
    assert "secrets.yaml" in errors[0].getMessage()
    assert TEST_TOKEN not in caplog.text
    assert f"Bearer {TEST_TOKEN}" not in caplog.text
    assert "accepted again" in caplog.text
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_HEARTBEAT_AUTH) is None
    await client.async_stop()


async def test_401_raises_repair_issue_and_marks_unreachable(
    hass: HomeAssistant, session: FakeSession, sleeper: Sleeper
) -> None:
    session.default = (401, {"error": "unauthorized"}, None)
    client = await setup_hb(hass)
    await settle(lambda: hass.states.get(BINARY) and hass.states.get(BINARY).state == "off")
    issue = ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_HEARTBEAT_AUTH)
    assert issue is not None
    assert issue.severity is ir.IssueSeverity.ERROR
    assert not issue.is_fixable
    assert TEST_TOKEN not in str(issue.translation_placeholders)
    assert hass.states.get(BINARY).attributes["last_status"] == 401
    assert hass.states.get(STATE).state == "unavailable"
    assert hass.states.get(PEER).state == "unavailable"
    await client.async_stop()


async def test_403_instance_mismatch(
    hass: HomeAssistant,
    session: FakeSession,
    sleeper: Sleeper,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session.default = (403, {"error": "forbidden"}, None)
    client = await setup_hb(hass)
    await settle(lambda: len(sleeper.delays) == 1)
    sleeper.release()
    await settle(lambda: len(sleeper.delays) == 2)
    msgs = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    assert sum("403" in m for m in msgs) == 1  # logged once across two beats
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_HEARTBEAT_INSTANCE) is not None
    assert TEST_TOKEN not in caplog.text
    await client.async_stop()


@pytest.mark.parametrize("status", [400, 413, 500, 502, 503])
async def test_other_http_errors_do_not_crash(
    hass: HomeAssistant, session: FakeSession, sleeper: Sleeper, status: int
) -> None:
    session.default = (status, b"nope", {"Content-Type": "text/plain"})
    client = await setup_hb(hass)
    await settle(lambda: hass.states.get(BINARY) and hass.states.get(BINARY).state == "off")
    assert hass.states.get(BINARY).attributes["last_status"] == status
    sleeper.release()
    session.default = (200, worker_view(), None)
    await settle(lambda: hass.states.get(BINARY).state == "on")
    assert hass.states.get(STATE).state == "ok"
    await client.async_stop()


@pytest.mark.parametrize(
    ("exc", "kind"),
    [
        (TimeoutError(), "timeout"),
        (aiohttp.ClientConnectionError("boom"), "network"),
        (RuntimeError("weird"), "error"),
    ],
)
async def test_transport_errors_do_not_crash(
    hass: HomeAssistant, session: FakeSession, sleeper: Sleeper, exc: BaseException, kind: str
) -> None:
    session.outcomes = [exc]
    client = await setup_hb(hass)
    await settle(lambda: hass.states.get(BINARY) and hass.states.get(BINARY).state == "off")
    assert hass.states.get(BINARY).attributes["last_error"] == kind
    sleeper.release()
    await settle(lambda: hass.states.get(BINARY).state == "on")
    await client.async_stop()


async def test_transport_error_message_is_redacted(
    hass: HomeAssistant,
    session: FakeSession,
    sleeper: Sleeper,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session.outcomes = [aiohttp.ClientConnectionError(f"bad Authorization: Bearer {TEST_TOKEN}")]
    client = await setup_hb(hass)
    await settle(lambda: hass.states.get(BINARY) and hass.states.get(BINARY).state == "off")
    assert TEST_TOKEN not in caplog.text
    await client.async_stop()


async def test_429_retry_after_is_honoured(
    hass: HomeAssistant, session: FakeSession, sleeper: Sleeper
) -> None:
    session.outcomes = [(429, {"error": "slow down"}, {"Retry-After": "100"})]
    client = await setup_hb(hass, interval=60)
    await settle(lambda: len(sleeper.delays) == 1)
    assert sleeper.delays[0] == 100  # longer than the 54-66 s jittered interval
    sleeper.release()
    await settle(lambda: len(sleeper.delays) == 2)
    assert 54 <= sleeper.delays[1] <= 66  # back to normal after a good beat
    await client.async_stop()


async def test_429_without_retry_after_keeps_interval(
    hass: HomeAssistant, session: FakeSession, sleeper: Sleeper
) -> None:
    session.outcomes = [(429, {}, None)]
    client = await setup_hb(hass, interval=60)
    await settle(lambda: len(sleeper.delays) == 1)
    assert 54 <= sleeper.delays[0] <= 66
    await client.async_stop()


async def test_unreadable_200_body_is_survived(
    hass: HomeAssistant, session: FakeSession, sleeper: Sleeper
) -> None:
    session.default = (200, b"<html>", {"Content-Type": "text/html"})
    client = await setup_hb(hass)
    await settle(lambda: hass.states.get(BINARY) and hass.states.get(BINARY).state == "on")
    assert hass.states.get(STATE).state == "unavailable"
    await client.async_stop()


async def test_unknown_state_from_worker_is_unavailable(
    hass: HomeAssistant, session: FakeSession, sleeper: Sleeper
) -> None:
    session.default = (200, worker_view("mystery"), None)
    client = await setup_hb(hass)
    await settle(lambda: hass.states.get(BINARY) and hass.states.get(BINARY).state == "on")
    assert hass.states.get(STATE).state == "unavailable"
    await client.async_stop()


# -------------------------------------------------------------------- shutdown


async def test_async_stop_cancels_the_loop(
    hass: HomeAssistant, session: FakeSession, sleeper: Sleeper
) -> None:
    client = await setup_hb(hass)
    await settle(lambda: len(sleeper.delays) == 1)
    task = client._task
    await client.async_stop()
    assert task.cancelled() or task.done()
    assert client._task is None
    calls = len(session.calls)
    sleeper.release()
    await settle()
    assert len(session.calls) == calls  # nothing posted after stop


async def test_stop_event_sends_going_down_beat(
    hass: HomeAssistant, session: FakeSession, sleeper: Sleeper
) -> None:
    client = await setup_hb(hass)
    await settle(lambda: len(sleeper.delays) == 1)
    before = len(session.calls)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    assert len(session.calls) == before + 1
    call = session.calls[-1]
    assert call["json"] == {"instance": "shop-ha", "ha_version": HA_VERSION, "going_down": True}
    assert call["timeout"].total == 3
    assert call["headers"]["Authorization"] == f"Bearer {TEST_TOKEN}"
    assert client._task is None
    # The loop is gone, so a late release posts nothing more.
    sleeper.release()
    await settle()
    assert len(session.calls) == before + 1


async def test_going_down_beat_cannot_block_shutdown(
    hass: HomeAssistant, session: FakeSession, sleeper: Sleeper
) -> None:
    client = await setup_hb(hass)
    await settle(lambda: len(sleeper.delays) == 1)
    session.outcomes = ["hang"]
    with patch("custom_components.botreact.heartbeat.HEARTBEAT_GOING_DOWN_TIMEOUT", 0.05):
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        async with asyncio.timeout(2):
            await hass.async_block_till_done()
    assert client._task is None


async def test_going_down_beat_failure_is_swallowed(
    hass: HomeAssistant, session: FakeSession, sleeper: Sleeper
) -> None:
    client = await setup_hb(hass)
    await settle(lambda: len(sleeper.delays) == 1)
    session.outcomes = [aiohttp.ClientConnectionError("down")]
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    assert client._task is None


async def test_going_down_beat_does_not_overlap_an_inflight_beat(
    hass: HomeAssistant, session: FakeSession, sleeper: Sleeper
) -> None:
    session.outcomes = ["hang"]  # the first beat never finishes
    client = await setup_hb(hass)
    await settle(lambda: len(session.calls) == 1)
    session.outcomes = []
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    assert len(session.calls) == 2
    assert session.calls[1]["json"]["going_down"] is True
    assert session.max_in_flight == 1
    assert client._task is None


async def test_send_action_still_works_with_heartbeat(
    hass: HomeAssistant, session: FakeSession, sleeper: Sleeper
) -> None:
    client = await setup_hb(hass)
    await settle(lambda: len(sleeper.delays) == 1)
    assert hass.services.has_service(DOMAIN, SERVICE_SEND)
    assert hass.data[DOMAIN][CONF_TOKEN] == TEST_TOKEN
    await client.async_stop()
