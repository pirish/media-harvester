# Quickstart & Validation Guide: Telegram, WhatsApp & IRC Interactive Notification Plugins (`013-telegram-whatsapp-chatops`)

**Date**: 2026-12-23 | **Spec**: [spec.md](spec.md) | **Contracts**: [contracts/chatops-api.md](contracts/chatops-api.md) | **Data Model**: [data-model.md](data-model.md)

Use this guide to validate outbound notifications (including Meta WhatsApp Cloud API Message Templates), Telegram zero-port-forwarding slash commands & inline buttons, WhatsApp dual-mode slash commands, IRC TLS/SASL/NickServ bot commands, domain-natural `/add` granularity, silent unlisted-sender rejection, scoped `/retry` recovery, and deduplication end to end.

---

## 1. Prerequisites

- Python `3.12+` with `uv` (`uv sync --extra dev`)
- Node.js `20+` (`cd frontend && npm ci`)
- Optional live testing credentials:
  - **Telegram**: Bot token from `@BotFather` + your personal numeric user/chat ID (from `@userinfobot`).
  - **WhatsApp (Cloud API)**: Meta Phone Number ID, Bearer Access Token, App Secret, Verify Token, and (for 24/7 unsolicited lifecycle alerts) an approved Meta Message Template name + language code (e.g., `harvester_media_alert`, `en_US`).
  - **WhatsApp (Self-Hosted Bridge)**: Running WAHA (`http://waha:3000`) or Evolution API (`http://evolution:8080`) container with webhook pointing to `http://<harvester>:8989/api/v1/chatops/webhooks/whatsapp/<instance_id>`.
  - **IRC**: Public IRC network (e.g., `irc.libera.chat:6697` with SASL) or private homelab IRC server/bouncer (e.g., Ergo, InspIRCd, ZNC).

---

## 2. Automated Verification Suite (Zero External Credentials Required)

All Telegram, WhatsApp, and IRC network protocols are verified deterministically via `httpx.MockTransport` and an in-memory async IRC server fake:

```bash
# 1. Unit tests (command grammar, IRC prefix/nick-addressing, RBAC roles, silent unlisted-sender
#    rejection in DMs & groups/channels, domain-natural /add granularity, scoped /retry preview &
#    queue/notifications subcommands, deduplication, rate limiting, truncation & IRC 400B splitting)
uv run pytest -q tests/unit/test_chatops_commands.py

# 2. Plugin contract tests (Telegram, WhatsApp Cloud API free-form + Message Templates +
#    WAHA/Evolution/Generic Bridge, & IRC TLS/SASL/NickServ)
uv run pytest -q tests/contract/test_chatops_plugins.py

# 3. End-to-end async ASGI integration tests (Telegram polling lease, IRC persistent bot lease +
#    flood pacing, webhooks + HMAC verification, /search -> /add + auto-search across domains,
#    /retry queue & notifications, disabled-domain blocking, shared-infra.yaml sync, 0008 migration)
uv run pytest -q tests/integration/test_chatops_e2e.py

# 4. Frontend ChatOps panel & Notification form tests
cd frontend && npx tsc --noEmit && npm test -- --run src/__tests__/ChatOpsPanel.test.tsx && npm run build && cd ..

# 5. Full repository static analysis & regression suite
uv run ruff check src tests examples scripts
uv run mypy src tests examples
uv run pytest -q
```

---

## 3. Manual End-to-End Validation Scenarios

### Scenario A — Telegram Zero-Port-Forwarding Off-Network Control (`SC-001`, `SC-002`, `SC-003`, `FR-003`, `FR-007`)

1. Start Media Harvester with Movies, Music, and Books enabled:
   ```bash
   HARVESTER_ENABLED_MEDIA_TYPES=movies,music,books HARVESTER_AUTH_MODE=none media-harvester serve
   ```
2. Open **Settings → Notifications → Add Target → Telegram** (or `POST /api/v1/notifications/targets`):
   - Enter `bot_token`, `chat_id`, set `enable_commands: true`, `command_transport: "polling"`, `auto_search_on_add: true`.
   - Click **Test Connection** → confirm test message arrives in Telegram.
3. Open **Settings → Chat Commands (ChatOps) → Authorized Senders**:
   - Add your Telegram user ID with role `admin`.
