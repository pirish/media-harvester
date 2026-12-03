# Torznab Indexer Plugin

> **Plugin ID**: `torznab` · **Category**: `indexers` · **Protocol**: `torrent` · **API Version**: `1`

The built-in **Torznab** plugin connects Media Harvester to Torrent indexers, **Prowlarr**, and **Jackett** via the standard Torznab XML API. It performs automatic capability discovery (`?t=caps`), parses swarm stats (seeders, peers, infohash, download volume factor / freeleech flags), enforces per-indexer daily query/grab quotas, and safely fetches and validates `.torrent` / `magnet:` descriptors with `defusedxml` XML parsing.

---

## Capabilities

| Capability | Supported | Details |
| :--- | :---: | :--- |
| Capability Discovery (`?t=caps`) | Yes | Discovers supported search parameters (`imdbid`, `tmdbid`, `tvdbid`, `artist`, `album`, `author`, `title`) and categories |
| Interactive & Automatic Search | Yes | Parallel search fan-out with per-indexer concurrency and result caching |
| Passive RSS Sync | Yes | Paginated RSS polling (`HARVESTER_INDEXER_RSS_SYNC_INTERVAL_SECONDS`) |
| Swarm & Freeleech Parsing | Yes | Extracts seeders, peers, `downloadvolumefactor`, `uploadvolumefactor`, and seeding goals |
| Quota & Circuit Breaker | Yes | Daily UTC query/grab caps and automatic exponential backoff on repeated failures |

---

## Configuration Reference

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `base_url` | Indexer URL | `string` (URI) | **Required** | Valid `http://` or `https://` URL | No | Base URL of the Torznab server (e.g., `http://prowlarr:9696/1` or `http://jackett:9117/api/v2.0/indexers/all/results/torznab`). |
| `api_path` | API Path | `string` | `"/api"` | 1–128 chars | No | Endpoint path appended to `base_url`. Set to `""` or match your server path if `base_url` already ends in `/api`. |
| `api_key` | API Key | `string` (`SecretStr`) | **Required** | Write-only | **Yes** | Torznab / Prowlarr / Jackett API key. Encrypted at rest and never logged. |
| `additional_params` | Additional Query Parameters | `string` | `""` | Max 512 chars | No | Optional extra query string parameters appended to requests (e.g., `extended=1`). |
| `enable_rss` | Enable RSS Sync | `boolean` | `true` | — | No | Include this indexer in scheduled passive RSS Sync polls. |
| `enable_automatic_search` | Enable Automatic Search | `boolean` | `true` | — | No | Include this indexer in background automated searches. |
| `enable_interactive_search` | Enable Interactive Search | `boolean` | `true` | — | No | Include this indexer in manual interactive searches. |
| `categories_movies` | Movies Categories | `list[string]` | `[]` | Numeric Newznab/Torznab IDs | No | Category IDs used for Movies searches/RSS (e.g., `["2000", "2040", "2045"]`). |
| `categories_audiobooks` | Audiobooks Categories | `list[string]` | `[]` | Numeric IDs | No | Category IDs used for Audiobooks searches/RSS (e.g., `["3030"]`). |
| `categories_tv` | TV Categories | `list[string]` | `[]` | Numeric IDs | No | Category IDs used for TV searches/RSS (e.g., `["5000", "5040", "5070"]`). |
| `categories_music` | Music Categories | `list[string]` | `[]` | Numeric IDs | No | Category IDs used for Music searches/RSS (e.g., `["3000", "3010", "3040"]`). |
| `categories_books` | Books Categories | `list[string]` | `[]` | Numeric IDs | No | Category IDs used for Books searches/RSS (e.g., `["7000", "7020", "7030"]`). |
| `minimum_seeders` | Minimum Seeders | `integer \| null` | `null` | `>= 0` | No | Flags torrent candidates below this seeder count (non-destructive rejection reason in Decision Engine). |
| `seed_ratio` | Seed Ratio Goal | `number \| null` | `null` | `>= 0.0` | No | Preferred seeding ratio passed to download clients (e.g., `1.0` or `2.0`). |
| `seed_time_minutes` | Seed Time (minutes) | `integer \| null` | `null` | `>= 0` | No | Preferred seeding duration in minutes passed to download clients (e.g., `1440` for 24 hours). |
| `retention_days` | Usenet Retention (days) | `integer \| null` | `null` | `>= 1` | No | Shared base field (typically left `null` for Torrent indexers). |
| `max_daily_queries` | Max Daily API Queries | `integer \| null` | `null` | `>= 1` | No | Maximum API queries per UTC day before throttling this indexer. |
| `max_daily_grabs` | Max Daily Grabs | `integer \| null` | `null` | `>= 1` | No | Maximum descriptor grabs per UTC day before throttling this indexer. |

---

## Setup Examples

### 1. Shared Infrastructure Config Sync (`shared-infra.yaml`)

```yaml
version: 1
on_missing: disable

indexers:
  - sync_id: prowlarr-torznab
    plugin_id: torznab
    display_name: "Prowlarr Tracker"
    priority: 15
    settings:
      base_url: "http://prowlarr:9696/1"
      api_path: "/api"
      api_key: "${TORZNAB_API_KEY}"
      categories_movies: ["2000", "2040", "2045"]
      categories_tv: ["5000", "5040"]
      categories_music: ["3000", "3040"]
      categories_audiobooks: ["3030"]
      categories_books: ["7000", "7020"]
      minimum_seeders: 2
      seed_ratio: 1.5
      seed_time_minutes: 2880
      max_daily_queries: 1000
```

### 2. REST API (`POST /api/v1/plugins/instances`)

```bash
curl -X POST http://localhost:8989/api/v1/plugins/instances \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "torznab",
    "display_name": "Prowlarr Torznab",
    "enabled": true,
    "priority": 15,
    "settings": {
      "base_url": "http://prowlarr:9696/1",
      "api_path": "/api",
      "api_key": "your-prowlarr-api-key",
      "categories_movies": ["2000", "2040"],
      "minimum_seeders": 1,
      "seed_ratio": 1.0
    }
  }'
```

### 3. Web UI

Go to **Settings → Indexers → Add Indexer → Torznab (Torrent / Prowlarr / Jackett)**, configure your URL and API key, and click **Test & Refresh Capabilities** to populate cached tracker capabilities.

---

## Operational Notes & Troubleshooting

- **Prowlarr Per-Indexer URLs**: In Prowlarr, copy the Torznab feed URL (e.g., `http://prowlarr:9696/1/api`) and split it into `base_url: "http://prowlarr:9696/1"` and `api_path: "/api"` (or leave `api_path` matching your endpoint).
- **HTTP 429 / Tracker Rate Limits**: Media Harvester respects `Retry-After` headers and opens the plugin circuit breaker with exponential backoff when a tracker rate-limits requests.
- **Descriptor Size Guard**: `.torrent` downloads are bounded by `HARVESTER_INDEXER_MAX_DESCRIPTOR_BYTES` (default 10 MiB) and validated before submission to your download client.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
