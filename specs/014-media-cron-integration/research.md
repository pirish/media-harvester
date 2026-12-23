# Research & Technical Decisions: Media-Cron Delegated Processing & Ad-Hoc Integration (`014-media-cron-integration`)

**Date**: 2026-12-23 | **Spec**: [spec.md](spec.md) | **Contract**: [contracts/media-cron-integration-api.md](contracts/media-cron-integration-api.md)

---

## 1. Zero-Coupling Interception & Standalone Independence (`FR-001`, `FR-002`, `FR-004`)

- **Decision**: Extend Media Harvester's existing per-domain `ImportSettings` table (`core/db/models.py`, exposed per-domain via `/api/v1/{media_type}/import-settings`) with `execution_mode: Literal["builtin", "media_cron"] = "builtin"` and `media_cron_options_json` (validated via `MediaCronOptionsDTO`). Intercept completed download imports at the top of `ImportPipelineService.handle_completed_download(tracked, *, force_builtin: bool = False)` via an optional injected `MediaCronDelegationHook`:
  - When `execution_mode == "builtin"` (default) or `force_builtin=True`, Media Harvester executes its normal built-in import pipeline (`domain_importer` or `SafeFileTransferEngine`) with zero dependency on Media-Cron.
  - When `execution_mode == "media_cron"` and `not force_builtin`, Media Harvester resolves authoritative catalog metadata, destination root folder, relative target paths, upgrade recycle-bin instructions, and per-domain directives through domain delegation adapters (`core/integrations/media_cron/adapters.py`) and persists a durable unified `import_download` `DelegatedImportJob` rather than running local file transfers.
- **Rationale**:
  - Guarantees 100% standalone independence when Media-Cron is absent (`SC-001`), per-domain isolation (Constitution Principles III & IV), and clean support across all 5 media domains (`movies`, `audiobooks`, `tv`, `music`, `books`) without duplicating decision-engine or naming logic.
  - Emitting a single unified `import_download` job in v1 with embedded post-processing, conversion, recycle-bin, and optional seeding-relocation directives avoids multi-job orchestration races while reserving `post_process` and `relocate_seed` as forward-compatible enum values (`Session 2026-12-23`).
- **Alternatives Considered**:
  - Intercepting inside each of the 5 domain services separately: Rejected due to 5x code duplication and risk of inconsistent lease/fallback behavior.
  - Separate chained `import_download` -> `relocate_seed` jobs in v1: Rejected as unnecessary complexity when Media-Cron already executes post-import relocation atomically at the end of a delegated import.

---

## 2. Atomic Single-Owner Leasing, Fencing Tokens & Idempotency (`FR-006`, `FR-007`, `SC-004`)

- **Decision**:
  - Store `DelegatedImportJob` rows in core SQL (`delegated_import_jobs`) compatible with both **SQLite (WAL mode)** and **PostgreSQL 16+** (`db_schema` isolation).
  - **Atomic Claim (`POST /jobs/claim`)**:
    - On PostgreSQL: use `SELECT ... FOR UPDATE SKIP LOCKED` filtered to `status == 'pending'`, `(next_retry_at IS NULL OR next_retry_at <= now)`, `media_type IN requested_allowed_domains`, ordered by `created_at ASC`, `LIMIT max_jobs`.
    - On SQLite: perform conditional optimistic compare-and-swap (`UPDATE delegated_import_jobs SET status='leased', lease_token=:tok, worker_id=:wid, lease_expires_at=:exp, attempt_count=attempt_count+1 WHERE job_id=:id AND status='pending'`) checking `rowcount == 1` inside a short transaction.
    - When `dry_run=True`, execute a read-only `SELECT` and return preview payloads with `lease_token=None` without mutating any row.
  - **Fencing & Idempotency**:
    - Every `heartbeat`, `complete`, and `fail` callback MUST match the job's current `lease_token` (`hmac.compare_digest`); superseded lease tokens return `409 Conflict` (preventing split-brain updates from crashed/slow workers).
    - Store `last_idempotency_key` + `result_json` on `DelegatedImportJob` (and a unique `idempotency_key` on `AdHocIntakeSubmission`): if a callback arrives with an `idempotency_key` matching an already-completed/failed job, immediately return `200 OK` with `"idempotent_replay": true` and the recorded response without re-running library registration or re-sending notifications.
