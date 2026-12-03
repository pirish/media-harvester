# OpenLibrary Metadata Provider Plugin (Books)

> **Plugin ID**: `books.openlibrary` · **Category**: `metadata` · **Media Domain**: `books` · **API Version**: `1`

The built-in **OpenLibrary** plugin is the default **zero-key** metadata provider for the **Books** domain (`HARVESTER_ENABLED_MEDIA_TYPES=books`). It resolves authors, works, ISBN-10/ISBN-13 editions, series metadata, and cover images from the Internet Archive's open OpenLibrary catalog with zero API keys required.

---

## Capabilities

| Capability | Supported | Details |
| :--- | :---: | :--- |
| Media Types | `books` | Mounted only when `books` is enabled |
| Zero-Key Operation | **Yes** | Works out of the box with no credentials |
| ISBN-10 / ISBN-13 Lookups | Yes | Resolves edition-specific ISBNs and language tags |
| Series & Works | Yes | Groups editions under canonical works and author bibliographies |
| Internal Cover Caching | Yes | Caches OpenLibrary covers inside app data (never writes sidecar files into Books folders) |

---

## Configuration Reference

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `base_url` | Base URL | `string` | `"https://openlibrary.org"` | Valid URL | No | OpenLibrary API base URL. |
| `covers_base_url` | Covers Base URL | `string` | `"https://covers.openlibrary.org"` | Valid URL | No | OpenLibrary Covers CDN base URL. |
| `priority` | Priority | `integer` | `10` | `1`–`100` | No | Lookup priority when multiple Books metadata providers are enabled (lower runs first). |
| `rate_limit_per_second` | Rate Limit Per Second | `number` | `2.0` | `> 0.0` and `<= 20.0` | No | Maximum HTTP requests per second against OpenLibrary. |
| `user_agent` | User Agent | `string` | `"MediaHarvester/0.1.0 (https://github.com/pirish/media-harvester)"` | 3–256 chars | No | Descriptive `User-Agent` header sent to OpenLibrary APIs. |

---

## Setup Examples

### 1. REST API (`POST /api/v1/plugins/instances`)

```bash
curl -X POST http://localhost:8989/api/v1/plugins/instances \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "books.openlibrary",
    "display_name": "OpenLibrary",
    "enabled": true,
    "priority": 10,
    "settings": {
      "base_url": "https://openlibrary.org",
      "covers_base_url": "https://covers.openlibrary.org",
      "priority": 10,
      "rate_limit_per_second": 2.0
    }
  }'
```

### 2. Web UI

Navigate to **Settings → Plugins → Metadata → Add Plugin → OpenLibrary** and click **Test Connection**.

---

## Operational Notes & Troubleshooting

- **Provider Chaining**: Combine `books.openlibrary` (priority `10`), [`books.hardcover`](hardcover.md) (priority `20`, rich series numbering), and [`books.googlebooks`](google-books.md) (priority `30`, strong ISBN fallback) for comprehensive coverage.
- **Strictly Non-Destructive**: Media Harvester inspects EPUB/OPF, PDF, and CBZ/CBR archive metadata read-only and never modifies book files or creates Calibre `metadata.opf` / `cover.jpg` sidecars.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
