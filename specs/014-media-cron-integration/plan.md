# Implementation Plan: Media-Cron Delegated Processing & Ad-Hoc Integration

**Branch**: `014-media-cron-integration` | **Date**: 2026-12-23 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/014-media-cron-integration/spec.md` (incorporating `Session 2026-12-23` clarifications) and shared protocol contract [contracts/media-cron-integration-api.md](contracts/media-cron-integration-api.md)

## Summary

Integrate **Media Harvester** (authoritative brain, catalog, decision engine, naming templates, and centralized notifications) with **Media-Cron** (optional delegated post-download execution engine and ad-hoc media feeder) while preserving 100% standalone independence when Media-Cron is absent or disabled:

- **Per-Domain Delegation Opt-In**: Extend `ImportSettings` (`execution_mode="builtin" | "media_cron"`, default `"builtin"`, plus `media_cron_options_json` including `auto_add_untracked_adhoc=False`) via Alembic migration `0009_media_cron_integration`. Intercept completed downloads at the top of `ImportPipelineService.handle_completed_download(..., force_builtin=False)` so all 5 domains (`movies`, `audiobooks`, `tv`, `music`, `books`) cleanly support per-domain delegation and seamless built-in fallback.
- **Durable Hybrid Job Queue & Atomic Leasing**: Add `core/integrations/media_cron/` exposing `/api/v1/integrations/media-cron/*` (`X-Integration-Protocol: 1`), backed by `delegated_import_jobs`, `registered_integration_workers`, `ad_hoc_intake_submissions`, and `external_review_items`. Emit unified `import_download` jobs in v1 (reserving `post_process` and `relocate_seed`), enforce single-owner atomic leasing (`SKIP LOCKED` on PostgreSQL, CAS on SQLite) with fencing `lease_token` validation and idempotent callback replay, and exchange all paths strictly in Media Harvester's canonical local path namespace (Media-Cron owns local container mount prefix translation).
- **Optional Signed Push Trigger Plugin**: Add `"on_delegated_job_ready"` to `NotificationTrigger` and implement built-in `MediaCronPushNotificationPlugin` (`notifications.media_cron`) supporting HMAC-SHA256 signed HTTP webhook wake-ups (`webhook`) and admin-only, `HARVESTER_ALLOW_CUSTOM_SCRIPTS=true`-gated co-located CLI triggers (`local_cli`), rendered dynamically via `DynamicPluginForm` and reconcilable via `shared-infra.yaml`.
- **Deconfliction, Ad-Hoc Intake & Unified Triage**: Provide domain-scoped `/managed-downloads` snapshots for torrent/directory deconfliction; accept idempotent `/adhoc-intake` submissions (`staged_for_import` and `already_organized`, routing untracked items to Manual Import by default with per-domain opt-in unmonitored auto-add); persist `/review-events` escalations with `on_manual_interaction_required` alerts; run background `core.media_cron_lease_reaper` + `media_cron.worker_health` checks; and support Principle-II-safe built-in fallback recording skipped Media-Cron-only directives in History.
- **RBAC, Admin UI & Documentation**: Reuse Media Harvester's `X-Api-Key` / RBAC roles (`curator`+ domain-scoped for worker runtime endpoints; `admin` for management, retry/fallback, and settings); add `<MediaCronIntegrationPanel />` in Settings and domain import-settings controls; and ship complete operator and plugin documentation (`docs/integrations/media-cron.md`, `docs/plugins/notifications/media-cron.md`).

---

## Technical Context

**Language/Version**: Python 3.12+ (backend, strict `mypy` & `ruff`); TypeScript 5.x + React 18 + Vite 6 (frontend)

**Primary Dependencies**: FastAPI, SQLAlchemy 2.x (async), Alembic, Pydantic v2, `httpx.AsyncClient`, Python stdlib `asyncio`, `hmac`, `hashlib` (zero new runtime dependencies required)

**Storage**: SQLite (WAL mode) default + PostgreSQL 16+ (with `db_schema` isolation); core Alembic migration `0009_media_cron_integration` revising `0008_chatops_messaging`

**Testing**: `pytest` + `pytest-asyncio` + `httpx.MockTransport` (unit, plugin contract compliance via `assert_plugin_contract_compliance`, and async ASGI E2E integration tests including concurrent claim races, lease expiry reaping, and SQLite + optional PostgreSQL `0009` migration), Vitest + React Testing Library (frontend)

**Target Platform**: Linux server / Docker containers / Kubernetes (Helm chart), supporting standalone, co-located, multi-container, multi-instance fleet, and split `web`/`worker` topologies

**Project Type**: Full-stack web service (Python FastAPI backend + React/TypeScript SPA frontend) with versioned plugin architecture

**Performance Goals**: Push wake-up dispatches within `< 5s` of download completion (`SC-003`); review escalations surface and trigger notifications within `< 15s` (`SC-006`); non-blocking async I/O with filesystem checks offloaded to `asyncio.to_thread`

**Constraints**: 100% standalone independence with zero runtime dependency on Media-Cron (`FR-001`, `SC-001`); zero sidecar writes, tag mutations, or format conversions inside Media Harvester (Constitution Principle II); canonical Harvester local path namespace with strict traversal/root-folder containment checks (`FR-008`, `FR-018`); zero raw secrets in logs/API responses; strict disabled-domain isolation (`SC-007`)

**Scale/Scope**: Single-domain, multi-domain, multi-worker concurrent claiming, and horizontally scaled split `web`/`worker` fleets

---

## Constitution Check

*GATE: Evaluated before Phase 0 research and re-verified post-Phase 1 design.*

| Principle | Status | Verification & Design Evidence |
| :--- | :---: | :--- |
| **I. Strict Download Delegation (Zero Direct Transfers)** | **PASS** | Media Harvester continues delegating all torrent/Usenet downloads strictly to external download clients; Media-Cron only performs post-download local/network file processing and optional client relocation when explicitly delegated. |
| **II. Strict File-Organization Boundary** | **PASS** | Media Harvester performs strictly read-only verification on files reported by Media-Cron completion/ad-hoc callbacks (including converted formats like `.epub`) and never writes sidecars, converts formats, or mutates tags itself. Built-in fallback strictly skips Media-Cron-only directives (conversion, OPF/UDC tagging, torrent relocation) and logs skipped directives in History (`FR-011`). |
| **III. Composable Instance Isolation & Scalability** | **PASS** | Integration adapters are instantiated strictly for boot-enabled domains (`enabled_media_types_tuple`). Requests targeting disabled domains return `404 Not Found` before touching disabled modules (`FR-017`, `SC-007`). Atomic SQL leasing (`SKIP LOCKED` / CAS) and singleton `core.media_cron_lease_reaper` work cleanly across split `web`/`worker` and multi-instance fleets. |
| **IV. Dedicated Domain Interfaces & Isolated Settings** | **PASS** | `execution_mode` and `media_cron_options` are stored and managed per media domain under `/api/v1/{media_type}/import-settings` (e.g., `ebook_convert_epub`/`ebook_inject_opf_udc` honored only on `books`; `auto_add_untracked_adhoc` configured independently per domain). |
| **V. Plugin-First Extensibility & Fault Isolation** | **PASS** | Optional push trigger `MediaCronPushNotificationPlugin` (`notifications.media_cron`) subclasses `NotificationPlugin` using declarative `PluginConfigSchema` + `x-ui.visible_when`, renders dynamically in `DynamicPluginForm` with zero hardcoded frontend forms, runs under `PluginExecutionGuard` with timeouts/circuit breakers, reconciles via `shared-infra.yaml`, and passes `assert_plugin_contract_compliance`. |
| **VI. Non-Destructive, Deterministic Library File Operations** | **PASS** | Delegated jobs carry explicit `preserve_seeding`, upgrade existing-file lists, and `recycle_bin_path` directives; completion callbacks record recycled paths in immutable History; built-in fallback preserves standard non-destructive hardlink/recycle-bin semantics; stale leases and replayed callbacks cannot overwrite or duplicate library files (`SC-004`). |
| **VII. Pythonic Async-First Core, Strong Typing & Contract-First Testing** | **PASS** | 100% async FastAPI + SQLAlchemy 2.x + `httpx` with `asyncio.to_thread` for filesystem checks, strict `mypy` + `ruff`, Pydantic v2 OpenAPI 3.1 schemas under `/api/v1/integrations/media-cron/*`, plus unit, plugin contract, async ASGI E2E, and Vitest tests. |
| **VIII. Documentation Required** | **PASS** | Ships dedicated operator integration guide (`docs/integrations/media-cron.md`), plugin configuration reference (`docs/plugins/notifications/media-cron.md`), and updated links in `docs/plugins/README.md` and `README.md`. |

**Gate Result**: **8/8 PASS** (pre-research & post-design; zero constitution exceptions required).

---

## Project Structure

### Documentation (this feature)

```text
specs/014-media-cron-integration/
├── plan.md                                      # This file (/speckit-plan output)
├── research.md                                  # Phase 0 architectural & protocol decisions
├── data-model.md                                # Phase 1 ORM models, migration 0009, plugin & instance config schemas
├── quickstart.md                                # Phase 1 automated & manual validation guide
├── contracts/
│   └── media-cron-integration-api.md            # Phase 1 shared Media Harvester <-> Media-Cron HTTP & webhook contract
├── checklists/
│   └── requirements.md                          # Spec quality checklist (16/16 PASS)
└── tasks.md                                     # Phase 2 output (/speckit-tasks — not created by /speckit-plan)
```

### Source Code (repository root)

```text
src/media_harvester/
├── core/
│   ├── config.py                                         # Add media_cron_* staleness, lease, reaper & retention settings
│   ├── app.py                                            # Wire MediaCronIntegrationService, delegation hook, health check, lease reaper task & Prometheus metrics
│   ├── api/
│   │   └── router.py                                     # Mount /api/v1/integrations/media-cron/* router
│   ├── db/
│   │   ├── models.py                                     # Extend ImportSettings; add DelegatedImportJob, RegisteredIntegrationWorker, AdHocIntakeSubmission, ExternalReviewItem
│   │   └── migrations/versions/
│   │       └── 0009_media_cron_integration.py            # Core Alembic migration revising 0008_chatops_messaging (SQLite WAL + PostgreSQL db_schema)
│   ├── plugins/
│   │   ├── contracts.py                                  # Add "on_delegated_job_ready" to NotificationTrigger
│   │   └── builtins.py                                   # Register MediaCronPushNotificationPlugin
│   ├── notifications/
│   │   ├── models.py                                     # Support "on_delegated_job_ready" trigger
│   │   ├── service.py                                    # Enforce admin + allow_custom_scripts guard when notifications.media_cron uses transport="local_cli"
│   │   └── plugins/
│   │       ├── __init__.py                               # Export MediaCronPushNotificationPlugin
│   │       └── media_cron.py                             # MediaCronPushConfig & MediaCronPushNotificationPlugin (HMAC webhook + opt-in local_cli)
│   ├── fleet/
│   │   └── sync.py                                       # Guard notifications.media_cron local_cli during Shared Config Sync when allow_custom_scripts=False
│   ├── importing/
│   │   ├── models.py                                     # Extend ImportSettingsDTO with execution_mode & MediaCronOptionsDTO
│   │   └── service.py                                    # Add delegation hook interception & force_builtin fallback support in handle_completed_download
│   ├── integrations/
│   │   ├── __init__.py                                   # Package exports
│   │   └── media_cron/
│   │       ├── __init__.py                               # Package exports
│   │       ├── models.py                                 # Pydantic v2 API request/response schemas (Handshake, Heartbeat, Deconfliction, Claim, Complete, Fail, AdHoc, Review, Admin Status)
│   │       ├── paths.py                                  # Canonical local path validation, traversal blocking & root-folder containment checks
│   │       ├── adapters.py                               # Enabled-domain delegation adapters (metadata/path extraction, read-only file registration, ad-hoc match + opt-in unmonitored auto-add)
│   │       ├── service.py                                # MediaCronIntegrationService (enqueue, atomic claim, lease fencing, complete/fail callbacks, ad-hoc intake, review triage, reaper, built-in fallback)
│   │       ├── health.py                                 # media_cron.worker_health check (silent ok when unused; warning when delegated domain lacks healthy worker)
│   │       └── router.py                                 # /api/v1/integrations/media-cron/* FastAPI router (X-Integration-Protocol: 1 + curator/admin RBAC)
│   └── observability/
│       └── metrics.py                                    # Add media_harvester_media_cron_jobs_total & media_harvester_media_cron_adhoc_total counters
└── media/
    └── _scaffold.py                                      # Expose execution_mode & media_cron_options on GET/PUT /api/v1/{media_type}/import-settings

frontend/src/
├── api/
│   └── mediaCron.ts                                      # Typed client for /api/v1/integrations/media-cron/* admin endpoints
├── components/
│   ├── MediaCronIntegrationPanel.tsx                     # Admin panel: connected workers, delegated jobs (Retry / Fallback), external review triage (Dismiss)
│   └── ImportPipelinePanel.tsx                           # Extend per-domain import settings UI with execution_mode & Media-Cron options
├── pages/
│   └── SettingsPage.tsx                                  # Mount <MediaCronIntegrationPanel /> in Settings
└── __tests__/
    └── MediaCronIntegrationPanel.test.tsx                # Vitest + RTL tests for worker status, job retry/fallback, and external review triage UI

docs/
├── integrations/
│   └── media-cron.md                                     # Operator architecture & setup guide (hybrid pull/push, path mapping, deconfliction, ad-hoc, fallback)
└── plugins/
    ├── README.md                                         # Link notifications.media_cron in built-in plugin catalog
    └── notifications/
        └── media-cron.md                                 # Dedicated Media-Cron Push Trigger plugin configuration reference (+ README.md link)

tests/
├── unit/
│   └── test_media_cron_integration.py                    # Path containment/traversal, protocol version 426, lease fencing, idempotency, backoff/reaper, Principle-II fallback directives, RBAC matrix
├── contract/
│   └── test_media_cron_plugin.py                         # assert_plugin_contract_compliance for notifications.media_cron (HMAC webhook signature + local_cli security gate + secret redaction)
└── integration/
    └── test_media_cron_e2e.py                            # Full async ASGI E2E (standalone zero-regression, delegated import lifecycle, concurrent claim race, push trigger + failure resilience, deconfliction snapshot, ad-hoc staged/already_organized/auto-add, review escalation, disabled domain 404, SQLite + optional PostgreSQL 0009 migration)
```

**Structure Decision**: Extends Media Harvester's existing monolithic Python backend (`src/media_harvester/core/`) and React/TypeScript SPA (`frontend/src/`) with a cohesive `core/integrations/media_cron/` package paired with a standard `NotificationPlugin` under `core/notifications/plugins/media_cron.py`, reusing existing `ImportSettings`, `ImportPipelineService`, `NotificationService`, `HealthService`, `TaskRunner`, `EventBus`, and `SharedConfigSyncService` foundations with zero duplicate infrastructure.

---

## Complexity Tracking

No Constitution Check violations exist; no exceptions require tracking.
