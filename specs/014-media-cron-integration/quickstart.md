# Quickstart & Validation Guide: Media-Cron Delegated Processing & Ad-Hoc Integration (`014-media-cron-integration`)

**Date**: 2026-12-23 | **Spec**: [spec.md](spec.md) | **Contract**: [contracts/media-cron-integration-api.md](contracts/media-cron-integration-api.md) | **Data Model**: [data-model.md](data-model.md)

Use this guide to validate standalone independence, delegated post-download imports with atomic leasing and fencing, hybrid push wake-up triggers, torrent deconfliction snapshots, ad-hoc intake (Manual Import default + per-domain opt-in unmonitored auto-add), external review triage, and Principle-II-safe built-in fallback end to end.

---

## 1. Prerequisites

- Python `3.12+` with `uv` (`uv sync --extra dev`)
- Node.js `20+` (`cd frontend && npm ci`)
- Optional live Media-Cron companion worker (or simulate worker HTTP calls directly via `curl` against `/api/v1/integrations/media-cron/*`).

---

## 2. Automated Verification Suite (Zero External Media-Cron Required)

All Media-Cron protocol flows, push webhooks, concurrent worker claims, lease expirations, and ad-hoc submissions are verified deterministically via `httpx.MockTransport` and async ASGI fixtures:

```bash
# 1. Unit tests (path traversal/containment, protocol header 426, RBAC curator vs admin vs readonly,
#    lease fencing 409, idempotent replay, backoff/reaper, Principle-II fallback skipped directives)
uv run pytest -q tests/unit/test_media_cron_integration.py

# 2. Push trigger plugin contract tests (assert_plugin_contract_compliance, HMAC-SHA256 signature,
#    local_cli admin + allow_custom_scripts security gate, secret masking)
uv run pytest -q tests/contract/test_media_cron_plugin.py

# 3. Full async ASGI E2E integration tests (standalone zero-regression, delegated import lifecycle,
#    concurrent worker claim race, push trigger wake-up + drop resilience, managed-downloads snapshot,
#    ad-hoc staged/already_organized/auto-add, review escalation, disabled domain 404, 0009 migration)
uv run pytest -q tests/integration/test_media_cron_e2e.py

# 4. Frontend Media-Cron Integration panel & Import Settings tests
cd frontend && npx tsc --noEmit && npm test -- --run src/__tests__/MediaCronIntegrationPanel.test.tsx && npm run build && cd ..

# 5. Full repository static analysis & regression suite
uv run ruff check src tests examples scripts
uv run mypy src tests examples
uv run pytest -q
```

---

## 3. Manual End-to-End Validation Scenarios

### Scenario A — Standalone Independence (`SC-001`, `FR-001`)

1. Start Media Harvester with default settings (`execution_mode: "builtin"` on all domains):
   ```bash
   HARVESTER_ENABLED_MEDIA_TYPES=movies,books HARVESTER_AUTH_MODE=none media-harvester serve
   ```
2. Query `GET /api/v1/system/health` → confirm `media_cron.worker_health` reports `ok` with zero Media-Cron warnings.
3. Complete a standard Movie import → confirm Media Harvester imports via `SafeFileTransferEngine` with zero delegated jobs created.

### Scenario B — Delegated Import Lifecycle, Fencing & Idempotent Replay (`SC-002`, `SC-004`, `FR-004`–`FR-008`)

