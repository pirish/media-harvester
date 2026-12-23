# Implementation Plan: Telegram, WhatsApp & IRC Interactive Notification Plugins

**Branch**: `013-telegram-whatsapp-chatops` | **Date**: 2026-12-23 (updated from 2026-12-17) | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/013-telegram-whatsapp-chatops/spec.md` (incorporating `Session 2026-12-17` and `Session 2026-12-23` clarifications)

## Summary

Deliver built-in **Telegram** (`notifications.telegram`), **WhatsApp** (`notifications.whatsapp`), and **IRC** (`notifications.irc`) plugins dogfooding Media Harvester's `NotificationPlugin` contract for outbound lifecycle alerts AND a shared, platform-agnostic **ChatOps Command Engine** (`core/chatops/`) enabling secure off-network two-way commands (`/help`, `/status`, `/health`, `/queue`, `/wanted`, `/calendar`, `/search`, `/add`, `/cancel`, `/rss`, `/missing`, `/sync`, `/retry`).

- **Telegram**: Outbound long-polling (`getUpdates`) by default for zero-port-forwarding off-network control (guarded by a SQL worker lease in split `web`/`worker` deployments), plus optional authenticated webhook mode (`X-Telegram-Bot-Api-Secret-Token`) and tappable inline keyboard buttons on `/search` results alongside explicit `/add <number>` (10-minute expiry).
- **WhatsApp**: Dual-mode plugin selectable via configuration — official **Meta WhatsApp Cloud API** (with `GET` verify-token handshake, `X-Hub-Signature-256` HMAC verification, and **optional pre-approved Meta Message Template configuration** — `notification_template_name`, `notification_template_language`, `notification_template_parameters` — so unattended 24/7 lifecycle alerts work outside Meta's 24-hour customer service window while interactive replies always use free-form text) AND **Self-Hosted HTTP Bridge** mode with built-in selectable presets for **WAHA**, **Evolution API**, and **Generic JSON Bridge**.
- **IRC**: Native zero-dependency `asyncio` + `ssl` IRC/IRCv3 client (`use_tls=True` default, port `6697`) supporting server `PASS`, SASL PLAIN (`CAP REQ :sasl account-tag message-tags`), NickServ `IDENTIFY`, auto-joined channels (with keys), nick-collision recovery, outbound line-rate flood pacing (UTF-8 `<= 400`-byte splitting + CRLF injection hardening), configurable command prefix (default `!`) + bot-nick addressing + raw `/`, and persistent worker-leased bot sessions (`IrcBotService`) for zero-port-forwarding off-network control.
- **Domain-Natural `/search` & `/add` Granularity**: Explicit `/add <number>` (or `!add <number>` on IRC) everywhere (no bare digits) plus Telegram inline buttons, expiring after 10 minutes. Movies monitors the movie; TV adds the series with its default all-seasons monitoring policy; Music searches both artists and albums and monitors either the selected album (`monitor_policy="none"` + `target_release_group_mbid` + `auto_search_album`) or the full artist when matched as an artist; Books and Audiobooks add the parent author if needed while monitoring and searching only the selected book/audiobook (`monitor_policy="specific_book"` + `search_book` / `auto_search_audiobook`).
- **Scoped Admin `/retry` Command**: Bare `/retry` presents a non-mutating preview of retryable failed/stalled queue items and failed notification deliveries with short IDs; `/retry queue <id|all>` retries failed imports or blocklists failed releases and queues a replacement indexer search via external download clients; `/retry notifications <id|all>` re-queues failed notification deliveries.
- **Security & Isolation**: Role-mapped sender allowlist (`admin` / `curator` / `readonly` + optional `allowed_media_types`) supporting Telegram user IDs, normalized WhatsApp E.164 phone numbers, and IRC verified accounts (`account:<name>`) / `nick!user@host` hostmasks (plus opt-in private-network bare-nick matching); per-sender authorization everywhere with **silent drop (zero outbound reply, audit log only)** for unlisted senders across both DMs and groups/IRC channels (while allowlisted users lacking role/domain permission receive a clear `"Permission denied"` reply); strict enabled-domain enforcement; update deduplication; sliding-window rate limiting; immutable secret-redacted command audit logs; and Shared Config Sync compatibility.

---

## Technical Context

**Language/Version**: Python 3.12+ (backend, strict `mypy` & `ruff`); TypeScript 5.x + React 18 + Vite 6 (frontend)

**Primary Dependencies**: FastAPI, SQLAlchemy 2.x (async), Alembic, Pydantic v2, `httpx.AsyncClient`, Python stdlib `asyncio` + `ssl` (zero new runtime dependencies required — Telegram Bot API, Meta WhatsApp Cloud API, WAHA/Evolution/Generic Bridges, and IRC/IRCv3 are pure async HTTPS/TLS protocols)

**Storage**: SQLite (WAL mode) default + PostgreSQL 16+ (with `db_schema` isolation); core Alembic migration `0008_chatops_messaging` revising `0007_fleet_federation_and_sync` (no additional schema migration required for `Session 2026-12-23` clarifications — WhatsApp template fields live in encrypted plugin JSON settings)

**Testing**: `pytest` + `pytest-asyncio` + `httpx.MockTransport` + in-memory async IRC server fake (unit, plugin contract compliance via `assert_plugin_contract_compliance`, and async ASGI integration tests), Vitest + React Testing Library (frontend)

**Target Platform**: Linux server / Docker containers / Kubernetes (Helm chart); off-network Telegram, WhatsApp, and IRC clients

**Project Type**: Full-stack web service (Python FastAPI backend + React/TypeScript SPA frontend) with plugin architecture

**Performance Goals**: Interactive commands respond in `< 5s` under normal network conditions (`SC-002`); non-blocking async I/O on event loop; burst notification coalescing and IRC line-rate pacing prevent flooding

**Constraints**: Zero inbound firewall ports required for Telegram polling and IRC persistent bots (`SC-003`); 4,096-character mobile limit + 400-byte IRC line splitting + CRLF sanitization (`FR-014`, `FR-015`); zero raw secrets in logs/responses/chat (`SC-007`); silent drop for unlisted senders everywhere (`FR-006`); strictly non-destructive chat command surface (`FR-007`)

**Scale/Scope**: Single-domain, multi-domain, and horizontally scaled multi-worker fleets (`chat_poller_states` distributed SQL lease prevents duplicate Telegram pollers and duplicate IRC bot connections across worker replicas)

---

## Constitution Check

*GATE: Evaluated before Phase 0 research and re-verified post-Phase 1 design.*

| Principle | Status | Verification & Design Evidence |
| :--- | :---: | :--- |
| **I. Strict Download Delegation (Zero Direct Transfers)** | **PASS** | `/add` (with immediate background search), `/rss`, `/missing`, and `/retry queue <id\|all>` (blocklisting failed releases and queueing replacement searches via `DownloadOrchestrationService.remove_queue_item`) strictly invoke Media Harvester's existing indexer/decision/download-client delegation services. Zero BitTorrent or NNTP transfers are performed. |
| **II. Strict File-Organization Boundary** | **PASS** | Telegram, WhatsApp, and IRC plugins only send/receive chat messages and invoke existing read-only/monitored domain APIs. Zero sidecar files, zero tag mutations, and zero downstream media server DB access. |
| **III. Composable Instance Isolation & Scalability** | **PASS** | `ChatCommandService` builds domain adapters dynamically **only** for enabled domains present on `app.state`. Disabled domains never appear in `/help`, return clean rejections if targeted, and allocate zero domain resources (`SC-006`). Multi-worker Telegram polling and IRC persistent bot sessions are lease-guarded via `chat_poller_states`. |
| **IV. Dedicated Domain Interfaces & Isolated Settings** | **PASS** | `/search` and `/add` respect each domain's distinct hierarchy, metadata providers, default root folder, quality profile, and domain-natural monitoring scope (Movies: movie; TV: series all-seasons default; Music: selected album or artist; Books/Audiobooks: single book/audiobook without bulk-monitoring the author's catalog). |
| **V. Plugin-First Extensibility & Fault Isolation** | **PASS** | `TelegramNotificationPlugin`, `WhatsAppNotificationPlugin`, and `IrcNotificationPlugin` subclass `NotificationPlugin` using declarative `PluginConfigSchema` + `x-ui` (`visible_when` for `provider_mode`, Cloud API template fields, `command_transport`, `auth_method`, `use_tls`), render dynamically in `DynamicPluginForm` with zero hardcoded per-plugin frontend forms, run under `PluginExecutionGuard`, and pass `assert_plugin_contract_compliance`. |
| **VI. Non-Destructive, Deterministic Library File Operations** | **PASS** | Destructive file/library deletion commands are explicitly excluded from ChatOps (`FR-007`). `/add` detects existing items to prevent duplicates, and bare `/retry` defaults to a non-mutating preview. |
| **VII. Pythonic Async-First Core, Strong Typing & Contract-First Testing** | **PASS** | 100% async `httpx` and `asyncio` TLS I/O, strict `mypy` + `ruff`, Pydantic v2 REST contracts under `/api/v1/chatops/*`, plus dedicated unit, mocked-HTTP/mocked-IRC plugin contract, async ASGI E2E, and Vitest tests. |
| **VIII. Documentation Required** | **PASS** | Dedicated plugin guides under `docs/plugins/notifications/{telegram,whatsapp,irc}.md` and links in `README.md` / `docs/plugins/README.md` document setup, Meta Cloud API message templates, per-domain `/add` granularity, silent-drop allowlist behavior, and `/retry` subcommands. |

**Gate Result**: **8/8 PASS** (pre-research & post-design; zero constitution exceptions required).

---

## Project Structure

### Documentation (this feature)

```text
specs/013-telegram-whatsapp-chatops/
├── plan.md                      # This file (/speckit-plan output)
├── research.md                  # Phase 0 architectural & protocol decisions (Telegram, WhatsApp + Cloud API templates, IRC, silent drop, domain granularity, /retry)
├── data-model.md                # Phase 1 ORM models, migration 0008, Telegram/WhatsApp/IRC & instance config schemas
├── quickstart.md                # Phase 1 automated & manual validation guide
├── contracts/
│   └── chatops-api.md           # Phase 1 REST API, webhook verification, template payload, and shared command grammar contracts
├── checklists/
│   └── requirements.md          # Spec quality checklist (16/16 PASS)
└── tasks.md                     # Phase 2 task breakdown (/speckit-tasks or /speckit-converge)
```

### Source Code (repository root)

```text
src/media_harvester/
├── core/
│   ├── config.py                                         # chatops_* rate-limit, TTL (600s), poll timeout & audit retention settings
│   ├── app.py                                            # Wire ChatOps services, TelegramPollingService & IrcBotService lifespan, & Prometheus metric
│   ├── api/
│   │   └── router.py                                     # Mount /api/v1/chatops/* router
│   ├── db/
│   │   ├── models.py                                     # ChatAuthorizedSender, ChatPendingInteraction, ChatProcessedUpdate, ChatCommandAuditLog, ChatPollerState
│   │   └── migrations/versions/
│   │       └── 0008_chatops_messaging.py                 # Core Alembic migration (SQLite WAL + PostgreSQL db_schema)
│   ├── plugins/
│   │   └── builtins.py                                   # Register TelegramNotificationPlugin, WhatsAppNotificationPlugin, & IrcNotificationPlugin
│   ├── notifications/
│   │   └── plugins/
│   │       ├── __init__.py                               # Export Telegram, WhatsApp, & IRC notification plugins
│   │       └── chatops.py                                # TelegramNotificationPlugin, WhatsAppNotificationPlugin (Cloud API + optional templates + WAHA/Evolution/Generic), & IrcNotificationPlugin
│   ├── chatops/
│   │   ├── __init__.py                                   # Package exports
│   │   ├── models.py                                     # Pydantic DTOs (InboundChatMessage, ChatCommandReply, AuthorizedChatSenderDTO, AuditDTO, StatusDTO)
│   │   ├── adapters.py                                   # Enabled-domain adapters with domain-natural granularity (movies, audiobooks, tv, music artist+album, books single-book)
│   │   ├── commands.py                                   # Shared ChatCommandService (parser, IRC prefix/nick-addressing, silent unlisted-sender drop, role denials, dedup, rate limiter, scoped /retry, formatter)
│   │   ├── irc_client.py                                 # Zero-dependency asyncio/TLS IRC & IRCv3 client (CAP, SASL PLAIN, NickServ, flood pacing, 400B line splitting, CRLF sanitization)
│   │   ├── irc_bot.py                                    # Supervised lease-guarded persistent IrcBotService (multi-worker safe, reconnect backoff, active-session resolver hook)
│   │   ├── poller.py                                     # TelegramPollingService (lease-guarded getUpdates loop + backoff + silent-drop handling)
│   │   ├── service.py                                    # ChatOpsManagementService (CRUD senders, audit queries, webhook verification & dispatch)
│   │   └── router.py                                     # /api/v1/chatops/{senders,audit,status,webhooks/telegram/{id},webhooks/whatsapp/{id}}
│   └── observability/
│       └── metrics.py                                    # media_harvester_chatops_commands_total counter

frontend/src/
├── api/
│   └── chatops.ts                                        # Typed client for /api/v1/chatops/{senders,audit,status}
├── components/
│   └── ChatOpsPanel.tsx                                  # Admin panel for Authorized Senders (Telegram/WhatsApp/IRC), Webhook URLs & Command Audit Log
├── pages/
│   └── SettingsPage.tsx                                  # Mount <ChatOpsPanel /> in Settings
└── __tests__/
    └── ChatOpsPanel.test.tsx                             # Vitest + RTL tests for ChatOps sender management & audit UI

docs/plugins/notifications/
├── telegram.md                                           # Dedicated Telegram plugin guide (polling/webhook, inline buttons, silent-drop allowlist, /retry)
├── whatsapp.md                                           # Dedicated WhatsApp plugin guide (Cloud API + 24h Message Templates, WAHA/Evolution/Generic Bridge)
└── irc.md                                                # Dedicated IRC plugin guide (TLS/SASL/NickServ, hostmask/account allowlist, flood pacing, /retry)

tests/
├── unit/
│   └── test_chatops_commands.py                          # Command grammar, IRC prefix/nick-addressing, RBAC, silent unlisted-sender drop (DM + group/channel), scoped /retry, domain-natural /add, dedup, rate limiting
├── contract/
│   └── test_chatops_plugins.py                           # assert_plugin_contract_compliance for Telegram, WhatsApp (Cloud API text + templates + WAHA/Evolution/Generic), & IRC (TLS/SASL/NickServ)
└── integration/
    └── test_chatops_e2e.py                               # Full async ASGI E2E (Telegram polling lease, IRC persistent bot lease + flood pacing, webhooks + HMAC, /search -> /add across domains, /retry queue & notifications, disabled domain, shared sync, 0008 migration)
```

### Alignment Deltas from `Session 2026-12-23` Clarifications

The initial `013-telegram-whatsapp-chatops` implementation already exists on `main`; the following targeted deltas align the codebase and docs with the clarified spec (to be tracked via `/speckit-converge` or `/speckit-tasks`):

1. **Meta WhatsApp Cloud API Optional Message Templates (`FR-004`)**: Add `notification_template_name`, `notification_template_language`, and `notification_template_parameters` to `WhatsAppConfig` (`chatops.py`) and render `type="template"` payloads in `WhatsAppNotificationPlugin.send_event` / `test_connection` when configured (keeping free-form text for interactive command replies and bridge mode).
2. **Music & Books Domain-Natural `/search` and `/add` Granularity (`FR-007`)**:
   - `_MusicChatAdapter` (`adapters.py`): Query both artist and album results, label entity type in search candidates, and when adding an album create/update parent artist with `monitor_policy="none"` + `target_release_group_mbid` and call `auto_search_album` (keeping artist-level monitoring & `search_artist_missing` for artist matches).
   - `_BooksChatAdapter` (`adapters.py`): Explicitly pass `monitor_policy="specific_book"` and call `search_book(book_id)` (not `search_author`) so only the selected book is monitored and searched.
3. **Silent Drop for Unlisted Senders Everywhere (`FR-006`)**: Update `ChatCommandService.handle_message` (`commands.py`) so unlisted senders return `should_reply=False, text=""` in **both** 1-on-1 DMs and shared groups/IRC channels (recording the `denied` audit log entry without replying), while keeping `"Permission denied"` replies for allowlisted senders lacking role/domain permissions.
4. **Scoped Admin `/retry` Command (`FR-007`)**: Upgrade `ChatCommandService._cmd_retry` (`commands.py`) to accept `args`: bare `/retry` lists retryable failed/stalled download queue items and failed notification deliveries with short IDs; `/retry queue <id|all>` retries failed imports or blocklists failed releases and queues replacement searches via `DownloadOrchestrationService`; `/retry notifications <id|all>` re-queues failed notification deliveries via `NotificationService`.
5. **Tests & Documentation (`Constitution Principles VII & VIII`)**: Add/update unit, contract, and integration tests covering all four code deltas above, and update `docs/plugins/notifications/{telegram,whatsapp,irc}.md` accordingly.

**Structure Decision**: Extends Media Harvester's existing monolithic Python backend (`src/media_harvester/core/`) and React/TypeScript SPA (`frontend/src/`) with a cohesive `core/chatops/` subsystem paired with standard `NotificationPlugin` implementations under `core/notifications/plugins/chatops.py`—preserving zero frontend plugin-form duplication and clean separation between transport plugins and shared command orchestration.

---

## Complexity Tracking

No Constitution Check violations exist; no exceptions require tracking.
