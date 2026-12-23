---

description: "Actionable, dependency-ordered implementation tasks for Feature 013: Telegram, WhatsApp & IRC Interactive Notification Plugins"
---

# Tasks: Telegram, WhatsApp & IRC Interactive Notification Plugins (`013-telegram-whatsapp-chatops`)

**Input**: Design documents from `/specs/013-telegram-whatsapp-chatops/`
**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/chatops-api.md](contracts/chatops-api.md), [quickstart.md](quickstart.md)

**Tests**: Explicitly required by Constitution Principle VII and `spec.md` (`SC-001`–`SC-007`) — includes unit tests for command parsing/RBAC/IRC auth/dedup/rate-limiting/splitting, contract tests (`assert_plugin_contract_compliance` + mocked HTTP/IRC fixtures) for all 3 plugins, async ASGI E2E integration tests, and Vitest frontend tests.

**Organization**: Tasks are grouped by User Story (`US1`–`US5`) in priority order so each slice can be implemented and validated independently.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: User story label (`[US1]`–`[US5]`) — omitted for Setup, Foundational, and Polish phases
- Exact file paths included in every task description

---

## Phase 1: Setup (Configuration & Metrics)

**Purpose**: Extend `InstanceConfig` with ChatOps tuning knobs and wire Prometheus command telemetry.

- [X] T001 Add ChatOps runtime settings (`chatops_rate_limit_requests`, `chatops_rate_limit_window_seconds`, `chatops_interaction_ttl_seconds`, `chatops_telegram_poll_timeout_seconds`, `chatops_audit_retention_days`) to `InstanceConfig` in `src/media_harvester/core/config.py`
- [X] T002 [P] Add `media_harvester_chatops_commands_total` Prometheus counter (labeled by `instance_id`, `platform`, `command`, `status`) and `chatops.command.*` EventBus listener handling in `src/media_harvester/core/observability/metrics.py`

---

## Phase 2: Foundational (Persistence, DTOs, Async IRC Client & Domain Adapters)

**Purpose**: Establish core ChatOps persistence tables (`0008_chatops_messaging`), typed Pydantic DTOs, the zero-dependency `asyncio`/TLS IRC protocol client, and enabled-domain adapters before user story implementation begins.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [X] T003 Add `ChatAuthorizedSender`, `ChatPendingInteraction`, `ChatProcessedUpdate`, `ChatCommandAuditLog`, and `ChatPollerState` (including `platform` column distinguishing `telegram` vs `irc` leases) SQLAlchemy 2.x ORM models to `src/media_harvester/core/db/models.py`
- [X] T004 Create core Alembic migration `0008_chatops_messaging` (revising `0007_fleet_federation_and_sync`, including `chat_poller_states.platform`, compatible with SQLite WAL and PostgreSQL 16+ with `db_schema` isolation) in `src/media_harvester/core/db/migrations/versions/0008_chatops_messaging.py`
- [X] T005 [P] Define Pydantic v2 ChatOps DTOs and identity normalization helpers (`ChatPlatform`, `InboundChatMessage`, `ChatInlineButton`, `ChatCommandReply`, `AuthorizedChatSenderCreate`, `AuthorizedChatSenderUpdate`, `AuthorizedChatSenderDTO`, `ChatCommandAuditDTO`, `ChatOpsInstanceStatusDTO`, `ChatOpsStatusDTO`, Telegram/WhatsApp E.164/IRC normalizers) in `src/media_harvester/core/chatops/models.py` and export package symbols in `src/media_harvester/core/chatops/__init__.py`
- [X] T006 [P] Implement zero-dependency async TCP/TLS IRC & IRCv3 protocol client (`IrcConnectionConfig`, `IrcMessage`, `IrcClient`, injectable `IrcStreamFactory`, `CAP LS/REQ sasl account-tag message-tags`, SASL PLAIN, NickServ `IDENTIFY`, `433` nick fallback, channel auto-join with keys, `PING`/`PONG`, UTF-8 <= 400-byte line splitting, CRLF injection sanitization, and flood pacing) in `src/media_harvester/core/chatops/irc_client.py`
- [X] T007 [P] Implement enabled-domain ChatOps adapters (`DomainChatAdapter`, `build_enabled_domain_adapters` covering `movies`, `audiobooks`, `tv`, `music`, `books` strictly when enabled on `app.state`, supporting metadata search, duplicate-safe add/monitor + immediate background search, wanted, calendar, and missing search) in `src/media_harvester/core/chatops/adapters.py`

