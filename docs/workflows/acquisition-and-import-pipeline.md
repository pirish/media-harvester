# 2. Automated Acquisition, Decision Engine & Non-Destructive Import

This guide explains how Media Harvester discovers releases, scores and filters candidates, delegates downloads to external clients, recovers from failures automatically, and imports completed files without disrupting torrent seeding or altering media metadata.

---

## Release Discovery: Three Complementary Flows

Media Harvester uses three distinct discovery paths so you stay within indexer API quotas while still getting fast results on demand:

```mermaid
flowchart TD
    R1["1. Periodic RSS Sync<br/>(&lt;domain&gt;.rss_sync every 15m)"] --> DE["Decision Engine"]
    R2["2. Wanted / Missing Search<br/>(One-click or ChatOps /missing)"] --> DE
    R3["3. Interactive Search<br/>(Inspect all candidates &amp; scores)"] -->|"Auto-approved or<br/>Force Manual Grab"| DL["Download Orchestrator"]
    DE -->|"Approved"| DL
    DE -->|"Delayed"| DP["Delay Profile Hold<br/>(Wait for preferred protocol/quality)"]
    DP -->|"Timer elapsed or<br/>bypass threshold met"| DL
    DE -->|"Rejected"| LOG["Decision Explanation<br/>(Visible in UI Release List)"]
```

1. **RSS Sync (Primary Automation Loop)** — Every `<domain>.rss_sync` cycle fetches the latest feed entries from enabled indexers (respecting daily API/grab quotas and indexer capabilities), matches them against your monitored library items, and grabs qualifying releases automatically. This consumes minimal indexer hits and is the intended primary way new releases and upgrades are acquired.
2. **Wanted / Missing & Cutoff-Unmet Search** — When you add older titles, backfill a series, or raise a quality cutoff, trigger an on-demand search from **Wanted → Missing** / **Wanted → Cutoff Unmet** (`POST /api/v1/<domain>/wanted/search`), on an individual item, or via ChatOps `/missing [domain]`.
3. **Interactive Search & Force Manual Grab** — Open any item's **Interactive Search** (`GET /api/v1/<domain>/.../releases`) to view every candidate returned by your indexers along with its **Decision Engine score**, **Custom Format matches**, **quality badge**, and **exact rejection reasons** (e.g., *below cutoff*, *blocklisted*, *insufficient seeders*, *wrong language*). Curators and admins can inspect why a release was rejected and optionally trigger a **Force Manual Grab** override when appropriate.

---

## Decision Engine: Quality Profiles, Custom Formats & Delay Profiles

Before any candidate is sent to a download client, the **Decision Engine** evaluates it deterministically against your domain's rules:

### 1. Quality Profiles & Upgrade Cutoffs
- Each domain maintains its own isolated Quality Profiles (**Workspace → Settings → Quality Profiles**).
- A profile defines:
  - Allowed qualities (ordered from lowest to highest preference, e.g., `WEBDL-1080p` → `Bluray-1080p` → `Remux-2160p`, or `MP3-320` → `FLAC`, or `EPUB` → `MOBI`).
  - Whether **Upgrades** are allowed and at which **Cutoff Quality** automatic upgrading stops.
  - Minimum Custom Format score and upgrade-until Custom Format score thresholds.

### 2. Custom Formats & Scoring
- Define **Custom Formats** with weighted scores (positive to reward, negative to penalize or reject) matching release attributes such as HDR/Dolby Vision, Atmos, Repack/Proper, Remux, Unabridged, Specific Release Groups, or unwanted formats (e.g., CAM/TS).
- Every candidate receives a transparent total score and breakdown shown in Interactive Search and Media History.

### 3. Delay Profiles (Usenet vs. Torrent Grace Windows)
- Configure **Delay Profiles** (**Settings → Download Clients / Activity → Delay Profiles**) to avoid grabbing the first low-quality upload when a preferred protocol or higher-scoring release typically arrives minutes later:
  - Set preferred protocol (`usenet` or `torrent`) and independent delay windows (`usenet_delay_minutes`, `torrent_delay_minutes`).
  - Configure optional **Bypass Thresholds** (e.g., bypass immediately if a release meets the highest quality or exceeds a target Custom Format score).

---

## Download Client Orchestration & Automatic Recovery

