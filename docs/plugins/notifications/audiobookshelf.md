# Audiobookshelf Notification Plugin

> **Plugin ID**: `notifications.audiobookshelf` · **Category**: `notifications` · **API Version**: `1`

The built-in **Audiobookshelf** plugin triggers read-only library scans via Audiobookshelf's REST API (`/api/libraries/{id}/scan`) whenever Media Harvester imports, upgrades, renames, or deletes audiobooks or eBooks.

---

## Capabilities & Routing Defaults

| Property | Value |
| :--- | :--- |
| Refresh Granularity | **Library Scan** (specific `library_id` or all matching libraries) |
| Read-Only Scan | **Yes** (never writes `metadata.json`/cover sidecars or mutates `.m4b` tags) |
| Supports Path Mapping | **Yes** |
| Default Triggers | `on_import`, `on_upgrade`, `on_rename`, `on_delete` |
| Default Debounce | `5.0` seconds |
| Admin Required | No |

---

## Configuration Reference

### Plugin Settings (`settings`)

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `base_url` | Audiobookshelf URL | `string` (URI) | **Required** | Valid `http://` or `https://` URL | No | Base URL of your Audiobookshelf server (e.g., `http://audiobookshelf:13378`). |
| `api_token` | API Token | `string` (`SecretStr`) | **Required** | Write-only | **Yes** | Audiobookshelf Bearer API token (found under **Settings → Users → Account → API Token**). Encrypted at rest and never logged. |
| `library_id` | Library ID (Optional) | `string` | `""` | Optional library UUID | No | Specific Audiobookshelf library ID to scan. Leave blank to scan all libraries automatically. |
| `verify_ssl` | Verify SSL Certificate | `boolean` | `true` | — | No | Verify TLS certificates when connecting over `https://`. |

### Target Routing Fields

Supports `media_types` (recommended: `["audiobooks"]` or `["audiobooks", "books"]`), `triggers`, `tags`, `path_mappings`, and `debounce_seconds` (`0.0`–`300.0`, default `5.0`).

---

## Setup Examples

### 1. Shared Infrastructure Config Sync (`shared-infra.yaml`)

```yaml
version: 1
on_missing: disable

notifications:
  - sync_id: abs-audiobooks
    plugin_id: notifications.audiobookshelf
    display_name: "Audiobookshelf"
    media_types: ["audiobooks"]
    triggers: ["on_import", "on_upgrade", "on_rename", "on_delete"]
    debounce_seconds: 5.0
    settings:
      base_url: "http://audiobookshelf:13378"
      api_token: "${ABS_API_TOKEN}"
      library_id: ""
      verify_ssl: true
```

### 2. REST API (`POST /api/v1/notifications/targets`)

```bash
curl -X POST http://localhost:8989/api/v1/notifications/targets \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "notifications.audiobookshelf",
    "display_name": "Audiobookshelf",
    "enabled": true,
    "media_types": ["audiobooks"],
    "settings": {
      "base_url": "http://audiobookshelf:13378",
      "api_token": "your-audiobookshelf-token",
      "library_id": "",
      "verify_ssl": true
    }
  }'
```

---

## Operational Notes & Troubleshooting

- **Multi-Library Setup**: If you maintain separate Audiobookshelf libraries for Audiobooks and eBooks, configure two target instances—each pinned to its respective `library_id` and `media_types` (`["audiobooks"]` vs. `["books"]`).
- **Disabled-Domain Skip**: In a dedicated fleet using `shared-infra.yaml`, instances where `audiobooks` is disabled automatically skip syncing `notifications.audiobookshelf` targets scoped to `media_types: ["audiobooks"]`.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
