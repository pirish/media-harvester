# SMTP Email Notification Plugin

> **Plugin ID**: `notifications.smtp` · **Category**: `notifications` · **API Version**: `1`

The built-in **SMTP Email** plugin delivers operational email alerts over standard SMTP with **STARTTLS**, **implicit SSL/TLS**, or plaintext (for internal mail relays). By default it subscribes to failure, manual-interaction, and health events so your inbox stays focused on actionable alerts.

---

## Capabilities & Routing Defaults

| Property | Value |
| :--- | :--- |
| Transport Security | `starttls` (default, port `587`), `ssl` (port `465`), or `none` (local relay) |
| Recipients | One or more destination email addresses |
| Supports Path Mapping | No |
| Default Triggers | `on_download_failed`, `on_manual_interaction_required`, `on_health_issue`, `on_health_restored` |
| Default Debounce | `5.0` seconds |
| Admin Required | No |

---

## Configuration Reference

### Plugin Settings (`settings`)

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `host` | SMTP Host | `string` | **Required** | Min 1 char | No | Hostname or IP address of your SMTP server (e.g., `smtp.example.com`). |
| `port` | SMTP Port | `integer` | `587` | `1`–`65535` | No | SMTP server TCP port (`587` for STARTTLS, `465` for SSL, `25` for unauthenticated relay). |
| `security` | Encryption | `enum` | `"starttls"` | `starttls`, `ssl`, `none` | No | Transport encryption mode. |
| `username` | Username (Optional) | `string` | `""` | Optional | No | SMTP authentication username (leave blank for IP-allowlisted internal relays). |
| `password` | Password (Optional) | `string \| null` (`SecretStr`) | `null` | Write-only | **Yes** | SMTP authentication password or app password. Encrypted at rest and never logged. |
| `from_address` | From Address | `string` | **Required** | Min 3 chars | No | Sender email address (e.g., `harvester@example.com`). |
| `to_addresses` | Recipient Addresses | `list[string]` | **Required** | At least 1 email address | No | One or more recipient email addresses (e.g., `["ops@example.com"]`). |

### Target Routing Fields

Supports `media_types`, `triggers`, `tags`, and `debounce_seconds` (`0.0`–`300.0`, default `5.0`).

---

## Setup Examples

### 1. Shared Infrastructure Config Sync (`shared-infra.yaml`)

```yaml
version: 1
on_missing: disable

notifications:
  - sync_id: smtp-ops
    plugin_id: notifications.smtp
    display_name: "Ops Email Alerts"
    triggers:
      - on_download_failed
      - on_manual_interaction_required
      - on_health_issue
      - on_health_restored
    settings:
      host: "smtp.example.com"
      port: 587
      security: "starttls"
      username: "harvester@example.com"
      password: "file:///run/secrets/smtp_password" # or "${SMTP_PASSWORD}"
      from_address: "harvester@example.com"
      to_addresses:
        - "admin@example.com"
```

### 2. REST API (`POST /api/v1/notifications/targets`)

```bash
curl -X POST http://localhost:8989/api/v1/notifications/targets \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_API_KEY" \
  -d '{
    "plugin_id": "notifications.smtp",
    "display_name": "Ops Email",
    "enabled": true,
    "settings": {
      "host": "smtp.example.com",
      "port": 587,
      "security": "starttls",
      "username": "harvester@example.com",
      "password": "your-smtp-app-password",
      "from_address": "harvester@example.com",
      "to_addresses": ["admin@example.com"]
    }
  }'
```

---

## Operational Notes & Troubleshooting

- **App Passwords**: For providers like Gmail, Fastmail, or iCloud Mail, generate a dedicated application-specific password rather than using your primary account password.
- **Retry Persistence**: Transient SMTP timeouts or `4xx` soft-bounces are persisted to the notification delivery retry queue and retried automatically with exponential backoff (`HARVESTER_NOTIFICATION_MAX_RETRY_ATTEMPTS`).

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
