# Phase 1 Interface Contracts: Notifications & Media Server Refresh Hooks (`011-notifications-media-hooks`)

**Base Prefix**: `/api/v1/notifications`
**Schema Standard**: OpenAPI 3.1 auto-generated via FastAPI + Pydantic v2 strict models.

---

## 1. RBAC Access Control Matrix

| Role | Permitted Notification Operations |
|---|---|
| `readonly` | `GET /catalog`, `GET /targets`, `GET /targets/{id}`, `GET /deliveries` (all secrets masked/redacted) |
| `curator` (scoped to media types) | Everything in `readonly` PLUS: Create/Update/Delete/Test targets bound strictly to their allowed media types (cannot configure `on_health_issue`/`on_health_restored` global targets, cannot create `notifications.custom_script`), Retry deliveries belonging to their allowed media types |
| `admin` | Full access across all media types, global health triggers, Delivery History across all domains, and (when `HARVESTER_ALLOW_CUSTOM_SCRIPTS=true`) `notifications.custom_script` targets |

---

## 2. REST Endpoints (`/api/v1/notifications/*`)

### Plugin Catalog & Schema Discovery
- `GET /api/v1/notifications/catalog`
  - Returns all discovered `category="notifications"` plugins (both built-in and third-party entry-point/local plugins) with:
    - `plugin_id`, `name`, `version`, `description`, `source`
    - `config_schema` (JSON Schema rendered dynamically by `DynamicPluginForm`, including `secret: true` markers)
    - `supported_triggers`, `default_triggers`, `default_debounce_seconds`, `supports_path_mapping`, `requires_admin`, `available` (e.g., `notifications.custom_script` reports `available=false` with explanation when `HARVESTER_ALLOW_CUSTOM_SCRIPTS=false`).

### Notification Targets CRUD & Testing
- `GET /api/v1/notifications/targets?media_type={optional}`
  - Lists configured notification targets (filtered by optional `media_type` for per-domain Settings panels, and scoped by RBAC) with masked secret fields, bound media types, triggers, tags, path mappings, debounce window, and circuit-breaker health state.
- `POST /api/v1/notifications/targets`
  - Creates a new Notification Target (`plugin_id`, `display_name`, `enabled`, `media_types`, `triggers`, `tags`, `path_mappings`, `debounce_seconds`, `settings`). Validates `media_types` against enabled domains and enforces `allow_custom_scripts` + `admin` gate.
- `GET /api/v1/notifications/targets/{instance_id}`
  - Fetch single Notification Target (masked secrets).
- `PUT /api/v1/notifications/targets/{instance_id}`
  - Update target routing rules, triggers, tags, path mappings, debounce window, enabled flag, or settings (blank secret fields preserve existing encrypted secret).
- `DELETE /api/v1/notifications/targets/{instance_id}`
  - Remove target and cascade-delete routing config and deliveries.
- `POST /api/v1/notifications/targets/test-draft`
  - Test an unsaved notification configuration (`plugin_id`, `settings`, optional `path_mappings`), returning `{ok, message, latency_ms, details}` with all secrets redacted.
- `POST /api/v1/notifications/targets/{instance_id}/test`
  - Dispatch a live test notification using saved encrypted credentials (`{ok, message, latency_ms, details}`).

### Delivery Audit History & Retry
- `GET /api/v1/notifications/deliveries?media_type={optional}&instance_id={optional}&status={optional}&limit=50`
  - Lists recent persisted notification deliveries (newest first) with status (`pending`, `retrying`, `delivered`, `failed`), `attempt_count`, `coalesced_count`, `latency_ms`, redacted `error_message`, and timestamps.
- `POST /api/v1/notifications/deliveries/{delivery_id}/retry`
  - Immediately re-queues and dispatches a `failed` delivery, returning the updated `NotificationDeliveryDTO`.

---

## 3. Canonical `NotificationEvent` Schema

```json
{
  "event_id": "uuid",
  "trigger": "on_import",
  "media_type": "movies",
  "timestamp": "2026-12-02T20:00:00Z",
  "item_summary": {
    "item_id": "uuid",
    "title": "Dune",
    "year": 2021,
    "parent_title": null,
    "external_ids": {"tmdb": "438631"}
  },
  "release_summary": {
    "release_title": "Dune.2021.2160p.WEB-DL.mkv",
    "quality_id": "webdl_2160p",
    "quality_title": "WEBDL-2160p",
    "custom_formats": ["HDR10"],
    "indexer_id": "idx-1",
    "download_client_id": "dc-1"
  },
  "file_paths": ["/media/movies/Dune (2021)/Dune (2021).mkv"],
  "folder_paths": ["/media/movies/Dune (2021)"],
  "is_upgrade": false,
  "tags": ["4k-requests"],
  "coalesced_count": 1,
  "details": {}
}
```

---

## 4. Built-In Plugin Config Schemas (12 Built-Ins)

| Plugin ID | Category | Default Debounce | Secret Fields (Masked & Encrypted) |
|---|---|---:|---|
| `notifications.plex` | Media Server | `5.0s` | `plex_token` |
| `notifications.jellyfin_emby` | Media Server | `5.0s` | `api_key` |
| `notifications.navidrome` | Media Server | `5.0s` | `password` |
| `notifications.audiobookshelf` | Media Server | `5.0s` | `api_token` |
| `notifications.kavita` | Media Server | `5.0s` | `api_key` |
| `notifications.komga` | Media Server | `5.0s` | `api_key`, `password` |
| `notifications.webhook` | Messaging/Automation | `0.0s` | `hmac_secret`, `auth_header_value` |
| `notifications.discord` | Messaging | `5.0s` | `webhook_url` |
| `notifications.ntfy` | Messaging | `5.0s` | `access_token` |
| `notifications.gotify` | Messaging | `5.0s` | `app_token` |
| `notifications.smtp` | Messaging | `5.0s` | `password` |
| `notifications.custom_script` | Automation (Admin Boot Opt-In) | `0.0s` | *(none; executable path validated, no shell)* |

---

## 5. Frontend UI Contract (`frontend/src/components/NotificationsPanel.tsx`)

- Reusable `<NotificationsPanel mediaType?: MediaType isAdmin: boolean />` rendered in:
  - Global **Settings** (`SettingsPage.tsx`) showing all enabled media types + Health triggers + Delivery History.
  - Per-domain Settings (optional `mediaType` prop scoping targets & deliveries strictly to that domain).
- Uses the existing `<DynamicPluginForm />` component so **zero** hardcoded per-plugin frontend forms exist (Constitution Principle V).
- Displays trigger checkboxes (`on_grab`, `on_import`, `on_upgrade`, `on_rename`, `on_delete`, `on_download_failed`, `on_manual_interaction_required`, `on_health_issue`, `on_health_restored`), tag filters, remote path translation rows (for media servers), debounce seconds, **Test Draft** / **Test Saved** buttons with latency/error banner, and **Delivery History** table with **Retry** button for failed deliveries.
