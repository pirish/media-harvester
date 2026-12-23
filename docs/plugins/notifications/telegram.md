# Telegram Notification & Interactive Bot Plugin

> **Plugin ID**: `notifications.telegram` · **Category**: `notifications` · **API Version**: `1`

The built-in **Telegram** plugin delivers formatted outbound lifecycle notifications to a Telegram chat, group, or forum topic AND optionally supports **two-way interactive slash commands** (`/help`, `/status`, `/health`, `/queue`, `/wanted`, `/calendar`, `/search`, `/add`, `/cancel`, `/rss`, `/missing`, `/sync`, `/retry`) with clickable inline keyboard buttons.

In its default **`polling`** command transport mode, Telegram operates over outbound HTTPS long-polling (`getUpdates`)—enabling full off-network control behind home NAT/firewalls with **zero open inbound ports** and **zero public exposure** of the Media Harvester web UI.

---

## Capabilities & Routing Defaults

| Property | Value |
| :--- | :--- |
| Interactive Commands | **Yes** (opt-in via `enable_commands=true`) |
| Command Transports | `polling` (default, zero inbound ports, worker-leased) or `webhook` (`X-Telegram-Bot-Api-Secret-Token`) |
| Inline Keyboard Buttons | **Yes** (`Add #1`, `Add #2`, ..., `Cancel` on `/search` results) |
| Default Triggers | `on_import`, `on_upgrade`, `on_download_failed`, `on_manual_interaction_required`, `on_health_issue`, `on_health_restored` |
| Default Debounce | `5.0` seconds |
| Supports Path Mapping | No |
| Admin Required | No |

---

## Configuration Reference

### Plugin Settings (`settings`)

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `bot_token` | Bot Token | `string` (`SecretStr`) | **Required** | Write-only | **Yes** | Telegram Bot API token obtained from `@BotFather`. Encrypted at rest and redacted from all logs. |
| `chat_id` | Default Chat ID | `string` | **Required** | 1–128 chars | No | Numeric user/group chat ID or `@channel` username for outbound notifications. |
| `thread_id` | Forum Topic Thread ID (Optional) | `integer \| null` | `null` | `>= 1` | No | Optional Telegram forum topic `message_thread_id`. |
| `parse_mode` | Message Formatting | `enum` | `"HTML"` | `HTML`, `MarkdownV2`, `plain` | No | Telegram message formatting mode. |
| `disable_notification` | Silent Notifications | `boolean` | `false` | — | No | Send outbound alerts silently without notification sound. |
| `api_base_url` | Telegram Bot API Base URL | `string` (URI) | `"https://api.telegram.org"` | Valid HTTP(S) URL | No | Override only when running a self-hosted Telegram Bot API server. |
| `enable_commands` | Enable Interactive Slash Commands (Opt-In) | `boolean` | `false` | — | No | Enables two-way slash commands for allowlisted senders (off by default for notification-only targets). |
| `command_transport` | Command Transport | `enum` | `"polling"` | `polling`, `webhook` | No | Visible when `enable_commands=true`. `polling` requires zero open inbound ports. |
| `webhook_secret_token` | Webhook Secret Token | `string \| null` (`SecretStr`) | `null` | Required when `command_transport="webhook"` | **Yes** | Verified via `X-Telegram-Bot-Api-Secret-Token` on `POST /api/v1/chatops/webhooks/telegram/{instance_id}`. |
| `auto_search_on_add` | Auto-Search on `/add` | `boolean` | `true` | — | No | Immediately triggers a background indexer search when adding items via `/add` (can also be bypassed per command with `--monitor-only`). |
| `include_instance_name` | Include Instance Name | `boolean` | `true` | — | No | Prefixes alerts and command replies with `[<instance_name>]` for multi-instance clarity. |

---

## Setup Examples

### 1. Shared Infrastructure Config Sync (`shared-infra.yaml`)

```yaml
version: 1
on_missing: disable

notifications:
  - sync_id: telegram-ops
    plugin_id: notifications.telegram
    display_name: "Telegram Ops Bot"
    triggers: ["on_import", "on_upgrade", "on_download_failed", "on_health_issue", "on_health_restored"]
    settings:
      bot_token: "file:///run/secrets/telegram_bot_token" # or "${TELEGRAM_BOT_TOKEN}"
      chat_id: "${TELEGRAM_CHAT_ID}"
      parse_mode: "HTML"
      enable_commands: true
      command_transport: "polling"
      auto_search_on_add: true
```

### 2. REST API (`POST /api/v1/notifications/targets`)

```bash
curl -X POST http://localhost:8989/api/v1/notifications/targets \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "notifications.telegram",
    "display_name": "Telegram Bot",
    "enabled": true,
    "settings": {
      "bot_token": "123456:ABC-DEF-your-bot-token",
      "chat_id": "123456789",
      "enable_commands": true,
      "command_transport": "polling",
      "auto_search_on_add": true
    }
  }'
```

### 3. Authorizing Senders (`POST /api/v1/chatops/senders`)

After enabling commands, register each authorized Telegram numeric user ID under **Settings → Chat Commands (ChatOps)** or via API:

```bash
curl -X POST http://localhost:8989/api/v1/chatops/senders \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_ADMIN_API_KEY" \
  -d '{
    "instance_id": "<telegram-target-instance-id>",
    "external_user_id": "123456789",
    "display_label": "Operator Mobile",
    "role": "admin",
    "allowed_media_types": []
  }'
```

---

## Operational Notes & Troubleshooting

- **Group Chat & Silent Unlisted-Sender Policy**: Even inside an allowlisted group chat, commands and inline button taps are authorized strictly against the **individual sender's** numeric user ID (`from.id`) and mapped role (`admin`, `curator`, `readonly`). Ordinary non-command chatter is ignored, and commands or callbacks from unlisted senders are silently dropped everywhere (both DMs and groups: zero outbound reply, recorded in the audit log); allowlisted users lacking a required role or media-domain permission receive a clear `"Permission denied"` reply.
- **Domain-Natural `/add` & Scoped `/retry`**: Search results accept explicit `/add <number>` or tappable inline buttons for 10 minutes (bare numbers are ignored). `/add` monitors the selected movie, TV series (default all-seasons policy), selected Music album (or full artist when matched as an artist), or single Book/Audiobook without bulk-monitoring an author's full catalog. Admin `/retry` previews retryable failures with short IDs before executing `/retry queue <id|all>` or `/retry notifications <id|all>`.
- **Multi-Worker Scale-Out**: In split `web` + multi-`worker` topologies, Telegram long-polling acquires a distributed SQL lease in `chat_poller_states` so only one worker polls `getUpdates` per bot token at a time (preventing Telegram `409 Conflict` errors).

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
