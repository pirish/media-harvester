# 4. Media Server Refresh Hooks, Alerting & Off-Network ChatOps

This guide covers the two outbound/interactive workflows that close the loop after imports finish and keep you in full control when you are away from your local network:

1. **Automated Post-Import Media Server Refreshes & Alerting**
2. **Off-Network Interactive ChatOps via Telegram, WhatsApp, and IRC**

---

## Part A: Read-Only Media Server Refresh & Alerting Workflow

Whenever a grab, import, upgrade, rename, download failure, or health warning occurs, Media Harvester dispatches events through its unified **Notification Router** (**Settings → Notifications & Media Servers**):

```mermaid
flowchart LR
    E["Lifecycle Event<br/>(Grab, Import, Upgrade, Rename,<br/>Failure, Health Warning)"] --> R["Notification Router<br/>(Filter by Event Type &amp; Media Domain)"]
    R -->|"5s Burst Coalescing"| MS["Read-Only Media Server Scan<br/>Plex · Jellyfin/Emby · Navidrome<br/>Audiobookshelf · Kavita · Komga"]
    R -->|"5s Burst Coalescing"| AL["Alerts &amp; ChatOps<br/>Telegram · WhatsApp · IRC<br/>Discord · Ntfy · Gotify · SMTP"]
    R -->|"Immediate (0s)"| WH["Automation Hooks<br/>Generic HMAC Webhook<br/>Custom Script (opt-in)"]
    MS -.->|"Retry on failure<br/>(30s backoff loop)"| Q["Persistent Delivery Audit<br/>&amp; Manual Retry UI"]
    AL -.-> Q
    WH -.-> Q
```

### Recommended Post-Import Setup

1. **Attach Targeted Refresh Plugins** (strictly API-based — never touches server DB files):
   - **Movies / TV**: [Plex](../plugins/notifications/plex.md) and/or [Jellyfin / Emby](../plugins/notifications/jellyfin-emby.md)
   - **Music**: [Navidrome](../plugins/notifications/navidrome.md)
   - **Audiobooks**: [Audiobookshelf](../plugins/notifications/audiobookshelf.md)
   - **Books / Comics**: [Kavita](../plugins/notifications/kavita.md) and/or [Komga](../plugins/notifications/komga.md)
2. **Configure Path Mappings When Mounts Differ**:
   - If Media Harvester imports to `/data/media/movies/...` but Plex/Jellyfin/Kavita mounts the same directory at `/media/movies/...`, add a **Notification Path Mapping** (`local_prefix: /data/media` → `remote_prefix: /media`) on the target so targeted folder scans hit the exact path your media server expects instead of triggering a full library scan.
3. **Automatic Burst Coalescing (Default `5.0s`)**:
   - Importing a 24-episode season pack or a 16-track album does **not** spam 24 Plex scans or 16 Telegram messages. Media Harvester coalesces bursts within the debounce window into a single summary alert and targeted refresh.
4. **Delivery Audit & Retry**:
   - Every delivery attempt is recorded under **Settings → Notifications → Recent Deliveries** (`GET /api/v1/notifications/deliveries`).
   - Transient failures are retried automatically by `core.notification_retry_dispatch`, and admins can manually replay any failed delivery via **Retry** (`POST /api/v1/notifications/deliveries/{delivery_id}/retry`) or `/retry` in chat.
5. **Opt-In Custom Scripts**:
   - To run local post-import scripts (`notifications.custom_script`), explicitly boot with `HARVESTER_ALLOW_CUSTOM_SCRIPTS=true`. Scripts execute with `shell=False` and structured environment variables only.

---

## Part B: Off-Network ChatOps Workflow (Telegram, WhatsApp & IRC)

Managing Media Harvester over a mobile browser behind a VPN or reverse proxy can be tedious. Built-in **Telegram**, **WhatsApp**, and **IRC** plugins turn your everyday messaging app into a secure, audited remote control for searching, adding, monitoring, and maintaining your libraries.

### Step 1: Pick the Best Transport for Your Network

| Platform | Transport Mode | Inbound Ports Needed? | Highlights | Guide |
| :--- | :--- | :---: | :--- | :--- |
| **Telegram** *(Recommended)* | `polling` *(default)* | **None** | Zero port forwarding, works behind CGNAT/firewalls, interactive **Inline Add Buttons** on `/search`, worker-leased | [telegram.md](../plugins/notifications/telegram.md) |
| **Telegram** | `webhook` | HTTPS Reverse Proxy | Push delivery verified via `X-Telegram-Bot-Api-Secret-Token` | [telegram.md](../plugins/notifications/telegram.md) |
| **IRC** | Persistent TLS/SASL Bot | **None** | Zero port forwarding, zero extra Python deps, TLS default (`6697`), SASL PLAIN / NickServ, channel `!cmd` or DM control, shares live socket with outbound alerts | [irc.md](../plugins/notifications/irc.md) |
| **WhatsApp (Cloud API)** | Meta Cloud API Webhook | HTTPS Reverse Proxy | Official Meta API with `GET` verify challenge & `X-Hub-Signature-256` HMAC-SHA256 verification | [whatsapp.md](../plugins/notifications/whatsapp.md) |
| **WhatsApp (Bridge)** | Self-Hosted HTTP Bridge | Local/LAN or Reverse Proxy | Built-in presets for **WAHA**, **Evolution API**, and **Generic JSON Bridge** (ideal for personal WhatsApp numbers) | [whatsapp.md](../plugins/notifications/whatsapp.md) |

