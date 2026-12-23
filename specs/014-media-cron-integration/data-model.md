# Data Model: Media-Cron Delegated Processing & Ad-Hoc Integration (`014-media-cron-integration`)

**Date**: 2026-12-23 | **Migration**: `0009_media_cron_integration` (revises `0008_chatops_messaging`)

All schema additions reside in Media Harvester's **core** database schema (compatible with both SQLite WAL mode and PostgreSQL 16+ with `db_schema` isolation). Disabled media domains never read, write, or allocate rows in these tables (`FR-017`).

---

## 1. Existing Table Extension

### 1.1 `import_settings` (`ImportSettings`)

Adds two columns with backward-compatible defaults so existing standalone installations require zero configuration changes (`FR-001`, `FR-002`):

| Column | Type | Nullable | Default | Description |
| :--- | :--- | :---: | :--- | :--- |
| `execution_mode` | `String(16)` | No | `"builtin"` | Per-domain import execution engine: `"builtin"` (default) or `"media_cron"`. |
| `media_cron_options_json` | `Text` | No | `"{}"` | JSON-serialized `MediaCronOptionsDTO` for this domain. |

#### `MediaCronOptionsDTO` Schema (Pydantic v2)

| Field | Type | Default | Constraints / Notes |
| :--- | :--- | :--- | :--- |
| `validate_integrity` | `bool` | `True` | Instructs Media-Cron to run container/header integrity validation. |
| `purge_junk` | `bool` | `True` | Instructs Media-Cron to remove junk files before transfer. |
| `purge_samples` | `bool` | `True` | Instructs Media-Cron to remove sample clips before transfer. |
| `ebook_convert_epub` | `bool` | `False` | Honored strictly on `books` domain; ignored on non-book domains. |
| `ebook_inject_opf_udc` | `bool` | `False` | Honored strictly on `books` domain; ignored on non-book domains. |
| `relocate_seed_enabled` | `bool` | `False` | Request post-import torrent payload relocation by Media-Cron. |
| `relocate_seed_target_path` | `str \| None` | `None` | Canonical Harvester local path; required & validated (no `..`) when `relocate_seed_enabled=True`. |
| `relocate_seed_completion_tag` | `str \| None` | `None` | Optional tag applied to download client after relocation. |
| `relocate_seed_completion_category` | `str \| None` | `None` | Optional category applied to download client after relocation. |
| `relocate_seed_pause` | `bool` | `False` | Pause torrent after relocation. |
| `auto_add_untracked_adhoc` | `bool` | `False` | Opt-in (`Session 2026-12-23`): when `True`, high-confidence untracked ad-hoc items auto-create unmonitored library entries; when `False` (default), route to Manual Import. |
| `fallback_to_builtin_after_seconds` | `int \| None` | `None` | `None` (wait indefinitely) or `>= 300` seconds before automatic Principle-II-safe built-in fallback. |
| `max_attempts` | `int` | `3` | `1`–`20` total claim/retry attempts before terminal failure. |
| `lease_seconds` | `int` | `900` | `60`–`7200` default per-claim lease window in seconds. |

---

## 2. New Persistent Entities (SQLAlchemy 2.x ORM)

### 2.1 `delegated_import_jobs` (`DelegatedImportJob`)

Durable work queue bridging Media Harvester download completions to authenticated Media-Cron workers (`FR-004`–`FR-011`).

