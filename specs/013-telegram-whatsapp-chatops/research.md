# Research & Technical Decisions: Telegram, WhatsApp & IRC Interactive Notification Plugins (`013-telegram-whatsapp-chatops`)

**Date**: 2026-12-17 | **Spec**: [spec.md](spec.md)

---

## 1. Plugin Architecture Integration (Zero Duplicate Infrastructure)

- **Decision**: Implement `TelegramNotificationPlugin` (`notifications.telegram`), `WhatsAppNotificationPlugin` (`notifications.whatsapp`), and `IrcNotificationPlugin` (`notifications.irc`) as built-in `NotificationPlugin` subclasses registered in `BUILTIN_PLUGINS` and `BUILTIN_NOTIFICATION_PLUGIN_IDS`, paired with a dedicated, platform-agnostic `core/chatops/` package for interactive command parsing, authorization, outbound listener/webhook ingestion, and audit logging.
- **Rationale**:
  - Reuses 100% of Feature `011`'s `NotificationService` routing, media-type/tag filtering, burst coalescing/debounce, `NotificationDelivery` audit table, exponential retry queue, `DynamicPluginForm` UI generation, `SecretStr` Fernet encryption, `PluginExecutionGuard` circuit breakers, and Feature `012`'s `SharedConfigSyncService` manifest reconciliation (`FR-001`, `FR-002`, `FR-013`).
  - Avoids inventing a second notification pipeline or hardcoded frontend plugin forms (Constitution Principle V).
- **Alternatives Considered**:
  - Creating a brand-new `chat_bots` plugin category separate from `notifications`: Rejected because users expect Telegram, WhatsApp, and IRC to appear directly alongside Discord/Ntfy/Gotify in **Settings → Notifications**, share trigger/debounce rules, and sync under `notifications:` in `shared-infra.yaml`.

---

## 2. Telegram Off-Network Transport & Split-Process Safety

- **Decision**: Support two configurable `command_transport` modes on `TelegramConfig`:
  1. **`polling` (Default)**: Outbound HTTPS long-polling against Telegram Bot API `getUpdates` (`timeout=25s`, `allowed_updates=["message", "callback_query"]`), executed inside `TelegramPollingService` strictly when `config.process_role in {"all", "worker"}`.
  2. **`webhook` (Optional)**: Inbound `POST /api/v1/chatops/webhooks/telegram/{instance_id}` validated via constant-time `hmac.compare_digest` against `X-Telegram-Bot-Api-Secret-Token` (`webhook_secret_token`), active when `config.process_role in {"all", "web"}`.
  - To prevent Telegram `409 Conflict` duplicate-poller errors in horizontally scaled multi-worker deployments (`role=worker` with `replicas > 1`), `TelegramPollingService` acquires a renewable SQL lease row in `chat_poller_states` (`lease_owner`, `lease_expires_at`, `last_update_id`). Only the lease holder polls `getUpdates` for a given bot instance; if a worker crashes, another worker seamlessly takes over after lease expiry.
- **Rationale**: Outbound long-polling completely satisfies the core problem statement (off-network two-way control behind NAT/home firewalls with zero open inbound ports, `SC-003`), while optional webhook mode supports operators who already front Media Harvester with HTTPS/Caddy/Ingress.
- **Alternatives Considered**:
  - Adding `python-telegram-bot` or `aiogram` dependency: Rejected because Telegram's Bot API is a clean, minimal REST JSON API (`getMe`, `sendMessage`, `getUpdates`, `answerCallbackQuery`) easily called through Media Harvester's existing shared `httpx.AsyncClient` (`ctx.http_client`), which guarantees operator proxy settings, TLS verification, secret redaction, `PluginExecutionGuard` timeouts, and zero-socket `httpx.MockTransport` contract testing with zero extra runtime dependencies.

---

## 3. Dual-Mode WhatsApp Integration (Meta Cloud API + Self-Hosted HTTP Bridges)

