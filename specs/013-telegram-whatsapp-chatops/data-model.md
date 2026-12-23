# Data Model: Telegram, WhatsApp & IRC Interactive Notification Plugins (`013-telegram-whatsapp-chatops`)

**Date**: 2026-12-23 (updated from 2026-12-17) | **Migration**: `0008_chatops_messaging` (revises `0007_fleet_federation_and_sync`)

All new relational tables live in the **core** database schema (compatible with both SQLite WAL and PostgreSQL 16+ with `db_schema` isolation) and reference existing `plugin_instances.instance_id` with cascading deletes so removing a Telegram, WhatsApp, or IRC target automatically cleans up its chat state.

---

## 1. Persistent Entities (SQLAlchemy 2.x ORM)

### 1.1 `chat_authorized_senders` (`ChatAuthorizedSender`)

Maps individual Telegram user IDs, normalized WhatsApp E.164 phone numbers, or verified IRC identities (`account:<name>`, `nick!user@host`, or opt-in private-network `nick`) to Media Harvester RBAC roles and optional per-domain scopes for a specific chat plugin instance (`FR-006`).

| Column | Type | Nullable | Default / Constraint | Description |
| :--- | :--- | :---: | :--- | :--- |
| `sender_id` | `String(36)` | No | Primary Key (UUID) | Unique record identifier. |
| `instance_id` | `String(36)` | No | FK → `plugin_instances.instance_id` (`ON DELETE CASCADE`), indexed | Owning Telegram, WhatsApp, or IRC plugin instance. |
| `platform` | `String(16)` | No | `"telegram"` \| `"whatsapp"` \| `"irc"` | Messaging platform. |
| `external_user_id` | `String(128)` | No | Normalized identity | Telegram numeric user ID (`"123456789"`), WhatsApp E.164 (`"+15551234567"`), or IRC identity (`"account:alice"`, `"alice!*@home.arpa"`, or `"alice"`). |
| `allowed_chat_id` | `String(128)` | Yes | `NULL` | Optional specific chat/group/IRC channel constraint (e.g., `"#media-ops"`; `NULL` allows DMs and any joined channel/group where this sender is authorized). |
| `display_label` | `String(128)` | No | `""` | Human-readable label shown in admin UI and audit logs (e.g., `"Alice (Mobile)"`). |
| `role` | `String(16)` | No | `"readonly"` | Mapped Media Harvester RBAC role: `"admin"`, `"curator"`, or `"readonly"`. |
| `allowed_media_types_json` | `Text` | No | `"[]"` | JSON array of allowed `MediaType` values; empty array `[]` permits all enabled domains on this instance. |
| `enabled` | `Boolean` | No | `True` | Quick enable/disable toggle without deleting the sender mapping. |
| `created_at` | `DateTime(tz=True)` | No | `utcnow()` | Creation timestamp. |
| `updated_at` | `DateTime(tz=True)` | No | `utcnow()` | Last update timestamp. |

- **Unique Constraint**: `uq_chat_sender_instance_user` on `(instance_id, external_user_id)`.
- **Authorization Rule**: Unlisted senders (no enabled matching row) are **silently dropped** across all chats (DMs, groups, and IRC channels: zero outbound reply, audit log entry written). Allowlisted senders lacking the required role or `allowed_media_types` permission receive a clear `"Permission denied"` reply.

---

### 1.2 `chat_pending_interactions` (`ChatPendingInteraction`)

Short-lived conversational state bridging `/search` result listings to subsequent explicit `/add <number>` (or `!add <number>` on IRC) or Telegram inline keyboard button callbacks (`FR-003`).

| Column | Type | Nullable | Default / Constraint | Description |
| :--- | :--- | :---: | :--- | :--- |
| `interaction_id` | `String(36)` | No | Primary Key (UUID / short token) | Referenced in Telegram `callback_data` (`mh:add:<id>:<idx>`). |
| `instance_id` | `String(36)` | No | FK → `plugin_instances.instance_id` (`ON DELETE CASCADE`), indexed | Owning plugin instance. |
| `platform` | `String(16)` | No | `"telegram"` \| `"whatsapp"` \| `"irc"` | Messaging platform. |
| `chat_id` | `String(128)` | No | Indexed | Target chat/thread where search occurred. |
| `external_user_id` | `String(128)` | No | Indexed | Sender who initiated the search (prevents another group/channel member from hijacking a selection). |
| `action_kind` | `String(32)` | No | `"search_add"` | Interaction type. |
| `payload_json` | `Text` | No | `"{}"` | Serialized numbered candidate list (`index`, `media_type`, `external_id`, `title`, `year`, `subtitle`, `in_library`, and domain-specific `provider_payload` such as Music `entity: "artist" \| "album"` + `musicbrainz_artist_id` + `target_release_group_mbid`, or Books `book_external_id` + `author_external_id`). |
| `expires_at` | `DateTime(tz=True)` | No | `now + 10 min`, indexed | Automatic 10-minute expiration boundary; expired interactions return a friendly re-search prompt. |
| `created_at` | `DateTime(tz=True)` | No | `utcnow()` | Creation timestamp. |