| Column | Type | Nullable | Default / Constraint | Description |
| :--- | :--- | :---: | :--- | :--- |
| `job_id` | `String(36)` | No | Primary Key (`"job_" + uuid4().hex[:24]`) | Unique job identifier. |
| `job_type` | `String(32)` | No | `"import_download"` | `"import_download"` (actively emitted in v1 with embedded directives); `"post_process"` and `"relocate_seed"` reserved for forward compatibility. |
| `media_type` | `String(32)` | No | Indexed | Enabled domain (`movies`, `audiobooks`, `tv`, `music`, `books`). |
| `tracked_download_id` | `String(36)` | Yes | FK → `tracked_downloads.download_id` (`ON DELETE SET NULL`), indexed | Originating tracked download. |
| `media_item_id` | `String(64)` | Yes | Indexed | Authoritative domain entity ID (`movie_id`, `series_id`, `album_id`, `book_id`, `audiobook_id`). |
| `status` | `String(24)` | No | `"pending"`, indexed | `"pending"` \| `"leased"` \| `"completed"` \| `"failed"` \| `"canceled"` \| `"fallback_builtin"` |
| `attempt_count` | `Integer` | No | `0` | Monotonic claim attempt counter. |
| `max_attempts` | `Integer` | No | `3` | Maximum attempts before terminal `failed`. |
| `worker_id` | `String(128)` | Yes | Indexed | Currently assigned (or last assigned) Media-Cron worker ID. |
| `lease_token` | `String(64)` | Yes | `NULL` | Unique cryptographic fencing token (`lt_<hex>`) invalidated on completion, failure, expiry, cancel, or fallback. |
| `lease_expires_at` | `DateTime(tz=True)` | Yes | Indexed | UTC expiry timestamp monitored by `core.media_cron_lease_reaper`. |
| `next_retry_at` | `DateTime(tz=True)` | Yes | Indexed | Backoff eligibility timestamp for retryable failures. |
| `payload_json` | `Text` | No | `"{}"` | Canonical job payload (`source`, `authoritative_metadata`, `destination`, `processing_directives` — all paths in Harvester canonical local namespace; `suppress_media_server_notify=True`). |
| `progress_json` | `Text` | No | `"{}"` | Last worker heartbeat snapshot (`current_phase`, `progress_percent`, `bytes_transferred`, `total_bytes`). |
| `result_json` | `Text` | No | `"{}"` | Terminal callback result (`imported_file_ids`, `recycled_files`, `purged_files`, `torrent_relocation`, `processing_metadata`, or `skipped_media_cron_directives` on fallback). |
| `failure_code` | `String(64)` | Yes | `NULL` | Canonical failure code (`corrupt_container`, `disk_full`, `permission_denied`, `transfer_failed`, `conversion_failed`, `source_missing`, `timeout`, `unrecognized`). |
| `failure_message` | `Text` | Yes | `NULL` | Secret-redacted failure diagnostic. |
| `quarantine_path` | `Text` | Yes | `NULL` | Canonical path to quarantined payload if reported by Media-Cron. |
| `last_idempotency_key` | `String(192)` | Yes | Indexed | Idempotency key of the accepted terminal completion/failure callback for safe retries. |
| `created_at` | `DateTime(tz=True)` | No | `utcnow()`, indexed | Creation timestamp. |
| `updated_at` | `DateTime(tz=True)` | No | `utcnow()` | Last update timestamp. |
| `completed_at` | `DateTime(tz=True)` | Yes | `NULL` | Terminal completion/failure/fallback timestamp. |

- **Composite Index**: `ix_delegated_jobs_claim` on `(status, media_type, next_retry_at, created_at)` for fast claim scans.

#### Job State Transitions

```text
  [enqueue] ──▶ pending ──(claim)──▶ leased ──(complete callback)──▶ completed
                   ▲                   │
                   │ (retryable fail   │ (terminal fail or attempts >= max_attempts)
                   │  or lease expiry) ▼
                   └────────── [reaper / backoff] ──▶ failed
                   │                                    │
                   └──(admin /retry)────────────────────┘
                   │
                   └──(admin fallback or opt-in timeout)──▶ fallback_builtin (clears lease_token)
                   └──(download deleted / upgraded)───────▶ canceled (clears lease_token)
```

---

### 2.2 `registered_integration_workers` (`RegisteredIntegrationWorker`)

Tracks Media-Cron workers checking in via `/workers/heartbeat` for admin visibility and staleness health checks (`FR-010`, `US6`).