- **Decision**: Implement a dual-mode `WhatsAppNotificationPlugin` controlled by `provider_mode: Literal["cloud_api", "bridge"]` (`FR-004`, `Q1`, `Q4`):
  1. **Official Meta WhatsApp Cloud API (`provider_mode="cloud_api"`)**:
     - Outbound: `POST {cloud_api_base_url}/{phone_number_id}/messages` with `Authorization: Bearer <access_token>` and `{"messaging_product": "whatsapp", "to": "<e164>", "type": "text", "text": {"body": "..."}}`.
     - Connectivity test: Read-only `GET {cloud_api_base_url}/{phone_number_id}` verifying token & phone number ID validity without sending spam (or optional test message on explicit test target).
     - Inbound webhook verification: `GET /api/v1/chatops/webhooks/whatsapp/{instance_id}` responds with `hub.challenge` when `hub.mode == "subscribe"` and `hub.verify_token` matches `webhook_verify_token` (`hmac.compare_digest`); `POST` verifies `X-Hub-Signature-256: sha256=<hmac_sha256(app_secret, raw_body)>` strictly before parsing JSON.
  2. **Self-Hosted HTTP Bridge Mode (`provider_mode="bridge"`)** with selectable `bridge_preset: Literal["waha", "evolution", "generic"]`:
     - **`waha` (WAHA — WhatsApp HTTP API)**:
       - Outbound: `POST {bridge_base_url}/api/sendText` with `X-Api-Key` header and `{"session": "<session>", "chatId": "<phone>@c.us", "text": "..."}`.
       - Inbound webhook: Parses WAHA `event == "message"` payload (`payload.from`, `payload.author`, `payload.body`, `payload.id`, `payload.fromMe`) while ignoring `fromMe == true` echoes.
     - **`evolution` (Evolution API v2)**:
       - Outbound: `POST {bridge_base_url}/message/sendText/{session}` with `apikey` header and `{"number": "<phone>", "text": "..."}`.
       - Inbound webhook: Parses Evolution `messages.upsert` payload (`data.key.remoteJid`, `data.key.participant`, `data.key.id`, `data.key.fromMe`, `data.message.conversation` / `extendedTextMessage.text`) while ignoring `fromMe == true`.
     - **`generic` (Generic JSON Bridge)**:
       - Outbound: `POST {bridge_base_url}` with optional `Authorization: Bearer <bridge_api_key>` / `X-Api-Key` and `{"recipient": "<phone>", "text": "...", "instance_name": "..."}`.
       - Inbound webhook: Accepts normalized JSON `{"update_id": "...", "sender": "+1555...", "chat_id": "...", "is_group": false, "text": "/queue"}`.
     - Bridge inbound authentication: Verified via `X-Harvester-Webhook-Secret` header or `X-Webhook-Signature` HMAC-SHA256 using `bridge_webhook_secret` (`FR-010`).
- **Rationale**: Covers both official business accounts and the two dominant homelab personal-WhatsApp Docker bridges cleanly with zero unofficial WhatsApp Web browser automation inside Media Harvester.
- **Alternatives Considered**:
  - Embedding a Node.js/WhatsApp Web multi-device client inside Media Harvester: Rejected (massive footprint, fragile reverse-engineered protocol, violates Python-native lightweight runtime).

---

## 3.5 Native Async IRC Protocol Client & Persistent Bot Service (`FR-015`)

