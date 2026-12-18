# 1. Initial Setup & Existing Library Onboarding

This guide walks through setting up a new Media Harvester deployment from scratch and safely importing an existing media library without moving, re-tagging, or breaking active torrent seeds.

---

## Step 1: Choose Your Deployment Topology

Select the topology that best fits your environment (each has a ready-to-run Compose stack under [`deploy/compose/`](../../deploy/compose/) or the [Kubernetes Helm chart](../../charts/media-harvester/README.md)):

| Topology | `HARVESTER_ENABLED_MEDIA_TYPES` | Database | When to Choose It |
| :--- | :--- | :--- | :--- |
| **Single Dedicated Domain** | e.g. `movies` | SQLite WAL *(default)* | You want a zero-dependency container focused on one media type |
| **Combined Homelab** | `movies,audiobooks,tv,music,books` | SQLite WAL or PostgreSQL 16 | One UI with a workspace switcher and one set of plugins for everything |
| **Dedicated Fleet (2–5+ Instances)** | One domain per container (or `movies-hd` + `movies-4k`) | Shared PostgreSQL 16 (`HARVESTER_DB_SCHEMA`) | Independent restarts, separate quality profiles/categories, shared infra via `shared-infra.yaml` |
| **Split Web + Workers + Redis** | Any subset | PostgreSQL 16 + Redis | High-volume libraries requiring independent HTTP scaling and background workers |

---

## Step 2: Plan Storage for Zero-Copy Hardlinks

To make torrent imports instantaneous and seeding-safe (zero duplicated disk space), **your download client's completed downloads directory and Media Harvester's media root folders must reside on the same filesystem and mount point**.

### Recommended Container Volume Layout

Mount a single shared `/data` volume into Media Harvester, qBittorrent, SABnzbd, and your media servers:

```text
/data
├── torrents/
│   ├── movies/          # qBittorrent category: harvester-movies
│   ├── tv/              # qBittorrent category: harvester-tv
│   ├── audiobooks/      # qBittorrent category: harvester-audiobooks
│   ├── music/           # qBittorrent category: harvester-music
│   └── books/           # qBittorrent category: harvester-books
├── usenet/
│   └── complete/        # SABnzbd completed categories
└── media/
    ├── movies/          # Movies Root Folder
    ├── tv/              # TV Root Folder
    ├── audiobooks/      # Audiobooks Root Folder
    ├── music/           # Music Root Folder
    └── books/           # Books Root Folder
```

> [!TIP]
> Avoid mounting `/movies` and `/downloads` as two separate Docker bind mounts even if they live on the same host disk — Docker exposes separate mounts as distinct filesystems, which prevents hardlinks and forces full file copies. Mount the common parent (`/data:/data`) instead.

### Remote Path Mappings (When Paths Differ)

If your download client runs on a separate host or reports a different path prefix (for example, qBittorrent reports `/downloads/complete/...` while Media Harvester sees `/mnt/nas/downloads/complete/...`), configure a **Remote Path Mapping**:

- **Web UI**: **Settings → Download Clients → Remote Path Mappings**
- **REST API**: `POST /api/v1/remote-path-mappings`
- **Shared Config Sync**: Declare under `remote_path_mappings:` in `shared-infra.yaml`

---

## Step 3: Configure Authentication & Access Control

Set `HARVESTER_AUTH_MODE` before exposing the instance:

| Mode | Intended Workflow |
| :--- | :--- |
| `forms` *(default)* | Built-in Argon2id local users with HTTP-only session cookies. On first boot, bootstrap your initial admin account via the login screen or `POST /api/v1/auth/bootstrap`. |
| `external` | Trusted reverse-proxy SSO (Authelia, Authentik, Traefik ForwardAuth) via `HARVESTER_AUTH_EXTERNAL_HEADER` and optional `HARVESTER_AUTH_EXTERNAL_GROUPS_HEADER`. |
| `oidc` | Direct OpenID Connect / OAuth2 login (`HARVESTER_AUTH_OIDC_*`) with automatic group-to-role mapping. |
| `basic` | HTTP Basic Authentication for lightweight reverse-proxy or automation setups. |
| `none` | Localhost / isolated LAN appliance mode with no authentication prompts. |

### Enabling Granular RBAC (Multi-User Homelabs)

Set `HARVESTER_AUTH_RBAC_ENABLED=true` to scope family or team accounts by role and media domain (**Settings → Core Settings & Access Control**):

- **`admin`**: Full system, plugin, download client, indexer, remote path mapping, ChatOps allowlist, and user management access.
- **`curator`**: Can search, add, monitor, edit, and trigger imports within their `allowed_media_types` (e.g., `["movies", "tv"]`).
- **`readonly`**: Can browse libraries, wanted lists, calendars, and download status within their `allowed_media_types` without mutating state.
- **API Keys**: Create, inspect, and rotate scoped API keys (`X-Api-Key`) under **Settings → API Keys** (`POST /api/v1/auth/api-keys`).

