# BotReact for Home Assistant

Send an alert to [DELROBCO React](https://github.com/rbridal/botreact) from an automation or script, using the visual editor.

The intake token stays in Home Assistant `secrets.yaml`. It is not typed on each action, and it is not copied into `.storage`.

> **Status: 0.1.1.** Requires Home Assistant 2026.11 or newer.

## At a glance

| | |
|---|---|
| Action | **BotReact: Send** (`botreact.send`) |
| Where | Automations, scripts, and Developer tools → Actions |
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
  "event_id": "shop-maglock-offline"
}
```

`Content-Type` is `application/json`. Authorization is `Bearer` plus the token from `secrets.yaml`. Optional `summary`, `event_id`, and `data` are omitted when empty.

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