- **Decision**: Implement a lightweight, zero-dependency Python `asyncio` + `ssl` IRC/IRCv3 protocol client (`core/chatops/irc_client.py`) and supervised `IrcBotService` (`core/chatops/irc_bot.py`) supporting:
  - **Transport & Auth**: Direct outbound TCP/TLS (`use_tls=True`, `verify_ssl=True`, default port `6697`) with zero inbound ports required (`SC-003`), optional server `PASS`, **IRCv3 capability negotiation** (`CAP LS 302` → `CAP REQ :sasl account-tag message-tags` → `AUTHENTICATE PLAIN` → `CAP END`), optional **NickServ `IDENTIFY`**, and automatic `433 ERR_NICKNAMEINUSE` nick fallback (`<nick>_`).
  - **Channels & Pacing**: Auto-join configured channels (supporting optional `channel:key` pairs), automatic `PING`/`PONG` keepalive, outbound **line-rate flood pacing** (configurable `flood_delay_seconds`, default `0.7s` per line with burst allowance, splitting messages cleanly at UTF-8 <= `400` bytes), and strict `\r`/`\n` sanitization preventing CRLF protocol injection from media titles.
  - **Command Trigger Normalization (`FR-003`)**: Strips configurable `command_prefix` (default `"!"`, e.g., `!status`, `!search Dune`), bot-nick addressing (`"<bot_nick>: status"` / `"<bot_nick>, status"`), or raw `"/"` prefix, translating all three into the exact same canonical `/command` grammar consumed by `ChatCommandService`.
  - **Sender Identity Verification (`FR-006`)**: Parses IRCv3 `@account=<acct>` message tags (or `account:` from `WHOIS` / authenticated session) alongside full `nick!user@host` prefix. Allowlist entries support:
    1. `account:<name>` (case-insensitive verified IRC account name — recommended for public networks)
    2. `nick!user@host` glob hostmask patterns (`fnmatch`, e.g., `alice!*@*.home.arpa`)
    3. Bare `nick` matching **strictly** when the plugin instance explicitly enables `allow_nick_only_auth=True` for trusted private LAN/ZNC IRC servers.
  - **Split-Process & Notification-Only Modes**:
    - When `enable_commands=True` and `process_role in {"all", "worker"}`, `IrcBotService` acquires a renewable distributed lease in `chat_poller_states` (identical to `TelegramPollingService`) so multiple worker replicas never open duplicate IRC connections.
    - Outbound `IrcNotificationPlugin.send_event(...)` sends through the live persistent bot session when running, or opens a brief outbound TLS session (`connect → auth → PRIVMSG/NOTICE → QUIT`) for notification-only targets (`enable_commands=False`).
    - Injectable `IrcStreamFactory` allows 100% deterministic in-memory contract & E2E testing without a live IRC daemon.
- **Rationale**: RFC 1459 / IRCv3 is a compact line-oriented TCP/TLS protocol (~250 lines of clean typed `asyncio` code). Avoiding external IRC libraries eliminates unmaintained transitive dependencies, guarantees strict `mypy` compliance, and ensures full secret redaction and CRLF hardening.
- **Alternatives Considered**:
  - `irc` / `bottom` / `pydle` third-party libraries: Rejected due to varying Python 3.12+ typing/maintenance quality and unnecessary dependency bloat when stdlib `asyncio.open_connection` + `ssl` is simpler, safer, and cleaner to mock.

---

## 4. Role-Mapped Sender Allowlist, Group Chat Safety & Rate Limiting

- **Decision**: Store explicit allowlist records in `chat_authorized_senders` (`FR-006`, `Q2`, `Q3`) linked to a `plugin_instances.instance_id`:
  - **Normalization**: Telegram sender IDs are canonical stringified numeric user IDs (`"123456789"`); WhatsApp sender identifiers are normalized to canonical E.164 (`"+15551234567"`, stripping `@c.us`, `@s.whatsapp.net`, spaces, dashes, and parentheses); IRC sender identifiers store lowercase `account:<name>`, `nick!user@host` glob pattern, or bare `nick` (only honored when `allow_nick_only_auth=True`).
  - **Group Chat / IRC Channel Rule (`Q3`)**:
    - Non-command messages (no slash/IRC prefix and no interactive callback payload) are silently ignored before authorization checks so bots never spam group chats or IRC channels.
    - Every command in a group chat or IRC channel is evaluated strictly against the **individual sender's** allowlisted identity (Telegram `from.id`; WhatsApp `participant`/`author` JID; IRC verified account / `nick!user@host`), optionally further constrained by `allowed_chat_id` (group/channel name) if configured.
    - Unauthorized senders in DMs receive a generic `"Unauthorized sender."` reply (zero instance/library disclosure); unauthorized senders in group chats or IRC channels are silently ignored (zero reply) while still logging a `denied` audit entry (`SC-004`).
  - **RBAC Mapping**:
    - `readonly`: `/help`, `/status`, `/health`, `/queue`, `/wanted`, `/calendar`
    - `curator`: all `readonly` commands + `/search`, `/add`, `/cancel`
    - `admin`: all `curator` commands + `/rss`, `/missing`, `/sync`, `/retry`
    - Optional `allowed_media_types`: further restricts which enabled media domains a sender can query or add to.
  - **Rate Limiting & Deduplication**:
    - Per-sender sliding-window rate limiter (`chatops_rate_limit_requests=10`, `chatops_rate_limit_window_seconds=60` in `InstanceConfig`).
    - Inbound `update_id` / message ID inserted into `chat_processed_updates` with unique `(platform, instance_id, external_update_id)` constraint (`IntegrityError` -> idempotent no-op, `SC-005`).
