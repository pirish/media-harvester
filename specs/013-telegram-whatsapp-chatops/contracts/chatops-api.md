# API & Chat Command Contracts: Telegram, WhatsApp & IRC Interactive Plugins (`013-telegram-whatsapp-chatops`)

**Date**: 2026-12-23 (updated from 2026-12-17) | **Base API Prefix**: `/api/v1/chatops`

---

## 1. Admin Management REST API (Requires `admin` Role / `X-Api-Key`)

### 1.1 Authorized Chat Senders

- **`GET /api/v1/chatops/senders?instance_id=<id>&platform=<telegram|whatsapp|irc>`**
  - Returns `list[AuthorizedChatSenderDTO]`.
- **`POST /api/v1/chatops/senders`** (`201 Created`)
  - Request (`AuthorizedChatSenderCreate`):
    ```json
    {
      "instance_id": "uuid-of-telegram-whatsapp-or-irc-target",
      "external_user_id": "account:alice",
      "allowed_chat_id": "#media-ops",
      "display_label": "Alice (IRC)",
      "role": "curator",
      "allowed_media_types": ["movies", "tv"],
      "enabled": true
    }
    ```
  - Validates that `instance_id` refers to an existing `notifications.telegram`, `notifications.whatsapp`, or `notifications.irc` plugin instance, normalizes `external_user_id` (digits for Telegram, E.164 `+...` for WhatsApp, lowercase `account:<name>` / `nick!user@host` / `nick` for IRC), and validates `allowed_media_types` against valid `MediaType` values.
  - Duplicate `(instance_id, external_user_id)` returns `409 Conflict`.
- **`PUT /api/v1/chatops/senders/{sender_id}`** (`200 OK`)
  - Partial update of `display_label`, `role`, `allowed_chat_id`, `allowed_media_types`, `enabled`.
- **`DELETE /api/v1/chatops/senders/{sender_id}`** (`204 No Content`)

### 1.2 Audit Logs & Runtime Status

- **`GET /api/v1/chatops/audit?instance_id=<id>&platform=<p>&status=<s>&limit=50`**
  - Returns `list[ChatCommandAuditDTO]` ordered newest-first, strictly secret-redacted.
- **`GET /api/v1/chatops/status`**
  - Returns `ChatOpsStatusDTO`:
    - `process_role`
    - `enabled_media_types`
    - `instances`: list of configured Telegram/WhatsApp/IRC targets with `instance_id`, `display_name`, `platform`, `enable_commands`, `transport` (`polling` | `webhook` | `cloud_api` | `bridge` | `irc_tls` | `irc_plain`), `webhook_path` (`null` for polling & IRC), `authorized_sender_count`, `listener_active`, `last_activity_at`, `last_error`.

---

## 2. Inbound Provider Webhook Endpoints & Outbound Delivery Contracts

> Inbound webhooks are active ONLY when `config.process_role in {"all", "web"}` AND the referenced target has `enabled=True` and `enable_commands=True`. Otherwise they return `404 Not Found` (never revealing internal state).

### 2.1 Telegram Webhook

- **`POST /api/v1/chatops/webhooks/telegram/{instance_id}`**
  - **Authentication**: Header `X-Telegram-Bot-Api-Secret-Token` MUST match the instance's encrypted `webhook_secret_token` via constant-time `hmac.compare_digest` (missing or invalid → `403 Forbidden`).
  - **Requires**: `command_transport == "webhook"`.
  - **Behavior**: Parses Telegram `Update` (`message` or `callback_query`), dispatches via `ChatCommandService`, sends reply via Telegram Bot API (`sendMessage` / `answerCallbackQuery`) only when `reply.should_reply` is true (silent drop for unlisted senders), returns `200 OK {"ok": true, "status": "<outcome>"}`.

### 2.2 WhatsApp Webhook & Cloud API Template Delivery (Dual-Mode)

