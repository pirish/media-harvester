# TheTVDB v4 Metadata Provider Plugin (TV Series & Anime)

> **Plugin ID**: `builtin.metadata.tvdb_v4` · **Category**: `metadata` · **Media Domain**: `tv` · **API Version**: `1`

The built-in **TheTVDB v4** plugin connects to the official TVDB v4 REST API with automatic JWT login caching, native **Anime absolute episode numbering**, cross-provider TMDB/IMDb IDs, season/episode schedules, and artwork metadata for the **TV Series** domain (`HARVESTER_ENABLED_MEDIA_TYPES=tv`).

---

## Capabilities

| Capability | Supported | Details |
| :--- | :---: | :--- |
| Media Types | `tv` | Mounted only when `tv` is enabled |
| Anime Absolute Order | **Yes** | Native `absolute_episode_number` support for Anime series |
| External ID Cross-Referencing | Yes | Resolves TVDB IDs ↔ TMDB IDs ↔ IMDb IDs |
| Automatic JWT Caching | Yes | Exchanges `api_key` (+ optional subscriber `pin`) for a cached Bearer JWT |

---

## Configuration Reference

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `api_key` | API Key | `string` (`SecretStr`) | **Required** | Write-only | **Yes** | TheTVDB v4 API key. Encrypted at rest and redacted from all logs. |
| `pin` | Subscriber PIN | `string \| null` (`SecretStr`) | `null` | Write-only (optional) | **Yes** | Optional TheTVDB v4 subscriber PIN (required for user-subscribed API keys). |
| `base_url` | Base URL | `string` | `"https://api4.thetvdb.com/v4"` | Valid URL | No | TheTVDB v4 API base URL. |
| `language` | Language | `string` | `"eng"` | 3-letter ISO-639-2 code | No | Preferred metadata language code (e.g., `eng`, `jpn`, `fra`, `deu`). |
| `cache_ttl_hours` | Cache TTL Hours | `integer` | `24` | `1`–`720` | No | Local metadata cache duration in hours. |

---

## Setup Examples

### 1. REST API (`POST /api/v1/plugins/instances`)

```bash
curl -X POST http://localhost:8989/api/v1/plugins/instances \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "builtin.metadata.tvdb_v4",
    "display_name": "TheTVDB v4",
    "enabled": true,
    "priority": 5,
    "settings": {
      "api_key": "your-tvdb-v4-api-key",
      "pin": "optional-subscriber-pin",
      "language": "eng",
      "cache_ttl_hours": 24
    }
  }'
```

### 2. Web UI

Navigate to **Settings → Plugins → Metadata → Add Plugin → TheTVDB v4 (TV Series & Anime)**, enter your TVDB v4 API Key (and optional subscriber PIN), and click **Test Connection** to verify JWT login.

---

## Operational Notes & Troubleshooting

- **ISO-639-2 Language Codes**: Unlike TMDB (`en-US`), TVDB v4 expects 3-letter ISO-639-2 language codes (`eng`, `spa`, `jpn`, etc.).
- **Series Types**: Works seamlessly across `standard` (`S01E01`), `daily` (`2026-05-12`), and `anime` (absolute episode numbers) series types in Media Harvester's TV workspace.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
