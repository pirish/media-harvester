# TMDB Metadata Provider Plugin (Movies)

> **Plugin ID**: `core.metadata.tmdb` · **Category**: `metadata` · **Media Domain**: `movies` · **API Version**: `1`

The built-in **TMDB (The Movie Database)** Movies plugin supplies rich theatrical/digital/physical release milestones, alternate titles, IMDb cross-references, cast/crew details, artwork URLs, and franchise collections for the **Movies** domain (`HARVESTER_ENABLED_MEDIA_TYPES=movies`). Artwork is cached strictly inside Media Harvester's internal data directory and is never written as `.nfo` or poster sidecar files into your media folders.

---

## Capabilities

| Capability | Supported | Details |
| :--- | :---: | :--- |
| Media Types | `movies` | Mounted only when `movies` is enabled |
| Authentication | API Key (v3) or Read Access Bearer Token (v4) | Provide either `api_key` or `read_access_token` |
| Release Milestones | Yes | In Cinemas, Digital, and Physical release date tracking for Minimum Availability |
| Collections & Franchises | Yes | Imports TMDB Collection graphs for one-click franchise monitoring |
| Alternate Titles & External IDs | Yes | Cross-references IMDb IDs and regional titles for accurate indexer matching |

---

## Configuration Reference

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `api_key` | API Key | `string \| null` (`SecretStr`) | `null` | Write-only (provide `api_key` or `read_access_token`) | **Yes** | TMDB v3 API key. Encrypted at rest and never returned in API responses or logs. |
| `read_access_token` | Read Access Token | `string \| null` (`SecretStr`) | `null` | Write-only (preferred if both are set) | **Yes** | TMDB v4 Bearer Read Access Token. |
| `language` | Language | `string` | `"en-US"` | 2–16 chars (BCP-47) | No | Preferred metadata language code (e.g., `en-US`, `fr-FR`, `ja-JP`). |
| `region` | Region | `string` | `"US"` | 2–4 chars (ISO-3166-1) | No | Regional release-date calendar used to calculate In Cinemas / Digital / Physical availability. |
| `include_adult` | Include Adult | `boolean` | `false` | — | No | Whether to include adult titles in TMDB search results. |
| `cache_ttl_hours` | Cache TTL Hours | `integer` | `24` | `1`–`720` | No | Local metadata cache duration in hours before refreshing from TMDB. |
| `base_url` | Base URL | `string` | `"https://api.themoviedb.org/3"` | Valid URL | No | TMDB API v3 base URL (override for local proxies/mirrors). |
| `image_base_url` | Image Base URL | `string` | `"https://image.tmdb.org/t/p"` | Valid URL | No | TMDB image CDN base URL used for poster/backdrop thumbnails. |

---

## Setup Examples

### 1. REST API (`POST /api/v1/plugins/instances`)

```bash
curl -X POST http://localhost:8989/api/v1/plugins/instances \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "core.metadata.tmdb",
    "display_name": "TMDB Movies",
    "enabled": true,
    "priority": 10,
    "settings": {
      "read_access_token": "your-tmdb-v4-bearer-token",
      "language": "en-US",
      "region": "US",
      "include_adult": false,
      "cache_ttl_hours": 24
    }
  }'
```

### 2. Web UI

Navigate to **Settings → Plugins → Metadata → Add Plugin → TMDB (The Movie Database)**, paste either your TMDB v3 API Key or v4 Read Access Token (free at [themoviedb.org/settings/api](https://www.themoviedb.org/settings/api)), and click **Test Connection**.

---

## Operational Notes & Troubleshooting

- **Authentication Choice**: Supply either `read_access_token` (recommended v4 Bearer auth) or `api_key` (v3 query auth). If both are provided, `read_access_token` is used.
- **Region & Minimum Availability**: `region` controls which theatrical/digital/physical release dates govern Movies **Minimum Availability** (`announced`, `in_cinemas`, `released`).
- **Zero Sidecars**: Poster and backdrop URLs are served via Media Harvester's internal cache—your movie directories stay strictly media-file-only.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
