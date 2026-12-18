# qBittorrent Download Client Plugin

> **Plugin ID**: `qbittorrent` · **Category**: `download_clients` · **Protocol**: `torrent` · **API Version**: `1`

The built-in **qBittorrent** plugin delegates torrent grabs (`.torrent` files and `magnet:` links) to an external qBittorrent instance over WebUI API v2. Media Harvester never runs an embedded BitTorrent engine — qBittorrent owns all peer connections, piece hashing, and seeding while Media Harvester monitors queue progress, enforces seeding-safe hardlink imports, and optionally cleans up completed/failed jobs.

---

## Capabilities

| Capability | Supported | Details |
| :--- | :---: | :--- |
| Categories | Yes | Isolates downloads per media domain (`category_movies`, `category_tv`, etc.) |
| Tags | Yes | Assigns instance/domain tags on submission |
| Paused Start | Yes | Supports submitting torrents paused (`add_paused`) |
| Seed Ratio / Seed Time Limits | Yes | Applies indexer-derived `seed_ratio` and `seed_time_minutes` goals |
| Client-Side Priority | No | qBittorrent WebUI queue priority is managed by qBittorrent |
| Delete Data on Opt-In Removal | Yes | Passes `deleteFiles=true` only when `remove_completed` / `remove_failed` is enabled |
| Separate History API | No | State is read directly from qBittorrent torrent list |

---

## Configuration Reference

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `base_url` | qBittorrent URL | `string` (URI) | **Required** | Valid `http://` or `https://` URL | No | Base URL of the qBittorrent WebUI (e.g., `http://qbittorrent:8080`). |
| `api_key` | API Key (Optional) | `string` (`SecretStr`) | Optional (`null`) | Write-only | **Yes** | Optional qBittorrent v5.2+ WebUI API key (sent via `Authorization: Bearer`). Takes precedence over `username`/`password`; leave blank when unused. |
| `username` | Username (Optional) | `string` | `""` | Max 128 chars | No | Optional qBittorrent WebUI username. Leave blank when authentication is disabled on local services or when using `api_key`. |
| `password` | Password (Optional) | `string` (`SecretStr`) | Optional (`null`) | Write-only | **Yes** | Optional qBittorrent WebUI password. Encrypted at rest, never returned by APIs, and redacted from logs. Leave blank when unused or using `api_key`. |
| `category_movies` | Movies Category | `string` | `"harvester-movies"` | 1–128 chars | No | Category assigned to Movies downloads. |
| `category_audiobooks` | Audiobooks Category | `string` | `"harvester-audiobooks"` | 1–128 chars | No | Category assigned to Audiobooks downloads. |
| `category_tv` | TV Category | `string` | `"harvester-tv"` | 1–128 chars | No | Category assigned to TV downloads. |
| `category_music` | Music Category | `string` | `"harvester-music"` | 1–128 chars | No | Category assigned to Music downloads. |
| `category_books` | Books Category | `string` | `"harvester-books"` | 1–128 chars | No | Category assigned to Books downloads. |
| `default_priority` | Default Download Priority | `enum` | `"normal"` | `low`, `normal`, `high`, `force` | No | Default priority requested when submitting jobs. |
| `add_paused` | Add Paused | `boolean` | `false` | — | No | Submit newly grabbed torrents in a paused state. |
| `sequential_download` | Sequential Download | `boolean` | `false` | — | No | Request sequential piece downloading by default. |
| `first_last_piece_prio` | Prioritize First & Last Pieces | `boolean` | `false` | — | No | Prioritize downloading the first and last pieces of each torrent. |
| `remove_completed` | Remove Completed Downloads (Opt-In) | `boolean` | `false` | — | No | When enabled, removes torrent jobs **strictly after both** Media Harvester import completes **and** qBittorrent confirms seeding goals are satisfied. |
| `remove_failed` | Remove Failed Downloads (Opt-In) | `boolean` | `false` | — | No | When enabled, removes failed torrent jobs after automatic blocklisting. |
| `remove_data` | Delete Client Data on Removal | `boolean` | `true` | — | No | Passes `deleteFiles=true` when opt-in removal deletes a job from qBittorrent. Safe for hardlinked imports because your library hardlink remains intact. |

---

## Setup Examples

### 1. Shared Infrastructure Config Sync (`shared-infra.yaml`)

Connection credentials (`base_url`, `username`, `password`) are synced centrally across your fleet, while per-domain categories (`category_*`) and `priority` remain locally overridable per instance (e.g., `movies-hd` vs. `movies-4k`):

```yaml
version: 1
on_missing: disable

download_clients:
  - sync_id: qbit-primary
    plugin_id: qbittorrent
    display_name: "Primary qBittorrent"
    priority: 10
    settings:
      base_url: "http://qbittorrent:8080"
      username: "admin"
      password: "file:///run/secrets/qbit_password" # or "${QBIT_PASSWORD}"
      category_movies: "harvester-movies"
      category_tv: "harvester-tv"
      remove_completed: false
      sequential_download: false
```

### 2. REST API (`POST /api/v1/plugins/instances`)

```bash
curl -X POST http://localhost:8989/api/v1/plugins/instances \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "qbittorrent",
    "display_name": "Primary qBittorrent",
    "enabled": true,
    "priority": 10,
    "settings": {
      "base_url": "http://qbittorrent:8080",
      "username": "admin",
      "password": "change-me",
      "category_movies": "harvester-movies",
      "add_paused": false,
      "remove_completed": false
    }
  }'
```

### 3. Web UI

Navigate to **Settings → Plugins → Download Clients → Add Plugin → qBittorrent (Torrent)**, fill in the connection settings, and click **Test Connection** to validate WebUI API v2 authentication and version compatibility before saving.

---

## Operational Notes & Troubleshooting

- **Transparent Session Re-Authentication**: If qBittorrent restarts or expires the `SID` cookie, the plugin automatically re-authenticates and retries the API request.
- **Hardlink-Safe Seeding**: Place your qBittorrent completed downloads directory and Media Harvester media root on the **same filesystem/volume** (e.g., `/data/torrents` and `/data/media`) so Media Harvester creates zero-copy hardlinks while qBittorrent continues seeding undisturbed.
- **Remote Path Mappings**: If qBittorrent runs in a separate container or host with a different mount prefix (e.g., `/downloads` vs. `/mnt/nas/downloads`), configure a **Remote Path Mapping** under **Settings → Download Clients** (or in `shared-infra.yaml`).
- **Dual-Instance Isolation**: When running two instances of the same domain (such as `movies-hd` and `movies-4k`), assign distinct `category_movies` values (e.g., `harvester-movies-hd` and `harvester-movies-4k`) on each instance.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
