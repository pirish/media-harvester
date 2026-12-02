# Media Harvester

Modern, Python-native, composable media automation platform covering **Movies**, **Audiobooks**, **TV Series**, **Music**, and **Books**.

## Key Features

- **Composable Media Domains**: Run a single dedicated domain (`HARVESTER_ENABLED_MEDIA_TYPES=music`), an independent multi-instance fleet, or a combined multi-media deployment (`movies,audiobooks,tv,music,books`). Disabled domains mount zero routes, zero UI workspaces, zero migrations, and zero background jobs.
- **Strict Download Delegation**: Discovers, evaluates, and delegates grabs exclusively to external Torrent and Usenet download clients (e.g., qBittorrent, SABnzbd) with isolated per-domain categories.
- **Strictly Non-Destructive File Organization**: Hardlinks active torrent seeds, performs atomic moves for Usenet, inspects media headers strictly read-only, and never writes `.nfo`/cover sidecars or mutates embedded audio tags.
- **Plugin-First Extensibility**: Versioned, typed plugin contracts for Indexers (Torznab/Newznab/custom), Download Clients, Metadata Providers (TMDB, Audnexus, TVDB, zero-key MusicBrainz), and Notifications.
- **Kubernetes & Container Ready**: Supports SQLite (WAL) out of the box or PostgreSQL 16+ with split `web`/`worker` scale-out and an official Helm chart under `charts/media-harvester/`.

## Quick Start

```bash
pip install media-harvester
HARVESTER_ENABLED_MEDIA_TYPES=movies,music media-harvester serve
```

See `charts/media-harvester/README.md` for Kubernetes Helm deployment instructions.
