# BotReact for Home Assistant

Send an alert to [DELROBCO React](https://github.com/rbridal/botreact) from an automation or script, using the visual editor.

The intake token stays in Home Assistant `secrets.yaml`. It is not typed on each action, and it is not copied into `.storage`.

> **Status: 0.3.0.** Requires Home Assistant 2026.11 or newer.

## At a glance

| | |
|---|---|
| Action | **BotReact: Send** (`botreact.send`) |
| Where | Automations, scripts, and Developer tools → Actions |
| Heartbeat | Optional. Tells DELROBCO React this Home Assistant is alive (`heartbeat:` block) |
| Token | `secrets.yaml` via `botreact:` in `configuration.yaml` |
| Endpoint | `https://react-intake.delrobco.com/v1/intake` (override optional) |
| Install | HACS custom repository, MyHACS, or a manual copy |

## Install

You need Home Assistant 2026.11 or newer.

### HACS custom repository

1. HACS → three-dot menu → **Custom repositories**.
2. Add `https://github.com/rbridal/ha-botreact`, category **Integration**.
3. Find **BotReact** and download it.
4. Add the YAML below, then restart Home Assistant.

### MyHACS

If BotReact is already in the household MyHACS catalog, install it from there. The repository is `https://github.com/rbridal/ha-botreact`, category Integration. Then add the YAML below and restart Home Assistant.

### Manual

Copy `custom_components/botreact` into your Home Assistant `config/custom_components/` folder. Add the YAML below and restart Home Assistant.

## Configure

Put the intake token in `secrets.yaml`:

```yaml
botreact_intake_token: your-intake-token
```

Then add this to `configuration.yaml`:

```yaml
botreact:
  token: !secret botreact_intake_token
```

Optional keys:

| Key | Default | What it does |
|---|---|---|
| `url` | `https://react-intake.delrobco.com/v1/intake` | Intake endpoint |
| `default_owner_hint` | `casa-rob` | Used when an action leaves Owner hint blank |
| `route_key_prefix` | _(none)_ | Prepended to a route key that does not already start with it, e.g. `home-ha` or `shop-ha` |
| `timeout` | `10` | Seconds to wait. Maximum 300 |
| `verify_ssl` | `true` | Check the server certificate |

Example with a site prefix:

```yaml
botreact:
  token: !secret botreact_intake_token
  default_owner_hint: casa-rob
  route_key_prefix: home-ha
```

Restart Home Assistant after adding or changing this block. The token is resolved from `secrets.yaml` at startup and kept in memory. It is not written to a config entry.

## Heartbeat

Home Assistant cannot report its own outage. With the optional `heartbeat:` block, BotReact posts a small beat to DELROBCO React every minute. If the beats stop, React (which runs outside your network) raises the alert `<instance>/heartbeat/offline` and pushes you. The Worker keeps the clock, so nothing here sets a grace or an alert rule. The contract is `docs/ha-heartbeat.md` in [rbridal/botreact](https://github.com/rbridal/botreact).

```yaml
botreact:
  token: !secret botreact_intake_token
  heartbeat:
    instance: shop-ha
```

`instance` is the intake source id for this Home Assistant (`shop-ha` or `home-ha`) and **must match the source the token belongs to**. A wrong value gets HTTP 403. Ready-to-copy blocks are in [`examples/`](examples/).

| Key | Default | What it does |
|---|---|---|
| `instance` | _(required)_ | Intake source id: `shop-ha` or `home-ha` |
| `interval` | `60` | Seconds between beats, 10 to 120, with about ±10 % jitter |
| `enabled` | `true` | `false` turns the heartbeat off without removing the block |
| `url` | `/v1/heartbeat` on the same host as the intake `url` | Override for staging |

It reuses the intake token already in `secrets.yaml`. There is no second token and no config entry. Heartbeat-offline alerts leave `subject` empty: the source is the thing the alert is about.

How it behaves:

- The first beat goes out at startup, then every `interval` seconds. There is never more than one request in flight, each has a 10 second timeout, and there is no backoff. A `429` with `Retry-After` delays the next beat (up to 2 minutes).
- When Home Assistant stops cleanly, it sends one last beat with `going_down: true` and a 3 second limit, which tells the Worker to wait longer before alerting. It never holds up shutdown.
- The body is only `instance`, `ha_version` and, on that last beat, `going_down`. It never carries grace or peer status.
- Nothing alerts before an instance's first beat. Turn it on for `shop-ha` first, then `home-ha`.
- `401` (token revoked or wrong) is logged once and raises a Repair issue. `403` (wrong `instance`) does the same with its own issue. Both clear after the next accepted beat. Other errors (timeouts, `400`, `5xx`) are logged once per kind and the beats keep going.
- The token is only sent in the `Authorization` header. It is not logged and not shown in any entity or Repair issue.

Entities (all diagnostic, not exposed to Assist; they are only created when `heartbeat:` is on):

| Entity | What it shows |
|---|---|
| `binary_sensor.botreact_endpoint_reachable` | On when the last beat got a 200 |
| `sensor.botreact_heartbeat_state` | This instance as the Worker sees it: `unknown`, `ok` or `overdue`. Attributes: `due_at`, `grace_seconds`, `going_down`, `severity`, `alerting`, `quiet_window_active`, `was_overdue` |
| `sensor.botreact_heartbeat_last_ack` | When the Worker last heard this instance. **Disabled by default.** Enable it in the entity registry if you want it |
| `sensor.botreact_peer_heartbeat_state` | The other Home Assistant instance as the Worker sees it |

The state sensors are `unavailable` until the Worker has answered and after a beat that failed.

## Use it in the visual editor

1. Open an automation or script and choose **Add action**.
2. Search for **BotReact**. Pick **BotReact: Send**.
3. Fill in the fields:

| Field | Required | What it does |
|---|---|---|
| Title | yes | Alert title |
| Route key | yes | e.g. `home-ha/alarm/leak` or `shop-ha/alarm/maglock` |
| Severity | yes | `Info`, `Warning`, or `Emergency`. Default `Warning`. Only `Emergency` sends a Time Sensitive push |
| State | yes | `firing` or `resolved`. Default `firing` |
| Summary | no | Longer description |
| Event ID | no | Stable id so a later `resolved` can match this alert |
| Subject | no | The thing the alert is about, e.g. `shop-box`. Sent as a top-level intake field, not inside Data. Leave blank for heartbeat alerts |
| Owner hint | no | Defaults to `casa-rob` (or `default_owner_hint` from YAML) |
| Data | no | Optional JSON object of extra fields |

4. Save the automation and run it.

Developer tools → **Actions** uses the same fields.

### YAML

```yaml
action: botreact.send
data:
  title: Shop maglock offline
  route_key: shop-ha/alarm/maglock
  severity_hint: Warning
  state: firing
  summary: The shop office maglock stopped reporting.
  event_id: shop-maglock-offline
  subject: shop-box
  owner_hint: casa-rob
```

The request body is native BotReact intake JSON:

```json
{
  "title": "Shop maglock offline",
  "route_key": "shop-ha/alarm/maglock",
  "severity_hint": "Warning",
  "state": "firing",
  "owner_hint": "casa-rob",
  "summary": "The shop office maglock stopped reporting.",
  "event_id": "shop-maglock-offline",
  "subject": "shop-box"
}
```

`Content-Type` is `application/json`. Authorization is `Bearer` plus the token from `secrets.yaml`. Optional `summary`, `event_id`, `subject`, and `data` are omitted when empty. `subject` is always a top-level field; putting it only under `data` will not set the alert subject.

If `route_key_prefix` is set and the route key does not already start with that prefix, BotReact joins them with a `/`. `shop-ha/alarm/maglock` is left as-is when the prefix is `shop-ha`.

## Use the response

Turn on **Response variable** (YAML: `response_variable`) when the automation needs the reply. The variable is an object:

| Key | Value |
|---|---|
| `status` | HTTP status code |
| `ok` | `true` for 2xx |
| `headers` | Response headers. `Authorization` and `Proxy-Authorization` are `***`. Hop-by-hop headers are omitted |
| `body` | Parsed JSON when the body is JSON, otherwise text. Empty is `null` |
| `body_truncated` | Present and `true` when the body was longer than 64 KiB |

```yaml
actions:
  - action: botreact.send
    data:
      title: Shop maglock offline
      route_key: shop-ha/alarm/maglock
      severity_hint: Warning
      state: firing
    response_variable: botreact_result
  - action: notify.persistent_notification
    data:
      message: >-
        BotReact HTTP {{ botreact_result.status }}
        (ok={{ botreact_result.ok }}): {{ botreact_result.body }}
```

What happens when the call fails:

- **Timeout or connection error.** The action raises an error and stops the automation, including when a response variable was requested.
- **HTTP status outside 2xx.** The action raises an error and stops the automation. With a response variable, it returns `ok: false` and the body instead, so you can branch on `botreact_result.ok`.

The error text includes the method, URL, and status or reason. The intake token in that text is replaced with `***`.

## Security

The intake token belongs in `secrets.yaml` and is referenced from `configuration.yaml` with `!secret`. That is the supported way to keep it out of `.storage` and out of automations. Debug logs and error messages redact the token and the `Authorization` header. The request on the wire still sends `Authorization: Bearer <token>`.

Treat a backup of `secrets.yaml` as a copy of that token. Prefer a token you can revoke, and leave SSL verification on unless you trust the certificate path.

## Removing it

1. Remove the `botreact:` block from `configuration.yaml`.
2. Remove it from HACS or MyHACS, or delete `custom_components/botreact`, and restart Home Assistant.
3. You can also drop `botreact_intake_token` from `secrets.yaml` once nothing references it.

Automations that still call `botreact.send` will fail once the action is gone.

## Development

Python 3.14 or newer. From a checkout:

```bash
pip install -r requirements_test.txt
ruff check .
pytest
```

Tests run against Home Assistant 2026.11 via `pytest-homeassistant` (the package that replaced `pytest-homeassistant-custom-component` for this Core version).

The GitHub repository topics are `home-assistant`, `hacs`, `hacs-integration`, and `custom-component`. HACS requires those.

## License

MIT. See [LICENSE](LICENSE).