4. From your phone off-network (cellular data, no VPN):
   - Send `/help` → verify only Movies, Music, and Books commands appear (zero TV/Audiobooks leakage).
   - Send `/status` and `/queue` → receive formatted mobile summary with instance name.
   - Send `/search Dune` → receive grouped Movies (top 3) + Music (top 3) + Books (top 3) results with tappable inline buttons.
   - Tap **Add #1** (or reply `/add 1`) within 10 minutes → confirm item is added, monitored with domain-natural scope (e.g., selecting a Book monitors and searches only that single book, not the author's entire bibliography; selecting a Music album monitors and searches only that album), and background search queued.
   - Send bare `1` → confirm it is ignored rather than triggering an unintended `/add`.
   - Send `/search tv Severance` → verify clean rejection (`Domain 'tv' is not enabled on this instance.`).
   - Send `/retry` → verify read-only preview listing any retryable failed downloads and failed notifications with short IDs; run `/retry notifications <id>` or `/retry queue <id>` to confirm targeted recovery.
5. From an unlisted Telegram account (DM or group chat), send `/status`:
   - Verify **zero outbound reply** (completely silent) and confirm a `denied` entry appears in `GET /api/v1/chatops/audit`.

### Scenario B — WhatsApp Dual-Mode Notifications (Including Cloud API Templates) & Slash Commands (`SC-001`, `SC-004`, `SC-005`, `FR-004`)

1. Configure **Settings → Notifications → Add Target → WhatsApp**:
   - **Cloud API mode**: Select `provider_mode: "cloud_api"`, enter `phone_number_id`, `access_token`, `recipient_phone`, optional `notification_template_name` + `notification_template_language` + `notification_template_parameters` (for unattended 24/7 lifecycle alerts outside Meta's 24-hour window), plus `app_secret` & `webhook_verify_token` when `enable_commands: true`.
   - **Bridge mode**: Or select `provider_mode: "bridge"` with `bridge_preset: "waha"` / `"evolution"` / `"generic"`, `bridge_base_url`, `bridge_recipient`, and `bridge_webhook_secret`.
   - Click **Test Connection** → verify test message arrives in WhatsApp (using template payload in Cloud API mode when configured).
2. Add your E.164 phone number (`+15551234567`) under **Authorized Senders** with role `curator`.
3. Send `/queue` from WhatsApp → receive free-form text queue summary.
4. Send `/rss` as `curator` → verify clear `"Permission denied"` reply and inspect `GET /api/v1/chatops/audit`.
5. Send `/status` from an unlisted E.164 number → verify **zero outbound reply** (silent drop) and a `denied` audit log entry.
6. Replay the exact same signed webhook request body twice → confirm duplicate `update_id` is deduplicated with zero double execution.

### Scenario C — IRC Direct TLS Notifications & Bot Commands (`SC-001`, `SC-003`, `SC-004`, `FR-015`)

1. Configure **Settings → Notifications → Add Target → IRC**:
   - Set `server_host`, `server_port: 6697`, `use_tls: true`, `nickname`, `auth_method: "sasl_plain"` (or `"nickserv"`), `default_target: "#homelab-media"`, `enable_commands: true`, `command_prefix: "!"`.
   - Click **Test Connection** → verify test message arrives in `#homelab-media`.
2. Add `account:alice` (or `alice!*@*.home.arpa`) under **Authorized Senders** with role `admin`.
3. In `#homelab-media` (or DM to the bot):
   - Post casual chatter (`"hey everyone"`) → verify bot remains completely silent.
   - Post `!status` or `HarvesterBot: search Dune` → verify paced multi-line replies stay under 400 bytes per line.
   - Post `!add 1` within 10 minutes → verify item is added with domain-natural monitoring scope and background search queued.
   - Have an unallowlisted nick post `!rss` in-channel or via DM → verify complete silence (zero outbound reply) and a `denied` audit log entry.

---

## 4. Expected Verification Outcomes

- See [contracts/chatops-api.md](contracts/chatops-api.md) for exact REST schemas, webhook signature headers, Meta Cloud API template payload structure, and the shared slash/IRC command RBAC matrix (including `/retry` subcommands).
- See [data-model.md](data-model.md) for persistence tables (`0008_chatops_messaging`) and plugin/instance config schemas.
