# Komga Notification Plugin

> **Plugin ID**: `notifications.komga` · **Category**: `notifications` · **API Version**: `1`

The built-in **Komga** plugin triggers read-only Komga library scans (`/api/v1/libraries/{id}/scan`) for eBooks, comics, and manga whenever Media Harvester imports, upgrades, renames, or deletes files in the **Books** domain. Supports both Komga `X-API-Key` authentication (recommended) and optional HTTP Basic Auth.

---

## Capabilities & Routing Defaults

| Property | Value |
| :--- | :--- |
| Refresh Granularity | **Library Scan** (specific `library_id` or all libraries) |
| Read-Only Scan | **Yes** (never writes sidecar files or modifies Komga's DB) |
| Supports Path Mapping | **Yes** |
| Default Triggers | `on_import`, `on_upgrade`, `on_rename`, `on_delete` |
| Default Debounce | `5.0` seconds |
| Admin Required | No |

---

## Configuration Reference

### Plugin Settings (`settings`)

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `base_url` | Komga URL | `string` (URI) | **Required** | Valid `http://` or `https://` URL | No | Base URL of your Komga server (e.g., `http://komga:25600`). |
| `api_key` | API Key (Recommended) | `string \| null` (`SecretStr`) | `null` | Write-only (preferred auth) | **Yes** | Komga `X-API-Key` token (generated in **Account Settings → API Keys**). Encrypted at rest and never logged. |
| `username` | Username (Optional Basic Auth) | `string` | `""` | Optional (used if `api_key` is unset) | No | Komga account email/username for HTTP Basic authentication. |
| `password` | Password (Optional Basic Auth) | `string \| null` (`SecretStr`) | `null` | Write-only (used with `username`) | **Yes** | Komga account password for HTTP Basic authentication. |
| `library_id` | Library ID (Optional) | `string` | `""` | Optional Komga library ID | No | Specific Komga library ID to scan; leave blank to scan all libraries. |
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
  - sync_id: komga-books
    plugin_id: notifications.komga
    display_name: "Komga Library"
    media_types: ["books"]
    triggers: ["on_import", "on_upgrade", "on_rename", "on_delete"]
    settings:
      base_url: "http://komga:25600"
      api_key: "${KOMGA_API_KEY}"
      library_id: ""
      verify_ssl: true
```

### 2. REST API (`POST /api/v1/notifications/targets`)

```bash
curl -X POST http://localhost:8989/api/v1/notifications/targets \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "notifications.komga",
    "display_name": "Komga",
    "enabled": true,
    "media_types": ["books"],
    "settings": {
      "base_url": "http://komga:25600",
      "api_key": "your-komga-api-key",
      "library_id": "",
      "verify_ssl": true
    }
  }'
```

---

## Operational Notes & Troubleshooting

- **Authentication Precedence**: If `api_key` is supplied, Media Harvester authenticates using the `X-API-Key` header (recommended for Komga `>= 1.13`). Otherwise, it falls back to HTTP Basic Auth with `username` and `password`.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