| Column | Type | Nullable | Default / Constraint | Description |
| :--- | :--- | :---: | :--- | :--- |
| `worker_id` | `String(128)` | No | Primary Key | Unique operator/container worker identifier. |
| `hostname` | `String(255)` | No | `""` | Reporting worker hostname. |
| `version` | `String(64)` | No | `""` | Media-Cron software version string. |
| `mode` | `String(16)` | No | `"cron"` | Operating mode: `"cron"` \| `"listener"` \| `"poll"`. |
| `supported_media_types_json` | `Text` | No | `"[]"` | JSON array of media domains this worker supports. |
| `capabilities_json` | `Text` | No | `"[]"` | JSON array of declared capabilities (`native_transfer`, `custom_transfer`, `sha256_resume`, `container_integrity`, `ebook_convert`, `opf_udc_tag`, `torrent_relocate`). |
| `active_job_ids_json` | `Text` | No | `"[]"` | JSON array of job IDs currently reported active by this worker. |
| `last_seen_at` | `DateTime(tz=True)` | No | `utcnow()`, indexed | Last heartbeat timestamp (compared against `media_cron_worker_stale_seconds`). |
| `created_at` | `DateTime(tz=True)` | No | `utcnow()` | First registration timestamp. |
| `updated_at` | `DateTime(tz=True)` | No | `utcnow()` | Last update timestamp. |

---

### 2.3 `ad_hoc_intake_submissions` (`AdHocIntakeSubmission`)

Idempotent ledger of unmanaged media handoffs from Media-Cron (`FR-015`).

| Column | Type | Nullable | Default / Constraint | Description |
| :--- | :--- | :---: | :--- | :--- |
| `intake_id` | `String(36)` | No | Primary Key (`"int_" + uuid4().hex[:24]`) | Unique submission record ID. |
| `idempotency_key` | `String(192)` | No | Unique (`uq_adhoc_intake_idempotency`) | Prevents duplicate library imports or notifications on retries. |
| `worker_id` | `String(128)` | No | Indexed | Submitting Media-Cron worker ID. |
| `media_type` | `String(32)` | No | Indexed | Enabled target media domain. |
| `source_type` | `String(32)` | No | `"directory"` | Originating source type (e.g., `"directory"`, `"torrent"`, `"usenet"`). |
| `disposition` | `String(32)` | No | Required | `"staged_for_import"` \| `"already_organized"`. |
| `status` | `String(32)` | No | Indexed | `"imported"` \| `"queued_for_import"` \| `"manual_import_required"` \| `"already_exists"`. |
| `auto_created` | `Boolean` | No | `False` | `True` when an untracked catalog entry was auto-created (unmonitored) via per-domain opt-in. |
| `matched_entity_id` | `String(64)` | Yes | `NULL` | Matched/created domain entity ID. |
| `imported_file_ids_json` | `Text` | No | `"[]"` | JSON array of created `TrackedLibraryFile.file_id` values. |
| `files_json` | `Text` | No | `"[]"` | Submitted file descriptors (canonical Harvester local paths). |
| `detected_metadata_json` | `Text` | No | `"{}"` | Preserved Media-Cron metadata hints (title, year, author, external IDs, UDC code). |
| `response_message` | `Text` | No | `""` | Human-readable summary returned on original & idempotent replay responses. |
| `created_at` | `DateTime(tz=True)` | No | `utcnow()`, indexed | Submission timestamp. |

---

### 2.4 `external_review_items` (`ExternalReviewItem`)

Unified operator triage queue for unrecognized or corrupt ad-hoc items escalated by Media-Cron (`FR-016`).