---

## Step 4: Connect Core Infrastructure Plugins

All built-in integrations are configured dynamically through **Settings → Plugins** (or declaratively via [Shared Config Sync](multi-instance-and-scaling.md#declarative-shared-config-sync-shared-infrayaml)). Always click **Test Connection** before saving.

1. **Metadata Providers** (per enabled domain):
   - **Movies**: Configure [TMDB Movies](../plugins/metadata/tmdb-movies.md) (`core.metadata.tmdb`).
   - **TV Series**: Configure [TMDB TV](../plugins/metadata/tmdb-tv.md) and/or [TheTVDB v4](../plugins/metadata/tvdb-v4.md).
   - **Audiobooks / Music / Books**: Zero-key providers ([Audnexus + OpenLibrary](../plugins/metadata/audnexus.md), [MusicBrainz](../plugins/metadata/musicbrainz.md), [OpenLibrary](../plugins/metadata/openlibrary.md), [Google Books](../plugins/metadata/google-books.md)) work out of the box; optionally add [Hardcover](../plugins/metadata/hardcover.md) for richer book series/edition metadata.
2. **Download Clients**:
   - Add [qBittorrent](../plugins/download-clients/qbittorrent.md) (Torrent) and/or [SABnzbd](../plugins/download-clients/sabnzbd.md) (Usenet).
   - Verify per-domain categories (`category_movies`, `category_tv`, `category_audiobooks`, `category_music`, `category_books`) match categories defined in the download client.
   - Leave `remove_completed` disabled until you have confirmed imports and seeding limits behave as expected.
3. **Indexers**:
   - Add [Torznab](../plugins/indexers/torznab.md) (including Prowlarr/Jackett endpoints) and/or [Newznab](../plugins/indexers/newznab.md) indexers.
   - Capabilities (`caps`) are automatically cached and refreshed; configure optional daily API/grab quotas and seed ratio/time goals per indexer.
4. **Root Folders & Profiles** (inside each enabled domain workspace's **Settings** tab):
   - Register at least one **Root Folder** per enabled domain (e.g., `/data/media/movies`) and mark one as default (required for ChatOps `/add` as well).
   - Review or customize the domain's **Quality Profiles**, **Metadata Profiles** (Music/Books), **Naming Templates**, and **Import Settings**.

---

## Step 5: Onboard an Existing Media Library Safely

If you already have organized folders on disk, Media Harvester imports them **read-only** without moving or modifying any file until you explicitly approve:

```mermaid
flowchart LR
    S1["1. Register Root Folder<br/>(e.g. /data/media/movies)"] --> S2["2. Scan Existing Folders<br/>POST /api/v1/{domain}/library-import/scan"]
    S2 --> S3["3. Review Proposed Matches<br/>(Fix IDs, set Quality Profile & Monitored state)"]
    S3 --> S4["4. Commit Import<br/>POST /api/v1/{domain}/library-import/commit"]
    S4 --> S5["5. Optional Preview-First Rename<br/>organize/preview → organize/apply"]
```

### Step-by-Step Onboarding Workflow

1. **Add the Root Folder** in the target domain workspace (**Workspace → Settings → Root Folders**).
2. **Run Library Import Scan** (**Workspace → Library Import** or `POST /api/v1/<domain>/library-import/scan`):
   - Media Harvester walks the root folder, parses folder/file names, inspects media container headers strictly **read-only**, and matches entries against your configured metadata provider.
   - No files on disk are renamed, moved, or deleted during scan.
3. **Review & Adjust Selections**:
   - Verify matched IDs (TMDB, TVDB, MusicBrainz, Audnexus, OpenLibrary/ISBN).
   - Choose whether imported items should be **Monitored** (for future upgrades or missing episodes/books) and assign their **Quality Profile**.
4. **Commit the Import** (`POST /api/v1/<domain>/library-import/commit`):
   - Records the library items and links existing on-disk files in the database.
5. **Keep Disk State in Sync**:
   - Periodic `<domain>.disk_sync` tasks automatically detect files added or removed outside Media Harvester (trigger manually anytime via `POST /api/v1/<domain>/disk-sync`).
6. **Optional Preview-First Renaming**:
   - If you want existing files standardized to your naming template, always run **Organize Preview** (`POST /api/v1/<domain>/organize/preview`) first to inspect exact `old_path → new_path` diffs before calling **Apply** (`POST /api/v1/<domain>/organize/apply`).

---

[← Back to Workflows Hub](README.md) · [Next: Acquisition & Import Pipeline →](acquisition-and-import-pipeline.md)