- **Lifecycle**: Creating a new `/search` interaction for `(instance_id, chat_id, external_user_id)` supersedes any prior unconsumed interaction for that user/chat; completing `/add` or `/cancel` deletes the row; expired rows are pruned periodically. Bare numeric messages (e.g., `"1"`) are never treated as selection confirmations.

---

### 1.3 `chat_processed_updates` (`ChatProcessedUpdate`)

Deduplication ledger guaranteeing idempotent execution when Telegram, WhatsApp, or an IRC bouncer retries webhook deliveries or polling offsets (`FR-011`, `SC-005`).

| Column | Type | Nullable | Default / Constraint | Description |
| :--- | :--- | :---: | :--- | :--- |
| `receipt_id` | `String(36)` | No | Primary Key (UUID) | Internal key. |
| `instance_id` | `String(36)` | No | FK → `plugin_instances.instance_id` (`ON DELETE CASCADE`) | Owning plugin instance. |
| `platform` | `String(16)` | No | `"telegram"` \| `"whatsapp"` \| `"irc"` | Platform name. |
| `external_update_id` | `String(192)` | No | Required | Telegram `update_id` / `callback_query.id`, WhatsApp `message.id` (`wamid...`), or IRCv3 `msgid`. |
| `processed_at` | `DateTime(tz=True)` | No | `utcnow()`, indexed | Processing timestamp (pruned after retention window, default 7 days). |

- **Unique Constraint**: `uq_chat_processed_update` on `(instance_id, platform, external_update_id)`.

---

### 1.4 `chat_command_audit_logs` (`ChatCommandAuditLog`)

Immutable audit trail for every evaluated slash/bot command (authorized, denied, throttled, or failed) with zero raw secrets (`FR-012`, `SC-004`, `SC-007`).

| Column | Type | Nullable | Default / Constraint | Description |
| :--- | :--- | :---: | :--- | :--- |
| `audit_id` | `String(36)` | No | Primary Key (UUID) | Unique audit entry ID. |
| `instance_id` | `String(36)` | No | FK → `plugin_instances.instance_id` (`ON DELETE CASCADE`), indexed | Owning plugin instance. |
| `platform` | `String(16)` | No | `"telegram"` \| `"whatsapp"` \| `"irc"`, indexed | Platform name. |
| `sender_ref` | `String(128)` | No | Masked/normalized sender ID | Normalized user ID or masked phone/hostmask reference for unknown callers; label/ID for authorized callers. |
| `chat_ref` | `String(128)` | No | Chat identifier | DM, group chat, or IRC channel identifier. |
| `role` | `String(16)` | Yes | `NULL` if unauthorized | Effective role (`admin`, `curator`, `readonly`). |
| `command` | `String(64)` | No | Slash command token | Normalized command name (e.g., `/queue`, `/search`, `/add`, `/rss`, `/retry`). |
| `media_type` | `String(32)` | Yes | `NULL` | Target media domain if applicable (`movies`, `tv`, `music`, `audiobooks`, `books`). |
| `status` | `String(16)` | No | Indexed | `"succeeded"` \| `"denied"` \| `"throttled"` \| `"error"` |
| `summary` | `Text` | No | `""` | Secret-redacted short outcome summary (max 500 chars). |
| `latency_ms` | `Integer` | No | `0` | Execution duration in milliseconds. |
| `created_at` | `DateTime(tz=True)` | No | `utcnow()`, indexed | Timestamp (pruned per `chatops_audit_retention_days`, default 30 days). |

---

### 1.5 `chat_poller_states` (`ChatPollerState`)

Tracks distributed worker lease ownership for outbound-initiated listeners (**Telegram** long-polling `getUpdates` offset AND **IRC** persistent bot connection lease) so split `web` + multi-`worker` topologies never run duplicate bot connections or pollers for the same plugin instance.

