# Quickstart & Validation Guide: Telegram, WhatsApp & IRC Interactive Notification Plugins (`013-telegram-whatsapp-chatops`)

Use this guide to validate outbound notifications, Telegram zero-port-forwarding slash commands, WhatsApp dual-mode (Meta Cloud API + WAHA/Evolution/Generic Bridge) slash commands, IRC TLS/SASL/NickServ bot commands, role-mapped sender authorization, and deduplication end to end.

---

## 1. Prerequisites

- Python `3.12+` with `uv` (`uv sync --extra dev`)
- Node.js `20+` (`cd frontend && npm ci`)
- Optional live testing credentials:
  - **Telegram**: Bot token from `@BotFather` + your personal numeric user/chat ID (from `@userinfobot`).
  - **WhatsApp (Cloud API)**: Meta Phone Number ID, Bearer Access Token, App Secret, and Verify Token.
  - **WhatsApp (Self-Hosted Bridge)**: Running WAHA (`http://waha:3000`) or Evolution API (`http://evolution:8080`) container with webhook pointing to `http://<harvester>:8989/api/v1/chatops/webhooks/whatsapp/<instance_id>`.
  - **IRC**: Public IRC network (e.g., `irc.libera.chat:6697` with SASL) or private homelab IRC server/bouncer (e.g., Ergo, InspIRCd, ZNC).

---

## 2. Automated Verification Suite (Zero External Credentials Required)

All Telegram, WhatsApp, and IRC network protocols are verified deterministically via `httpx.MockTransport` and an in-memory async IRC server fake:

```bash
# 1. Unit tests (command grammar, IRC prefix/nick-addressing, RBAC roles, IRC account/hostmask auth,
#    group/channel silence, deduplication, rate limiting, message truncation & IRC 400-byte line splitting)
uv run pytest -q tests/unit/test_chatops_commands.py

# 2. Plugin contract tests (Telegram, WhatsApp Cloud API/WAHA/Evolution/Generic, & IRC TLS/SASL/NickServ)
uv run pytest -q tests/contract/test_chatops_plugins.py

# 3. End-to-end async ASGI integration tests (Telegram polling lease, IRC persistent bot lease + flood pacing,
#    webhooks + HMAC verification, /search -> /add + auto-search, multi-domain fan-out, disabled-domain blocking,
#    shared-infra.yaml sync, SQLite + optional PostgreSQL 0008 migration)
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

### Scenario A — Telegram Zero-Port-Forwarding Off-Network Control (`SC-001`, `SC-002`, `SC-003`)

1. Start Media Harvester with Movies and Books enabled:
   ```bash
   HARVESTER_ENABLED_MEDIA_TYPES=movies,books HARVESTER_AUTH_MODE=none media-harvester serve
   ```
2. Open **Settings → Notifications → Add Target → Telegram** (or `POST /api/v1/notifications/targets`):
   - Enter `bot_token`, `chat_id`, set `enable_commands: true`, `command_transport: "polling"`, `auto_search_on_add: true`.
   - Click **Test Connection** → confirm test message arrives in Telegram.
3. Open **Settings → Chat Commands (ChatOps) → Authorized Senders**:
   - Add your Telegram user ID with role `admin`.
4. From your phone off-network (cellular data, no VPN):
   - Send `/help` → verify only Movies and Books commands appear (zero TV/Music/Audiobooks leakage).
   - Send `/status` and `/queue` → receive formatted mobile summary with instance name.
   - Send `/search Dune` → receive grouped Movies (top 3) + Books (top 3) results with inline buttons.
   - Tap **Add #1** (or reply `/add 1`) → confirm item is added, monitored, and background search queued.
   - Send `/search tv Severance` → verify clean rejection (`Domain 'tv' is not enabled on this instance.`).

### Scenario B — WhatsApp Dual-Mode Notifications & Slash Commands (`SC-001`, `SC-004`, `SC-005`)

1. Configure **Settings → Notifications → Add Target → WhatsApp**:
   - Choose `provider_mode: "bridge"` with `bridge_preset: "waha"` (or `provider_mode: "cloud_api"` for Meta Cloud API).
   - Configure `enable_commands: true` and webhook secret.
   - Click **Test Connection** → verify test message arrives in WhatsApp.
2. Add your E.164 phone number (`+15551234567`) under **Authorized Senders** with role `curator`.
3. Send `/queue` from WhatsApp → receive queue summary.
4. Send `/rss` as `curator` → verify denial (`Admin privileges required`) and inspect `GET /api/v1/chatops/audit`.
5. Replay the exact same webhook request body twice → confirm duplicate `update_id` is deduplicated with zero double execution.

### Scenario C — IRC Direct TLS Notifications & Bot Commands (`SC-001`, `SC-003`, `SC-004`)

1. Configure **Settings → Notifications → Add Target → IRC**:
   - Set `server_host`, `server_port: 6697`, `use_tls: true`, `nickname`, `auth_method: "sasl_plain"` (or `"nickserv"`), `default_target: "#homelab-media"`, `enable_commands: true`, `command_prefix: "!"`.
   - Click **Test Connection** → verify test message arrives in `#homelab-media`.
2. Add `account:alice` (or `alice!*@*.home.arpa`) under **Authorized Senders** with role `admin`.
3. In `#homelab-media` (or DM to the bot):
   - Post casual chatter (`"hey everyone"`) → verify bot remains completely silent.
   - Post `!status` or `HarvesterBot: search Dune` → verify paced multi-line replies stay under 400 bytes per line.
   - Post `!add 1` → verify item is added, monitored, and background search queued.
   - Have an unauthenticated nick post `!rss` → verify denial and `denied` audit log entry.

---

## 4. Expected Verification Outcomes

- See [contracts/chatops-api.md](contracts/chatops-api.md) for exact REST schemas, webhook signature headers, and slash command RBAC matrix.
- See [data-model.md](data-model.md) for persistence tables (`0008_chatops_telegram_whatsapp`) and config schemas.