**Checkpoint**: Database schema, DTOs, async IRC client, and enabled-domain adapters are ready for independent user story implementation.

---

## Phase 3: User Story 1 - Receive Off-Network Lifecycle Notifications on Telegram, WhatsApp, and IRC (Priority: P1) 🎯 MVP

**Goal**: Deliver built-in `notifications.telegram`, `notifications.whatsapp` (dual-mode Meta Cloud API + WAHA/Evolution/Generic Bridge), and `notifications.irc` (TLS/SASL/NickServ/flood-paced) `NotificationPlugin` implementations with declarative UI schemas, secret encryption/redaction, burst coalescing, retries, Shared Config Sync compatibility, and dedicated plugin configuration guides.

**Independent Test**: Configure Telegram, WhatsApp, and IRC notification targets via `/api/v1/notifications/targets`, run connectivity tests (`test-draft` & `test`), fire multi-file import/failure/health events, and verify formatted coalesced messages, secret redaction, and `assert_plugin_contract_compliance` pass across all three plugins.

### Contract Tests for User Story 1 ⚠️

- [X] T008 [P] [US1] Write contract compliance and protocol tests (`assert_plugin_contract_compliance`, mocked HTTP fixtures for Telegram Bot API, WhatsApp Meta Cloud API + WAHA + Evolution API + Generic JSON Bridge, and an in-memory async IRC server fake verifying TLS/SASL PLAIN/NickServ/400-byte line splitting/CRLF sanitization/redaction) in `tests/contract/test_chatops_plugins.py`

### Implementation & Documentation for User Story 1

- [X] T009 [US1] Implement `TelegramConfig` + `TelegramNotificationPlugin` (`notifications.telegram`), `WhatsAppConfig` + `WhatsAppNotificationPlugin` (`notifications.whatsapp` dual-mode `cloud_api` + `bridge` with `waha`/`evolution`/`generic` presets, coercing blank hidden `DynamicPluginForm` fields cleanly), and `IrcConfig` + `IrcNotificationPlugin` (`notifications.irc` with pluggable `IrcSessionResolver` for active-bot reuse and `IrcStreamFactory` for ephemeral/mocked connections) with `x-ui` `visible_when`, cross-field validators, secret masking, and mobile/IRC-safe formatting in `src/media_harvester/core/notifications/plugins/chatops.py` and export them in `src/media_harvester/core/notifications/plugins/__init__.py`
- [X] T010 [US1] Register `TelegramNotificationPlugin`, `WhatsAppNotificationPlugin`, and `IrcNotificationPlugin` in `BUILTIN_PLUGINS` and `BUILTIN_NOTIFICATION_PLUGIN_IDS` in `src/media_harvester/core/plugins/builtins.py`
- [X] T011 [P] [US1] Write dedicated plugin configuration guides in `docs/plugins/notifications/telegram.md`, `docs/plugins/notifications/whatsapp.md`, and `docs/plugins/notifications/irc.md`, and link all three plugins from `docs/plugins/README.md` and `README.md`

**Checkpoint**: User Story 1 delivers a complete, independently testable outbound notification MVP across Telegram, WhatsApp (Cloud API + 3 bridge presets), and IRC with dynamic UI forms and full documentation.

---

## Phase 4: User Story 2 - Execute Off-Network Monitoring & Library Commands via Telegram Slash Commands (Priority: P1)

**Goal**: Deliver the shared, platform-agnostic `ChatCommandService` (Full Common Ops Suite, role-mapped sender allowlist, per-sender group chat authorization, multi-domain `/search` fan-out, `/add` immediate background search with opt-out, deduplication, rate limiting, and audit logs) and zero-port-forwarding `TelegramPollingService` with distributed worker lease and inline keyboard support.