- **Outbound Meta Cloud API Delivery (`provider_mode="cloud_api"`)**:
  - **Lifecycle Notifications (`send_event`, `test_connection`)**:
    - When `notification_template_name` is configured, sends a pre-approved Meta Message Template payload (deliverable 24/7 outside Meta's 24-hour customer service window):
      ```json
      {
        "messaging_product": "whatsapp",
        "to": "15551234567",
        "type": "template",
        "template": {
          "name": "harvester_media_alert",
          "language": { "code": "en_US" },
          "components": [
            {
              "type": "body",
              "parameters": [
                { "type": "text", "text": "[Movies 4K] MOVIES • On Import" },
                { "type": "text", "text": "Dune (2021) [Bluray-2160p]" }
              ]
            }
          ]
        }
      }
      ```
    - When `notification_template_name` is empty, sends standard free-form `"type": "text"`.
  - **Interactive Command Replies (`send_chat_message`)**: Always sends free-form `"type": "text"` (recipient just messaged the bot, guaranteeing an active 24-hour customer service window).
- **Outbound Self-Hosted Bridge Delivery (`provider_mode="bridge"`)**: Always sends free-form text via the selected preset (`waha`, `evolution`, or `generic`).
- **`GET /api/v1/chatops/webhooks/whatsapp/{instance_id}`** *(Meta Cloud API verification handshake)*
  - Query params: `hub.mode`, `hub.verify_token`, `hub.challenge`.
  - Requires `provider_mode == "cloud_api"` and `hmac.compare_digest(hub.verify_token, webhook_verify_token)` → returns `200 OK` plain text `hub.challenge`; otherwise `403 Forbidden`.
- **`POST /api/v1/chatops/webhooks/whatsapp/{instance_id}`**
  - **Authentication**:
    - `cloud_api`: Header `X-Hub-Signature-256` MUST match `"sha256=" + hmac.new(app_secret, raw_body, sha256).hexdigest()` via `hmac.compare_digest` (invalid/missing → `403 Forbidden`).
    - `bridge`: Header `X-Harvester-Webhook-Secret` (exact constant-time match) OR `X-Webhook-Signature` (`sha256=<hmac>`) against `bridge_webhook_secret` (invalid/missing → `403 Forbidden`).
  - **Payload Translation**:
    - `cloud_api`: Extracts `entry[].changes[].value.messages[]` (`from`, `id`, `text.body`).
    - `bridge (waha)`: Extracts `payload` (`id`, `from`, `author`, `body`, `fromMe`); ignores `fromMe == true`.
    - `bridge (evolution)`: Extracts `data` (`key.id`, `key.remoteJid`, `key.participant`, `key.fromMe`, `message.conversation` / `extendedTextMessage.text`); ignores `fromMe == true`.
    - `bridge (generic)`: Extracts `{"update_id", "sender", "chat_id", "is_group", "text"}`.
  - **Behavior**: Dispatches each extracted command via `ChatCommandService`, sends reply via `WhatsAppNotificationPlugin` only when `reply.should_reply` is true (silent drop for unlisted senders), returns `200 OK {"ok": true, "processed": N}`.

---

## 3. Shared Slash & IRC Command Grammar & RBAC Matrix

All commands are case-insensitive.
- **Telegram**: `/command` (automatically strips `@BotName` suffix like `/queue@MyHarvesterBot`) plus inline keyboard callbacks (`mh:add:<short_id>:<idx>`, `mh:cancel:<short_id>`).
- **WhatsApp**: `/command` (case-insensitive).
- **IRC**: Configurable prefix defaulting to `!` (`!command`), bot-nick addressing (`<bot_nick>: command` / `<bot_nick>, command`), or raw `/command` — all normalized to canonical `/command` before dispatch. Non-command IRC channel chatter is silently ignored.
- **Bare Numbers**: Bare numeric replies (e.g., `1`) are NEVER parsed as commands or search selections; explicit `/add <index>` (or `!add <index>` on IRC) or a Telegram inline button tap is required.

| Command | Min Role | Domain Scope | Description |
| :--- | :--- | :--- | :--- |
| `/help` | `readonly` | Enabled + Allowed | Lists commands permitted for the sender's role and enabled media domains. |
| `/status` | `readonly` | Core + Enabled | Displays instance name, mode, enabled domains, library item counts, active downloads, and overall health summary. |
| `/health` | `readonly` | Core + Enabled | Lists non-`ok` system health checks (or confirms all checks healthy). |
| `/queue` | `readonly` | Enabled + Allowed | Shows active downloads (title, progress %, ETA, status) and any `manual_import_required` items. |
| `/wanted [domain]` | `readonly` | Enabled + Allowed | Shows top missing/wanted monitored items across enabled domains (or specific domain). |
| `/calendar [days]` | `readonly` | Enabled + Allowed | Shows upcoming releases over the next `days` (default `7`, max `30`). |
| `/search [domain] <query>` | `curator` | Enabled + Allowed | Searches metadata providers across enabled+allowed domains. When `[domain]` is omitted on a multi-domain instance, fans out concurrently across all enabled+allowed domains (top 3 per domain, grouped by domain label) and opens a 10-minute numbered selection. Music searches include both artist and album matches clearly labeled. |
| `/add <index> [--monitor-only]` | `curator` | Enabled + Allowed | Adds & monitors selection `#<index>` from the sender's active 10-minute `/search` interaction using default root folder & quality profile, applying **domain-natural granularity**: Movies monitors the movie; TV adds the series using its default monitoring policy (all seasons by default); Music adds the parent artist and monitors the selected album (or full artist when matched as an artist); Books and Audiobooks add the parent author if needed and monitor only the selected book/audiobook. Immediately queues a background indexer search for that specific added item unless `auto_search_on_add=False` or `--monitor-only` is passed. |
| `/cancel` | `curator` | Per-sender | Cancels the sender's pending `/search` selection. |
| `/rss` | `admin` | Enabled | Triggers passive RSS Sync task (`core.indexer_rss_sync`). |
| `/missing [domain]` | `admin` | Enabled | Triggers missing-items search across enabled domains (or specified domain). |
| `/sync` | `admin` | Core | Triggers Shared Infrastructure Config Sync (`SharedConfigSyncService.run_sync(trigger="manual")`) if configured. |
| `/retry` | `admin` | Core + Enabled | **Read-only preview**: Lists retryable failed/stalled download queue items (short ID, domain, release title, status) and failed notification deliveries (short ID, target/platform, trigger, error summary), with subcommand usage hints. |
| `/retry queue <id\|all>` | `admin` | Enabled | Retries matching failed/stalled queue item(s) by exact ID, unambiguous short-ID prefix, or `all`: re-triggers import sync for failed/stalled imports or blocklists failed releases and queues a replacement indexer search via external download clients (Principle I). |
| `/retry notifications <id\|all>` | `admin` | Core | Re-queues matching failed notification delivery(ies) by exact ID, unambiguous short-ID prefix, or `all` via `NotificationService`. |

### Safety & Isolation Guarantees
- **Silent Unlisted-Sender Policy (`FR-006`)**: Commands and callbacks from senders not on the enabled allowlist are **silently ignored** across both DMs and shared groups/IRC channels (zero outbound reply, immutable `denied` audit log entry). Allowlisted senders lacking the required role or domain scope receive a clear `"Permission denied"` reply.
- **Disabled Domains (`FR-008`)**: Targeting a disabled domain (e.g., `/search books Dune` when `books` is not in `enabled_media_types`) returns `"Domain 'books' is not enabled on this instance."` and executes zero domain code.
- **No Destructive Commands (`FR-007`)**: Deleting files, removing library items, changing credentials, or modifying RBAC/auth settings is strictly unavailable from chat.
- **Telegram Inline Keyboards (`FR-003`)**: `/search` replies on Telegram attach inline buttons (`Add #1`, `Add #2`, ..., `Cancel`) carrying compact callback data (`mh:add:<interaction_id>:<idx>`, `mh:cancel:<interaction_id>`), enforcing the exact same per-sender allowlist, role, and interaction-owner checks as text commands.

---

## 4. Shared Infrastructure Config Sync (`shared-infra.yaml`) Support

All three plugins reconcile seamlessly under `notifications:` in `shared-infra.yaml` with `${ENV_VAR}` and allowlist-sandboxed `file:///run/secrets/...` resolution:

```yaml
notifications:
  - sync_id: telegram-ops
    plugin_id: notifications.telegram
    display_name: "Telegram Ops Bot"
    triggers: ["on_import", "on_upgrade", "on_download_failed", "on_health_issue"]
    settings:
      bot_token: "file:///run/secrets/telegram_bot_token"
      chat_id: "${TELEGRAM_CHAT_ID}"
      enable_commands: true
      command_transport: "polling"
      auto_search_on_add: true

  - sync_id: whatsapp-cloud
    plugin_id: notifications.whatsapp
    display_name: "WhatsApp Cloud API"
    triggers: ["on_import", "on_download_failed", "on_health_issue"]
    settings:
      provider_mode: "cloud_api"
      phone_number_id: "${WA_PHONE_NUMBER_ID}"
      access_token: "file:///run/secrets/wa_access_token"
      recipient_phone: "${WHATSAPP_PHONE}"
      notification_template_name: "harvester_media_alert"
      notification_template_language: "en_US"
      notification_template_parameters: ["event_header", "summary_text"]
      app_secret: "file:///run/secrets/wa_app_secret"
      webhook_verify_token: "file:///run/secrets/wa_verify_token"
      enable_commands: true

  - sync_id: whatsapp-homelab
    plugin_id: notifications.whatsapp
    display_name: "WhatsApp Bridge"
    triggers: ["on_import", "on_download_failed", "on_health_issue"]
    settings:
      provider_mode: "bridge"
      bridge_preset: "waha"
      bridge_base_url: "http://waha:3000"
      bridge_session: "default"
      bridge_api_key: "${WAHA_API_KEY}"
      bridge_recipient: "${WHATSAPP_PHONE}"
      bridge_webhook_secret: "${WAHA_WEBHOOK_SECRET}"
      enable_commands: true

  - sync_id: irc-ops
    plugin_id: notifications.irc
    display_name: "Libera IRC Bot"
    triggers: ["on_import", "on_upgrade", "on_download_failed", "on_health_issue"]
    settings:
      server_host: "irc.libera.chat"
      server_port: 6697
      use_tls: true
      nickname: "HarvesterBot"
      auth_method: "sasl_plain"
      sasl_username: "${IRC_SASL_USER}"
      sasl_password: "file:///run/secrets/irc_sasl_password"
      default_target: "#homelab-media"
      channels: ["#homelab-media"]
      enable_commands: true
      command_prefix: "!"
```
