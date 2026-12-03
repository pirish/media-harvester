# Generic HTTP Webhook Notification Plugin

> **Plugin ID**: `notifications.webhook` · **Category**: `notifications` · **API Version**: `1`

The built-in **Generic HTTP Webhook** plugin dispatches structured JSON lifecycle event envelopes (`NotificationEvent`) to any HTTP or HTTPS endpoint (Home Assistant, n8n, Node-RED, Slack workflows, custom automation receivers) with optional **HMAC-SHA256 payload signing** (`X-Harvester-Signature: sha256=<hex_digest>`), custom headers, and automatic persisted retry on transient failures.

---

## Capabilities & Routing Defaults

| Property | Value |
| :--- | :--- |
| Payload Signing | **HMAC-SHA256** (`X-Harvester-Signature: sha256=<digest>`) |
| HTTP Methods | `POST` (default) or `PUT` |
| Supports Path Mapping | No |
| Default Triggers | `on_import`, `on_upgrade`, `on_download_failed`, `on_health_issue` |
| Default Debounce | `0.0` seconds (immediate delivery) |
| Admin Required | No |

---

## Configuration Reference

### Plugin Settings (`settings`)

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `url` | Webhook URL | `string` (URI) | **Required** | Valid `http://` or `https://` URL | No | Destination HTTP(S) endpoint receiving JSON event payloads. |
| `method` | HTTP Method | `enum` | `"POST"` | `POST`, `PUT` | No | HTTP verb used to deliver the JSON payload. |
| `custom_headers` | Custom Headers (JSON Object) | `dict[string, string]` | `{}` | JSON object of string key/value pairs | No | Optional extra HTTP headers sent with each request (e.g., `{"X-Env": "prod"}`). |
| `hmac_secret` | HMAC-SHA256 Secret (Optional) | `string \| null` (`SecretStr`) | `null` | Write-only | **Yes** | Shared secret used to compute `X-Harvester-Signature: sha256=<hex>` over the raw UTF-8 JSON request body. Encrypted at rest and never logged. |
| `verify_ssl` | Verify SSL Certificate | `boolean` | `true` | — | No | Verify TLS certificates when posting to `https://` endpoints. |

### Target Routing Fields

Supports `media_types`, `triggers` (all 9 lifecycle triggers), `tags`, and `debounce_seconds` (`0.0`–`300.0`, default `0.0`).

---

## Setup Examples

### 1. Shared Infrastructure Config Sync (`shared-infra.yaml`)

```yaml
version: 1
on_missing: disable

notifications:
  - sync_id: automation-webhook
    plugin_id: notifications.webhook
    display_name: "Home Automation Webhook"
    triggers: ["on_import", "on_upgrade", "on_download_failed", "on_health_issue"]
    settings:
      url: "https://automation.example.com/hooks/media-harvester"
      method: "POST"
      custom_headers:
        X-Source: "media-harvester"
      hmac_secret: "${WEBHOOK_HMAC_SECRET}"
      verify_ssl: true
```

### 2. REST API (`POST /api/v1/notifications/targets`)

```bash
curl -X POST http://localhost:8989/api/v1/notifications/targets \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "notifications.webhook",
    "display_name": "Ops Webhook",
    "enabled": true,
    "triggers": ["on_import", "on_download_failed", "on_health_issue"],
    "settings": {
      "url": "https://hooks.example.com/harvester",
      "method": "POST",
      "hmac_secret": "super-secret-signing-key",
      "verify_ssl": true
    }
  }'
```

---

## Verifying HMAC-SHA256 Signatures

When `hmac_secret` is configured, verify incoming requests on your receiver using constant-time comparison:

```python
import hashlib, hmac

def verify_signature(raw_body: bytes, header_value: str, secret: str) -> bool:
    expected = "sha256=" + hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header_value)
```

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