**Independent Test**: Enable interactive commands on a Telegram target in `polling` mode, register an authorized sender with role `curator`/`admin`, feed simulated `getUpdates` messages & inline button callbacks (both authorized and unauthorized, DM and group chat), and verify `/help`, `/status`, `/health`, `/queue`, `/wanted`, `/calendar`, `/search`, `/add`, `/rss`, `/missing`, `/sync`, `/retry`, disabled-domain blocking, and audit logging.

### Unit Tests for User Story 2 ⚠️

- [X] T012 [P] [US2] Write unit tests for command parsing (Telegram `/cmd@bot`, WhatsApp `/cmd`, IRC `!cmd` / `nick: cmd` / `/cmd`), role-mapped allowlist RBAC (`admin`/`curator`/`readonly` + `allowed_media_types`), IRC `account:<name>` / `nick!user@host` / opt-in nick matching, group/channel silence on non-command chatter, update deduplication, per-sender rate limiting, and 4,096-char truncation / 400-byte IRC line splitting in `tests/unit/test_chatops_commands.py`

### Implementation for User Story 2

- [X] T013 [US2] Implement shared `ChatCommandService` (command parser, update deduplication via `chat_processed_updates`, per-sender authorization via `chat_authorized_senders`, per-sender sliding-window rate limiter, Full Common Ops Suite `/help`, `/status`, `/health`, `/queue`, `/wanted`, `/calendar`, `/search` multi-domain top-3 fan-out, `/add` with immediate search + `--monitor-only`/setting opt-out, `/cancel`, `/rss`, `/missing`, `/sync`, `/retry`, expiring `ChatPendingInteraction` state, secret-redacted `ChatCommandAuditLog` persistence, and Telegram inline keyboard button generation) in `src/media_harvester/core/chatops/commands.py`
- [X] T014 [US2] Implement `TelegramPollingService` (distributed SQL lease in `chat_poller_states` for `process_role in {"all", "worker"}`, `getUpdates` long-polling loop, exponential reconnect backoff, `sendMessage` with inline keyboards & `answerCallbackQuery`, and persisted `last_update_id` offset) in `src/media_harvester/core/chatops/poller.py`
- [X] T015 [US2] Implement `ChatOpsManagementService` (CRUD authorized senders with normalization & 409 duplicate detection, audit log queries, runtime listener status, and Telegram webhook `X-Telegram-Bot-Api-Secret-Token` constant-time verification & dispatch) in `src/media_harvester/core/chatops/service.py`

**Checkpoint**: User Stories 1 AND 2 deliver zero-port-forwarding Telegram two-way ChatOps plus the shared command engine for all platforms.

---

## Phase 5: User Story 3 - Execute Off-Network Tasks via WhatsApp Slash Commands (Priority: P2)

**Goal**: Add cryptographically authenticated WhatsApp inbound webhook endpoints supporting Meta Cloud API (`GET` challenge + `X-Hub-Signature-256` HMAC-SHA256) and Self-Hosted HTTP Bridges (WAHA, Evolution API, and Generic JSON Bridge) plus the full `/api/v1/chatops/*` REST API router.

**Independent Test**: Post signed Meta Cloud API, WAHA, Evolution API, and Generic Bridge inbound webhook payloads to `/api/v1/chatops/webhooks/whatsapp/{instance_id}`; verify invalid signatures return `403`, `fromMe` echoes are ignored, duplicate `wamid`/message IDs are deduplicated, and authorized senders receive formatted WhatsApp replies via the shared command engine.

### Implementation for User Story 3

- [X] T016 [US3] Extend `ChatOpsManagementService` with WhatsApp webhook challenge verification (`GET` `hub.verify_token`), `X-Hub-Signature-256` HMAC-SHA256 verification (Meta Cloud API), bridge webhook secret/HMAC verification, inbound payload extractors for Meta Cloud API, WAHA, Evolution API, and Generic JSON Bridge (ignoring `fromMe` echoes), and outbound WhatsApp reply dispatch in `src/media_harvester/core/chatops/service.py`
- [X] T017 [US3] Implement `/api/v1/chatops/senders`, `/api/v1/chatops/audit`, `/api/v1/chatops/status` (admin-only) and provider-authenticated `/api/v1/chatops/webhooks/telegram/{instance_id}` & `/api/v1/chatops/webhooks/whatsapp/{instance_id}` endpoints in `src/media_harvester/core/chatops/router.py`, and mount the ChatOps router in `src/media_harvester/core/api/router.py`

