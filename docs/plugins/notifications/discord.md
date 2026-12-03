# Discord Notification Plugin

> **Plugin ID**: `notifications.discord` · **Category**: `notifications` · **API Version**: `1`

The built-in **Discord** plugin posts rich color-coded embeds to a Discord channel webhook whenever Media Harvester imports media, completes upgrades, detects download failures, requests manual intervention, or reports system health changes.

---

## Capabilities & Routing Defaults

| Property | Value |
| :--- | :--- |
| Format | Rich Discord embeds with domain color coding, release/quality summaries, and coalesced burst counts |
| Supports Path Mapping | No |
| Default Triggers | `on_import`, `on_upgrade`, `on_download_failed`, `on_manual_interaction_required`, `on_health_issue`, `on_health_restored` |
| Default Debounce | `5.0` seconds |
| Admin Required | No |

---

## Configuration Reference

### Plugin Settings (`settings`)

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `webhook_url` | Discord Webhook URL | `string` (`SecretStr`) | **Required** | Write-only Discord webhook URL | **Yes** | Discord channel webhook URL (`https://discord.com/api/webhooks/...`). Encrypted at rest, masked in UI/API, and redacted from all logs. |
| `username` | Bot Display Name | `string` | `"Media Harvester"` | 1–80 chars | No | Display name shown as the message author in Discord. |
| `avatar_url` | Avatar URL (Optional) | `string` | `""` | Optional image URL | No | Optional custom avatar image URL for the webhook bot. |

### Target Routing Fields

Supports `media_types`, `triggers`, `tags`, and `debounce_seconds` (`0.0`–`300.0`, default `5.0`).

---

## Setup Examples

### 1. Shared Infrastructure Config Sync (`shared-infra.yaml`)

```yaml
version: 1
on_missing: disable

notifications:
  - sync_id: discord-alerts
    plugin_id: notifications.discord
    display_name: "Discord #media-alerts"
    triggers:
      - on_import
      - on_upgrade
      - on_download_failed
      - on_health_issue
      - on_health_restored
    settings:
      webhook_url: "${DISCORD_WEBHOOK_URL}"
      username: "Media Harvester"
      avatar_url: ""
```

### 2. REST API (`POST /api/v1/notifications/targets`)

```bash
curl -X POST http://localhost:8989/api/v1/notifications/targets \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "notifications.discord",
    "display_name": "Discord Alerts",
    "enabled": true,
    "settings": {
      "webhook_url": "https://discord.com/api/webhooks/123456/secret-token",
      "username": "Media Harvester"
    }
  }'
```

---

## Operational Notes & Troubleshooting

- **Burst Coalescing**: Keep `debounce_seconds` at `5.0` or higher so importing a full TV season or music album posts one clean coalesced summary embed instead of triggering Discord's per-channel rate limit.
- **Webhook URL Protection**: Because Discord webhook URLs contain the authentication token directly in the path, `webhook_url` is treated as a strict `SecretStr` and scrubbed from every error trace and delivery log.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