| Column | Type | Nullable | Default / Constraint | Description |
| :--- | :--- | :---: | :--- | :--- |
| `instance_id` | `String(36)` | No | Primary Key, FK → `plugin_instances.instance_id` (`ON DELETE CASCADE`) | Telegram or IRC plugin instance ID. |
| `platform` | `String(16)` | No | `"telegram"` \| `"irc"`, indexed | Distinguishes Telegram pollers from persistent IRC bot listeners. |
| `last_update_id` | `BigInteger` | No | `0` | Highest Telegram `update_id` acknowledged (`offset = last_update_id + 1`; `0` for IRC). |
| `lease_owner` | `String(128)` | Yes | `NULL` | Worker ID currently holding the polling/bot lease. |
| `lease_expires_at` | `DateTime(tz=True)` | Yes | `NULL` | UTC timestamp when lease expires if not renewed. |
| `last_poll_at` | `DateTime(tz=True)` | Yes | `NULL` | Last successful poll/activity timestamp. |
| `last_error` | `Text` | Yes | `NULL` | Secret-redacted last listener error (cleared on success). |
| `updated_at` | `DateTime(tz=True)` | No | `utcnow()` | Last update timestamp. |

---

## 2. Plugin Configuration Schemas (Pydantic v2 `PluginConfigSchema`)

### 2.1 `TelegramConfig` (`notifications.telegram`)

- `bot_token: SecretStr` (required, write-only)
- `chat_id: str` (required, default outbound notification chat/group/channel ID)
- `thread_id: int | None = None` (optional forum topic `message_thread_id`)
- `parse_mode: Literal["HTML", "MarkdownV2", "plain"] = "HTML"`
- `disable_notification: bool = False` (silent push option)
- `api_base_url: AnyHttpUrl = "https://api.telegram.org"`
- `enable_commands: bool = False` (opt-in interactive slash commands, `FR-009`)
- `command_transport: Literal["polling", "webhook"] = "polling"` (`visible_when: enable_commands == True`)
- `webhook_secret_token: SecretStr | None = None` (`visible_when: command_transport == "webhook"`)
- `auto_search_on_add: bool = True` (`visible_when: enable_commands == True`)
- `include_instance_name: bool = True`

### 2.2 `WhatsAppConfig` (`notifications.whatsapp`)

