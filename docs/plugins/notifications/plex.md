# Plex Media Server Notification Plugin

> **Plugin ID**: `notifications.plex` · **Category**: `notifications` · **API Version**: `1`

The built-in **Plex Media Server** plugin triggers **read-only, targeted library section scans** whenever Media Harvester imports, upgrades, renames, or deletes media files. It strictly uses Plex's official HTTP scan API and never writes `.nfo`/artwork sidecars or touches Plex's internal SQLite database.

---

## Capabilities & Routing Defaults

| Property | Value |
| :--- | :--- |
| Refresh Granularity | **Targeted Path Refresh** (scans only affected folder/section) |
| Read-Only Scan | **Yes** (zero sidecars, zero Plex DB access) |
| Supports Path Mapping | **Yes** (translates Harvester library paths to Plex container paths) |
| Default Triggers | `on_import`, `on_upgrade`, `on_rename`, `on_delete` |
| Default Debounce | `5.0` seconds (coalesces burst imports such as full TV seasons into a single scan) |
| Admin Required | No |

---

## Configuration Reference

### Plugin Settings (`settings`)

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `base_url` | Plex Server URL | `string` (URI) | **Required** | Valid `http://` or `https://` URL | No | Base URL of your Plex Media Server (e.g., `http://plex:32400`). |
| `plex_token` | X-Plex-Token | `string` (`SecretStr`) | **Required** | Write-only | **Yes** | Plex authentication token (`X-Plex-Token`). Encrypted at rest and never logged. |
| `section_ids` | Library Section Keys (Optional) | `list[string]` | `[]` | Plex section key strings | No | Optional explicit list of Plex library section keys to scan (e.g., `["1", "2"]`). Leave empty to auto-discover sections whose folder locations match refreshed paths. |
| `verify_ssl` | Verify SSL Certificate | `boolean` | `true` | — | No | Verify TLS certificates when connecting over `https://`. |

### Target Routing Fields (Shared Across Notification Targets)

| Field | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `media_types` | `list[string]` | `[]` (all enabled) | Restrict target to specific domains (e.g., `["movies", "tv"]`). |
| `triggers` | `list[string]` | `["on_import", "on_upgrade", "on_rename", "on_delete"]` | Subset of `on_grab`, `on_import`, `on_upgrade`, `on_rename`, `on_delete`, `on_download_failed`, `on_manual_interaction_required`, `on_health_issue`, `on_health_restored`. |
| `tags` | `list[string]` | `[]` | Optional item tags filter. |
| `path_mappings` | `list[{from_prefix, to_prefix}]` | `[]` | Maps Media Harvester paths (e.g., `/media/movies`) to Plex paths (e.g., `/data/movies`). |
| `debounce_seconds` | `number` | `5.0` (`0.0`–`300.0`) | Burst coalescing window before triggering scans. |

---

## Setup Examples

### 1. Shared Infrastructure Config Sync (`shared-infra.yaml`)

```yaml
version: 1
on_missing: disable

notifications:
  - sync_id: plex-main
    plugin_id: notifications.plex
    display_name: "Plex Media Server"
    media_types: ["movies", "tv", "music"]
    triggers: ["on_import", "on_upgrade", "on_rename", "on_delete"]
    debounce_seconds: 5.0
    path_mappings:
      - from_prefix: "/media/movies"
        to_prefix: "/movies"
      - from_prefix: "/media/tv"
        to_prefix: "/tv"
    settings:
      base_url: "http://plex:32400"
      plex_token: "file:///run/secrets/plex_token" # or "${PLEX_TOKEN}"
      section_ids: []
      verify_ssl: true
```

### 2. REST API (`POST /api/v1/notifications/targets`)

```bash
curl -X POST http://localhost:8989/api/v1/notifications/targets \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "notifications.plex",
    "display_name": "Plex Media Server",
    "enabled": true,
    "media_types": ["movies", "tv"],
    "path_mappings": [{"from_prefix": "/media", "to_prefix": "/data"}],
    "settings": {
      "base_url": "http://plex:32400",
      "plex_token": "your-x-plex-token",
      "verify_ssl": true
    }
  }'
```

### 3. Web UI

Navigate to **Settings → Notifications → Add Target → Plex Media Server**, configure URL, token, and optional path mappings, and click **Test Connection**.

---

## Operational Notes & Troubleshooting

- **Targeted Path Matching**: When `section_ids` is empty, the plugin queries `/library/sections` and refreshes only sections whose configured root locations match the mapped folder path. If Plex mounts media under a different prefix than Media Harvester, configure `path_mappings` so auto-discovery matches accurately.
- **Finding `X-Plex-Token`**: See Plex's official documentation for obtaining your token from an authenticated XML view in Plex Web.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
