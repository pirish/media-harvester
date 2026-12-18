# Implementation Plan: Telegram, WhatsApp & IRC Interactive Notification Plugins

**Branch**: `013-telegram-whatsapp-chatops` | **Date**: 2026-12-17 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/013-telegram-whatsapp-chatops/spec.md`

## Summary

Deliver built-in **Telegram** (`notifications.telegram`), **WhatsApp** (`notifications.whatsapp`), and **IRC** (`notifications.irc`) plugins dogfooding Media Harvester's `NotificationPlugin` contract for outbound lifecycle alerts AND a shared, platform-agnostic **ChatOps Command Engine** (`core/chatops/`) enabling secure off-network two-way commands (`/help`, `/status`, `/health`, `/queue`, `/wanted`, `/calendar`, `/search`, `/add`, `/cancel`, `/rss`, `/missing`, `/sync`, `/retry`).

- **Telegram**: Outbound long-polling (`getUpdates`) by default for zero-port-forwarding off-network control (guarded by a SQL worker lease in split `web`/`worker` deployments), plus optional authenticated webhook mode (`X-Telegram-Bot-Api-Secret-Token`) and interactive inline keyboard buttons on `/search` results.
- **WhatsApp**: Dual-mode plugin selectable via configuration — official **Meta WhatsApp Cloud API** (with `GET` verify-token handshake and `X-Hub-Signature-256` HMAC verification) AND **Self-Hosted HTTP Bridge** mode with built-in selectable presets for **WAHA**, **Evolution API**, and **Generic JSON Bridge**.
- **IRC**: Native zero-dependency `asyncio` + `ssl` IRC/IRCv3 client (`use_tls=True` default, port `6697`) supporting server `PASS`, SASL PLAIN (`CAP REQ :sasl account-tag message-tags`), NickServ `IDENTIFY`, auto-joined channels (with keys), nick-collision recovery, outbound line-rate flood pacing (UTF-8 <= 400-byte splitting + CRLF injection hardening), configurable command prefix (default `!`) + bot-nick addressing + raw `/`, and persistent worker-leased bot sessions (`IrcBotService`) for zero-port-forwarding off-network control.
- **Security & Isolation**: Role-mapped sender allowlist (`admin` / `curator` / `readonly` + optional `allowed_media_types`) supporting Telegram user IDs, normalized WhatsApp E.164 phone numbers, and IRC verified accounts (`account:<name>`) / `nick!user@host` hostmasks (plus opt-in private-network bare-nick matching); per-sender authorization even inside group chats & IRC channels (silently ignoring non-command chatter); strict enabled-domain enforcement; update deduplication; sliding-window rate limiting; immutable secret-redacted command audit logs; and Shared Config Sync compatibility.

---

## Technical Context

**Language/Version**: Python 3.12+ (backend, strict `mypy` & `ruff`); TypeScript 5.x + React 18 + Vite 6 (frontend)

**Primary Dependencies**: FastAPI, SQLAlchemy 2.x (async), Alembic, Pydantic v2, `httpx.AsyncClient`, Python stdlib `asyncio` + `ssl` (zero new runtime dependencies required — Telegram Bot API, Meta WhatsApp Cloud API, WAHA/Evolution/Generic Bridges, and IRC/IRCv3 are pure async HTTPS/TLS protocols)

**Storage**: SQLite (WAL mode) default + PostgreSQL 16+ (with `db_schema` isolation); core Alembic migration `0008_chatops_messaging` revising `0007_fleet_federation_and_sync`

**Testing**: `pytest` + `pytest-asyncio` + `httpx.MockTransport` + in-memory async IRC server fake (unit, plugin contract compliance via `assert_plugin_contract_compliance`, and async ASGI integration tests), Vitest + React Testing Library (frontend)

**Target Platform**: Linux server / Docker containers / Kubernetes (Helm chart); off-network Telegram, WhatsApp, and IRC clients

**Project Type**: Full-stack web service (Python FastAPI backend + React/TypeScript SPA frontend) with plugin architecture

**Performance Goals**: Interactive commands respond in `< 5s` under normal network conditions (`SC-002`); non-blocking async I/O on event loop; burst notification coalescing and IRC line-rate pacing prevent flooding

**Constraints**: Zero inbound firewall ports required for Telegram polling and IRC persistent bots (`SC-003`); 4,096-character mobile limit + 400-byte IRC line splitting + CRLF sanitization (`FR-014`, `FR-015`); zero raw secrets in logs/responses/chat (`SC-007`); strictly non-destructive chat command surface

**Scale/Scope**: Single-domain, multi-domain, and horizontally scaled multi-worker fleets (`chat_poller_states` distributed SQL lease prevents duplicate Telegram pollers and duplicate IRC bot connections across worker replicas)

---

## Constitution Check

*GATE: Evaluated before Phase 0 research and re-verified after Phase 1 design.*

| Principle | Status | Verification & Design Evidence |
| :--- | :---: | :--- |
| **I. Strict Download Delegation (Zero Direct Transfers)** | **PASS** | `/add` (with immediate background search), `/rss`, `/missing`, and `/retry` strictly invoke Media Harvester's existing indexer/decision/download-client delegation services. Zero BitTorrent or NNTP transfers are performed. |
| **II. Strict File-Organization Boundary** | **PASS** | Telegram, WhatsApp, and IRC plugins only send/receive chat messages and invoke existing read-only/monitored domain APIs. Zero sidecar files, zero tag mutations, and zero downstream media server DB access. |
| **III. Composable Instance Isolation & Scalability** | **PASS** | `ChatCommandService` builds domain adapters dynamically **only** for enabled domains present on `app.state`. Disabled domains never appear in `/help`, return clean rejections if targeted, and allocate zero domain resources (`SC-006`). Multi-worker Telegram polling and IRC persistent bot sessions are lease-guarded via `chat_poller_states`. |
| **IV. Dedicated Domain Interfaces & Isolated Settings** | **PASS** | `/search` and `/add` respect each domain's own metadata providers, default root folder, and default quality profile; no cross-media settings coupling is introduced. |
| **V. Plugin-First Extensibility & Fault Isolation** | **PASS** | `TelegramNotificationPlugin`, `WhatsAppNotificationPlugin`, and `IrcNotificationPlugin` subclass `NotificationPlugin` using declarative `PluginConfigSchema` + `x-ui` (`visible_when` for `provider_mode`, `command_transport`, `auth_method`, `use_tls`), render dynamically in `DynamicPluginForm` with zero hardcoded per-plugin frontend forms, run under `PluginExecutionGuard`, and pass `assert_plugin_contract_compliance`. |
| **VI. Non-Destructive, Deterministic Library File Operations** | **PASS** | Destructive file/library deletion commands are explicitly excluded from ChatOps (`FR-007`). `/add` detects existing items to prevent duplicates. |
| **VII. Pythonic Async-First Core, Strong Typing & Contract-First Testing** | **PASS** | 100% async `httpx` and `asyncio` TLS I/O, strict `mypy` + `ruff`, Pydantic v2 REST contracts under `/api/v1/chatops/*`, plus dedicated unit, mocked-HTTP/mocked-IRC plugin contract, async ASGI E2E, and Vitest tests. |

**Gate Result**: **7/7 PASS** (pre-research & post-design; zero constitution exceptions required).

---

## Project Structure

### Documentation (this feature)

```text
specs/013-telegram-whatsapp-chatops/
├── plan.md                      # This file (/speckit-plan output)
├── research.md                  # Phase 0 architectural & protocol decisions (Telegram, WhatsApp, IRC)
├── data-model.md                # Phase 1 ORM models, migration 0008, Telegram/WhatsApp/IRC & instance config schemas
├── quickstart.md                # Phase 1 automated & manual validation guide
├── contracts/
│   └── chatops-api.md           # Phase 1 REST API, webhook verification, and shared command grammar contracts
├── checklists/
│   └── requirements.md          # Spec quality checklist (16/16 PASS)
└── tasks.md                     # Phase 2 output (/speckit-tasks — not created by /speckit-plan)
```

### Source Code (repository root)

```text
src/media_harvester/
├── core/
│   ├── config.py                                         # Add chatops_* rate-limit, TTL, poll timeout & audit retention settings
│   ├── app.py                                            # Wire ChatOps services, TelegramPollingService & IrcBotService lifespan, & Prometheus metric
│   ├── api/
│   │   └── router.py                                     # Mount /api/v1/chatops/* router
│   ├── db/
│   │   ├── models.py                                     # Add ChatAuthorizedSender, ChatPendingInteraction, ChatProcessedUpdate, ChatCommandAuditLog, ChatPollerState
│   │   └── migrations/versions/
│   │       └── 0008_chatops_messaging.py                 # Core Alembic migration (SQLite WAL + PostgreSQL db_schema)
│   ├── plugins/
│   │   └── builtins.py                                   # Register TelegramNotificationPlugin, WhatsAppNotificationPlugin, & IrcNotificationPlugin
│   ├── notifications/
│   │   └── plugins/
│   │       ├── __init__.py                               # Export Telegram, WhatsApp, & IRC notification plugins
│   │       └── chatops.py                                # TelegramNotificationPlugin, WhatsAppNotificationPlugin (Cloud API + WAHA/Evolution/Generic), & IrcNotificationPlugin
│   ├── chatops/
│   │   ├── __init__.py                                   # Package exports
│   │   ├── models.py                                     # Pydantic DTOs (InboundChatMessage, ChatCommandReply, AuthorizedChatSenderDTO, AuditDTO, StatusDTO)
│   │   ├── adapters.py                                   # Enabled-domain adapters (movies, audiobooks, tv, music, books) for search/add/wanted/calendar/missing
│   │   ├── commands.py                                   # Shared ChatCommandService (parser, IRC prefix/nick-addressing, allowlist authz, group/channel filter, rate limiter, dedup, dispatcher, formatter)
│   │   ├── irc_client.py                                 # Zero-dependency asyncio/TLS IRC & IRCv3 client (CAP, SASL PLAIN, NickServ, flood pacing, 400B line splitting, CRLF sanitization, injectable IrcStreamFactory)
│   │   ├── irc_bot.py                                    # Supervised lease-guarded persistent IrcBotService (multi-worker safe, reconnect backoff, active-session resolver hook for IrcNotificationPlugin)
│   │   ├── poller.py                                     # TelegramPollingService (lease-guarded getUpdates loop + backoff)
│   │   ├── service.py                                    # ChatOpsManagementService (CRUD senders, audit queries, webhook verification & dispatch)
│   │   └── router.py                                     # /api/v1/chatops/{senders,audit,status,webhooks/telegram/{id},webhooks/whatsapp/{id}}
│   └── observability/
│       └── metrics.py                                    # Add media_harvester_chatops_commands_total counter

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
├── telegram.md                                           # Dedicated Telegram plugin configuration guide
├── whatsapp.md                                           # Dedicated WhatsApp plugin configuration guide
└── irc.md                                                # Dedicated IRC plugin configuration guide (+ README.md & docs/plugins/README.md links)

tests/
├── unit/
│   └── test_chatops_commands.py                          # Command grammar, IRC prefix/nick-addressing, RBAC, IRC account/hostmask auth, group/channel silence, dedup, rate limiting, truncation/splitting
├── contract/
│   └── test_chatops_plugins.py                           # assert_plugin_contract_compliance for Telegram, WhatsApp (Cloud API + WAHA/Evolution/Generic), & IRC (TLS/SASL/NickServ)
└── integration/
    └── test_chatops_e2e.py                               # Full async ASGI E2E (Telegram polling lease, IRC persistent bot lease + flood pacing, webhooks + HMAC, /search -> /add, multi-domain, disabled domain, shared sync, 0008 migration)
```

**Structure Decision**: Extends Media Harvester's existing monolithic Python backend (`src/media_harvester/core/`) and React/TypeScript SPA (`frontend/src/`) with a cohesive `core/chatops/` subsystem (including the zero-dependency `asyncio`/TLS IRC client & bot supervisor) paired with standard `NotificationPlugin` implementations under `core/notifications/plugins/chatops.py`—preserving zero frontend plugin-form duplication and clean separation between transport plugins and shared command orchestration.

---

## Complexity Tracking

No Constitution Check violations exist; no exceptions require tracking.