- **Rationale**: Provides linearizable single-owner claiming on both zero-dependency SQLite homelabs and horizontally scaled PostgreSQL multi-replica fleets with zero external broker dependencies.
- **Alternatives Considered**:
  - Requiring Redis for job leasing: Rejected (violates SQLite-default zero-dependency architecture in Constitution Technical Standards).

---

## 3. Canonical Path Namespace & Strict Containment Security (`FR-008`, `FR-018`, `Session 2026-12-23`)

- **Decision**:
  - Media Harvester ALWAYS emits and expects filesystem paths in **Media Harvester's own canonical local path namespace** across `DelegatedImportJob`, `ManagedDownloadsSnapshot`, completion callbacks, ad-hoc intake, and review escalations. Media-Cron owns translating between Media Harvester paths and Media-Cron's local container mount prefixes before communicating with Media Harvester (`Session 2026-12-23`).
  - **Path Containment Validator** (`core/integrations/media_cron/paths.py`):
    - Rejects any path containing `..` segments, NUL bytes, or non-absolute paths (`422 Unprocessable Entity`).
    - On job completion (`POST /jobs/{id}/complete`) and `already_organized` ad-hoc intake, resolves symlinks (`Path.resolve(strict=False)` inside `asyncio.to_thread`) and verifies every reported `destination_path` is strictly inside an authorized root folder for that `media_type` (via `Path.is_relative_to(root)`) and exists on disk as a readable regular file.
    - On `staged_for_import` ad-hoc intake, verifies paths exist as readable files (and rejects traversal/control chars) before handing off to the domain import/manual-import pipeline.
    - Media Harvester inspects reported destination/converted files (e.g., `.mobi` -> `.epub`) strictly **read-only** — never writing sidecars, converting formats, or rewriting tags itself (Constitution Principle II).
- **Rationale**: Eliminates duplicate remote-path mapping tables in Media Harvester and guarantees airtight protection against path-traversal or out-of-root file registration attacks.
- **Alternatives Considered**:
  - Maintaining per-worker path prefix translation tables inside Media Harvester: Rejected because Media-Cron already knows its own container mounts and may connect to multiple Media Harvester fleet instances.

---

## 4. Authentication, Protocol Versioning & RBAC Model (`FR-003`, `FR-017`, `Session 2026-12-23`)

- **Decision**:
  - Reuse Media Harvester's existing rotatable `X-Api-Key` + RBAC `AuthorizationService` (no duplicate auth mechanism):
    - **Worker runtime endpoints** (`/handshake`, `/workers/heartbeat`, `/managed-downloads`, `/jobs/claim`, `/jobs/{id}/heartbeat`, `/jobs/{id}/complete`, `/jobs/{id}/fail`, `/adhoc-intake`, `/review-events`, `/review-events/{id}/status`): require `role in {"curator", "admin"}` AND restrict every operation strictly to `principal.allowed_media_types ∩ config.enabled_media_types_tuple`.
    - **Admin management endpoints** (`/status`, `GET /jobs`, `POST /jobs/{id}/retry`, `POST /jobs/{id}/fallback-builtin`, `GET /review-items`, `POST /review-items/{id}/dismiss`, and `/api/v1/{media_type}/import-settings` writes): require `role == "admin"`.
    - Unauthenticated callers and `readonly` users are rejected (`401`/`403`).
  - **Protocol Version Negotiation**: FastAPI dependency validates optional/provided `X-Integration-Protocol` header (`"1"` supported); unsupported major versions return `426 Upgrade Required` with `{"supported_versions": ["1"]}`; every response echoes `X-Integration-Protocol: 1`.
  - **Disabled Domain Isolation**: Any request explicitly naming a media domain not in `enabled_media_types_tuple` returns `404 Not Found` before touching any domain adapter or DB table (`SC-007`).
- **Rationale**: Follows least privilege (a domain-scoped `curator` API key for Media-Cron cannot alter system settings, trigger local scripts, or touch other domains) while integrating cleanly with existing RBAC and OIDC/API-key infrastructure.

---

## 5. Hybrid Push Trigger Plugin (`notifications.media_cron`, `FR-012`, `FR-013`)

