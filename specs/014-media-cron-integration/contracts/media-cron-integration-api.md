# Integration API & Plugin Contract: Media-Cron Integration (`014-media-cron-integration`)

**Protocol Version**: `1` (`X-Integration-Protocol: 1`)
**Base API Prefix**: `/api/v1/integrations/media-cron`
**Companion Spec**: `media-cron/specs/013-media-harvester-integration`

---

## 1. Authentication, Versioning & Domain Scoping

### 1.1 Inbound Worker & Admin Requests (`media-cron` / UI -> `media-harvester`)
- **Authentication**: Standard Media Harvester `X-Api-Key` header (or authenticated admin session cookie for UI management endpoints).
- **Protocol Header**: Workers send `X-Integration-Protocol: 1`. Media Harvester echoes `X-Integration-Protocol: 1` on every response and returns `426 Upgrade Required` with `{supported_versions: ["1"]}` if an incompatible major protocol version is requested.
- **RBAC Matrix**:
  - Worker endpoints (`/handshake`, `/workers/heartbeat`, `/managed-downloads`, `/jobs/claim`, `/jobs/{id}/heartbeat`, `/jobs/{id}/complete`, `/jobs/{id}/fail`, `/adhoc-intake`, `/review-events`, `/review-events/{id}/status`): require `curator` or `admin` role, restricted strictly to the API key's `allowed_media_types` intersected with the instance's boot-enabled `enabled_media_types` (`readonly` and unauthenticated callers are rejected).
  - Admin management endpoints (`/status`, `GET /jobs`, `POST /jobs/{id}/retry`, `POST /jobs/{id}/fallback-builtin`, `GET /review-items`, `POST /review-items/{id}/dismiss`, and `/api/v1/{media_type}/import-settings` writes): require `admin` role.
- **Canonical Path Namespace**: Media Harvester ALWAYS emits and expects filesystem paths in Media Harvester's own canonical local path namespace across all payloads, snapshots, callbacks, ad-hoc submissions, and review events. When Media-Cron mounts shared storage at different container prefixes, Media-Cron owns translating between Media Harvester paths and its local mounts before calling Media Harvester.
- **Disabled Domain Isolation**: Any request explicitly targeting a media domain not in `enabled_media_types` returns `404 Not Found` (`{"detail": "Media domain '<domain>' is not enabled on this instance."}`) without touching disabled domain modules or tables.