Media Harvester never downloads media directly; it delegates approved grabs to your configured external clients ([qBittorrent](../plugins/download-clients/qbittorrent.md) / [SABnzbd](../plugins/download-clients/sabnzbd.md)):

1. **Category Isolation**: Every grab is submitted with the client's domain-specific category (e.g., `harvester-movies`, `harvester-tv`, `harvester-audiobooks`) so multiple domains or dual instances (`movies-hd` vs. `movies-4k`) never collide.
2. **Protocol & Seeding Hints**: For torrents, Media Harvester forwards indexer-derived `seed_ratio` and `seed_time_minutes` goals as well as configured priority and `add_paused` defaults.
3. **Adaptive Queue Sync (`<domain>.queue_sync`)**:
   - Polls at `HARVESTER_DOWNLOAD_QUEUE_ACTIVE_POLL_SECONDS` when items are actively downloading, and backs off when idle to avoid unnecessary load on download clients.
   - Publishes real-time queue progress updates over WebSocket/SSE to the Web UI and **Activity → Queue**.
4. **Automatic Failure Handling & Blocklisting**:
   - If a download fails (stalled/errored torrent, broken NZB, missing par2 repair, corrupted archive, or unimportable sample), Media Harvester records the release in the **Blocklist** so it is never re-grabbed, logs the failure event, fires failure notifications, and automatically searches for the **next-best qualifying candidate**.
   - Curators/admins can also manually **Remove & Blocklist** stuck downloads from **Activity → Queue**.
5. **Opt-In Completed & Failed Job Cleanup**:
   - Controlled strictly by opt-in flags on each download client plugin (`remove_completed`, `remove_failed`, `remove_data`).
   - For torrents, Media Harvester removes a completed job **only after both** the library import succeeds **and** the download client confirms your seeding ratio/time limits are satisfied.

---

## Non-Destructive Import Pipeline

Once a download finishes, the import pipeline moves or links the verified media files into your library root folder cleanly:

```mermaid
flowchart LR
    C["Completed Download<br/>(Remote Path Mapped)"] --> P["1. Read-Only Header Probe<br/>(MKV/MP4/FLAC/MP3/M4B/EPUB/PDF/CBZ)"]
    P --> N["2. Render Clean Target Path<br/>(Domain Naming Template)"]
    N --> T{"Protocol?"}
    T -->|"Torrent"| HL["3a. Hardlink (Zero-Copy)<br/>Seeding stays intact!"]
    T -->|"Usenet"| MV["3b. Atomic Move"]
    HL --> R["4. Upgrade Handling<br/>(Move superseded file to<br/>opt-in Recycle Bin)"]
    MV --> R
    R --> E["5. Record Library File + History<br/>&amp; Emit Import Event"]
```

### Key Import Behaviors

- **Strict Read-Only Media Probing**: Media Harvester reads container headers (resolution, codecs, audio channels, bitrate, duration, chapter counts, ISBN/EPUB OPF metadata) purely in read-only mode. It **never** rewrites ID3/Vorbis/MP4 tags, **never** writes `.nfo` or `.jpg` sidecars into media directories, and **never** writes to external media server databases.
- **Hardlink-First for Torrents**: When downloads and root folders share a filesystem (see [Storage Layout](initial-setup-and-library-onboarding.md#step-2-plan-storage-for-zero-copy-hardlinks)), torrents are hardlinked into your library instantly with zero additional disk usage. If cross-filesystem fallback is necessary, a safe copy preserves the seeding original.
- **Naming Templates with Live Preview**: Configure folder and filename tokens per domain (**Workspace → Settings → Naming**) and test exact output paths via `POST /api/v1/<domain>/naming/preview` before applying.
- **Safe Upgrades with Optional Recycle Bin**: When an upgraded release replaces an existing library file, configure a Recycle Bin directory and retention window (`cleanup_days`) in **Import Settings** so replaced files are recoverable before `<domain>.recycle_bin_cleanup` expires them.
- **Manual Import (Fallback for Unmatched Downloads)**: If a download has ambiguous naming or is dropped manually into a staging folder, use **Manual Import** (`POST /api/v1/<domain>/manual-import`) to map files explicitly to the right movie, episode, album, audiobook, or book without bypassing naming or hardlink protections.

---

[← Previous: Initial Setup & Onboarding](initial-setup-and-library-onboarding.md) · [Back to Workflows Hub](README.md) · [Next: Domain-Specific Workflows →](media-domains.md)
