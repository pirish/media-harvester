# 3. Domain-Specific Workflows (Movies, Audiobooks, TV, Music & Books)

Media Harvester treats each media type as a first-class, isolated module with its own workspace UI, accent color, metadata providers, quality profiles, naming templates, and domain-specific automation rules. Enable any combination via `HARVESTER_ENABLED_MEDIA_TYPES`.

---

## Movies (`movies` — Amber Workspace)

**Primary Metadata Provider**: [TMDB Movies](../plugins/metadata/tmdb-movies.md) (`core.metadata.tmdb`)
**API Prefix**: `/api/v1/movies` · **Media Server Hooks**: [Plex](../plugins/notifications/plex.md), [Jellyfin/Emby](../plugins/notifications/jellyfin-emby.md)

### Intended Workflow
1. **Discover & Add**: Search by title, year, TMDB ID, or IMDb ID (**Add Movie**, `GET /api/v1/movies/lookup`, or ChatOps `/search movies <title>` → `/add <#>`).
2. **Minimum Availability Guardrails**: Choose when Media Harvester is allowed to grab a release so you never download fakes or CAMs prematurely:
   - `announced` — Allow grabs immediately upon announcement.
   - `in_cinemas` — Wait until theatrical release date.
   - `released` *(recommended default)* — Wait until physical/digital release date.
3. **Franchise Collections**: Browse **Collections** (`GET /api/v1/movies/collections`) discovered automatically from TMDB. Toggle monitoring on a collection to automatically track and add future sequels in that franchise during `movies.metadata_refresh`.
4. **Quality & Custom Format Upgrades**: Use Quality Profiles (e.g., `1080p Bluray/WEB-DL` or `4K Remux + HDR/Atmos`) and Custom Formats to upgrade releases transparently until cutoff is met.
5. **Release Calendar**: Track upcoming theatrical, digital, and physical release dates in **Calendar** or subscribe in any calendar app via `/api/v1/movies/calendar.ics`.
6. **Bulk Maintenance**: Use the **Bulk Edit** toolbar on the library table to toggle monitoring, swap quality profiles, assign tags, or change root folders across dozens of movies at once.

---

## Audiobooks (`audiobooks` — Violet Workspace)

**Primary Metadata Provider**: [Audnexus + OpenLibrary](../plugins/metadata/audnexus.md) (`builtin.metadata.audnexus` — *zero API key required*)
**API Prefix**: `/api/v1/audiobooks` · **Media Server Hooks**: [Audiobookshelf](../plugins/notifications/audiobookshelf.md), [Plex](../plugins/notifications/plex.md), [Jellyfin/Emby](../plugins/notifications/jellyfin-emby.md)

### Intended Workflow
1. **Author, Title & Series Discovery**: Search by title, author, narrator, or ASIN (**Add Audiobook** or ChatOps `/search audiobooks <query>`). Audnexus + OpenLibrary resolves full author catalogs, series ordering (e.g., *Book 1*, *Book 2.5*), runtimes, and narrators with zero API keys.
2. **Narrator & Edition Awareness**: Inspect narrator credits, runtime, and **Unabridged vs. Abridged** flags when selecting editions or evaluating candidates in the Decision Engine.
3. **Single-File (`.m4b`) & Multi-File Chapter Imports**:
   - Both single-file `.m4b` audiobooks and multi-file MP3/M4A/FLAC chapter folders are inspected **strictly read-only** (extracting duration, bitrate, codec, and chapter count without modifying embedded tags).
   - Folder organization places each audiobook cleanly under `Author/Series/Book` (customizable via Naming Templates) so Audiobookshelf picks up series and metadata immediately on scan.
4. **Series & Author Completion**: Monitor an entire author or series to automatically catch newly released entries via **Wanted → Missing** and **Calendar** (`/api/v1/audiobooks/calendar.ics`).
5. **Targeted Audiobookshelf Refresh**: Pair with the [Audiobookshelf](../plugins/notifications/audiobookshelf.md) notification plugin so every imported audiobook triggers a clean library refresh automatically.

---

## TV Series (`tv` — Cyan Workspace)

**Primary Metadata Providers**: [TMDB TV](../plugins/metadata/tmdb-tv.md) (`builtin.metadata.tmdb_tv`) and/or [TheTVDB v4](../plugins/metadata/tvdb-v4.md) (`builtin.metadata.tvdb_v4`)
**API Prefix**: `/api/v1/tv` · **Media Server Hooks**: [Plex](../plugins/notifications/plex.md), [Jellyfin/Emby](../plugins/notifications/jellyfin-emby.md)

### Intended Workflow
1. **Select the Right Series Type**: When adding a show, choose the parsing & numbering mode that matches its release conventions:
   - **`standard`** — Classic `S01E01` season/episode numbering (dramas, comedies, miniseries).
   - **`daily`** — Date-based `YYYY-MM-DD` numbering (late-night, talk shows, news).
   - **`anime`** — Absolute episode numbering (`001`, `1042`) paired with TheTVDB v4 / TMDB TV mapping and anime release-group/dual-audio Custom Formats.
