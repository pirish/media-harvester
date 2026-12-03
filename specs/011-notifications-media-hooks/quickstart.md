# Quickstart Validation Guide: Notifications & Media Server Refresh Hooks (`011-notifications-media-hooks`)

Run these concrete validation suites to verify Feature `011` end-to-end.

## 1. Prerequisites & Static Checks

```bash
uv run ruff check src tests examples
uv run mypy src tests examples
cd frontend && npx tsc --noEmit && cd ..
```

## 2. Unit Tests: Path Translation, Routing, Tag Filtering, Debouncer & Health Edges (`SC-002`, `SC-004`)

Verifies:
- Longest-prefix remote path translation (`/media/movies/...` -> `/movies/...`).
- Per-media-type routing isolation & tag-filter matching.
- Mutually exclusive `on_import` vs `on_upgrade` trigger routing (`Q4`).
- Keyed coalescing debouncer collapsing 20 music tracks / 24 TV episodes into `<= 1` consolidated delivery (`SC-002`, `Q3`) while dispatching Webhooks & Custom Scripts per-event by default.
- Edge-triggered health alert state machine (`ok -> error` fires `on_health_issue`, repeated `error` suppressed, `error -> ok` fires `on_health_restored`, `Q5`).

```bash
uv run pytest tests/unit/test_notifications_engine.py -v
```

## 3. Contract Tests: All 12 Built-In Notification Plugins (`SC-001`, `Q1`, `Q2`)

Verifies mocked HTTP / SMTP / sandboxed script contracts, payload formatting, HMAC signature generation, remote path translation, `test_connection()`, boot-time Custom Script gating (`HARVESTER_ALLOW_CUSTOM_SCRIPTS`), and 100% secret masking across all 12 plugins:
- Plex, Jellyfin/Emby, Navidrome, Audiobookshelf, Kavita, Komga
- Generic HTTP Webhook, Discord, Ntfy, Gotify, SMTP Email, Custom Script

```bash
uv run pytest tests/contract/test_notification_plugins.py -v
```

## 4. End-to-End Integration, Retries, Third-Party Plugin & Isolation Tests (`SC-002`–`SC-007`)

Verifies:
- Movie import emits `on_import` -> triggers only Plex Movies target with translated path while Audiobookshelf/TV targets receive 0 calls.
- Upgrade emits `on_upgrade` only (zero duplicate `on_import` calls, `Q4`).
- Failing/slow endpoint causes **0** import failures, adds **< 10 ms** overhead (`SC-003`), persists `retrying` delivery, and succeeds on retry once endpoint recovers (`SC-006`).
- 20-track album burst emits `<= 1` coalesced scan call to Navidrome/Jellyfin (`SC-002`).
- Custom third-party `NotificationPlugin` receives `on_manual_interaction_required` on blocked imports (`SC-005`).
- Disabled media types rejected with `422` and absent from catalog/targets (`SC-007`).
- RBAC boundaries (`readonly`, scoped `curator`, `admin`) + `Custom Script` blocked when `allow_custom_scripts=False` or caller is non-admin (`Q2`).
- SQLite + optional PostgreSQL `0006_notifications` migration.

```bash
uv run pytest tests/integration/test_notifications_e2e.py -v
```

## 5. Frontend UI & Build Verification

```bash
cd frontend
npx tsc --noEmit
npm test -- --run
npm run build
```

Expected: `NotificationsPanel.test.tsx` and all existing Vitest suites pass, zero hardcoded per-plugin forms (`DynamicPluginForm` used throughout), and clean Vite production build.