1. Enable delegation for Movies only (`PUT /api/v1/movies/import-settings` with `execution_mode: "media_cron"`), leaving Books on `"builtin"`.
2. Trigger a completed Movie download → verify a unified `job_type: "import_download"` job is created in `GET /api/v1/integrations/media-cron/jobs` containing authoritative metadata, canonical Harvester target paths, `recycle_bin_path`, and `suppress_media_server_notify: true` (and verify no local file transfer ran).
3. As a `curator`-role API key scoped to `movies`:
   - Call `GET /api/v1/integrations/media-cron/handshake` with `X-Integration-Protocol: 1` → verify `delegated_media_types: ["movies"]`.
   - Call `POST /api/v1/integrations/media-cron/jobs/claim` with `dry_run: true` → verify preview returns `lease_token: null` and job remains `pending`.
   - Call `POST /api/v1/integrations/media-cron/jobs/claim` with `dry_run: false` → receive `lease_token`; verify a second concurrent claim returns `jobs: []`.
   - Call `POST /api/v1/integrations/media-cron/jobs/{job_id}/heartbeat` with the valid `lease_token` → verify `lease_expires_at` extends; verify a bogus/stale `lease_token` returns `409 Conflict`.
   - Place the destination file at the authorized canonical root-folder path and call `POST /api/v1/integrations/media-cron/jobs/{job_id}/complete` with `idempotency_key` → verify `200 OK`, library file & immutable History created, download marked `imported`, and centralized notifications dispatched.
   - Replay the exact same `/complete` payload with the same `idempotency_key` → verify `200 OK` with `"idempotent_replay": true` and zero duplicate files or notifications.

### Scenario C — Optional Push Trigger & Pull Resilience (`SC-003`, `FR-012`, `FR-013`)

1. Add a `notifications.media_cron` target via **Settings → Notifications** (or `POST /api/v1/notifications/targets`) with `transport: "webhook"`, `webhook_url`, and `webhook_secret`, subscribed to `on_delegated_job_ready`.
2. Click **Test Connection** → verify signed `X-Harvester-Event: media_cron.test` webhook with valid `X-Harvester-Signature` arrives and secrets remain masked.
3. Point `webhook_url` to an unreachable host and enqueue a delegated job → verify the job stays durably `pending` and succeeds when claimed by a scheduled poll.

### Scenario D — Deconfliction Snapshot, Ad-Hoc Intake & Unified Triage (`SC-005`, `SC-006`, `FR-014`–`FR-016`)

1. Query `GET /api/v1/integrations/media-cron/managed-downloads` → verify active Harvester categories, download client IDs, tracked hashes, and source paths are returned strictly for enabled domains (targeting a disabled domain like `tv` returns `404`).
2. Submit `POST /api/v1/integrations/media-cron/adhoc-intake` for an untracked movie with `auto_add_untracked_adhoc: false` (default) → verify `status: "manual_import_required"` and `on_manual_interaction_required` notification fired.
3. Enable `auto_add_untracked_adhoc: true` on Movies and submit a high-confidence `already_organized` movie inside the Movies root folder → verify `auto_created: true`, entry created **unmonitored** by default, and centralized notification dispatched.
4. Submit `POST /api/v1/integrations/media-cron/review-events` (`event_type: "corrupt_container"`) → verify the item appears in `GET /api/v1/integrations/media-cron/review-items` and triggers `on_manual_interaction_required` within 15 seconds.

### Scenario E — Principle-II-Safe Built-In Fallback (`FR-011`, `US5/AC4`)

1. Enqueue a delegated Books job requesting `ebook_convert_epub: true` while no Media-Cron worker is running.
2. Call `POST /api/v1/integrations/media-cron/jobs/{job_id}/fallback-builtin` as `admin`:
   - Verify the job transitions to `fallback_builtin` and clears `lease_token`.
   - Verify Media Harvester imports the original file via its built-in engine (zero conversion, zero sidecar/tag writes).
   - Verify immutable History records `fallback_from_media_cron: true` and `skipped_media_cron_directives: ["ebook_convert_epub"]`.

---

## 4. Reference Contracts

- Full HTTP request/response schemas, RBAC matrix, and webhook signature format: [contracts/media-cron-integration-api.md](contracts/media-cron-integration-api.md)
- Database tables (`0009_media_cron_integration`), state machine, and config schemas: [data-model.md](data-model.md)
