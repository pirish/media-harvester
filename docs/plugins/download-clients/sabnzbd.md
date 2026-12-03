# SABnzbd Download Client Plugin

> **Plugin ID**: `sabnzbd` · **Category**: `download_clients` · **Protocol**: `usenet` · **API Version**: `1`

The built-in **SABnzbd** plugin delegates Usenet grabs (`.nzb` payloads) to an external SABnzbd server (v3.0+). Media Harvester uploads NZB descriptors with per-domain categories and priority mapping, polls combined queue and history status, extracts failure reasons (encrypted RAR, missing articles, unpack failures), and triggers atomic moves into your media library upon completion.

---

## Capabilities

| Capability | Supported | Details |
| :--- | :---: | :--- |
| Categories | Yes | Assigns isolated per-domain categories (`category_movies`, `category_books`, etc.) |
| Tags | No | SABnzbd uses categories rather than arbitrary tags |
| Client-Side Priority | Yes | Maps `low` (`-1`), `normal` (`0`), `high` (`1`), and `force` (`2`) |
| Paused Start | Yes | Supports submitting NZBs paused (`add_paused`) |
| Seed Limits | No | Not applicable to Usenet |
| Delete Data on Opt-In Removal | Yes | Passes `del_files=1` when `remove_completed` / `remove_failed` is enabled |
| History Polling | Yes | Polls both active queue and completed/failed history slots |

---

## Configuration Reference

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `base_url` | SABnzbd URL | `string` (URI) | **Required** | Valid `http://` or `https://` URL | No | Base URL of the SABnzbd server (e.g., `http://sabnzbd:8080`). |
| `api_key` | API Key | `string` (`SecretStr`) | **Required** | Write-only | **Yes** | SABnzbd full API key (found under **SABnzbd → Config → General → Security**). Encrypted at rest and redacted from all logs. |
| `category_movies` | Movies Category | `string` | `"harvester-movies"` | 1–128 chars | No | SABnzbd category assigned to Movies downloads. |
| `category_audiobooks` | Audiobooks Category | `string` | `"harvester-audiobooks"` | 1–128 chars | No | SABnzbd category assigned to Audiobooks downloads. |
| `category_tv` | TV Category | `string` | `"harvester-tv"` | 1–128 chars | No | SABnzbd category assigned to TV downloads. |
| `category_music` | Music Category | `string` | `"harvester-music"` | 1–128 chars | No | SABnzbd category assigned to Music downloads. |
| `category_books` | Books Category | `string` | `"harvester-books"` | 1–128 chars | No | SABnzbd category assigned to Books downloads. |
| `default_priority` | Default Download Priority | `enum` | `"normal"` | `low`, `normal`, `high`, `force` | No | Default SABnzbd priority applied to submitted NZBs. |
| `add_paused` | Add Paused | `boolean` | `false` | — | No | Submit newly grabbed NZBs in a paused state. |
| `remove_completed` | Remove Completed Downloads (Opt-In) | `boolean` | `false` | — | No | When enabled, removes Usenet jobs from SABnzbd history immediately after successful import. |
| `remove_failed` | Remove Failed Downloads (Opt-In) | `boolean` | `false` | — | No | When enabled, removes failed Usenet jobs from SABnzbd after blocklisting and fallback search. |
| `remove_data` | Delete Client Data on Removal | `boolean` | `true` | — | No | Passes `del_files=1` when opt-in removal deletes a job from SABnzbd. |

---

## Setup Examples

### 1. Shared Infrastructure Config Sync (`shared-infra.yaml`)

```yaml
version: 1
on_missing: disable

download_clients:
  - sync_id: sab-primary
    plugin_id: sabnzbd
    display_name: "Primary SABnzbd"
    priority: 20
    settings:
      base_url: "http://sabnzbd:8080"
      api_key: "${SAB_API_KEY}" # or "file:///run/secrets/sab_api_key"
      category_movies: "harvester-movies"
      category_tv: "harvester-tv"
      default_priority: "normal"
      remove_completed: true
```

### 2. REST API (`POST /api/v1/plugins/instances`)

```bash
curl -X POST http://localhost:8989/api/v1/plugins/instances \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "sabnzbd",
    "display_name": "Primary SABnzbd",
    "enabled": true,
    "priority": 20,
    "settings": {
      "base_url": "http://sabnzbd:8080",
      "api_key": "your-sabnzbd-api-key",
      "category_movies": "harvester-movies",
      "default_priority": "normal",
      "remove_completed": true
    }
  }'
```

### 3. Web UI

Navigate to **Settings → Plugins → Download Clients → Add Plugin → SABnzbd (Usenet)**, enter your server URL and API key, and click **Test Connection**. Media Harvester validates SABnzbd version `>= 3.0.0` and confirms category availability.

---

## Operational Notes & Troubleshooting

- **API Key Permissions**: Use the **API Key** (not the NZB-only key) so Media Harvester can poll queue/history status and perform opt-in cleanup.
- **Automatic Failure Fallback**: When SABnzbd marks a history slot as `Failed`, Media Harvester records the failure reason, blocklists the release, and automatically triggers a fallback search (when `HARVESTER_DOWNLOAD_AUTO_FALLBACK_SEARCH=true`).
- **Atomic Moves**: Because Usenet downloads do not seed, Media Harvester performs atomic moves into the library folder when source and destination share a filesystem. Configure a **Remote Path Mapping** if SABnzbd reports container paths that differ from Media Harvester's mounts.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