### 1.2 Per-Domain Import Settings Extension (`GET/PUT /api/v1/{media_type}/import-settings`)
Adds isolated fields to each domain's `ImportSettings`:
```json
{
  "execution_mode": "builtin",
  "media_cron_options": {
    "validate_integrity": true,
    "purge_junk": true,
    "purge_samples": true,
    "ebook_convert_epub": false,
    "ebook_inject_opf_udc": false,
    "relocate_seed_enabled": false,
    "relocate_seed_target_path": null,
    "relocate_seed_completion_tag": null,
    "relocate_seed_completion_category": null,
    "relocate_seed_pause": false,
    "auto_add_untracked_adhoc": false,
    "fallback_to_builtin_after_seconds": null,
    "max_attempts": 3,
    "lease_seconds": 900
  }
}
```
- `execution_mode`: `"builtin"` (default — 100% standalone) or `"media_cron"`.
- `ebook_convert_epub` and `ebook_inject_opf_udc` are honored strictly on the `books` domain and ignored on non-book domains.
- `auto_add_untracked_adhoc`: `false` (default — route untracked ad-hoc items to Manual Import) or `true` (opt-in auto-creation of high-confidence metadata matches as **unmonitored** entries using the domain's default root folder and quality profile).
- `fallback_to_builtin_after_seconds`: `null` (default: wait indefinitely for Media-Cron worker / manual intervention) or positive integer `>= 300` (auto-fallback to built-in `SafeFileTransferEngine` if job remains unclaimed beyond threshold, strictly obeying Principle II without conversion/sidecars/relocation and recording skipped directives in History).

---

## 2. Worker Discovery, Heartbeat & Deconfliction Endpoints

### 2.1 `GET /api/v1/integrations/media-cron/handshake`
Returns `200 OK`:
```json
{
  "integration_protocol_version": "1",
  "instance_id": "harvester-combined-01",
  "instance_name": "Homelab Harvester",
  "harvester_version": "0.3.0",
  "enabled_media_types": ["movies", "tv", "music", "audiobooks", "books"],
  "delegated_media_types": ["movies", "books"],
  "worker_heartbeat_interval_seconds": 60,
  "default_lease_seconds": 900,
  "server_time": "2026-12-18T22:46:00Z"
}
```

### 2.2 `POST /api/v1/integrations/media-cron/workers/heartbeat`
Request:
```json
{
  "worker_id": "media-cron-nas-01",
  "hostname": "nas-worker-01",
  "version": "0.5.0",
  "mode": "cron",
  "supported_media_types": ["movies", "tv", "music", "audiobooks", "books"],
  "capabilities": [
    "native_transfer",
    "custom_transfer",
    "sha256_resume",
    "container_integrity",
    "ebook_convert",
    "opf_udc_tag",
    "torrent_relocate"
  ],
  "active_job_ids": ["job_01J..."]
}
```
Response (`200 OK`):
```json
{
  "ok": true,
  "worker_id": "media-cron-nas-01",
  "server_time": "2026-12-18T22:46:05Z",
  "pending_job_counts": {
    "movies": 2,
    "books": 1
  }
}
```

### 2.3 `GET /api/v1/integrations/media-cron/managed-downloads`
Query parameters: `media_types` (optional comma-separated filter).
Response (`200 OK`):
```json
{
  "snapshot_version": "2026-12-18T22:46:05Z",
  "instance_id": "harvester-combined-01",
  "managed_categories": [
    {
      "download_client_id": "qbit-main",
      "client_type": "qbittorrent",
      "category": "harvester-movies",
      "media_type": "movies"
    }
  ],
  "active_downloads": [
    {
      "tracked_download_id": "dl_01J...",
      "download_client_id": "qbit-main",
      "external_download_id": "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b",
      "media_type": "movies",
      "status": "downloading",
      "category": "harvester-movies"
    }
  ],
  "managed_source_paths": [
    "/downloads/complete/harvester-movies",
    "/downloads/complete/harvester-books"
  ]
}
```

---

## 3. Durable Delegated Job Queue Endpoints

### 3.1 `POST /api/v1/integrations/media-cron/jobs/claim`
Request:
```json
{
  "worker_id": "media-cron-nas-01",
  "media_types": ["movies", "books"],
  "capabilities": ["native_transfer", "container_integrity", "ebook_convert", "opf_udc_tag"],
  "max_jobs": 5,
  "lease_seconds": 900,
  "dry_run": false
}
```
Response (`200 OK`):
```json
{
  "dry_run": false,
  "jobs": [
    {
      "job_id": "job_01JXYZ...",
      "lease_token": "lt_8f9a2b...",
      "attempt_number": 1,
      "max_attempts": 3,
      "job_type": "import_download",
      "media_type": "movies",
      "tracked_download_id": "dl_01J...",
      "created_at": "2026-12-18T22:45:00Z",
      "lease_expires_at": "2026-12-18T23:00:00Z",
      "source": {
        "download_client_id": "qbit-main",
        "client_type": "qbittorrent",
        "external_download_id": "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b",
        "category": "harvester-movies",
        "source_path": "/downloads/complete/harvester-movies/Dune.Part.Two.2024.2160p",
        "remote_path": "/data/torrents/harvester-movies/Dune.Part.Two.2024.2160p",
        "preserve_seeding": true
      },
      "authoritative_metadata": {
        "entity_id": "mov_42",
        "entity_type": "movie",
        "title": "Dune: Part Two",
        "sort_title": "dune part two",
        "year": 2024,
        "parent_title": null,
        "external_ids": {
          "tmdb_id": "693134",
          "imdb_id": "tt15239678"
        },
        "quality": {
          "quality_id": "webdl-2160p",
          "quality_title": "WEBDL-2160p",
          "resolution": "2160p"
        },
        "custom_formats": ["HDR10", "Atmos"],
        "release_title": "Dune.Part.Two.2024.2160p.WEB-DL.DDP5.1.Atmos.HDR.H.265-GRP"
      },
      "destination": {
        "root_folder": "/media/movies",
        "transfer_mode": "hardlink",
        "file_mappings": [
          {
            "source_relative_path": "Dune.Part.Two.2024.2160p.mkv",
            "target_relative_path": "Dune Part Two (2024)/Dune Part Two (2024) [WEBDL-2160p].mkv",
            "media_role": "primary"
          },
          {
            "source_relative_path": "Subs/English.srt",
            "target_relative_path": "Dune Part Two (2024)/Dune Part Two (2024) [WEBDL-2160p].en.srt",
            "media_role": "subtitle"
          }
        ],
        "upgrade_existing_files": [
          {
            "existing_file_id": "mf_19",
            "existing_path": "/media/movies/Dune Part Two (2024)/Dune Part Two (2024) [Bluray-1080p].mkv"
          }
        ],
        "recycle_bin_path": "/media/.recycle-bin/movies"
      },
      "processing_directives": {
        "validate_integrity": true,
        "purge_junk": true,
        "purge_samples": true,
        "ebook_convert_epub": false,
        "ebook_inject_opf_udc": false,
        "relocate_seed": {
          "enabled": true,
          "target_path": "/downloads/seeding/movies",
          "completion_tag": "imported",
          "completion_category": null,
          "pause_after_relocate": false
        },
        "suppress_media_server_notify": true
      }
    }
  ]
}
```
- When `dry_run: true`, `lease_token` is `null` and `jobs` are NOT transitioned to `leased`.
- In v1, Media Harvester emits unified `job_type: "import_download"` jobs carrying all embedded processing, conversion, recycle-bin, and optional seeding-relocation directives; `"post_process"` and `"relocate_seed"` are reserved forward-compatible enum values.

### 3.2 `POST /api/v1/integrations/media-cron/jobs/{job_id}/heartbeat`
Request:
```json
{
  "worker_id": "media-cron-nas-01",
  "lease_token": "lt_8f9a2b...",
  "current_phase": "transferring",
  "progress_percent": 62.5,
  "bytes_transferred": 15032385536,
  "total_bytes": 24051816857,
  "extend_lease_seconds": 900
}
```
- `200 OK`: `{"ok": true, "lease_expires_at": "2026-12-18T23:12:00Z"}`
- `409 Conflict`: Stale/superseded `lease_token` or job already canceled/fallback.

### 3.3 `POST /api/v1/integrations/media-cron/jobs/{job_id}/complete`
Request:
```json
{
  "worker_id": "media-cron-nas-01",
  "lease_token": "lt_8f9a2b...",
  "idempotency_key": "complete:job_01JXYZ:1",
  "imported_files": [
    {
      "source_path": "/downloads/complete/harvester-movies/Dune.Part.Two.2024.2160p/Dune.Part.Two.2024.2160p.mkv",
      "destination_path": "/media/movies/Dune Part Two (2024)/Dune Part Two (2024) [WEBDL-2160p].mkv",
      "size_bytes": 24051816857,
      "sha256": "e3b0c44298fc1c149afbf4c8996fb924...",
      "media_role": "primary",
      "original_format": "mkv",
      "converted_format": null,
      "transfer_strategy_used": "native",
      "fallback_used": false,
      "duration_ms": 1820.4
    }
  ],
  "recycled_files": [
    {
      "existing_file_id": "mf_19",
      "original_path": "/media/movies/Dune Part Two (2024)/Dune Part Two (2024) [Bluray-1080p].mkv",
      "recycle_bin_path": "/media/.recycle-bin/movies/Dune Part Two (2024)/Dune Part Two (2024) [Bluray-1080p].mkv"
    }
  ],
  "purged_files": [
    {
      "path": "/downloads/complete/harvester-movies/Dune.Part.Two.2024.2160p/sample.mkv",
      "reason": "sample"
    }
  ],
  "torrent_relocation": {
    "relocated": true,
    "new_location": "/downloads/seeding/movies",
    "tag_applied": "imported",
    "category_applied": null,
    "paused": false
  },
  "processing_metadata": {
    "integrity_verified": true,
    "recovery_resumed": false,
    "epub_converted": false,
    "udc_code": null
  }
}
```
- `200 OK`: `{"ok": true, "job_id": "job_01JXYZ...", "status": "completed", "idempotent_replay": false, "imported_file_ids": ["mf_88"], "notifications_dispatched": true}`
- `409 Conflict`: Stale `lease_token` (unless exact `idempotency_key` already succeeded, which returns `200 OK` with `"idempotent_replay": true`).
- `422 Unprocessable Entity`: Reported destination path fails root-folder containment validation or does not exist on disk.

### 3.4 `POST /api/v1/integrations/media-cron/jobs/{job_id}/fail`
Request:
```json
{
  "worker_id": "media-cron-nas-01",
  "lease_token": "lt_8f9a2b...",
  "idempotency_key": "fail:job_01JXYZ:1",
  "failure_code": "corrupt_container",
  "retryable": false,
  "message": "MKV container magic bytes invalid; quarantined payload.",
  "quarantine_path": "/data/review/Dune.Part.Two_a1b2c3d4",
  "review_item_id": "rev_a1b2c3d4",
  "diagnostics": {
    "transfer_strategy": "native",
    "exit_code": null
  }
}
```
- Canonical `failure_code` values: `corrupt_container`, `disk_full`, `permission_denied`, `transfer_failed`, `conversion_failed`, `source_missing`, `timeout`, `unrecognized`.
- `200 OK`: `{"ok": true, "job_id": "job_01JXYZ...", "status": "failed" | "pending", "tracked_download_status": "import_blocked" | "manual_import_required" | "completed_pending_import", "next_retry_at": null}`

---

## 4. Ad-Hoc Intake & External Review Escalation Endpoints

### 4.1 `POST /api/v1/integrations/media-cron/adhoc-intake`
Request:
```json
{
  "worker_id": "media-cron-nas-01",
  "idempotency_key": "adhoc:sha256:9b71d224bd...",
  "media_type": "books",
  "source_type": "directory",
  "disposition": "staged_for_import",
  "files": [
    {
      "path": "/downloads/staging/Dune (1965).epub",
      "size_bytes": 1482910,
      "media_role": "primary",
      "original_format": "mobi",
      "converted_format": "epub"
    }
  ],
  "detected_metadata": {
    "title": "Dune",
    "author": "Frank Herbert",
    "year": 1965,
    "external_ids": {
      "openlibrary_id": "OL102749W",
      "isbn13": "9780441172719"
    },
    "udc_code": "821.111-311.9"
  },
  "preserve_seeding": false,
  "torrent_info_hash": null
}
```
Response (`200 OK` / `202 Accepted`):
```json
{
  "intake_id": "int_01J...",
  "idempotent_replay": false,
  "status": "imported",
  "auto_created": false,
  "matched_entity_id": "book_104",
  "imported_file_ids": ["bf_209"],
  "media_server_notified": true,
  "message": "Matched existing book 'Dune' and imported."
}
```
- `status` values: `imported`, `queued_for_import`, `manual_import_required`, `already_exists`.
- `auto_created`: `true` only when `auto_add_untracked_adhoc` is enabled for the domain and a high-confidence untracked item was newly created (as unmonitored by default) and imported/registered.

### 4.2 `POST /api/v1/integrations/media-cron/review-events`
Request:
```json
{
  "worker_id": "media-cron-nas-01",
  "review_item_id": "unknown_archive_a1b2c3d4",
  "event_type": "unrecognized",
  "media_type_guess": "movies",
  "source_path": "/downloads/adhoc/Mystery.File.mkv",
  "review_path": "/data/review/Mystery.File_a1b2c3d4",
  "reason": "No lookup plugin matched with sufficient confidence.",
  "detected_hints": {
    "filename_tokens": ["Mystery", "File"],
    "size_bytes": 2147483648
  },
  "created_at": "2026-12-18T22:45:30Z"
}
```
Response (`201 Created` or `200 OK` if already registered):
```json
{
  "id": "extrev_01J...",
  "review_item_id": "unknown_archive_a1b2c3d4",
  "status": "open",
  "notification_dispatched": true
}
```

### 4.3 `POST /api/v1/integrations/media-cron/review-events/{review_item_id}/status`
Allows Media-Cron to synchronize resolution when an operator resolves/discards an item via `media-cron review`:
```json
{
  "worker_id": "media-cron-nas-01",
  "status": "resolved",
  "resolution_action": "organize_now",
  "resolved_at": "2026-12-18T22:55:00Z"
}
```

---

## 5. Admin Management Endpoints (Requires `admin` Role)

- **`GET /api/v1/integrations/media-cron/status`**: Returns active/stale `RegisteredIntegrationWorker` list, per-domain queue counts (`pending`, `leased`, `failed`), and open external review count.
- **`GET /api/v1/integrations/media-cron/jobs?media_type=&status=&limit=50`**: Paginated list of `DelegatedImportJob` summaries.
- **`POST /api/v1/integrations/media-cron/jobs/{job_id}/retry`**: Resets a `failed` or `canceled` job back to `pending` and optionally emits a push wake-up trigger.
- **`POST /api/v1/integrations/media-cron/jobs/{job_id}/fallback-builtin`**: Cancels a `pending`, `leased`, or `failed` delegated job (invalidating any active `lease_token` so stale callbacks return `409 Conflict`), executes Media Harvester's standard non-destructive built-in import strictly obeying Principle II (zero format conversion, zero tag/sidecar writes, zero torrent seeding relocation), and records an explicit immutable History note listing any skipped Media-Cron-only directives.
- **`GET /api/v1/integrations/media-cron/review-items?status=open&media_type=`**: Lists external review escalations from Media-Cron.
- **`POST /api/v1/integrations/media-cron/review-items/{id}/dismiss`**: Marks an external review item as `dismissed`.

---

## 6. Optional Push Trigger Plugin (`notifications.media_cron`)

Built-in plugin conforming to `PLUGIN_API_VERSION = 1` (`NotificationPlugin`), reconcilable via `shared-infra.yaml`:

### 6.1 Plugin Configuration Schema
```yaml
notifications:
  - sync_id: media-cron-push
    plugin_id: notifications.media_cron
    display_name: "Media-Cron Wake-Up Trigger"
    triggers: ["on_delegated_job_ready"]
    settings:
      transport: "webhook"            # "webhook" (default) | "local_cli" (requires admin + HARVESTER_ALLOW_CUSTOM_SCRIPTS=true)
      webhook_url: "http://media-cron:8990/hooks/harvester"
      webhook_secret: "file:///run/secrets/media_cron_webhook_secret"
      timeout_seconds: 10
      verify_tls: true
      local_cli_binary: null          # Only when transport == "local_cli", e.g., "/usr/local/bin/media-cron"
      local_cli_args: ["harvester", "sync"]
```

### 6.2 Signed Webhook Payload (`media-harvester` -> `media-cron`)
- **Method**: `POST <webhook_url>`
- **Headers**:
  - `Content-Type: application/json`
  - `X-Integration-Protocol: 1`
  - `X-Harvester-Event: media_cron.job_available` (or `media_cron.test` for `test_connection()`)
  - `X-Harvester-Delivery-Id: <uuid>`
  - `X-Harvester-Timestamp: <unix_epoch_seconds>`
  - `X-Harvester-Signature: sha256=<hmac_sha256(webhook_secret, f"{timestamp}.{raw_body}")>`
- **Body**:
```json
{
  "event": "media_cron.job_available",
  "instance_id": "harvester-combined-01",
  "media_type": "movies",
  "job_id": "job_01JXYZ...",
  "timestamp": "2026-12-18T22:45:01Z"
}
```
- **Expected Response**: `202 Accepted` (or `200 OK`) `{"ok": true, "accepted": true}`. Media-Cron then pulls full job details via `POST /api/v1/integrations/media-cron/jobs/claim`.
