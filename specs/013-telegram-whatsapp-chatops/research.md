# Research & Technical Decisions: Telegram, WhatsApp & IRC Interactive Notification Plugins (`013-telegram-whatsapp-chatops`)

**Date**: 2026-12-23 (updated from 2026-12-17) | **Spec**: [spec.md](spec.md)

---

## 1. Plugin Architecture Integration (Zero Duplicate Infrastructure)

- **Decision**: Implement `TelegramNotificationPlugin` (`notifications.telegram`), `WhatsAppNotificationPlugin` (`notifications.whatsapp`), and `IrcNotificationPlugin` (`notifications.irc`) as built-in `NotificationPlugin` subclasses registered in `BUILTIN_PLUGINS` and `BUILTIN_NOTIFICATION_PLUGIN_IDS`, paired with a dedicated, platform-agnostic `core/chatops/` package for interactive command parsing, authorization, outbound listener/webhook ingestion, and audit logging.
- **Rationale**:
  - Reuses 100% of Media Harvester's `NotificationService` routing, media-type/tag filtering, burst coalescing/debounce, `NotificationDelivery` audit table, exponential retry queue, `DynamicPluginForm` UI generation, `SecretStr` Fernet encryption, `PluginExecutionGuard` circuit breakers, and `SharedConfigSyncService` manifest reconciliation (`FR-001`, `FR-002`, `FR-013`).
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
  - Adding `python-telegram-bot` or `aiogram` dependency: Rejected because Telegram's Bot API is a clean, minimal REST JSON API (`getMe`, `sendMessage`, `getUpdates`, `answerCallbackQuery`) easily called through Media Harvester's existing shared `httpx.AsyncClient` (`ctx.http_client`), guaranteeing operator proxy settings, TLS verification, secret redaction, `PluginExecutionGuard` timeouts, and zero-socket `httpx.MockTransport` contract testing with zero extra runtime dependencies.

---

## 3. Dual-Mode WhatsApp Integration (Meta Cloud API + Template Messages + Self-Hosted HTTP Bridges)

