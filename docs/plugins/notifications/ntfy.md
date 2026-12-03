# Ntfy Notification Plugin

> **Plugin ID**: `notifications.ntfy` · **Category**: `notifications` · **API Version**: `1`

The built-in **Ntfy** plugin publishes push notifications to a self-hosted or public [ntfy](https://ntfy.sh) topic with configurable message priorities, emoji/header tags, and optional Bearer access token authentication for protected topics.

---

## Capabilities & Routing Defaults

| Property | Value |
| :--- | :--- |
| Delivery Protocol | HTTP(S) `POST` to `<server_url>/<topic>` |
| Authentication | Optional Bearer token (`access_token`) for private/protected topics |
| Supports Path Mapping | No |
| Default Triggers | `on_import`, `on_upgrade`, `on_download_failed`, `on_health_issue`, `on_health_restored` |
| Default Debounce | `5.0` seconds |
| Admin Required | No |

---

## Configuration Reference

### Plugin Settings (`settings`)

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `server_url` | Ntfy Server URL | `string` (URI) | `"https://ntfy.sh/"` | Valid `http://` or `https://` URL | No | Base URL of your self-hosted Ntfy server or `https://ntfy.sh`. |
| `topic` | Topic | `string` | **Required** | 1–128 chars | No | Ntfy topic name to publish notifications to (e.g., `homelab-media-alerts`). |
| `access_token` | Access Token (Optional) | `string \| null` (`SecretStr`) | `null` | Write-only | **Yes** | Optional Ntfy Bearer access token (`tk_...`) for protected topics. Encrypted at rest and never logged. |
| `priority` | Priority | `enum` | `"default"` | `min`, `low`, `default`, `high`, `urgent` | No | Default Ntfy priority header (`X-Priority`). |
| `tags` | Emoji / Header Tags (Optional) | `list[string]` | `[]` | Ntfy tag/emoji shortcodes | No | Optional Ntfy `X-Tags` list (e.g., `["clapper", "white_check_mark"]`). |

### Target Routing Fields

Supports `media_types`, `triggers`, `tags`, and `debounce_seconds` (`0.0`–`300.0`, default `5.0`).

---

## Setup Examples

### 1. Shared Infrastructure Config Sync (`shared-infra.yaml`)

```yaml
version: 1
on_missing: disable

notifications:
  - sync_id: ntfy-ops
    plugin_id: notifications.ntfy
    display_name: "Ntfy Push Alerts"
    triggers: ["on_import", "on_upgrade", "on_download_failed", "on_health_issue"]
    settings:
      server_url: "https://ntfy.example.com"
      topic: "media-harvester"
      access_token: "${NTFY_ACCESS_TOKEN}"
      priority: "default"
      tags: ["package"]
```

### 2. REST API (`POST /api/v1/notifications/targets`)

```bash
curl -X POST http://localhost:8989/api/v1/notifications/targets \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "notifications.ntfy",
    "display_name": "Ntfy Push",
    "enabled": true,
    "settings": {
      "server_url": "https://ntfy.sh",
      "topic": "my-private-harvester-topic",
      "priority": "default",
      "tags": ["bell"]
    }
  }'
```

---

## Operational Notes & Troubleshooting

- **Topic Privacy**: On public `ntfy.sh`, anyone who knows a topic name can subscribe unless access control is enabled. Use either a self-hosted Ntfy instance with `access_token` or a high-entropy topic name.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
