# Hardcover Metadata Provider Plugin (Books)

> **Plugin ID**: `books.hardcover` · **Category**: `metadata` · **Media Domain**: `books` · **API Version**: `1`

The built-in **Hardcover** plugin queries the Hardcover GraphQL API for community-curated book metadata, accurate **series numbering** (including fractional novellas such as `#1.5`), edition ISBNs, publication dates, and covers for the **Books** domain (`HARVESTER_ENABLED_MEDIA_TYPES=books`).

---

## Capabilities

| Capability | Supported | Details |
| :--- | :---: | :--- |
| Media Types | `books` | Mounted only when `books` is enabled |
| Zero-Key Operation | No | Requires a personal Hardcover API Bearer token |
| ISBN-10 / ISBN-13 Lookups | Yes | Resolves hardcover, paperback, and eBook editions |
| Rich Series Ordering | **Yes** | Curated series names, positions, and multi-book reading orders |

---

## Configuration Reference

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `base_url` | Base URL | `string` | `"https://api.hardcover.app/v1/graphql"` | Valid URL | No | Hardcover GraphQL API endpoint. |
| `api_token` | API Token | `string` | `""` | Bearer token (recommended) | No | Personal Hardcover API Bearer token (obtainable from your Hardcover account settings). |
| `priority` | Priority | `integer` | `20` | `1`–`100` | No | Lookup priority when multiple Books metadata providers are enabled (lower runs first). |
| `rate_limit_per_second` | Rate Limit Per Second | `number` | `1.0` | `> 0.0` and `<= 10.0` | No | Maximum GraphQL requests per second against Hardcover. |

---

## Setup Examples

### 1. REST API (`POST /api/v1/plugins/instances`)

```bash
curl -X POST http://localhost:8989/api/v1/plugins/instances \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "books.hardcover",
    "display_name": "Hardcover",
    "enabled": true,
    "priority": 20,
    "settings": {
      "base_url": "https://api.hardcover.app/v1/graphql",
      "api_token": "your-hardcover-bearer-token",
      "priority": 20,
      "rate_limit_per_second": 1.0
    }
  }'
```

### 2. Web UI

Navigate to **Settings → Plugins → Metadata → Add Plugin → Hardcover**, paste your Hardcover personal API token, and click **Test Connection**.

---

## Operational Notes & Troubleshooting

- **Token Prefix**: Paste only the raw Bearer token value (Media Harvester automatically formats the `Authorization: Bearer <token>` header).
- **Rate Limiting**: Keep `rate_limit_per_second` at `1.0` (default) to stay comfortably within Hardcover's community GraphQL rate limits.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