- **Rationale**: Maps 1:1 to Media Harvester's existing RBAC roles (`admin`, `curator`, `readonly`) and per-domain scoping (`AuthorizationService`), ensuring strict least-privilege off-network access.

---

## 5. Domain-Agnostic Command Dispatcher & Enabled-Domain Isolation

- **Decision**: Implement `ChatCommandService` using a clean registry of lightweight domain adapters (`_DomainChatAdapter`) instantiated **strictly** for enabled domains present on `app.state` (`movies_service`, `audiobooks_service`, `tv_service`, `music_service`, `books_service`) — never importing or calling disabled domain modules (Constitution Principle III).
- **Command Behaviors (`FR-007`, `Q1`, `Q2`)**:
  - `/search [domain] <query>`:
    - If `[domain]` is supplied and disabled on this instance -> immediate error: `"Domain '<domain>' is not enabled on this instance."` (`FR-008`, `SC-006`).
    - If `[domain]` is omitted on a multi-domain instance -> fans out concurrently across all enabled domains permitted for the sender, taking up to **3 top results per domain**, grouped by domain heading, and stores a numbered `ChatPendingInteraction` (10-minute TTL).
    - On Telegram, attaches inline keyboard buttons (`Add #1`, `Add #2`, ..., `Cancel`) with compact `callback_data` (`mh:add:<short_id>:<n>` / `mh:cancel:<short_id>`), while also accepting text `/add <n>` on both Telegram and WhatsApp.
  - `/add <n> [--monitor-only]`:
    - Resolves selection `<n>` from the sender's active `ChatPendingInteraction`, verifies the item isn't already in the library (reporting existing status if present), validates the domain has a default root folder & quality profile (actionable message if missing), creates & monitors the item, and **immediately triggers background auto-search** if `auto_search_on_add=True` and `--monitor-only` was not passed (`Q1`).
  - `/rss`, `/missing [domain]`, `/sync`, `/retry` (`admin` only):
    - Enqueues or triggers the corresponding core/domain task via `TaskRunner`, `SharedConfigSyncService`, `DownloadOrchestrationService`, or `NotificationService` (always delegating downloads strictly to external clients, Principle I).
- **Message Length & Formatting (`FR-014`)**:
  - Replies include `[<instance_name>]` header when `include_instance_name=True`.
  - Cleanly truncates/paginates replies exceeding `3,800` characters (safely inside Telegram & WhatsApp 4,096-character limits) with a trailing `"... (+N more — narrow your query or view Web UI)"` notice.

---

## 6. Observability & Frontend Integration

- **Decision**:
  - Emit structured `structlog` events (`chatops_command_executed`, `chatops_command_denied`, `chatops_command_throttled`, `chatops_poller_error`) and expose a Prometheus counter `media_harvester_chatops_commands_total{instance_id,platform,command,status}` in `MetricsService` when `metrics_enabled=True`.
  - Surface Telegram & WhatsApp plugins automatically via `DynamicPluginForm` in `NotificationsPanel.tsx`, and mount a dedicated admin `<ChatOpsPanel />` in `SettingsPage.tsx` for managing Authorized Chat Senders (add/edit/toggle/delete role & domain scopes), viewing webhook endpoint URLs, and inspecting recent Chat Command Audit Logs.
- **Rationale**: Zero hardcoded per-plugin frontend forms (Principle V), full operational visibility, and clean admin UX for allowlist management.
