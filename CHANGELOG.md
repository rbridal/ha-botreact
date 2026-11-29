# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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

[0.1.1]: https://github.com/rbridal/ha-botreact/releases/tag/v0.1.1
[0.1.0]: https://github.com/rbridal/ha-botreact/releases/tag/v0.1.0