| Column | Type | Nullable | Default / Constraint | Description |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `String(36)` | No | Primary Key (`"extrev_" + uuid4().hex[:24]`) | Internal review record ID. |
| `review_item_id` | `String(128)` | No | Unique (`uq_external_review_item_id`) | Media-Cron's stable external review identifier. |
| `worker_id` | `String(128)` | No | Indexed | Escalating Media-Cron worker ID. |
| `event_type` | `String(32)` | No | Required | `"unrecognized"` \| `"corrupt_container"`. |
| `media_type_guess` | `String(32)` | Yes | Indexed | Optional guessed media domain (`movies`, `tv`, `music`, `audiobooks`, `books`). |
| `source_path` | `Text` | No | Required | Canonical Harvester source path (validated against traversal). |
| `review_path` | `Text` | No | Required | Canonical Harvester quarantine/review path (validated against traversal). |
| `reason` | `Text` | No | `""` | Secret-redacted escalation diagnostic. |
| `detected_hints_json` | `Text` | No | `"{}"` | JSON hints (filename tokens, size, metadata guesses). |
| `status` | `String(16)` | No | `"open"`, indexed | `"open"` \| `"resolved"` \| `"dismissed"`. |
| `resolution_action` | `String(64)` | Yes | `NULL` | Resolution action synchronized from Media-Cron or admin UI. |
| `created_at` | `DateTime(tz=True)` | No | `utcnow()`, indexed | Creation timestamp. |
| `resolved_at` | `DateTime(tz=True)` | Yes | `NULL` | Resolution/dismissal timestamp. |
| `updated_at` | `DateTime(tz=True)` | No | `utcnow()` | Last update timestamp. |

---

## 3. Built-In Push Trigger Plugin Schema (`notifications.media_cron`)

### 3.1 `MediaCronPushConfig` (`PluginConfigSchema`)

- `transport: Literal["webhook", "local_cli"] = "webhook"`
- **Webhook fields** (`visible_when: transport == "webhook"`):
  - `webhook_url: str = ""` (validated as HTTP(S) URL when `transport == "webhook"`)
  - `webhook_secret: SecretStr | None = None` (required write-only signing secret when `transport == "webhook"`, encrypted at rest & globally redacted)
  - `timeout_seconds: int = 10` (`1`–`60`)
  - `verify_tls: bool = True`
- **Local CLI fields** (`visible_when: transport == "local_cli"`, gated behind `admin` role + `HARVESTER_ALLOW_CUSTOM_SCRIPTS=true`):
  - `local_cli_binary: str = ""` (absolute path to executable, no shell metacharacters, required when `transport == "local_cli"`)
  - `local_cli_args: list[str] = Field(default_factory=lambda: ["harvester", "sync"])` (fixed argv list executed via `create_subprocess_exec` with `shell=False`)
- **Cross-Field Validator**:
  - Coerces blank hidden `SecretStr` values cleanly for `DynamicPluginForm`.
  - Validates HTTP(S) `webhook_url` and non-empty `webhook_secret` in `webhook` mode.
  - Validates non-empty absolute `local_cli_binary` without CR/LF/NUL in `local_cli` mode.

---

## 4. Instance Configuration Extensions (`InstanceConfig`)

| Setting | Env Variable | Default | Constraints | Description |
| :--- | :--- | :--- | :--- | :--- |
| `media_cron_worker_stale_seconds` | `HARVESTER_MEDIA_CRON_WORKER_STALE_SECONDS` | `300` | `30`–`86400` | Heartbeat staleness threshold before health check warns for delegated domains. |
| `media_cron_default_lease_seconds` | `HARVESTER_MEDIA_CRON_DEFAULT_LEASE_SECONDS` | `900` | `60`–`7200` | Default lease duration reported in `/handshake` and applied when claim omits `lease_seconds`. |
| `media_cron_reaper_interval_seconds` | `HARVESTER_MEDIA_CRON_REAPER_INTERVAL_SECONDS` | `60` | `15`–`3600` | Interval for `core.media_cron_lease_reaper` background task. |
| `media_cron_job_retention_days` | `HARVESTER_MEDIA_CRON_JOB_RETENTION_DAYS` | `30` | `1`–`365` | Retention window for terminal `delegated_import_jobs` and `ad_hoc_intake_submissions`. |
