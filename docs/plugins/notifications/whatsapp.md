# WhatsApp Notification & Interactive Bot Plugin

> **Plugin ID**: `notifications.whatsapp` · **Category**: `notifications` · **API Version**: `1`

The built-in **WhatsApp** plugin delivers outbound lifecycle alerts and supports two-way interactive slash commands (`/help`, `/status`, `/health`, `/queue`, `/wanted`, `/calendar`, `/search`, `/add`, `/cancel`, `/rss`, `/missing`, `/sync`, `/retry`) through **two selectable provider modes**:

1. **Official Meta WhatsApp Cloud API (`provider_mode="cloud_api"`)** — Direct Graph API delivery with `GET` verify-token handshake and `X-Hub-Signature-256` HMAC-SHA256 webhook verification.
2. **Self-Hosted HTTP Bridge (`provider_mode="bridge"`)** — Built-in presets for **WAHA**, **Evolution API**, and a **Generic JSON Bridge**, enabling personal WhatsApp numbers in homelabs without Meta Business verification.

---

## Capabilities & Routing Defaults

| Property | Value |
| :--- | :--- |
| Provider Modes | `cloud_api` (Meta Cloud API) or `bridge` (`waha`, `evolution`, `generic`) |
| Interactive Commands | **Yes** (opt-in via `enable_commands=true`, webhook-authenticated) |
| Webhook Endpoints | `GET` & `POST /api/v1/chatops/webhooks/whatsapp/{instance_id}` |
| Default Triggers | `on_import`, `on_upgrade`, `on_download_failed`, `on_manual_interaction_required`, `on_health_issue`, `on_health_restored` |
| Default Debounce | `5.0` seconds |
| Admin Required | No |

---

## Configuration Reference

### Plugin Settings (`settings`)

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `provider_mode` | Provider Mode | `enum` | `"cloud_api"` | `cloud_api`, `bridge` | No | Select official Meta Cloud API or a self-hosted HTTP bridge. |
| `cloud_api_base_url` | Meta Graph API Base URL | `string` | `"https://graph.facebook.com/v21.0"` | Valid HTTP(S) URL (`cloud_api`) | No | Meta Graph API base URL. |
| `phone_number_id` | Phone Number ID | `string` | `""` | Required in `cloud_api` mode | No | Meta WhatsApp Business Phone Number ID. |
| `access_token` | Cloud API Access Token | `string \| null` (`SecretStr`) | `null` | Required in `cloud_api` mode | **Yes** | Meta permanent/system-user Bearer token. Encrypted at rest and redacted from logs. |
| `recipient_phone` | Default Recipient Phone (E.164) | `string` | `""` | Required in `cloud_api` mode (E.164) | No | Default recipient phone number (e.g., `+15551234567`). |
| `app_secret` | Meta App Secret (Webhook HMAC) | `string \| null` (`SecretStr`) | `null` | Required when `cloud_api` + `enable_commands` | **Yes** | Used to verify `X-Hub-Signature-256` HMAC-SHA256 on inbound Meta webhooks. |
| `webhook_verify_token` | Webhook Verify Token | `string \| null` (`SecretStr`) | `null` | Required when `cloud_api` + `enable_commands` | **Yes** | Secret checked on Meta `GET hub.verify_token` webhook registration handshake. |
| `notification_template_name` | Notification Message Template Name (Optional) | `string` | `""` | Optional (`cloud_api`, max 512 chars) | No | Pre-approved Meta Message Template name used for unsolicited outbound lifecycle alerts outside Meta's 24-hour customer service window. Leave blank for free-form text inside active 24h sessions. |
| `notification_template_language` | Notification Template Language | `string` | `"en_US"` | Required when `notification_template_name` is set | No | Meta template locale code (e.g., `en_US`) paired with `notification_template_name`. |
| `notification_template_parameters` | Notification Template Body Parameters | `list[string]` | `["event_header", "summary_text"]` | Allowed keys: `instance_name`, `media_type`, `trigger`, `title`, `quality`, `message`, `event_header`, `summary_text`, `item_count` | No | Ordered notification placeholders mapped to Meta template body parameters `{{1}}`, `{{2}}`, ... |
| `bridge_preset` | Bridge Preset | `enum` | `"waha"` | `waha`, `evolution`, `generic` | No | Built-in outbound request & inbound webhook payload translator (`bridge` mode). |
| `bridge_base_url` | Bridge Base URL | `string` | `""` | Required HTTP(S) URL in `bridge` mode | No | Base URL of WAHA (`http://waha:3000`), Evolution API (`http://evolution:8080`), or Generic endpoint. |
| `bridge_session` | Bridge Session / Instance Name | `string` | `"default"` | — | No | WAHA session name or Evolution API instance name. |
| `bridge_api_key` | Bridge API Key (Optional) | `string \| null` (`SecretStr`) | `null` | Write-only | **Yes** | Sent via `X-Api-Key` (WAHA/Generic) or `apikey` (Evolution API). |
| `bridge_recipient` | Default Bridge Recipient Phone / Chat ID | `string` | `""` | Required in `bridge` mode | No | Default E.164 phone or WhatsApp JID (`15551234567@c.us`) for outbound alerts. |
| `bridge_webhook_secret` | Bridge Webhook Secret | `string \| null` (`SecretStr`) | `null` | Required when `bridge` + `enable_commands` | **Yes** | Verified via `X-Harvester-Webhook-Secret` or `X-Webhook-Signature` HMAC-SHA256 on inbound webhooks. |
| `enable_commands` | Enable Interactive Slash Commands (Opt-In) | `boolean` | `false` | — | No | Activates authenticated inbound WhatsApp webhooks for allowlisted senders. |
| `auto_search_on_add` | Auto-Search on `/add` | `boolean` | `true` | — | No | Immediately triggers a background search when adding media via `/add`. |
| `include_instance_name` | Include Instance Name | `boolean` | `true` | — | No | Prefixes alerts and replies with `[<instance_name>]`. |

