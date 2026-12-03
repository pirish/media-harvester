# MusicBrainz Metadata Provider Plugin (Music)

> **Plugin ID**: `musicbrainz` · **Category**: `metadata` · **Media Domain**: `music` · **API Version**: `1`

The built-in **MusicBrainz** plugin provides **zero-key** artist, release-group (Albums, EPs, Singles, Compilations, Live), tracklist, and Cover Art Archive metadata for the **Music** domain (`HARVESTER_ENABLED_MEDIA_TYPES=music`). It ships with polite rate limiting (`1.0 req/sec` default for the public MusicBrainz WS/2 API) and first-class support for private/self-hosted MusicBrainz mirrors.

---

## Capabilities

| Capability | Supported | Details |
| :--- | :---: | :--- |
| Media Types | `music` | Mounted only when `music` is enabled |
| Zero-Key Operation | **Yes** | Works out of the box with no API key required |
| Private Mirror Support | Yes | Configurable `base_url` and higher `rate_limit_per_second` for self-hosted mirrors |
| Cover Art Archive Caching | Yes | Caches album art strictly inside Media Harvester's internal data directory (never writes `cover.jpg` or tags into user Music folders) |

---

## Configuration Reference

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `base_url` | MusicBrainz API Base URL | `string` | `"https://musicbrainz.org/ws/2"` | Valid URL | No | MusicBrainz WS/2 API endpoint. Point this at a local mirror (e.g., `http://musicbrainz-mirror:5000/ws/2`) for unlimited throughput. |
| `cover_art_base_url` | Cover Art Archive Base URL | `string` | `"https://coverartarchive.org"` | Valid URL | No | Base URL for fetching cover artwork cached strictly inside app storage. |
| `rate_limit_per_second` | Rate Limit (requests/sec) | `number` | `1.0` | `> 0.0` and `<= 100.0` | No | Maximum HTTP request rate. Keep `<= 1.0` for public `musicbrainz.org`; raise (e.g., `25.0`) for private mirrors. |
| `user_agent` | User-Agent Header | `string` | `"MediaHarvester/0.1.0 (+https://github.com/media-harvester/media-harvester)"` | 5–256 chars | No | Descriptive application `User-Agent` required by MusicBrainz API etiquette. |
| `timeout_seconds` | Request Timeout (seconds) | `number` | `15.0` | `1.0`–`60.0` | No | Per-request HTTP timeout in seconds. |
| `fetch_cover_art` | Cache Cover Art Internally | `boolean` | `true` | — | No | Fetches Cover Art Archive artwork into Media Harvester's internal cache (never writes cover files to your Music library). |

---

## Setup Examples

### 1. REST API (`POST /api/v1/plugins/instances`)

```bash
curl -X POST http://localhost:8989/api/v1/plugins/instances \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "musicbrainz",
    "display_name": "MusicBrainz Public",
    "enabled": true,
    "priority": 10,
    "settings": {
      "base_url": "https://musicbrainz.org/ws/2",
      "cover_art_base_url": "https://coverartarchive.org",
      "rate_limit_per_second": 1.0,
      "user_agent": "MediaHarvester/0.1.0 (+https://github.com/pirish/media-harvester)",
      "timeout_seconds": 15.0,
      "fetch_cover_art": true
    }
  }'
```

### 2. Private MusicBrainz Mirror Example

```json
{
  "base_url": "http://musicbrainz-mirror:5000/ws/2",
  "rate_limit_per_second": 30.0,
  "fetch_cover_art": true
}
```

---

## Operational Notes & Troubleshooting

- **Public API Etiquette**: MusicBrainz blocks generic or empty `User-Agent` strings and rate-limits clients exceeding 1 request/second on the public endpoint. Always retain a descriptive `user_agent` and `rate_limit_per_second <= 1.0` when using `https://musicbrainz.org/ws/2`.
- **Zero Tag Mutation**: Media Harvester reads existing FLAC/MP3/AAC/Opus/ALAC tags strictly read-only via `mutagen` to match tracks against MusicBrainz release groups and **never** rewrites ID3/Vorbis tags or writes `folder.jpg` sidecars.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
