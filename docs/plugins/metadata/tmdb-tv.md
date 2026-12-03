# TMDB TV Metadata Provider Plugin (TV Series)

> **Plugin ID**: `builtin.metadata.tmdb_tv` · **Category**: `metadata` · **Media Domain**: `tv` · **API Version**: `1`

The built-in **TMDB TV** plugin provides TV series search, season/episode air-date schedules, external TVDB/IMDb ID cross-references, status tracking (`continuing`, `ended`, `upcoming`), and artwork metadata for the **TV Series** domain (`HARVESTER_ENABLED_MEDIA_TYPES=tv`).

---

## Capabilities

| Capability | Supported | Details |
| :--- | :---: | :--- |
| Media Types | `tv` | Mounted only when `tv` is enabled |
| External ID Cross-Referencing | Yes | Maps TMDB IDs ↔ TVDB IDs ↔ IMDb IDs for indexer searches |
| Seasons & Episode Calendar | Yes | Full season breakdown, air dates, and specials (`Season 0`) |
| Authentication | API Key (v3) or Read Access Bearer Token (v4) | Provide either `api_key` or `read_access_token` |

---

## Configuration Reference

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `api_key` | API Key | `string \| null` (`SecretStr`) | `null` | Write-only (provide `api_key` or `read_access_token`) | **Yes** | TMDB v3 API key. Encrypted at rest and never logged. |
| `read_access_token` | Read Access Token | `string \| null` (`SecretStr`) | `null` | Write-only (preferred if both are set) | **Yes** | TMDB v4 Bearer Read Access Token. |
| `base_url` | Base URL | `string` | `"https://api.themoviedb.org/3"` | Valid URL | No | TMDB API base URL. |
| `language` | Language | `string` | `"en-US"` | BCP-47 tag | No | Preferred metadata language (e.g., `en-US`, `de-DE`, `ja-JP`). |
| `cache_ttl_hours` | Cache TTL Hours | `integer` | `24` | `1`–`720` | No | Local metadata cache duration in hours. |

---

## Setup Examples

### 1. REST API (`POST /api/v1/plugins/instances`)

```bash
curl -X POST http://localhost:8989/api/v1/plugins/instances \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "builtin.metadata.tmdb_tv",
    "display_name": "TMDB TV",
    "enabled": true,
    "priority": 10,
    "settings": {
      "read_access_token": "your-tmdb-v4-bearer-token",
      "language": "en-US",
      "cache_ttl_hours": 24
    }
  }'
```

### 2. Web UI

Navigate to **Settings → Plugins → Metadata → Add Plugin → TMDB TV (TV Series)**, enter your TMDB v3 API Key or v4 Read Access Token, and click **Test Connection**.

---

## Operational Notes & Troubleshooting

- **Pairing with TheTVDB v4**: You can configure both `builtin.metadata.tmdb_tv` and `builtin.metadata.tvdb_v4` with distinct priorities. For Anime series requiring absolute episode numbering, set [`builtin.metadata.tvdb_v4`](tvdb-v4.md) as a higher-priority provider or use TVDB-sourced series entries.
- **No Sidecars**: Artwork is cached internally by Media Harvester and never written into series or season directories.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