**Checkpoint**: User Story 3 achieves full WhatsApp slash command parity across both Meta Cloud API and self-hosted homelab bridges.

---

## Phase 6: User Story 4 - Execute Off-Network Tasks via IRC Bot Commands (Priority: P2)

**Goal**: Deliver the lease-guarded persistent `IrcBotService` for zero-port-forwarding off-network IRC channel and DM commands (`!status`, `HarvesterBot: search Dune`, `/add 1`), sharing live persistent connections with outbound `IrcNotificationPlugin` alerts and wiring the full ChatOps lifecycle into `core/app.py`.

**Independent Test**: Connect `IrcBotService` to an in-memory async IRC server fake, authenticate via SASL PLAIN / NickServ, join `#homelab-media`, verify non-command channel chatter is ignored, authorized `account:alice` / hostmask senders execute `!status`, `!search`, and `!add 1` with paced <= 400-byte replies, and unauthorized nicks are denied and audited.

### Implementation for User Story 4

- [X] T018 [US4] Implement supervised `IrcBotService` (distributed SQL lease in `chat_poller_states` with `platform="irc"` for `process_role in {"all", "worker"}`, persistent TLS/SASL/NickServ connection lifecycle, channel & DM `PRIVMSG` dispatch through `ChatCommandService`, IRCv3 `@account` + `nick!user@host` identity extraction, flood-paced multi-line replies, `IrcSessionResolver` registration for `IrcNotificationPlugin` live-session reuse, and exponential reconnect backoff) in `src/media_harvester/core/chatops/irc_bot.py`
- [X] T019 [US4] Wire `ChatCommandService`, `ChatOpsManagementService`, `TelegramPollingService`, `IrcBotService`, `IrcNotificationPlugin` session-resolver & `IrcStreamFactory` test hook (`app.state.irc_stream_factory`), and the `core.chatops_cleanup` scheduled retention task (pruning expired interactions, processed receipts, and old audit logs) into `src/media_harvester/core/app.py`

**Checkpoint**: All three chat platforms (Telegram, WhatsApp, and IRC) operate seamlessly end-to-end with zero-port-forwarding Telegram & IRC control and shared RBAC/command logic.

---

## Phase 7: User Story 5 - Multi-Instance Fleet Awareness, Admin ChatOps UI & E2E Safety Verification (Priority: P3)

**Goal**: Deliver the admin `<ChatOpsPanel />` UI for managing Authorized Chat Senders across Telegram/WhatsApp/IRC, inspecting webhook URLs & listener health, and viewing Command Audit Logs, plus full end-to-end async ASGI integration verification covering `SC-001`–`SC-007`.

**Independent Test**: Render `<ChatOpsPanel />` in Vitest to verify sender CRUD, role/domain scoping, and audit log rendering; execute the full async ASGI E2E suite verifying multi-instance labeling, RBAC denial, rate limiting, disabled-domain blocking, Shared Config Sync reconciliation, multi-worker lease deduplication, and SQLite + optional PostgreSQL `0008_chatops_messaging` migration.

### Frontend Implementation, UI Tests & E2E Integration Tests

