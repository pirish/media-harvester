# Phase 1 Data Model: Notifications & Media Server Refresh Hooks (`011-notifications-media-hooks`)

**Date**: 2026-12-02
**Branch**: `011-notifications-media-hooks`
**Migration Revision**: `0006_notifications` (`src/media_harvester/core/db/migrations/0006_notifications.py`, revises `0005_decision_engine_and_import`)

Compatible with both SQLite (WAL mode) and PostgreSQL 16+ (including per-instance schema isolation).

---

## Entity-Relationship Overview

```mermaid
erDiagram
    plugin_instances ||--|| notification_target_configs : "routing_rules"
    plugin_instances ||--o{ notification_deliveries : "audit_and_retry_queue"
```

---

## Tables & Columns

### 1. `notification_target_configs`
1:1 routing, trigger, tag-filter, path-translation, and debounce metadata attached to every `plugin_instances` row with `category = 'notifications'`.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `instance_id` | `String(36)` | PK, FK -> `plugin_instances.instance_id` ON DELETE CASCADE | Links directly to encrypted plugin settings, `display_name`, `enabled`, `media_types_json` |
| `triggers_json` | `Text` | NOT NULL, default `'[]'` | JSON list of subscribed triggers (`on_grab`, `on_import`, `on_upgrade`, `on_rename`, `on_delete`, `on_download_failed`, `on_manual_interaction_required`, `on_health_issue`, `on_health_restored`) |
| `tags_json` | `Text` | NOT NULL, default `'[]'` | Optional item tag filter list (`[]` = match all items; non-empty = match when any tag overlaps) |
| `path_mappings_json` | `Text` | NOT NULL, default `'[]'` | JSON list of `{"from_prefix": "...", "to_prefix": "..."}` translations for media server scans |
| `debounce_seconds` | `Float` | NOT NULL, default `5.0` | Burst coalescing window (`>= 0.0`, `0.0` = immediate per-event delivery) |
| `created_at` | `DateTime(tz)` | NOT NULL | UTC |
| `updated_at` | `DateTime(tz)` | NOT NULL | UTC |

### 2. `notification_deliveries`
Persisted out-of-band delivery queue & audit history supporting bounded exponential-backoff retries (`FR-006`, `FR-009`, `SC-006`).

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `delivery_id` | `String(36)` | PK | UUIDv4 |
| `instance_id` | `String(36)` | FK -> `plugin_instances.instance_id` ON DELETE CASCADE, NOT NULL, INDEX | Target notification instance |
| `target_name` | `String(128)` | NOT NULL | Snapshot of target display name |
| `plugin_id` | `String(64)` | NOT NULL | Snapshot of plugin ID (e.g., `notifications.plex`, `notifications.discord`) |
| `event_id` | `String(36)` | NOT NULL, INDEX | Originating `NotificationEvent.event_id` |
| `trigger` | `String(64)` | NOT NULL, INDEX | Canonical trigger name |
| `media_type` | `String(32)` | NOT NULL, INDEX | `movies`, `audiobooks`, `tv`, `music`, `books`, or `core` |
| `coalesce_key` | `String(256)` | NULLABLE | Coalescing group key when debounced |
| `coalesced_count` | `Integer` | NOT NULL, default `1` | Number of raw events merged into this delivery |
| `payload_json` | `Text` | NOT NULL | Secret-redacted serialized `NotificationEvent` (for retries & audit) |
| `status` | `String(24)` | NOT NULL, INDEX | `pending` \| `retrying` \| `delivered` \| `failed` |
| `attempt_count` | `Integer` | NOT NULL, default `0` | Delivery attempts made so far |
| `max_attempts` | `Integer` | NOT NULL, default `3` | Retry ceiling |
| `next_retry_at` | `DateTime(tz)` | NULLABLE, INDEX | Scheduled retry timestamp when `status == 'retrying'` |
| `latency_ms` | `Integer` | NULLABLE | Last attempt latency |
| `error_message` | `Text` | NULLABLE | Secret-redacted error diagnostic |
| `created_at` | `DateTime(tz)` | NOT NULL, INDEX | UTC |
| `completed_at` | `DateTime(tz)` | NULLABLE | UTC when `delivered` or permanently `failed` |

---

## State Transitions

```mermaid
stateDiagram-v2
    [*] --> pending : Enqueued (immediate or debounce flush)
    pending --> delivered : Dispatch succeeded
    pending --> retrying : Transient error (attempt < max_attempts)
    pending --> failed : Non-retryable error or max_attempts reached
    retrying --> delivered : Retry succeeded
    retrying --> retrying : Retry failed (attempt < max_attempts, backoff 30s/120s/300s)
    retrying --> failed : Retry failed (attempt >= max_attempts)
    failed --> pending : Operator triggers Manual Retry
```

## Validation & Security Rules

1. **Enabled Media Types Only (`SC-007`)**: `media_types` bound on a notification target MUST be a subset of the instance's `enabled_media_types` (or empty/`core` for health-only global targets). Disabled domains are rejected with `422`.
2. **Custom Script Gate (`Q2`)**: Creating, editing, testing, or executing a `notifications.custom_script` target MUST fail with `403` whenever `config.allow_custom_scripts` is `False` OR the caller is not `admin`.
3. **Secret Redaction**: `payload_json` and `error_message` are always passed through `redact_string()` before persisting to `notification_deliveries`.
4. **Upgrade vs. Import Exclusivity (`Q4`)**: First-time imports emit `on_import` (`is_upgrade=False`); quality upgrades emit `on_upgrade` (`is_upgrade=True`) — never both for the same operation.
5. **Health Edge Transitions (`Q5`)**: `HealthService` compares persisted `HealthCheckResult.severity` before updating; `on_health_issue` emits only on `ok/None -> warning/error` or `warning -> error`; `on_health_restored` emits only on `warning/error -> ok`.
