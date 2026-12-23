# Media-Cron Push Trigger Notification Plugin

> **Plugin ID**: `notifications.media_cron` · **Category**: `notifications` · **API Version**: `1`

The built-in **Media-Cron Push Trigger** plugin dispatches lightweight wake-up signals whenever Media Harvester enqueues a delegated post-download job (`on_delegated_job_ready`), enabling sub-5-second processing latency while keeping all authoritative job state anchored in Media Harvester's durable job queue.

If a push signal is dropped or the Media-Cron endpoint is temporarily unreachable, the job remains safely queued in `delegated_import_jobs` and is claimed automatically on Media-Cron's next scheduled poll.

---

## Capabilities & Routing Defaults

| Property | Value |
| :--- | :--- |
| Transports | `webhook` (default, HMAC-SHA256 signed HTTP) or `local_cli` (admin-only, requires `HARVESTER_ALLOW_CUSTOM_SCRIPTS=true`) |
| Supported Triggers | `on_delegated_job_ready` |
| Default Triggers | `on_delegated_job_ready` |
| Default Debounce | `0.0` seconds (immediate wake-up) |
| Protocol Header | `X-Integration-Protocol: 1` |
| Supports Path Mapping | No |

---

## Configuration Reference

### Plugin Settings (`settings`)

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `transport` | Push Transport | `enum` | `"webhook"` | `webhook`, `local_cli` | No | Signed HTTP webhook wake-up (recommended) or co-located local CLI execution. |
| `webhook_url` | Media-Cron Webhook URL | `string` | `""` | Required valid HTTP(S) URL in `webhook` mode | No | Media-Cron endpoint accepting wake-up signals (e.g., `http://media-cron:8990/hooks/harvester`). |
| `webhook_secret` | Webhook Signing Secret | `string \| null` (`SecretStr`) | `null` | Required in `webhook` mode | **Yes** | Write-only HMAC-SHA256 signing secret used to compute `X-Harvester-Signature`. Encrypted at rest and redacted from all logs. |
| `timeout_seconds` | Timeout (Seconds) | `integer` | `10` | `1`–`60` | No | Maximum wait time for webhook HTTP acknowledgement or local CLI exit. |
| `verify_tls` | Verify TLS Certificate | `boolean` | `true` | Visible in `webhook` mode | No | Verify HTTPS TLS certificates on the Media-Cron webhook endpoint. |
| `local_cli_binary` | Local Media-Cron Binary Path | `string \| null` | `null` | Required absolute path in `local_cli` mode (no CR/LF/NUL) | No | Absolute path to co-located `media-cron` executable. Requires `admin` role and `HARVESTER_ALLOW_CUSTOM_SCRIPTS=true`. |
| `local_cli_args` | Local CLI Arguments | `list[string]` | `["harvester", "sync"]` | Visible in `local_cli` mode (no CR/LF/NUL) | No | Fixed argv list executed directly via `create_subprocess_exec` (`shell=False`). |

---

## Signed Webhook Specification

Every webhook request includes:

- `X-Integration-Protocol: 1`
- `X-Harvester-Event: media_cron.job_available` (or `media_cron.test` on connectivity test)
- `X-Harvester-Delivery-Id: <uuid>`
- `X-Harvester-Timestamp: <unix_epoch_seconds>`
- `X-Harvester-Signature: sha256=<hmac_sha256(webhook_secret, f"{timestamp}.{raw_body}")>`

---

## Setup Examples

### Shared Infrastructure Config Sync (`shared-infra.yaml`)

```yaml
version: 1
on_missing: disable

notifications:
  - sync_id: media-cron-push
    plugin_id: notifications.media_cron
    display_name: "Media-Cron Wake-Up Trigger"
    triggers: ["on_delegated_job_ready"]
    settings:
      transport: "webhook"
      webhook_url: "http://media-cron:8990/hooks/harvester"
      webhook_secret: "file:///run/secrets/media_cron_webhook_secret"
      timeout_seconds: 10
      verify_tls: true
```

---

[← Full Media-Cron Integration Guide](../../integrations/media-cron.md) · [← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