- [X] T020 [P] [US5] Create typed `/api/v1/chatops/*` API client in `frontend/src/api/chatops.ts`, build admin `<ChatOpsPanel />` (Authorized Senders CRUD for Telegram/WhatsApp/IRC with role & per-domain scopes, Webhook URL helper, listener status indicators, and Command Audit Log viewer) in `frontend/src/components/ChatOpsPanel.tsx`, and mount `<ChatOpsPanel />` in `frontend/src/pages/SettingsPage.tsx`
- [X] T021 [P] [US5] Write Vitest + React Testing Library tests for `<ChatOpsPanel />` (adding/toggling/deleting Telegram, WhatsApp, and IRC authorized senders, role/domain selectors, webhook URL copy display, and audit log table) in `frontend/src/__tests__/ChatOpsPanel.test.tsx`
- [X] T022 [US5] Write comprehensive async ASGI E2E integration test suite covering outbound Telegram/WhatsApp/IRC notifications & coalescing (`SC-001`), Telegram polling & webhook + inline button `/search` → `/add` + immediate auto-search (`SC-002`, `SC-003`), WhatsApp Cloud API HMAC + WAHA/Evolution/Generic webhooks & replay dedup (`SC-004`, `SC-005`), IRC TLS/SASL bot `!status`/`!search`/`!add` + channel silence + flood pacing (`SC-003`), disabled-domain blocking (`SC-006`), secret redaction (`SC-007`), Shared Config Sync reconciliation & secret masking across all 3 plugins (`notifications.telegram`, `notifications.whatsapp`, `notifications.irc`), split `web`/`worker` lease dedup, and SQLite + optional PostgreSQL `0008_chatops_messaging` migration in `tests/integration/test_chatops_e2e.py`

**Checkpoint**: All 5 User Stories are verified end-to-end across backend, plugins, migrations, frontend, and documentation.

---

## Phase 8: Polish & Full Verification Gates

**Purpose**: Pass every repository-wide lint, strict typecheck, test, build, documentation link, and Helm validation gate.

- [X] T023 Run full backend verification gates (`uv run ruff check src tests examples scripts`, `uv run mypy src tests examples`, `uv run pytest -q`) and resolve any issues
- [X] T024 Run full frontend, documentation link, and Helm verification gates (`cd frontend && npx tsc --noEmit && npm test -- --run && npm run build`, relative Markdown link + 28-plugin field-coverage validation across `README.md` & `docs/plugins/*`, and `helm lint --strict charts/media-harvester`)

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1 (Setup, `T001`–`T002`)**: Starts immediately (`T002` parallel with `T001`).
- **Phase 2 (Foundational, `T003`–`T007`)**: Depends on Phase 1; **BLOCKS** all user stories (`T005`, `T006`, `T007` run in parallel alongside `T003` -> `T004`).
- **Phase 3 (`US1`, `T008`–`T011`)**: Depends on Phase 2 (`T008` and `T011` parallelize alongside `T009` -> `T010`).
- **Phase 4 (`US2`, `T012`–`T015`)**: Depends on Phase 2 & `T009` (`T012` parallel with `T013` -> `T014`/`T015`).
- **Phase 5 (`US3`, `T016`–`T017`)**: Depends on `T009`, `T013`, `T015`.
- **Phase 6 (`US4`, `T018`–`T019`)**: Depends on `T006`, `T009`, `T013`, `T014`, `T015`, `T017`.
- **Phase 7 (`US5`, `T020`–`T022`)**: Depends on `T017`, `T019` (`T020` and `T021` parallelize cleanly with `T022`).
- **Phase 8 (Polish, `T023`–`T024`)**: Depends on all user stories completing cleanly.

### Parallel Opportunities per Phase

```bash
# Phase 2 Foundational parallel batch:
T005 (core/chatops/models.py) + T006 (core/chatops/irc_client.py) + T007 (core/chatops/adapters.py)

# Phase 3 (US1) parallel batch:
T008 (tests/contract/test_chatops_plugins.py) + T011 (docs/plugins/notifications/{telegram,whatsapp,irc}.md)

# Phase 7 (US5) parallel batch:
T020 (frontend/src/api/chatops.ts + ChatOpsPanel.tsx + SettingsPage.tsx) + T021 (ChatOpsPanel.test.tsx)
```

---

## Implementation Strategy