- `provider_mode: Literal["cloud_api", "bridge"] = "cloud_api"`
- **Cloud API fields** (`visible_when: provider_mode == "cloud_api"`):
  - `cloud_api_base_url: str = "https://graph.facebook.com/v21.0"`
  - `phone_number_id: str = ""`
  - `access_token: SecretStr | None = None`
  - `recipient_phone: str = ""`
  - `app_secret: SecretStr | None = None`
  - `webhook_verify_token: SecretStr | None = None`
  - `notification_template_name: str = ""` *(Optional pre-approved Meta Message Template name used for unsolicited outbound lifecycle notifications outside Meta's 24-hour customer service window; leave blank to send free-form text inside an active 24h session. Interactive command replies always use free-form text.)*
  - `notification_template_language: str = "en_US"` *(Meta BCP-47 / locale code such as `en_US`, used when `notification_template_name` is set.)*
  - `notification_template_parameters: list[str] = ["event_header", "summary_text"]` *(Ordered notification placeholders mapped to template body parameters `{{1}}`, `{{2}}`, ... Supported keys: `instance_name`, `media_type`, `trigger`, `title`, `quality`, `message`, `event_header`, `summary_text`, `item_count`.)*
- **Bridge fields** (`visible_when: provider_mode == "bridge"`):
  - `bridge_preset: Literal["waha", "evolution", "generic"] = "waha"`
  - `bridge_base_url: str = ""` (validated as HTTP(S) URL inside `model_validator` when `provider_mode == "bridge"`, avoiding `DynamicPluginForm` hidden-field `""` coercion errors when `provider_mode == "cloud_api"`)
  - `bridge_session: str = "default"`
  - `bridge_api_key: SecretStr | None = None`
  - `bridge_recipient: str = ""`
  - `bridge_webhook_secret: SecretStr | None = None`
- **Interactive Command fields**:
  - `enable_commands: bool = False`
  - `auto_search_on_add: bool = True` (`visible_when: enable_commands == True`)
  - `include_instance_name: bool = True`
- **Cross-Field & Empty-String Validators**:
  - `mode="before"` field validator coerces empty strings (`""`) on optional `SecretStr | None` fields safely when hidden in `DynamicPluginForm`.
  - When `provider_mode == "cloud_api"`:
    - Requires valid HTTP(S) `cloud_api_base_url`, non-empty `phone_number_id`, `access_token`, and normalized E.164 `recipient_phone`.
    - When `notification_template_name` is non-empty, requires non-empty `notification_template_language` and validates every entry in `notification_template_parameters` against the allowed placeholder keys (`instance_name`, `media_type`, `trigger`, `title`, `quality`, `message`, `event_header`, `summary_text`, `item_count`).
    - When `enable_commands=True`, requires `app_secret` and `webhook_verify_token`.
  - When `provider_mode == "bridge"`:
    - Requires valid HTTP(S) `bridge_base_url` and non-empty `bridge_recipient`.
    - When `enable_commands=True`, requires `bridge_webhook_secret`.

### 2.3 `IrcConfig` (`notifications.irc`)

- `server_host: str` (required, e.g., `irc.libera.chat` or `inspircd.local`)
- `server_port: int = 6697` (`1`–`65535`)
- `use_tls: bool = True` (TLS enabled by default)
- `verify_ssl: bool = True` (`visible_when: use_tls == True`)
- `nickname: str = "MediaHarvester"` (1–64 chars, IRC-safe nick)
- `username: str = "harvester"` (1–64 chars)
- `realname: str = "Media Harvester Bot"` (1–128 chars)
- `server_password: SecretStr | None = None` (optional `PASS` secret, write-only)
- `auth_method: Literal["none", "sasl_plain", "nickserv"] = "none"`
- `sasl_username: str = ""` (`visible_when: auth_method == "sasl_plain"`)
- `sasl_password: SecretStr | None = None` (`visible_when: auth_method == "sasl_plain"`, write-only)
- `nickserv_password: SecretStr | None = None` (`visible_when: auth_method == "nickserv"`, write-only)
- `default_target: str` (required, e.g., `#media-alerts` or a user nick for outbound notifications)
- `channels: list[str] = Field(default_factory=list)` (optional extra channels to auto-join; supports `#chan` or `#chan:key`)
- `use_notice_for_notifications: bool = False` (send outbound notifications as `NOTICE` instead of `PRIVMSG` when enabled)
- `enable_commands: bool = False` (opt-in persistent IRC bot listener, `FR-009`)
- `command_prefix: str = "!"` (`visible_when: enable_commands == True`, 1–4 chars, default `"!"`)
- `allow_nick_only_auth: bool = False` (`visible_when: enable_commands == True`, explicit opt-in for trusted private IRC servers only)
- `auto_search_on_add: bool = True` (`visible_when: enable_commands == True`)
- `flood_delay_seconds: float = 0.7` (`0.0`–`5.0`, outbound line pacing to prevent Excess Flood kicks)
- `include_instance_name: bool = True`
- **Cross-Field Model Validator**:
  - Requires `sasl_username` + `sasl_password` when `auth_method == "sasl_plain"`.
  - Requires `nickserv_password` when `auth_method == "nickserv"`.
  - Rejects CR/LF/NUL characters in `server_host`, `nickname`, `username`, `realname`, `default_target`, `command_prefix`, and `channels` to prevent IRC command injection.

---

## 3. Instance Configuration Extensions (`InstanceConfig`)

| Setting | Env Variable | Default | Constraints | Description |
| :--- | :--- | :--- | :--- | :--- |
| `chatops_rate_limit_requests` | `HARVESTER_CHATOPS_RATE_LIMIT_REQUESTS` | `10` | `1`–`120` | Max inbound commands per sender per window. |
| `chatops_rate_limit_window_seconds` | `HARVESTER_CHATOPS_RATE_LIMIT_WINDOW_SECONDS` | `60` | `5`–`3600` | Sliding rate-limit window duration in seconds. |
| `chatops_interaction_ttl_seconds` | `HARVESTER_CHATOPS_INTERACTION_TTL_SECONDS` | `600` | `60`–`3600` | Pending `/search` selection expiry window (10 minutes). |
| `chatops_telegram_poll_timeout_seconds` | `HARVESTER_CHATOPS_TELEGRAM_POLL_TIMEOUT_SECONDS` | `25` | `1`–`50` | Telegram `getUpdates` long-poll timeout. |
| `chatops_audit_retention_days` | `HARVESTER_CHATOPS_AUDIT_RETENTION_DAYS` | `30` | `1`–`365` | Retention window for `chat_command_audit_logs`. |
