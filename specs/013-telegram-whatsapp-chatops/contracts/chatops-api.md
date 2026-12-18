# API & Chat Command Contracts: Telegram, WhatsApp & IRC Interactive Plugins (`013-telegram-whatsapp-chatops`)

**Base API Prefix**: `/api/v1/chatops`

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

## 2. Inbound Provider Webhook Endpoints (Provider-Authenticated, No Session Cookie)

> Only active when `config.process_role in {"all", "web"}` AND the referenced target has `enabled=True` and `enable_commands=True`. Otherwise returns `404 Not Found` (never revealing internal state).

### 2.1 Telegram Webhook

- **`POST /api/v1/chatops/webhooks/telegram/{instance_id}`**
  - **Authentication**: Header `X-Telegram-Bot-Api-Secret-Token` MUST match the instance's encrypted `webhook_secret_token` via constant-time `hmac.compare_digest` (missing or invalid -> `403 Forbidden`).
  - **Requires**: `command_transport == "webhook"`.
  - **Behavior**: Parses Telegram `Update` (`message` or `callback_query`), dispatches via `ChatCommandService`, sends reply via Telegram Bot API (`sendMessage` / `answerCallbackQuery`), returns `200 OK {"ok": true, "status": "<outcome>"}`.

### 2.2 WhatsApp Webhook (Dual-Mode: Meta Cloud API & Self-Hosted Bridge)

- **`GET /api/v1/chatops/webhooks/whatsapp/{instance_id}`** *(Meta Cloud API verification handshake)*
  - Query params: `hub.mode`, `hub.verify_token`, `hub.challenge`.
  - Requires `provider_mode == "cloud_api"` and `hmac.compare_digest(hub.verify_token, webhook_verify_token)` -> returns `200 OK` plain text `hub.challenge`; otherwise `403 Forbidden`.
- **`POST /api/v1/chatops/webhooks/whatsapp/{instance_id}`**
  - **Authentication**:
    - `cloud_api`: Header `X-Hub-Signature-256` MUST match `"sha256=" + hmac.new(app_secret, raw_body, sha256).hexdigest()` via `hmac.compare_digest` (invalid/missing -> `403 Forbidden`).
    - `bridge`: Header `X-Harvester-Webhook-Secret` (exact constant-time match) OR `X-Webhook-Signature` (`sha256=<hmac>`) against `bridge_webhook_secret` (invalid/missing -> `403 Forbidden`).
  - **Payload Translation**:
    - `cloud_api`: Extracts `entry[].changes[].value.messages[]` (`from`, `id`, `text.body`).
    - `bridge (waha)`: Extracts `payload` (`id`, `from`, `author`, `body`, `fromMe`); ignores `fromMe == true`.
    - `bridge (evolution)`: Extracts `data` (`key.id`, `key.remoteJid`, `key.participant`, `key.fromMe`, `message.conversation` / `extendedTextMessage.text`); ignores `fromMe == true`.
    - `bridge (generic)`: Extracts `{"update_id", "sender", "chat_id", "is_group", "text"}`.
  - **Behavior**: Dispatches each extracted command via `ChatCommandService`, replies to the sender/chat via `WhatsAppNotificationPlugin`, returns `200 OK {"ok": true, "processed": N}`.

---

## 3. Shared Slash & IRC Command Grammar & RBAC Matrix

All commands are case-insensitive.
- **Telegram**: `/command` (automatically strips `@BotName` suffix like `/queue@MyHarvesterBot`).
- **WhatsApp**: `/command` (case-insensitive).
- **IRC**: Configurable prefix defaulting to `!` (`!command`), bot-nick addressing (`<bot_nick>: command` / `<bot_nick>, command`), or raw `/command` — all normalized to canonical `/command` before dispatch. Non-command IRC channel chatter is silently ignored.

| Command | Min Role | Domain Scope | Description |
| :--- | :--- | :--- | :--- |
| `/help` | `readonly` | Enabled + Allowed | Lists commands permitted for the sender's role and enabled media domains. |
| `/status` | `readonly` | Core + Enabled | Displays instance name, mode, enabled domains, library item counts, active downloads, and overall health summary. |
| `/health` | `readonly` | Core + Enabled | Lists non-`ok` system health checks (or confirms all checks healthy). |
| `/queue` | `readonly` | Enabled + Allowed | Shows active downloads (title, progress %, ETA, status) and any `manual_import_required` items. |
| `/wanted [domain]` | `readonly` | Enabled + Allowed | Shows top missing/wanted monitored items across enabled domains (or specific domain). |
| `/calendar [days]` | `readonly` | Enabled + Allowed | Shows upcoming releases over the next `days` (default `7`, max `30`). |
| `/search [domain] <query>` | `curator` | Enabled + Allowed | Searches metadata providers. When `[domain]` is omitted on a multi-domain instance, fans out across enabled+allowed domains (top 3 per domain, grouped by domain) and opens a 10-minute numbered selection. |
| `/add <index> [--monitor-only]` | `curator` | Enabled + Allowed | Adds & monitors selection `#<index>` from the sender's active `/search` interaction using default root folder & quality profile, immediately queueing background search unless `auto_search_on_add=False` or `--monitor-only` is passed. |
| `/cancel` | `curator` | Per-sender | Cancels the sender's pending `/search` selection. |
| `/rss` | `admin` | Enabled | Triggers passive RSS Sync task (`core.indexer_rss_sync`). |
| `/missing [domain]` | `admin` | Enabled | Triggers missing-items search across enabled domains (or specified domain). |
| `/sync` | `admin` | Core | Triggers Shared Infrastructure Config Sync (`SharedConfigSyncService.run_sync(trigger="manual")`) if configured. |
| `/retry` | `admin` | Core | Retries failed notification deliveries and reports/re-queues retryable failed items. |

### Safety & Isolation Guarantees
- **Disabled Domains**: Targeting a disabled domain (e.g., `/search books Dune` when `books` is not in `enabled_media_types`) returns `"Domain 'books' is not enabled on this instance."` and executes zero domain code.
- **No Destructive Commands**: Deleting files, removing library items, changing credentials, or modifying RBAC/auth settings is strictly unavailable from chat.
- **Telegram Inline Keyboards**: `/search` replies on Telegram attach inline buttons (`Add #1`, `Add #2`, ..., `Cancel`) carrying compact callback data (`mh:add:<interaction_id>:<idx>`, `mh:cancel:<interaction_id>`).

---

## 4. Shared Infrastructure Config Sync (`shared-infra.yaml`) Support

Both plugins are reconciled seamlessly under `notifications:` in `shared-infra.yaml` with `${ENV_VAR}` and allowlist-sandboxed `file:///run/secrets/...` resolution:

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