1. **MVP First (`Phases 1–3`, `T001`–`T011`)**: Delivers `0008_chatops_messaging`, zero-dependency async IRC client, built-in `notifications.telegram`, `notifications.whatsapp` (Cloud API + WAHA/Evolution/Generic), and `notifications.irc` notification plugins with dynamic UI forms, contract tests, and dedicated plugin docs.
2. **Off-Network Two-Way ChatOps (`Phases 4–6`, `T012`–`T019`)**: Adds the shared `ChatCommandService` (Full Common Ops Suite, role-mapped allowlist, multi-domain `/search`, immediate-search `/add`), zero-port-forwarding `TelegramPollingService`, WhatsApp dual-mode authenticated webhooks, and persistent lease-guarded `IrcBotService`.
3. **Admin UX, Fleet E2E & Verification (`Phases 7–8`, `T020`–`T024`)**: Adds `<ChatOpsPanel />`, Vitest tests, full async ASGI E2E coverage (`SC-001`–`SC-007`), and repository-wide CI verification gates.


---

## Phase 9: Convergence

- [X] T025 [CRITICAL] Update `ChatCommandService.handle_message` in `src/media_harvester/core/chatops/commands.py` so commands and Telegram inline callbacks from unlisted senders are silently dropped everywhere (1-on-1 DMs, group chats, and IRC channels: `should_reply=False`, empty text, no disclosure toast, immutable `denied` audit log entry) while preserving `"Permission denied"` replies for allowlisted senders lacking role or domain permissions per FR-006, US2/AC5 (contradicts)
- [X] T026 Add optional Meta Cloud API Message Template settings (`notification_template_name`, `notification_template_language`, `notification_template_parameters` with placeholder validation and `x-ui.visible_when` metadata) to `WhatsAppConfig` and render Meta `type="template"` payloads in `WhatsAppNotificationPlugin.send_event` and `test_connection` when configured (keeping free-form text for interactive replies and Self-Hosted Bridge mode) in `src/media_harvester/core/notifications/plugins/chatops.py` per FR-004 (missing)
- [X] T027 Update `_BooksChatAdapter.add_candidate` in `src/media_harvester/core/chatops/adapters.py` to explicitly set `monitor_policy="specific_book"` and trigger `search_book(book_id)` instead of `search_author` so `/add` monitors and searches only the selected book per FR-007, Constitution IV (contradicts)
- [X] T028 Update `_MusicChatAdapter` in `src/media_harvester/core/chatops/adapters.py` to search both artists and albums, label candidate entity types in `provider_payload`, and when adding an album candidate add/update the parent artist with `monitor_policy="none"` and `target_release_group_mbid` followed by `auto_search_album` (preserving artist-level monitoring and `search_artist_missing` for artist candidates) per FR-007, Constitution IV (partial)
- [X] T029 Upgrade `ChatCommandService._cmd_retry` and `/help` text in `src/media_harvester/core/chatops/commands.py` to support bare `/retry` read-only preview of retryable failed/stalled queue items and failed notification deliveries with short IDs, `/retry queue <id|all>` (retrying failed imports or blocklisting failed releases and queueing replacement searches via `DownloadOrchestrationService.remove_queue_item`), and `/retry notifications <id|all>` (re-queuing failed deliveries via `NotificationService.list_deliveries` and `retry_delivery` / `process_due_retries`) per FR-007 (partial)
- [X] T030 Update and expand automated tests in `tests/unit/test_chatops_commands.py`, `tests/contract/test_chatops_plugins.py`, and `tests/integration/test_chatops_e2e.py` covering silent unlisted-sender drop across DMs and groups/channels, WhatsApp Cloud API Message Template validation and payload rendering, Music album-vs-artist and Books single-book `/add` granularity, and `/retry` preview + `/retry queue <id|all>` + `/retry notifications <id|all>`, then pass full `ruff`, `mypy`, and `pytest` verification gates per Constitution VII (partial)
- [X] T031 Update `docs/plugins/notifications/whatsapp.md`, `docs/plugins/notifications/telegram.md`, and `docs/plugins/notifications/irc.md` to document Meta Cloud API Message Template settings (`notification_template_name`, `notification_template_language`, `notification_template_parameters`) and 24-hour window behavior, silent unlisted-sender rejection, domain-natural `/add` granularity, and `/retry queue|notifications` subcommands, verifying plugin field-coverage and Markdown link checks pass per Constitution VIII (partial)