- **Decision**:
  - Add `"on_delegated_job_ready"` to `NotificationTrigger` (`core/plugins/contracts.py` & `core/notifications/models.py`).
  - Implement built-in `MediaCronPushNotificationPlugin` (`notifications.media_cron`) in `src/media_harvester/core/notifications/plugins/media_cron.py`, registered in `BUILTIN_PLUGINS` & `BUILTIN_NOTIFICATION_PLUGIN_IDS` (zero hardcoded frontend forms — renders dynamically via `DynamicPluginForm` + `x-ui.visible_when`).
  - Supports two selectable `transport` modes:
    1. **`webhook` (Default)**: Sends `POST <webhook_url>` with `X-Integration-Protocol: 1`, `X-Harvester-Event: media_cron.job_available` (or `media_cron.test`), `X-Harvester-Delivery-Id`, `X-Harvester-Timestamp`, and `X-Harvester-Signature: sha256=<hmac_sha256(webhook_secret, f"{timestamp}.{raw_body}")>`. Secrets stored as write-only Fernet-encrypted `SecretStr` and globally redacted.
    2. **`local_cli` (Opt-In, Admin-Only)**: Gated strictly behind `role == "admin"` AND server flag `HARVESTER_ALLOW_CUSTOM_SCRIPTS=true` (reusing the exact security gate of `CustomScriptNotificationPlugin` in `NotificationService` & `SharedConfigSyncService`), invoking `asyncio.create_subprocess_exec(local_cli_binary, *local_cli_args)` with `shell=False` and bounded timeout (no shell interpolation).
  - Enqueuing a `DelegatedImportJob` publishes a lightweight `NotificationEvent(trigger="on_delegated_job_ready", ...)` via `EventBus` (`debounce_seconds=0.0` default on `notifications.media_cron` for `<5s` wake-up latency, `SC-003`). If push delivery fails or no push plugin is configured, the durable job remains safely in `delegated_import_jobs` for the next scheduled worker poll.
- **Rationale**: Reuses 100% of Media Harvester's plugin contract, `PluginExecutionGuard`, circuit breaker, secret masking, delivery audit log, and `SharedConfigSyncService` manifest sync.

---

## 6. Ad-Hoc Intake Matching, Opt-In Auto-Add & External Triage (`FR-015`, `FR-016`, `Session 2026-12-23`)

- **Decision**:
  - **`POST /adhoc-intake`** deduplicates on `idempotency_key` (`ad_hoc_intake_submissions` table) and routes by `disposition`:
    - First attempts deterministic match against existing tracked library items in the enabled domain (using `external_ids` such as `tmdb_id`, `tvdb_id`, `imdb_id`, `musicbrainz_id`, `openlibrary_id`, `isbn13`, `asin`, then normalized title+year).
    - If matched to an **existing tracked item**:
      - `staged_for_import`: runs the domain's built-in safe import into the configured root folder, records immutable `MediaHistoryEvent`, and emits centralized `on_import` / `on_upgrade` notifications.
      - `already_organized`: verifies destination files exist read-only inside an authorized domain root folder, registers `TrackedLibraryFile` + domain file record without copying/moving, records history, and emits centralized notifications.
    - If **not matched to any existing tracked library item**:
      - When `media_cron_options.auto_add_untracked_adhoc == False` (**default**): persists an open manual-import / review triage entry preserving `detected_metadata` hints, emits `on_manual_interaction_required`, and returns `status="manual_import_required"`.
      - When `media_cron_options.auto_add_untracked_adhoc == True`: performs a high-confidence metadata lookup via the domain's configured metadata provider; if a high-confidence unique match is found and the domain has a default root folder & quality profile configured, creates the catalog entry as **`monitored=False`** (unmonitored by default so ad-hoc drops never trigger surprise automated downloads) and completes import/registration (`auto_created=True`). Low-confidence or ambiguous items still route cleanly to `manual_import_required`.
  - **`POST /review-events` & `POST /review-events/{review_item_id}/status`**: Upserts `ExternalReviewItem` (`open`, `resolved`, `dismissed`), emits `on_manual_interaction_required` on newly opened items (within `<15s`, `SC-006`), and synchronizes resolution states from Media-Cron CLI or Media Harvester admin UI.
