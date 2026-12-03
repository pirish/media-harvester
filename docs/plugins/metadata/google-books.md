# Google Books Metadata Provider Plugin (Books)

> **Plugin ID**: `books.googlebooks` · **Category**: `metadata` · **Media Domain**: `books` · **API Version**: `1`

The built-in **Google Books** plugin queries the Google Books Volumes API for titles, authors, publishers, descriptions, ISBN-10/ISBN-13 identifiers, and cover artwork for the **Books** domain (`HARVESTER_ENABLED_MEDIA_TYPES=books`). It operates zero-key by default and supports an optional API key for higher daily quotas.

---

## Capabilities

| Capability | Supported | Details |
| :--- | :---: | :--- |
| Media Types | `books` | Mounted only when `books` is enabled |
| Zero-Key Operation | **Yes** | Optional `api_key` raises Google API rate/quota limits |
| ISBN-10 / ISBN-13 Lookups | Yes | Strong international ISBN edition coverage |
| Series Ordering | No | Pair with [`books.hardcover`](hardcover.md) or [`books.openlibrary`](openlibrary.md) for series numbering |

---

## Configuration Reference

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `base_url` | Base URL | `string` | `"https://www.googleapis.com/books/v1"` | Valid URL | No | Google Books Volumes API base URL. |
| `api_key` | API Key | `string` | `""` | Optional | No | Optional Google Cloud Books API key for higher request quotas. |
| `priority` | Priority | `integer` | `30` | `1`–`100` | No | Lookup priority when multiple Books metadata providers are configured (lower runs first). |
| `rate_limit_per_second` | Rate Limit Per Second | `number` | `2.0` | `> 0.0` and `<= 20.0` | No | Maximum HTTP requests per second against Google Books. |

---

## Setup Examples

### 1. REST API (`POST /api/v1/plugins/instances`)

```bash
curl -X POST http://localhost:8989/api/v1/plugins/instances \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "books.googlebooks",
    "display_name": "Google Books",
    "enabled": true,
    "priority": 30,
    "settings": {
      "base_url": "https://www.googleapis.com/books/v1",
      "api_key": "",
      "priority": 30,
      "rate_limit_per_second": 2.0
    }
  }'
```

### 2. Web UI

Navigate to **Settings → Plugins → Metadata → Add Plugin → Google Books**, optionally provide a Google Books API key, and click **Test Connection**.

---

## Operational Notes & Troubleshooting

- **Quota Limits**: Unauthenticated requests share IP-based quotas from Google. If you perform large initial library imports, adding a free Google Cloud Books API key prevents HTTP `429` throttling.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
