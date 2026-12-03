# Kavita Notification Plugin

> **Plugin ID**: `notifications.kavita` · **Category**: `notifications` · **API Version**: `1`

The built-in **Kavita** plugin triggers read-only folder or library scans on your Kavita eBook/comics server whenever Media Harvester imports, upgrades, renames, or deletes books (EPUB, PDF, CBZ, CBR, etc.). It exchanges your OPDS/Plugin API key for a short-lived JWT automatically and prefers targeted folder scans (`/api/library/scan-folder`) with optional fallback to full library scans.

---

## Capabilities & Routing Defaults

| Property | Value |
| :--- | :--- |
| Refresh Granularity | **Targeted Folder Scan** (`/api/library/scan-folder`), falling back to `library_id` scan |
| Read-Only Scan | **Yes** (zero Calibre sidecars, zero Kavita DB writes) |
| Supports Path Mapping | **Yes** (maps Harvester book folders to Kavita container paths) |
| Default Triggers | `on_import`, `on_upgrade`, `on_rename`, `on_delete` |
| Default Debounce | `5.0` seconds |
| Admin Required | No |

---

## Configuration Reference

### Plugin Settings (`settings`)

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `base_url` | Kavita URL | `string` (URI) | **Required** | Valid `http://` or `https://` URL | No | Base URL of your Kavita server (e.g., `http://kavita:5000`). |
| `api_key` | OPDS / Plugin API Key | `string` (`SecretStr`) | **Required** | Write-only | **Yes** | Kavita API key (from **User Profile → 3rd Party Clients**), automatically exchanged for a short-lived Bearer JWT via `/api/Plugin/authenticate`. Encrypted at rest and never logged. |
| `library_id` | Library ID (Optional) | `integer \| null` | `null` | `>= 1` | No | Optional fallback Kavita numeric library ID scanned when a targeted folder scan cannot be matched. |
| `verify_ssl` | Verify SSL Certificate | `boolean` | `true` | — | No | Verify TLS certificates when connecting over `https://`. |

### Target Routing Fields

Supports `media_types` (recommended: `["books"]`), `triggers`, `tags`, `path_mappings`, and `debounce_seconds` (`0.0`–`300.0`, default `5.0`).

---

## Setup Examples

### 1. Shared Infrastructure Config Sync (`shared-infra.yaml`)

```yaml
version: 1
on_missing: disable

notifications:
  - sync_id: kavita-books
    plugin_id: notifications.kavita
    display_name: "Kavita Books"
    media_types: ["books"]
    triggers: ["on_import", "on_upgrade", "on_rename", "on_delete"]
    path_mappings:
      - from_prefix: "/media/books"
        to_prefix: "/books"
    settings:
      base_url: "http://kavita:5000"
      api_key: "${KAVITA_API_KEY}"
      library_id: 1
      verify_ssl: true
```

### 2. REST API (`POST /api/v1/notifications/targets`)

```bash
curl -X POST http://localhost:8989/api/v1/notifications/targets \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "notifications.kavita",
    "display_name": "Kavita Books",
    "enabled": true,
    "media_types": ["books"],
    "path_mappings": [{"from_prefix": "/media/books", "to_prefix": "/books"}],
    "settings": {
      "base_url": "http://kavita:5000",
      "api_key": "your-kavita-api-key",
      "library_id": 1,
      "verify_ssl": true
    }
  }'
```

---

## Operational Notes & Troubleshooting

- **Admin Account API Key**: Ensure the Kavita API key belongs to an administrator account so `/api/library/scan-folder` and `/api/library/scan` are permitted.
- **Path Mappings for Folder Scans**: Kavita's `/api/library/scan-folder` expects the folder path as seen inside the Kavita container. Configure `path_mappings` if Media Harvester mounts `/media/books` while Kavita mounts `/books`.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
