# Gotify Notification Plugin

> **Plugin ID**: `notifications.gotify` · **Category**: `notifications` · **API Version**: `1`

The built-in **Gotify** plugin delivers push notifications to a self-hosted [Gotify](https://gotify.net) server via `/message` using header-based `X-Gotify-Key` authentication (keeping your application token strictly out of URL query strings and server access logs).

---

## Capabilities & Routing Defaults

| Property | Value |
| :--- | :--- |
| Authentication | `X-Gotify-Key` HTTP header (never passed in URL query string) |
| Priority Scale | `0` (lowest) to `10` (highest) |
| Supports Path Mapping | No |
| Default Triggers | `on_import`, `on_upgrade`, `on_download_failed`, `on_health_issue`, `on_health_restored` |
| Default Debounce | `5.0` seconds |
| Admin Required | No |

---

## Configuration Reference

### Plugin Settings (`settings`)

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `server_url` | Gotify Server URL | `string` (URI) | **Required** | Valid `http://` or `https://` URL | No | Base URL of your Gotify server (e.g., `http://gotify:80`). |
| `app_token` | Application Token | `string` (`SecretStr`) | **Required** | Write-only | **Yes** | Gotify application token (sent via `X-Gotify-Key`). Encrypted at rest and never logged. |
| `priority` | Priority (0–10) | `integer` | `5` | `0`–`10` | No | Default Gotify message priority level. |

### Target Routing Fields

Supports `media_types`, `triggers`, `tags`, and `debounce_seconds` (`0.0`–`300.0`, default `5.0`).

---

## Setup Examples

### 1. Shared Infrastructure Config Sync (`shared-infra.yaml`)

```yaml
version: 1
on_missing: disable

notifications:
  - sync_id: gotify-alerts
    plugin_id: notifications.gotify
    display_name: "Gotify"
    triggers: ["on_import", "on_download_failed", "on_health_issue", "on_health_restored"]
    settings:
      server_url: "http://gotify:80"
      app_token: "${GOTIFY_APP_TOKEN}"
      priority: 5
```

### 2. REST API (`POST /api/v1/notifications/targets`)

```bash
curl -X POST http://localhost:8989/api/v1/notifications/targets \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "notifications.gotify",
    "display_name": "Gotify Homelab",
    "enabled": true,
    "settings": {
      "server_url": "http://gotify:80",
      "app_token": "your-gotify-app-token",
      "priority": 6
    }
  }'
```

---

## Operational Notes & Troubleshooting

- **App Token vs. Client Token**: Create an **Application** token (not a Client token) inside Gotify Web UI so Media Harvester can send messages.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
