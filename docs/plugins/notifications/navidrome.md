# Navidrome Notification Plugin

> **Plugin ID**: `notifications.navidrome` · **Category**: `notifications` · **API Version**: `1`

The built-in **Navidrome** plugin triggers read-only music library scans via the Subsonic `startScan` API (`v=1.16.1`) with salted MD5 token authentication whenever Media Harvester imports, upgrades, renames, or deletes music tracks or albums.

---

## Capabilities & Routing Defaults

| Property | Value |
| :--- | :--- |
| Refresh Granularity | **Library Scan** (Subsonic `startScan`) |
| Read-Only Scan | **Yes** (never mutates audio tags or Navidrome's DB) |
| Supports Path Mapping | **Yes** |
| Default Triggers | `on_import`, `on_upgrade`, `on_rename`, `on_delete` |
| Default Debounce | `5.0` seconds (ideal for full multi-track album imports) |
| Admin Required | No |

---

## Configuration Reference

### Plugin Settings (`settings`)

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `base_url` | Navidrome URL | `string` (URI) | **Required** | Valid `http://` or `https://` URL | No | Base URL of your Navidrome server (e.g., `http://navidrome:4533`). |
| `username` | Username | `string` | **Required** | Min 1 char | No | Navidrome / Subsonic API username (must have scan privileges). |
| `password` | Password | `string` (`SecretStr`) | **Required** | Write-only | **Yes** | Navidrome password used to compute per-request salted Subsonic MD5 tokens (`t` + `s`). Never sent in plaintext and never logged. |
| `client_name` | Subsonic Client Name | `string` | `"MediaHarvester"` | Min 1 char | No | Subsonic `c` client identifier query parameter. |
| `verify_ssl` | Verify SSL Certificate | `boolean` | `true` | — | No | Verify TLS certificates when connecting over `https://`. |

### Target Routing Fields

Supports `media_types` (recommended: `["music"]`), `triggers`, `tags`, `path_mappings`, and `debounce_seconds` (`0.0`–`300.0`, default `5.0`).

---

## Setup Examples

### 1. Shared Infrastructure Config Sync (`shared-infra.yaml`)

```yaml
version: 1
on_missing: disable

notifications:
  - sync_id: navidrome-music
    plugin_id: notifications.navidrome
    display_name: "Navidrome"
    media_types: ["music"]
    triggers: ["on_import", "on_upgrade", "on_rename", "on_delete"]
    debounce_seconds: 10.0
    settings:
      base_url: "http://navidrome:4533"
      username: "admin"
      password: "${NAVIDROME_PASSWORD}"
      client_name: "MediaHarvester"
      verify_ssl: true
```

### 2. REST API (`POST /api/v1/notifications/targets`)

```bash
curl -X POST http://localhost:8989/api/v1/notifications/targets \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "notifications.navidrome",
    "display_name": "Navidrome",
    "enabled": true,
    "media_types": ["music"],
    "settings": {
      "base_url": "http://navidrome:4533",
      "username": "admin",
      "password": "your-navidrome-password",
      "client_name": "MediaHarvester",
      "verify_ssl": true
    }
  }'
```

---

## Operational Notes & Troubleshooting

- **Admin Account Required on Navidrome**: Subsonic `startScan` requires a Navidrome user with administrator privileges.
- **Salted Authentication**: Media Harvester generates a fresh random salt per Subsonic request (`t=md5(password + salt)&s=salt`) and registers the secret with the global redaction registry so tokens and passwords never appear in logs.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
