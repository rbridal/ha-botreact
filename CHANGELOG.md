# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.3.1] - 2026-12-13

### Changed

- The heartbeat `interval` limit is raised from 120 to 600 seconds (default stays 60) so an install can beat every 5 minutes. The Worker's missed-beat grace is now 12 minutes on prod, so keep the interval well under it.

## [0.3.0] - 2026-12-06

### Added

- Optional first-class `subject` field on `botreact.send` (the thing the alert is about, e.g. `shop-box`). It is sent as a top-level intake field, not inside `data`. Blank values are omitted. The value is trimmed, interior whitespace is collapsed, and it is limited to 80 characters, matching `docs/alert-subject.md` in rbridal/botreact.

## [0.2.0] - 2026-12-06

### Added

- Optional HA heartbeat for DELROBCO React (`botreact:` → `heartbeat:` with `instance`, `interval`, `enabled`, `url`). Posts to `/v1/heartbeat` every 60 s (±10 % jitter, 10 s timeout, one request in flight) using the existing intake token, sends a best-effort `going_down` beat on Home Assistant shutdown, honours `Retry-After` on 429, and raises Repair issues on 401 and 403.
- Diagnostic entities `binary_sensor.botreact_endpoint_reachable`, `sensor.botreact_heartbeat_state`, `sensor.botreact_heartbeat_last_ack` (disabled by default) and `sensor.botreact_peer_heartbeat_state`.
- `examples/shop-ha.yaml` and `examples/home-ha.yaml`.

Nothing changes for installs without a `heartbeat:` block.

## [0.1.1] - 2026-11-29

### Changed

- Default `owner_hint` / `default_owner_hint` is now `casa-rob`.

## [0.1.0] - 2026-11-29

First release. Requires Home Assistant 2026.11.0 or newer.

### Added

- BotReact custom integration (`botreact`), configured in YAML so the intake token can live in `secrets.yaml`.
- Action **BotReact: Send** (`botreact.send`), with visual-editor selectors for title, route key, severity, state, summary, event ID, owner hint, and optional data.
- Posts the native BotReact intake JSON payload to `https://react-intake.delrobco.com/v1/intake` (URL override supported).
- Optional response data (`status`, `ok`, `headers`, `body`) for `response_variable`.
- Timeouts, connection errors, and non-2xx responses raise `HomeAssistantError`. A non-2xx response is returned instead when the caller asked for a response.
- Intake token and `Authorization` redaction in debug logs and error messages.
- HACS metadata and CI for pytest, hassfest, and HACS validation.

[0.3.1]: https://github.com/rbridal/ha-botreact/releases/tag/v0.3.1
[0.3.0]: https://github.com/rbridal/ha-botreact/releases/tag/v0.3.0
[0.2.0]: https://github.com/rbridal/ha-botreact/releases/tag/v0.2.0
[0.1.1]: https://github.com/rbridal/ha-botreact/releases/tag/v0.1.1
[0.1.0]: https://github.com/rbridal/ha-botreact/releases/tag/v0.1.0