### Step 2: Enable Commands & Authorize Senders (Strict Allowlist)

By default, **zero senders are authorized** — even if interactive commands are enabled, strangers can never execute commands or discover your library.

1. Configure your Telegram, WhatsApp, or IRC notification target under **Settings → Notifications & Media Servers** and toggle **Enable Interactive Commands** (`enable_commands: true`).
2. Open **Settings → Chat Commands (Telegram, WhatsApp & IRC)** (`<ChatOpsPanel />`) — or call `POST /api/v1/chatops/senders`:
   - **Telegram identity**: Numeric Telegram user ID (e.g., `123456789`).
   - **WhatsApp identity**: E.164 phone number (e.g., `+15551234567`, automatically normalized).
   - **IRC identity**: Verified IRCv3/SASL account (`account:alice`, *strongly recommended*) or glob hostmask (`alice!*@home.arpa`). Plain nick matching is disabled unless `allow_nick_only_auth: true` is explicitly opted in on a private IRC server.
3. Assign a **Role** and optional **Allowed Media Domains** (empty = all enabled domains) and optional **Allowed Chat / Channel** (e.g., `#homelab-media`):

| Role | Permitted Commands | Typical Persona |
| :--- | :--- | :--- |
| **`readonly`** | `/help`, `/status`, `/health`, `/queue`, `/wanted`, `/calendar` | Family member checking download progress or upcoming releases |
| **`curator`** | All `readonly` + `/search [domain] <query>`, `/add <#> [--monitor-only]`, `/cancel` | Household requester who can search and add Movies/TV/Books |
| **`admin`** | All `curator` + `/rss`, `/missing [domain]`, `/sync`, `/retry` | Homelab operator triggering syncs, RSS runs, and retries |

> [!NOTE]
> Destructive operations (deleting library items, removing files on disk, editing credentials, or managing users) are **intentionally excluded** from chat interfaces and remain restricted to the authenticated Web UI / REST API.

### Step 3: Everyday Off-Network ChatOps Workflows

#### 1. Search & Add a Title From Your Phone (Telegram / WhatsApp / IRC)

```text
# Telegram or WhatsApp:
You: /search Dune
Bot: [Movies Home] Search results for "Dune" (reply /add <#> or tap a button):
     1. [Movies] Dune (2021) — Paul Atreides arrives on Arrakis...
     2. [Movies] Dune: Part Two (2024) — ...
     3. [Books] Dune (1965) by Frank Herbert

# On Telegram: tap inline button "Add #1" (or reply "/add 1")
# On WhatsApp: reply "/add 1" (or "/add 1 --monitor-only" to add without searching immediately)
You: /add 1
Bot: [Movies Home] Added movie "Dune" (2021) to library and queued immediate search.
```

On **IRC**, use the configured command prefix (default `!`), bot-nick addressing, or `/`:

```text
<alice> !search movies Dune
<HarvesterBot> [Movies Home] 1. [Movies] Dune (2021) | 2. [Movies] Dune: Part Two (2024) — Reply !add <#>
<alice> HarvesterBot: add 1
<HarvesterBot> [Movies Home] Added movie "Dune" (2021) to library and queued immediate search.
```

- **Multi-domain fan-out**: Omitting `[domain]` searches across all enabled domains permitted for that sender (top 3 per domain). Specifying a disabled domain (e.g., `/search books Dune` on a Movies-only instance) returns a clean `"books is not enabled on this instance"` reply.
- **Immediate Search vs. Monitor-Only**: `/add <#>` adds the item with your default root folder and quality profile and **immediately triggers a background search** unless `auto_search_on_add: false` is configured on the target or you append `--monitor-only`.

#### 2. Check Queue, Upcoming Releases & System Health On the Go

```text
/status     → Instance name, enabled domains, library counts, active downloads, health summary
/health     → Failing or degraded health checks (indexers, download clients, disk space, plugins)
/queue      → Active downloads with progress %, ETA, and client status
/wanted     → Top missing monitored items across allowed domains
/calendar   → Upcoming releases over the next 7 days
```

#### 3. Remote Admin Maintenance (Admin Role Only)

```text
/rss              → Trigger immediate RSS Sync across enabled domains
/missing movies   → Trigger Wanted/Missing search for Movies (or all domains if omitted)
/sync             → Trigger Shared Infrastructure Config Sync (`shared-infra.yaml`)
/retry            → Retry due failed notification deliveries
```

### Built-In Safety & Group/Channel Etiquette

- **Per-Sender Authorization Everywhere**: Even inside a shared Telegram group or IRC channel (`#homelab-media`), every command is authorized strictly against the individual sender's identity — never blindly trusting everyone in the channel.
- **Zero Chatter Noise**: Normal conversation in group chats and IRC channels is silently ignored. Unauthorized command attempts in shared channels/groups receive **zero public reply** (preventing channel spam and bot enumeration) while recording a `denied` entry in the **Command Audit Log** (`GET /api/v1/chatops/audit`).
- **Deduplication & Rate Limiting**: Duplicate Telegram `update_id`s / WhatsApp message IDs are dropped idempotently, per-sender sliding-window rate limits prevent abuse, and all replies respect platform limits (4,096 chars on Telegram/WhatsApp, UTF-8 ≤ 400-byte flood-paced lines on IRC).

---

[← Previous: Domain-Specific Workflows](media-domains.md) · [Back to Workflows Hub](README.md) · [Next: Multi-Instance Fleets & Scaling →](multi-instance-and-scaling.md)
