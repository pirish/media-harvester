# Jellyfin / Emby Notification Plugin

> **Plugin ID**: `notifications.jellyfin_emby` · **Category**: `notifications` · **API Version**: `1`

The built-in **Jellyfin / Emby** plugin sends read-only, targeted `/Library/Media/Updated` notifications whenever Media Harvester imports, upgrades, renames, or deletes media files. It supports both **Jellyfin** and **Emby** servers through a single flavor selector, respects container path mappings, and coalesces bulk imports to prevent redundant scans.

---

## Capabilities & Routing Defaults

| Property | Value |
| :--- | :--- |
| Refresh Granularity | **Targeted Path Refresh** (`/Library/Media/Updated`) |
| Read-Only Scan | **Yes** (never writes `.nfo`/poster sidecars or mutates server DB) |
| Supports Path Mapping | **Yes** |
| Default Triggers | `on_import`, `on_upgrade`, `on_rename`, `on_delete` |
| Default Debounce | `5.0` seconds |
| Admin Required | No |

---

## Configuration Reference

### Plugin Settings (`settings`)

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `server_flavor` | Server Flavor | `enum` | `"jellyfin"` | `jellyfin`, `emby` | No | Target server software (`jellyfin` or `emby`). |
| `base_url` | Server URL | `string` (URI) | **Required** | Valid `http://` or `https://` URL | No | Base URL of your Jellyfin or Emby server (e.g., `http://jellyfin:8096`). |
| `api_key` | API Key | `string` (`SecretStr`) | **Required** | Write-only | **Yes** | Jellyfin or Emby API key (created in **Dashboard → API Keys**). Encrypted at rest and never logged. |
| `verify_ssl` | Verify SSL Certificate | `boolean` | `true` | — | No | Verify TLS certificates when connecting over `https://`. |

### Target Routing Fields

Supports `media_types`, `triggers`, `tags`, `path_mappings` (`from_prefix` -> `to_prefix`), and `debounce_seconds` (`0.0`–`300.0`, default `5.0`).

---

## Setup Examples

### 1. Shared Infrastructure Config Sync (`shared-infra.yaml`)

```yaml
version: 1
on_missing: disable

notifications:
  - sync_id: jellyfin-main
    plugin_id: notifications.jellyfin_emby
    display_name: "Jellyfin Server"
    media_types: ["movies", "tv", "music"]
    triggers: ["on_import", "on_upgrade", "on_rename", "on_delete"]
    path_mappings:
      - from_prefix: "/media"
        to_prefix: "/data/media"
    settings:
      server_flavor: "jellyfin"
      base_url: "http://jellyfin:8096"
      api_key: "${JELLYFIN_API_KEY}"
      verify_ssl: true
```

### 2. REST API (`POST /api/v1/notifications/targets`)

```bash
curl -X POST http://localhost:8989/api/v1/notifications/targets \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "notifications.jellyfin_emby",
    "display_name": "Jellyfin",
    "enabled": true,
    "media_types": ["movies", "tv"],
    "settings": {
      "server_flavor": "jellyfin",
      "base_url": "http://jellyfin:8096",
      "api_key": "your-jellyfin-api-key",
      "verify_ssl": true
    }
  }'
```

---

## Operational Notes & Troubleshooting

- **Path Mapping Accuracy**: Jellyfin/Emby uses the reported path in `/Library/Media/Updated` to perform a surgical refresh. If paths differ between containers, add `path_mappings` so Jellyfin/Emby avoids scanning the entire library.
- **Subpath Deployments**: If Jellyfin/Emby is served under a reverse-proxy subpath (e.g., `https://media.example.com/jellyfin`), include that subpath directly in `base_url`.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
