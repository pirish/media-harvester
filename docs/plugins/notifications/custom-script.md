# Custom Script Notification Plugin

> **Plugin ID**: `notifications.custom_script` · **Category**: `notifications` · **API Version**: `1`

The built-in **Custom Script** plugin executes a local script or binary upon Media Harvester lifecycle events, passing normalized `HARVESTER_*` environment variables. For defense-in-depth security, it is **disabled by default**, requires an explicit boot-time opt-in flag (`HARVESTER_ALLOW_CUSTOM_SCRIPTS=true`), restricts creation/editing strictly to **admin** users, and always spawns processes with `shell=False` (direct `argv` execution, preventing shell injection).

---

## Security & Routing Defaults

| Property | Value |
| :--- | :--- |
| Boot Opt-In Required | **Yes** (`HARVESTER_ALLOW_CUSTOM_SCRIPTS=true`, defaults to `false`) |
| Admin Role Required | **Yes** (`admin` only) |
| Execution Mode | `asyncio.create_subprocess_exec` (`shell=False`, zero shell interpolation) |
| Supports Path Mapping | **Yes** (mapped paths are passed in `HARVESTER_DESTINATION_PATHS` / `HARVESTER_FOLDER_PATHS`) |
| Default Triggers | `on_import`, `on_upgrade` |
| Default Debounce | `0.0` seconds |

---

## Configuration Reference

### Instance Opt-In Requirement

Before creating or running a Custom Script target, enable custom scripts in your instance configuration:

```bash
export HARVESTER_ALLOW_CUSTOM_SCRIPTS=true
```

### Plugin Settings (`settings`)

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `executable_path` | Executable Path | `string` | **Required** | Min 1 char (absolute path to executable file) | No | Absolute path to a local executable script or binary (e.g., `/scripts/on-import.sh`). Must have execute permissions (`chmod +x`). |
| `arguments` | Arguments (Optional) | `list[string]` | `[]` | Array of fixed CLI arguments | No | Optional fixed command-line arguments passed directly via `argv` (never expanded by a shell). |
| `timeout_seconds` | Execution Timeout (Seconds) | `number` | `30.0` | `> 0.0` and `<= 300.0` | No | Maximum runtime before the child process is terminated and marked failed. |

### Target Routing Fields

Supports `media_types`, `triggers`, `tags`, `path_mappings`, and `debounce_seconds` (`0.0`–`300.0`, default `0.0`).

---

## Normalized `HARVESTER_*` Environment Variables

Every invocation receives the following sanitized environment variables (all registered Media Harvester secrets are scrubbed):

| Environment Variable | Description |
| :--- | :--- |
| `HARVESTER_EVENT_ID` | Unique UUID of the lifecycle event (or `"test"` on Test Connection) |
| `HARVESTER_TRIGGER` | Trigger name (e.g., `on_import`, `on_upgrade`, `on_download_failed`, `test`) |
| `HARVESTER_MEDIA_TYPE` | Domain name (`movies`, `audiobooks`, `tv`, `music`, `books`, or `core`) |
| `HARVESTER_OCCURRED_AT` | ISO-8601 UTC event timestamp |
| `HARVESTER_IS_UPGRADE` | `"true"` or `"false"` |
| `HARVESTER_COALESCED_COUNT` | Number of coalesced items in this delivery |
| `HARVESTER_ITEM_ID` | Internal item identifier |
| `HARVESTER_ITEM_TITLE` | Media item title |
| `HARVESTER_ITEM_YEAR` | Release year (if available) |
| `HARVESTER_PARENT_FOLDER` | Primary destination folder path (after applying `path_mappings`) |
| `HARVESTER_DESTINATION_PATHS` | `os.pathsep`-delimited list of imported/affected file paths |
| `HARVESTER_FOLDER_PATHS` | `os.pathsep`-delimited list of affected folder paths |
| `HARVESTER_RELEASE_TITLE` | Grabbed/imported release title |
| `HARVESTER_QUALITY` | Resolved quality title |
| `HARVESTER_TAGS` | Comma-separated item tags |
| `HARVESTER_MESSAGE` | Human-readable event summary |
| `HARVESTER_HEALTH_CHECK_KEY` | Health check key (populated for health triggers) |
| `HARVESTER_HEALTH_SEVERITY` | Health severity (`ok`, `warning`, `error`) |

---

## Setup Examples

### 1. Example Hook Script (`/scripts/on-import.sh`)

```bash
#!/usr/bin/env bash
set -euo pipefail
echo "[$(date -Iseconds)] ${HARVESTER_TRIGGER} (${HARVESTER_MEDIA_TYPE}): ${HARVESTER_ITEM_TITLE} -> ${HARVESTER_PARENT_FOLDER}"
```

```bash
chmod +x /scripts/on-import.sh
```

### 2. REST API (`POST /api/v1/notifications/targets`)

```bash
curl -X POST http://localhost:8989/api/v1/notifications/targets \
  -H "Content-Type: application/json" \
  -H "X-Api-Key: $HARVESTER_ADMIN_API_KEY" \
  -d '{
    "plugin_id": "notifications.custom_script",
    "display_name": "Post-Import Hook",
    "enabled": true,
    "triggers": ["on_import", "on_upgrade"],
    "settings": {
      "executable_path": "/scripts/on-import.sh",
      "arguments": ["--notify"],
      "timeout_seconds": 30.0
    }
  }'
```

---

## Operational Notes & Troubleshooting

- **Exit Codes**: Exit status `0` marks delivery `delivered`; any non-zero exit code or timeout records `stderr`/`stdout` (redacted) in the Notification Delivery Audit Log and schedules an automatic retry.
- **Container Mounts**: When running in Docker or Kubernetes, mount your scripts directory read-only (e.g., `./scripts:/scripts:ro`) and ensure the file has a valid shebang (`#!/usr/bin/env bash` or `#!/usr/bin/env python3`) and executable bit.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