- **Decision**: Implement a dual-mode `WhatsAppNotificationPlugin` controlled by `provider_mode: Literal["cloud_api", "bridge"]` (`FR-004`):
  1. **Official Meta WhatsApp Cloud API (`provider_mode="cloud_api"`)**:
     - **24-Hour Customer Service Window & Optional Pre-Approved Message Templates**: Meta Cloud API rejects unsolicited free-form `type="text"` messages outside a 24-hour user-initiated session window. Therefore, `WhatsAppConfig` exposes optional Cloud API template settings (`notification_template_name`, `notification_template_language` defaulting to `"en_US"`, and `notification_template_parameters` defaulting to `["event_header", "summary_text"]`):
       - When `notification_template_name` is configured, outbound lifecycle notifications (`send_event`, and `test_connection`) dispatch `POST {cloud_api_base_url}/{phone_number_id}/messages` with `"type": "template"` and `template: {"name": ..., "language": {"code": ...}, "components": [{"type": "body", "parameters": [{"type": "text", "text": ...}]}]}` (each parameter stripped of newlines/tabs and bounded to Meta's parameter limits).
       - When `notification_template_name` is empty, outbound alerts fall back to free-form `"type": "text"`.
       - Interactive command replies (`send_chat_message`) are always responses within the active 24-hour customer service window and always use free-form `"type": "text"`.
     - **Inbound webhook verification**: `GET /api/v1/chatops/webhooks/whatsapp/{instance_id}` responds with `hub.challenge` when `hub.mode == "subscribe"` and `hub.verify_token` matches `webhook_verify_token` (`hmac.compare_digest`); `POST` verifies `X-Hub-Signature-256: sha256=<hmac_sha256(app_secret, raw_body)>` strictly before parsing JSON.
  2. **Self-Hosted HTTP Bridge Mode (`provider_mode="bridge"`)** with selectable `bridge_preset: Literal["waha", "evolution", "generic"]` (always free-form text for both notifications and interactive replies):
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
- **Rationale**: Covers both official business accounts (including unattended 24/7 lifecycle alerting via Meta pre-approved templates) and the dominant homelab personal-WhatsApp Docker bridges cleanly with zero unofficial WhatsApp Web browser automation inside Media Harvester.
- **Alternatives Considered**:
  - Free-form text only in Cloud API mode: Rejected because unattended lifecycle alerts fail whenever the operator has not messaged the bot in the last 24 hours.
  - Mandatory template for all Cloud API outbound calls: Rejected because operators who actively chat daily or test quickly benefit from optional template opt-in without blocking setup.
  - Embedding a Node.js/WhatsApp Web multi-device client inside Media Harvester: Rejected (massive footprint, fragile reverse-engineered protocol, violates Python-native lightweight runtime).

---

## 4. Native Async IRC Protocol Client & Persistent Bot Service (`FR-015`)

- **Decision**: Implement a lightweight, zero-dependency Python `asyncio` + `ssl` IRC/IRCv3 protocol client (`core/chatops/irc_client.py`) and supervised `IrcBotService` (`core/chatops/irc_bot.py`) supporting:
  - **Transport & Auth**: Direct outbound TCP/TLS (`use_tls=True`, `verify_ssl=True`, default port `6697`) with zero inbound ports required (`SC-003`), optional server `PASS`, **IRCv3 capability negotiation** (`CAP LS 302` → `CAP REQ :sasl account-tag message-tags` → `AUTHENTICATE PLAIN` → `CAP END`), optional **NickServ `IDENTIFY`**, and automatic `433 ERR_NICKNAMEINUSE` nick fallback (`<nick>_`).
  - **Channels & Pacing**: Auto-join configured channels (supporting optional `channel:key` pairs), automatic `PING`/`PONG` keepalive, outbound **line-rate flood pacing** (configurable `flood_delay_seconds`, default `0.7s` per line with burst allowance, splitting messages cleanly at UTF-8 <= `400` bytes), and strict `\r`/`\n` sanitization preventing CRLF protocol injection from media titles.
  - **Command Trigger Normalization (`FR-003`)**: Strips configurable `command_prefix` (default `"!"`, e.g., `!status`, `!search Dune`), bot-nick addressing (`"<bot_nick>: status"` / `"<bot_nick>, status"`), or raw `"/"` prefix, translating all three into the exact same canonical `/command` grammar consumed by `ChatCommandService`.
  - **Sender Identity Verification (`FR-006`)**: Parses IRCv3 `@account=<acct>` message tags alongside full `nick!user@host` prefix. Allowlist entries support:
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

## 5. Role-Mapped Sender Allowlist, Silent Rejection, Group Chat Safety & Rate Limiting

- **Decision**: Store explicit allowlist records in `chat_authorized_senders` (`FR-006`) linked to a `plugin_instances.instance_id`:
  - **Normalization**: Telegram sender IDs are canonical stringified numeric user IDs (`"123456789"`); WhatsApp sender identifiers are normalized to canonical E.164 (`"+15551234567"`, stripping `@c.us`, `@s.whatsapp.net`, spaces, dashes, and parentheses); IRC sender identifiers store lowercase `account:<name>`, `nick!user@host` glob pattern, or bare `nick` (only honored when `allow_nick_only_auth=True`).
  - **Silent Unlisted-Sender Policy (`FR-006`, Session 2026-12-23)**:
    - Non-command messages (no slash/IRC prefix and no interactive callback payload) are silently ignored before authorization checks so bots never spam group chats or IRC channels.
    - Every command in a DM, group chat, or IRC channel is evaluated strictly against the **individual sender's** allowlisted identity (Telegram `from.id`; WhatsApp `participant`/`author` JID; IRC verified account / `nick!user@host`), optionally further constrained by `allowed_chat_id` (group/channel name) if configured.
    - Commands (and Telegram inline button callbacks) from **unlisted senders** are **silently dropped everywhere** (both 1-on-1 DMs and shared groups/IRC channels: zero outbound chat reply, `should_reply=False`, immutable `denied` audit log entry, `SC-004`). This prevents bot discovery/enumeration and spam/flood amplification.
    - By contrast, **allowlisted senders** who invoke a command exceeding their mapped role (e.g., `readonly` running `/rss`) or restricted media domain receive a clear, helpful `"Permission denied"` reply plus a `denied` audit entry (`US5.2`).
  - **RBAC Mapping**:
    - `readonly`: `/help`, `/status`, `/health`, `/queue`, `/wanted`, `/calendar`
    - `curator`: all `readonly` commands + `/search`, `/add`, `/cancel`
    - `admin`: all `curator` commands + `/rss`, `/missing`, `/sync`, `/retry`
    - Optional `allowed_media_types`: further restricts which enabled media domains a sender can query or add to.
  - **Rate Limiting & Deduplication**:
    - Per-sender sliding-window rate limiter (`chatops_rate_limit_requests=10`, `chatops_rate_limit_window_seconds=60` in `InstanceConfig`).
    - Inbound `update_id` / message ID inserted into `chat_processed_updates` with unique `(platform, instance_id, external_update_id)` constraint (`IntegrityError` → idempotent no-op, `SC-005`).
- **Rationale**: Maps 1:1 to Media Harvester's existing RBAC roles (`admin`, `curator`, `readonly`) and per-domain scoping (`AuthorizationService`), while eliminating bot enumeration and flood risks from unauthenticated users.

---

## 6. Domain-Agnostic Command Dispatcher, Domain-Natural `/add` Granularity & Scoped `/retry`

- **Decision**: Implement `ChatCommandService` using a clean registry of lightweight domain adapters (`DomainChatAdapter`) instantiated **strictly** for enabled domains present on `app.state` (`movies_service`, `audiobooks_service`, `tv_service`, `music_service`, `books_service`) — never importing or calling disabled domain modules (Constitution Principle III).
- **Interactive Selection Mechanics (`FR-003`, Session 2026-12-23)**:
  - Explicit `/add <number>` (or `!add <number>` on IRC) is required across all three platforms; bare numeric replies (e.g., `1`) are never parsed as selections, preventing accidental additions in shared chats.
  - Telegram additionally attaches tappable inline keyboard buttons (`Add #1`, `Add #2`, ..., `Cancel`) carrying compact callback data (`mh:add:<short_id>:<n>`, `mh:cancel:<short_id>`), subject to the exact same per-sender allowlist, role, and interaction-owner verification.
  - Pending selections stored in `chat_pending_interactions` expire after **10 minutes** (`chatops_interaction_ttl_seconds=600`).
- **Domain-Natural `/search` & `/add` Granularity (`FR-007`, Constitution Principle IV, Session 2026-12-23)**:
  - **Movies**: Searches movies (`lookup_movies`), adds & monitors the selected movie, and triggers `auto_search_movie` (unless opted out).
  - **TV**: Searches TV series (`lookup`), adds the series using the domain's default monitoring policy (`monitoring_policy="all"`, all seasons by default), and triggers `auto_search_series`.
  - **Music**: Searches both artists and albums (`search_metadata(..., entity="artist")` and `entity="album"`, tagging each candidate's `entity` in `provider_payload`). When adding an **album** candidate, adds the parent artist with `monitor_policy="none"` and `target_release_group_mbid=<album_mbid>` (monitoring only the selected album) and triggers `auto_search_album(album_id)`. When adding an **artist** candidate, adds the artist with `monitor_policy="all"` and triggers `search_artist_missing(artist_id)`.
  - **Audiobooks**: Searches audiobooks (`kind="audiobook"`), creates parent author if needed, monitors only that specific audiobook, and triggers `auto_search_audiobook`.
  - **Books**: Searches books (`lookup_metadata`), passes `monitor_policy="specific_book"` explicitly to `add_author_or_book` (creating the parent author if needed while monitoring only the selected book), and triggers `search_book(book_id)` (never `search_author`, so an author's full bibliography is never bulk-searched).
- **Scoped Admin `/retry` Command (`FR-007`, Session 2026-12-23)**:
  - **Bare `/retry`**: Non-mutating preview listing retryable failed/stalled download queue items (short ID, media domain, release title, status) and failed notification deliveries (short ID, target/platform, trigger, error summary), with usage syntax.
  - **`/retry queue <id|all>`**: Resolves retryable download queue items across enabled domains (exact `download_id` or unambiguous short-ID prefix, or `all`). For failed imports where files are complete, runs a queue/import sync (`sync_queue`); for failed/stalled downloads, invokes `DownloadOrchestrationService.remove_queue_item(..., blocklist=True, search_for_replacement=True)` so Media Harvester blocklists the failed release and triggers a replacement indexer search delegating strictly to external download clients (Constitution Principle I).
  - **`/retry notifications <id|all>`**: Resolves failed notification deliveries via `NotificationService.list_deliveries(..., status="failed")` (exact `delivery_id`, unambiguous short-ID prefix, or `all`) and re-queues them via `NotificationService.retry_delivery` + `process_due_retries`.
- **Message Length & Formatting (`FR-014`)**:
  - Replies include `[<instance_name>]` header when `include_instance_name=True`.
  - Cleanly truncates replies exceeding `3,800` characters (safely inside Telegram & WhatsApp 4,096-character limits) with a trailing `"... (truncated — narrow your query or view Web UI)"` notice, while IRC splits multi-line responses into paced `<= 400`-byte UTF-8 lines.

---

## 7. Observability, Documentation & Frontend Integration

- **Decision**:
  - Emit structured `structlog` events (`chatops_command_executed`, `chatops_command_denied`, `chatops_command_throttled`, `chatops_poller_error`) and expose a Prometheus counter `media_harvester_chatops_commands_total{instance_id,platform,command,status}` in `MetricsService` when `metrics_enabled=True`.
  - Surface Telegram, WhatsApp (including optional Meta Cloud API template fields via `x-ui.visible_when`), and IRC plugins automatically via `DynamicPluginForm` in `NotificationsPanel.tsx`, and mount `<ChatOpsPanel />` in `SettingsPage.tsx` for managing Authorized Chat Senders, viewing webhook endpoint URLs, and inspecting recent Chat Command Audit Logs.
  - Maintain comprehensive user documentation under `docs/plugins/notifications/{telegram,whatsapp,irc}.md` and `README.md` covering Meta Cloud API message templates, per-domain `/add` granularity, silent unlisted-sender handling, and `/retry queue|notifications` usage (Constitution Principle VIII).
- **Rationale**: Zero hardcoded per-plugin frontend forms (Principle V), full operational visibility, and complete operator documentation (Principle VIII).
