# Audnexus + OpenLibrary Metadata Provider Plugin (Audiobooks)

> **Plugin ID**: `builtin.metadata.audnexus` · **Category**: `metadata` · **Media Domain**: `audiobooks` · **API Version**: `1`

The built-in **Audnexus + OpenLibrary** plugin provides **zero-key** audiobook metadata out of the box for the **Audiobooks** domain (`HARVESTER_ENABLED_MEDIA_TYPES=audiobooks`). It combines Audible's public catalog search, Audnexus ASIN/author/narrator/chapter/runtime lookups, and automatic OpenLibrary fallback—requiring zero API keys or accounts.

---

## Capabilities

| Capability | Supported | Details |
| :--- | :---: | :--- |
| Media Types | `audiobooks` | Mounted only when `audiobooks` is enabled |
| Zero-Key Operation | **Yes** | Works immediately with no API key required |
| ASIN & Author Lookups | Yes | Resolves narrators, unabridged/abridged edition flags, runtime minutes, series positions, and chapter data |
| Regional Catalogs | Yes | Supports 10 Audible storefront regions (`us`, `uk`, `ca`, `de`, `au`, `fr`, `it`, `es`, `jp`, `in`) |
| Automatic Fallback | Yes | Falls back gracefully to OpenLibrary when Audible/Audnexus is unreachable |

---

## Configuration Reference

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `audnexus_base_url` | Audnexus Base URL | `string` | `"https://api.audnex.us"` | Valid URL | No | Audnexus-compatible API base URL (override to use a self-hosted Audnexus instance). |
| `audible_region` | Audible Region | `enum` | `"us"` | `us`, `uk`, `ca`, `de`, `au`, `fr`, `it`, `es`, `jp`, `in` | No | Audible catalog storefront region used for search and ASIN metadata resolution. |
| `audible_base_url` | Audible Base URL | `string` | `""` | Optional URL override | No | Optional override for the Audible public catalog API base URL (auto-derived from `audible_region` when blank). |
| `openlibrary_base_url` | OpenLibrary Base URL | `string` | `"https://openlibrary.org"` | Valid URL | No | OpenLibrary fallback API base URL. |
| `enable_openlibrary_fallback` | Enable OpenLibrary Fallback | `boolean` | `true` | — | No | Automatically falls back to OpenLibrary if Audible/Audnexus returns no results or is temporarily unavailable. |
| `cache_ttl_hours` | Cache TTL Hours | `integer` | `24` | `1`–`720` | No | Local metadata cache duration in hours. |

---

## Setup Examples

### 1. REST API (`POST /api/v1/plugins/instances`)

```bash
curl -X POST http://localhost:8989/api/v1/plugins/instances \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "builtin.metadata.audnexus",
    "display_name": "Audnexus US",
    "enabled": true,
    "priority": 10,
    "settings": {
      "audnexus_base_url": "https://api.audnex.us",
      "audible_region": "us",
      "enable_openlibrary_fallback": true,
      "cache_ttl_hours": 24
    }
  }'
```

### 2. Web UI

Navigate to **Settings → Plugins → Metadata → Add Plugin → Audnexus + OpenLibrary (Audiobooks)**, select your preferred `audible_region`, and click **Test Connection**.

---

## Operational Notes & Troubleshooting

- **Strict Read-Only Audio Inspection**: When matching imported `.m4b`, `.mp3`, `.flac`, or `.opus` audiobooks against Audnexus metadata, Media Harvester inspects embedded tags/duration strictly **read-only** via `mutagen` and never modifies audio tags or writes cover/metadata sidecar files into your library.
- **Regional ASIN Differences**: Some audiobooks have region-specific ASINs (e.g., UK vs. US editions). Pick the `audible_region` that best matches your library, or configure multiple provider instances with different priorities.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
