# Media-Cron Delegated Processing & Ad-Hoc Integration Guide

Media Harvester can operate **100% standalone** (default `execution_mode="builtin"` on every media domain) OR optionally integrate with **Media-Cron** as a delegated post-download execution engine and ad-hoc media feeder.

In an integrated deployment:
- **Media Harvester** remains the authoritative brain: indexer searching, grabbing via external download clients, quality/upgrade decisions, catalog metadata, naming templates, and centralized media server / chat notifications.
- **Media-Cron** handles specialized post-download execution per opted-in domain: container integrity checks, junk/sample cleanup, optional Books e-book conversion (`epub`) & OPF/UDC tagging, native/custom transfers with failure resumption, and optional post-import torrent seeding relocation.

---

## 1. Enabling Per-Domain Delegation

Delegation is strictly opt-in per enabled media domain under **Settings → Import Settings** (or `PUT /api/v1/{media_type}/import-settings`):

```bash
curl -X PUT http://localhost:8989/api/v1/books/import-settings \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_ADMIN_API_KEY" \
  -d '{
    "execution_mode": "media_cron",
    "media_cron_options": {
      "validate_integrity": true,
      "purge_junk": true,
      "purge_samples": true,
      "ebook_convert_epub": true,
      "ebook_inject_opf_udc": true,
      "relocate_seed_enabled": false,
      "auto_add_untracked_adhoc": false,
      "fallback_to_builtin_after_seconds": null,
      "max_attempts": 3,
      "lease_seconds": 900
    }
  }'
```

- `ebook_convert_epub` and `ebook_inject_opf_udc` are honored strictly on the `books` domain.
- Unconfigured domains stay on `execution_mode="builtin"` with zero dependency on Media-Cron.

---

## 2. Authentication, Protocol Versioning & RBAC

Media-Cron authenticates using standard Media Harvester rotatable API keys (`X-Api-Key`) and sends `X-Integration-Protocol: 1`:

| Endpoint Group | Required Role | Domain Scoping |
| :--- | :--- | :--- |
| Worker runtime (`/handshake`, `/workers/heartbeat`, `/managed-downloads`, `/jobs/claim`, `/jobs/{id}/heartbeat`, `/jobs/{id}/complete`, `/jobs/{id}/fail`, `/adhoc-intake`, `/review-events`, `/review-events/{id}/status`) | `curator` or `admin` | Restricted to `allowed_media_types ∩ enabled_media_types`; disabled domains return `404` |
| Admin management (`/status`, `GET /jobs`, `POST /jobs/{id}/retry`, `POST /jobs/{id}/fallback-builtin`, `GET /review-items`, `POST /review-items/{id}/dismiss`, `PUT /api/v1/{media_type}/import-settings`) | `admin` | Instance-wide |

Incompatible major protocol headers return `426 Upgrade Required` with `{"supported_versions": ["1"]}`.

---

## 3. Canonical Path Namespace & Container Mounts

Media Harvester **always** emits and expects paths in **Media Harvester's own canonical local path namespace** across delegated jobs, deconfliction snapshots, completion callbacks, ad-hoc intake, and review escalations.

If Media-Cron runs in a container with different mount prefixes (for example `/data/library` vs Media Harvester's `/media`), configure mount prefix translation inside **Media-Cron** so all paths exchanged over HTTP match Media Harvester's local paths. Every reported destination path is strictly verified read-only for root-folder containment (blocking `..` traversal and out-of-root paths).

---

## 4. Hybrid Pull Queue & Optional Push Wake-Up Trigger

1. **Durable Pull (Always Available)**: Media-Cron polls `POST /api/v1/integrations/media-cron/jobs/claim` (supports `dry_run: true` preview, atomic single-owner leasing with fencing `lease_token`, and idempotent `/complete` & `/fail` callbacks). In v1, Media Harvester emits unified `import_download` jobs carrying all embedded processing/conversion/relocation directives (`post_process` and `relocate_seed` remain reserved for future use).
2. **Optional Low-Latency Push**: Configure the built-in [`notifications.media_cron`](../plugins/notifications/media-cron.md) plugin to send HMAC-SHA256 signed wake-up webhooks (or opt-in `admin` + `HARVESTER_ALLOW_CUSTOM_SCRIPTS=true` local CLI triggers) immediately when a job is enqueued.

---

## 5. Torrent Deconfliction, Ad-Hoc Intake & Built-In Fallback

- **Torrent Deconfliction (`GET /managed-downloads`)**: Returns Harvester-managed categories, client profiles, active tracked download hashes, and managed source root paths for enabled domains so Media-Cron skips Harvester-owned downloads during standalone scans.
- **Ad-Hoc Intake (`POST /adhoc-intake`)**: Accepts `staged_for_import` and `already_organized` items. Matching tracked entries import/register automatically with centralized notifications. Untracked items route to **Manual Import** by default (`auto_add_untracked_adhoc: false`); enabling `auto_add_untracked_adhoc: true` on a domain allows auto-creating high-confidence metadata matches as **unmonitored** entries using default root folder and quality profile settings.
- **Unified Triage & Built-In Fallback**: Terminal Media-Cron failures and `/review-events` escalations surface in **Settings → Media-Cron Integration** and emit `on_manual_interaction_required` alerts. If Media-Cron goes offline, `media_cron.worker_health` warns administrators, `core.media_cron_lease_reaper` reclaims expired leases and prunes aged records (`HARVESTER_MEDIA_CRON_JOB_RETENTION_DAYS`), and manual or opt-in timeout fallback runs Media Harvester's standard non-destructive built-in importer (skipping Media-Cron-only directives like e-book conversion or torrent relocation and recording them in immutable History).

---

[← Media-Cron Push Trigger Plugin Reference](../plugins/notifications/media-cron.md) · [← Back to Main README](../../README.md)