---

## Setup Examples

### 1. Shared Config Sync — Self-Hosted WAHA Bridge (`shared-infra.yaml`)

```yaml
version: 1
on_missing: disable

notifications:
  - sync_id: whatsapp-homelab
    plugin_id: notifications.whatsapp
    display_name: "WhatsApp (WAHA)"
    triggers: ["on_import", "on_upgrade", "on_download_failed", "on_health_issue"]
    settings:
      provider_mode: "bridge"
      bridge_preset: "waha"
      bridge_base_url: "http://waha:3000"
      bridge_session: "default"
      bridge_api_key: "${WAHA_API_KEY}"
      bridge_recipient: "+15551234567"
      bridge_webhook_secret: "${WAHA_WEBHOOK_SECRET}"
      enable_commands: true
```

### 2. REST API — Official Meta WhatsApp Cloud API (`POST /api/v1/notifications/targets`)

```bash
curl -X POST http://localhost:8989/api/v1/notifications/targets \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "notifications.whatsapp",
    "display_name": "WhatsApp Cloud",
    "enabled": true,
    "settings": {
      "provider_mode": "cloud_api",
      "phone_number_id": "104555123456789",
      "access_token": "EAAG-your-meta-token",
      "recipient_phone": "+15551234567",
      "notification_template_name": "harvester_media_alert",
      "notification_template_language": "en_US",
      "notification_template_parameters": ["event_header", "summary_text"],
      "app_secret": "your-meta-app-secret",
      "webhook_verify_token": "your-verify-token",
      "enable_commands": true
    }
  }'
```

---

## Operational Notes & Troubleshooting

- **Meta Cloud API 24-Hour Window & Message Templates**: Meta rejects unsolicited free-form text messages if the recipient has not messaged the business number in the past 24 hours. Configure `notification_template_name`, `notification_template_language`, and `notification_template_parameters` so unattended outbound lifecycle alerts send as pre-approved Meta Message Templates, while interactive command replies always use free-form text (inside the active 24-hour window) and Self-Hosted Bridge mode always uses free-form text.
- **Silent Unlisted-Sender Policy & Scoped Commands**: Commands from senders not on the allowlist are silently dropped across both DMs and groups (zero outbound reply, recorded in the audit log), whereas allowlisted senders lacking a role/domain permission receive a clear `"Permission denied"` reply. Search selections require explicit `/add <number>` within 10 minutes (applying domain-natural monitoring scope — e.g., single book/audiobook or selected album — rather than bulk-monitoring an author/artist catalog), and admin `/retry` previews failures before running `/retry queue <id|all>` or `/retry notifications <id|all>`.
- **Echo Loop Protection**: In WAHA and Evolution API bridge modes, messages with `fromMe: true` are automatically ignored so the bot never replies to its own messages.
- **Sender Normalization**: Allowlist entries and incoming WhatsApp JIDs (`15551234567@c.us`, `15551234567@s.whatsapp.net`) are normalized to canonical E.164 (`+15551234567`).
- **Replay Deduplication**: Duplicate WhatsApp webhook deliveries carrying the same `wamid` / message ID are deduplicated in `chat_processed_updates` so `/add` never executes twice.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
