# Newznab Indexer Plugin

> **Plugin ID**: `newznab` · **Category**: `indexers` · **Protocol**: `usenet` · **API Version**: `1`

The built-in **Newznab** plugin connects Media Harvester to Usenet indexers (NZBgeek, NZBPlanet, DrunkenSlug, Prowlarr Newznab feeds, etc.) via the standard Newznab XML API. It performs capability discovery (`?t=caps`), parses Usenet retention age and password-protection flags, tracks daily API query and grab quotas, and fetches validated `.nzb` descriptors for Usenet download clients such as SABnzbd.

---

## Capabilities

| Capability | Supported | Details |
| :--- | :---: | :--- |
| Capability Discovery (`?t=caps`) | Yes | Discovers supported ID searches (`imdbid`, `tmdbid`, `tvdbid`, `rageid`, etc.) and categories |
| Interactive & Automatic Search | Yes | Structured ID and text search with result caching |
| Passive RSS Sync | Yes | Paginated RSS polling on configured schedule |
| Retention & Password Inspection | Yes | Flags password-protected NZBs and releases exceeding `retention_days` |
| Daily Quota Enforcement | Yes | Tracks UTC daily query and grab counts per indexer instance |

---

## Configuration Reference

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `base_url` | Indexer URL | `string` (URI) | **Required** | Valid `http://` or `https://` URL | No | Base URL of the Newznab server (e.g., `https://api.nzbgeek.info`). |
| `api_path` | API Path | `string` | `"/api"` | 1–128 chars | No | Endpoint path appended to `base_url` (default `/api`). |
| `api_key` | API Key | `string` (`SecretStr`) | **Required** | Write-only | **Yes** | Newznab API key. Encrypted at rest and redacted from all logs and error messages. |
| `additional_params` | Additional Query Parameters | `string` | `""` | Max 512 chars | No | Optional extra query string parameters (e.g., `extended=1`). |
| `enable_rss` | Enable RSS Sync | `boolean` | `true` | — | No | Include this indexer in scheduled passive RSS Sync polls. |
| `enable_automatic_search` | Enable Automatic Search | `boolean` | `true` | — | No | Include this indexer in background automated searches. |
| `enable_interactive_search` | Enable Interactive Search | `boolean` | `true` | — | No | Include this indexer in manual interactive searches. |
| `categories_movies` | Movies Categories | `list[string]` | `[]` | Numeric Newznab IDs | No | Category IDs for Movies (e.g., `["2000", "2040", "2045"]`). |
| `categories_audiobooks` | Audiobooks Categories | `list[string]` | `[]` | Numeric IDs | No | Category IDs for Audiobooks (e.g., `["3030"]`). |
| `categories_tv` | TV Categories | `list[string]` | `[]` | Numeric IDs | No | Category IDs for TV Series (e.g., `["5000", "5040", "5070"]`). |
| `categories_music` | Music Categories | `list[string]` | `[]` | Numeric IDs | No | Category IDs for Music (e.g., `["3000", "3010", "3040"]`). |
| `categories_books` | Books Categories | `list[string]` | `[]` | Numeric IDs | No | Category IDs for Books (e.g., `["7000", "7020", "7030"]`). |
| `retention_days` | Usenet Retention (days) | `integer \| null` | `null` | `>= 1` | No | Flags Usenet releases older than your Usenet provider's retention window (e.g., `1500`). |
| `minimum_seeders` | Minimum Seeders | `integer \| null` | `null` | `>= 0` | No | Shared base field (unused for Usenet indexers). |
| `seed_ratio` | Seed Ratio Goal | `number \| null` | `null` | `>= 0.0` | No | Shared base field (unused for Usenet indexers). |
| `seed_time_minutes` | Seed Time (minutes) | `integer \| null` | `null` | `>= 0` | No | Shared base field (unused for Usenet indexers). |
| `max_daily_queries` | Max Daily API Queries | `integer \| null` | `null` | `>= 1` | No | Daily API query limit (resets at UTC midnight). |
| `max_daily_grabs` | Max Daily Grabs | `integer \| null` | `null` | `>= 1` | No | Daily NZB grab limit (resets at UTC midnight). |

---

## Setup Examples

### 1. Shared Infrastructure Config Sync (`shared-infra.yaml`)

```yaml
version: 1
on_missing: disable

indexers:
  - sync_id: nzbgeek-primary
    plugin_id: newznab
    display_name: "NZBgeek"
    priority: 10
    settings:
      base_url: "https://api.nzbgeek.info"
      api_path: "/api"
      api_key: "${NZBGEEK_API_KEY}"
      categories_movies: ["2000", "2040", "2045"]
      categories_tv: ["5000", "5040"]
      retention_days: 3000
      max_daily_queries: 2000
      max_daily_grabs: 200
```

### 2. REST API (`POST /api/v1/plugins/instances`)

```bash
curl -X POST http://localhost:8989/api/v1/plugins/instances \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "newznab",
    "display_name": "NZBgeek",
    "enabled": true,
    "priority": 10,
    "settings": {
      "base_url": "https://api.nzbgeek.info",
      "api_path": "/api",
      "api_key": "your-newznab-api-key",
      "retention_days": 3000,
      "max_daily_queries": 1000
    }
  }'
```

### 3. Web UI

Navigate to **Settings → Indexers → Add Indexer → Newznab (Usenet)**, enter your indexer URL and API key, and click **Test & Refresh Capabilities**.

---

## Operational Notes & Troubleshooting

- **Newznab Error Codes**: Standard Newznab XML error codes (such as `100` invalid credentials or `500` API limit reached) are surfaced cleanly in the Indexer Health view and automatically pause requests until quota reset.
- **XXE Protection**: All XML responses are parsed via `defusedxml` to prevent XML entity expansion attacks.
- **Combining with Torznab**: Use **Delay Profiles** under **Settings → Download Clients** to prefer Usenet or Torrent releases and apply grace periods before grabbing lower-priority protocols.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