2. **Granular Episode & Season Monitoring**: Monitor all seasons, future episodes only, missing episodes, first/latest season, or toggle individual seasons and episodes directly inside **Series Detail**.
3. **Season Packs vs. Individual Episodes**:
   - During weekly airings, RSS Sync grabs individual episodes as they air.
   - For backfilling completed seasons, the Decision Engine supports **Season Packs** — cleanly hardlinking/moving every episode in the pack and coalescing the resulting Plex/Jellyfin refresh into **one** scan after the burst completes.
4. **Airing Calendar**: Track upcoming episodes in week/month/agenda views or subscribe via `/api/v1/tv/calendar.ics` (and check the next 7 days off-network via ChatOps `/calendar`).

---

## Music (`music` — Emerald Workspace)

**Primary Metadata Provider**: [MusicBrainz](../plugins/metadata/musicbrainz.md) (`musicbrainz` — *zero API key required; supports self-hosted MusicBrainz mirrors*)
**API Prefix**: `/api/v1/music` · **Media Server Hooks**: [Navidrome](../plugins/notifications/navidrome.md), [Plex](../plugins/notifications/plex.md), [Jellyfin/Emby](../plugins/notifications/jellyfin-emby.md)

### Intended Workflow
1. **Configure Metadata Profiles First**: Music artists often have hundreds of bootlegs, promos, and compilations on MusicBrainz. Assign a **Metadata Profile** (**Music → Settings → Metadata Profiles**) specifying which release group types to track automatically (for example: *Studio Albums + EPs* while excluding *Singles*, *Live*, and *Compilations*).
2. **Add Artists & Select Monitored Albums**: Search MusicBrainz by artist name or MBID, attach your Metadata Profile and Quality Profile (e.g., `Lossless FLAC/ALAC` with `MP3-320` fallback), and choose whether to monitor existing albums, future releases only, or specific release groups.
3. **Strictly Read-Only Audio Matching**:
   - During import and disk sync, Media Harvester reads FLAC/ALAC/MP3/OGG/Opus headers and existing embedded tags strictly **read-only** to match tracks against MusicBrainz tracklists and verify album completeness.
   - Media Harvester **never overwrites your embedded tags** (ID3/Vorbis/MP4) and never drops cover/NFO sidecars into album folders.
4. **Coalesced Navidrome Refresh**: Multi-track album imports fire a single coalesced Subsonic `startScan` call to [Navidrome](../plugins/notifications/navidrome.md) once the entire album finishes importing.

---

## Books (`books` — Terracotta Workspace)

**Primary Metadata Providers**: [OpenLibrary](../plugins/metadata/openlibrary.md) (`books.openlibrary` — *zero-key*), [Google Books](../plugins/metadata/google-books.md) (`books.googlebooks` — *zero-key*), and/or [Hardcover](../plugins/metadata/hardcover.md) (`books.hardcover`)
**API Prefix**: `/api/v1/books` · **Media Server Hooks**: [Kavita](../plugins/notifications/kavita.md), [Komga](../plugins/notifications/komga.md), [Audiobookshelf](../plugins/notifications/audiobookshelf.md)

### Intended Workflow
1. **Configure Author Metadata Profiles**: Control which works are tracked per author (language filters, minimum page count, excluding study guides/summaries/omnibuses) under **Books → Settings → Metadata Profiles**.
2. **Discover by Author, Title, Series, or ISBN**: Search across OpenLibrary, Google Books, and Hardcover (`GET /api/v1/books/lookup` or ChatOps `/search books <query>`). Switch between editions (with ISBN-10 / ISBN-13 tracking) on **Book Detail**.
3. **Format-Aware Read-Only Import**:
   - Supports **EPUB**, **PDF**, **CBZ**, **CBR**, **AZW3**, and **MOBI** with Quality Profiles prioritizing your preferred reader format (e.g., `EPUB` for novels, `CBZ`/`PDF` for graphic novels & comics).
   - Container internals (EPUB OPF metadata, PDF info, comic archive structure) are inspected strictly **read-only** — files are never repacked, converted, or mutated in place.
4. **Targeted Kavita & Komga Scans**: Configure [Kavita](../plugins/notifications/kavita.md) (targeted folder scan) or [Komga](../plugins/notifications/komga.md) (library scan) so newly imported books and comic volumes appear in your reader immediately.
5. **Release Calendar**: Track upcoming publication dates in week/month/agenda views or subscribe via `/api/v1/books/calendar.ics`.

---

[← Previous: Acquisition & Import Pipeline](acquisition-and-import-pipeline.md) · [Back to Workflows Hub](README.md) · [Next: Notifications & ChatOps →](notifications-and-chatops.md)