- **Rationale**: Prevents accidental library pollution by default while supporting hands-free ad-hoc registration for operators who opt in per domain.

---

## 7. Lease Reaping, Staleness Health Check & Principle-II-Safe Built-In Fallback (`FR-010`, `FR-011`, `Session 2026-12-23`)

- **Decision**:
  - Register a singleton periodic core task `core.media_cron_lease_reaper` (every 60s when `process_role in {"all", "worker"}`) that:
    1. Reclaims `leased` jobs where `lease_expires_at < utcnow()`: if `attempt_count < max_attempts`, resets `status="pending"` with exponential `next_retry_at` backoff (`30s * 2^(attempt-1)`) and clears `lease_token`; if retries are exhausted, marks `status="failed"`, transitions `TrackedDownload` to `manual_import_required`, and emits `on_manual_interaction_required`.
    2. Checks `pending` jobs in domains with `fallback_to_builtin_after_seconds != None` where `created_at + fallback_to_builtin_after_seconds <= utcnow()` and no compatible worker is healthy: atomically transitions job to `fallback_builtin` (clearing any `lease_token`) and invokes built-in fallback execution.
  - **Built-In Fallback Execution (`execute_builtin_fallback`)**:
    - Used by both admin `POST /jobs/{id}/fallback-builtin` and opt-in timeout fallback.
    - Atomically transitions the job to `status="fallback_builtin"` and clears `lease_token` (so any late callback from a stale worker gets `409 Conflict`).
    - Invokes `ImportPipelineService.handle_completed_download(tracked, force_builtin=True)` — strictly executing Media Harvester's non-destructive built-in importer with **zero format conversion, zero sidecar/tag writes, and zero torrent seeding relocation** (Constitution Principle II).
    - Records an explicit `details.fallback_from_media_cron = True` and `details.skipped_media_cron_directives = [...]` (e.g., `["ebook_convert_epub", "ebook_inject_opf_udc", "relocate_seed"]`) in immutable `MediaHistoryEvent` so operators have complete audit visibility.
  - **Health Check (`media_cron.worker_health`)**: Registered on `HealthService`. When zero domains use `execution_mode="media_cron"`, returns `ok` silently with zero warnings (`SC-001`). When one or more enabled domains use `execution_mode="media_cron"`, verifies at least one `RegisteredIntegrationWorker` supporting each delegated domain has `last_seen_at >= now - media_cron_worker_stale_seconds` (default `300s`); otherwise emits `warning` with actionable remediation message.
- **Rationale**: Eliminates stalled queues on worker crashes or container outages while keeping Media Harvester's built-in file boundary 100% intact.

---

## 8. Observability, Frontend Admin UX & Documentation (`FR-018`, Constitution Principles V, VII, VIII)

- **Decision**:
  - **Metrics**: Add Prometheus counters in `MetricsService` (`media_harvester_media_cron_jobs_total{instance_id,media_type,status}` and `media_harvester_media_cron_adhoc_total{instance_id,media_type,disposition,status}`) and live `EventBus` events (`media_cron.job_created`, `media_cron.job_progress`, `media_cron.job_completed`, `media_cron.job_failed`, `media_cron.review_opened`) streamed over existing SSE `/api/v1/events/stream`.
  - **Frontend**:
    - Extend existing per-domain Import Settings form (in domain settings components) with `execution_mode` (`builtin` / `media_cron`) and collapsible Media-Cron options (including `auto_add_untracked_adhoc` and Books-only e-book conversion toggles).
    - Add `<MediaCronIntegrationPanel />` mounted in `SettingsPage.tsx` (admin-only) displaying connected workers & staleness status, delegated job queue with one-click **Retry** and **Fallback to Built-In** actions, and External Review Items triage table with **Dismiss** action.
    - `notifications.media_cron` push trigger renders automatically inside `NotificationsPanel.tsx` via `DynamicPluginForm` (zero hardcoded plugin form code, Principle V).
  - **Documentation**: Create dedicated operator guide `docs/integrations/media-cron.md` and plugin reference `docs/plugins/notifications/media-cron.md`, linked from `docs/plugins/README.md` and `README.md` (Constitution Principle VIII).
