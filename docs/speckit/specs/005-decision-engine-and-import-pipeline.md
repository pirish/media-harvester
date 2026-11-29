# Feature Specification: Decision Engine, Quality Profiles & File Import Pipeline

**Feature Branch**: `005-decision-engine-and-import-pipeline`  
**Milestone**: M1 — Platform Foundation & MVP Vertical Slice  
**Status**: Ready for `/speckit.specify`  
**Dependencies**: `003-indexer-framework-torznab-newznab`, `004-download-client-orchestration`

---

## Overview

Build the shared—yet strictly media-type-parameterized—intelligence and post-processing core of Media Harvester:
1. **Quality Definitions, Quality Profiles & Custom Format / Release Profiles** (isolated per media type);
2. **Release Decision Engine** that parses candidate titles via media-type-specific parser hooks, evaluates eligibility, computes deterministic scores, and generates transparent human-readable rejection reasons for interactive search;
3. **Safe File Import & Organization Pipeline** that validates completed downloads, applies hardlinks (default for torrents) or atomic moves (default for usenet), renames files/folders using media-type-specific templates, handles upgrades safely with optional recycle bin, and records a complete History audit trail.

---

## User Scenarios & Testing

### User Story 1 — Configure Per-Media-Type Quality & Release Profiles (Priority: P1)
As a Homelab Curator, I want to define independent Quality Definitions (size bounds), Quality Profiles (ordered quality tiers + upgrade cutoff), and Release/Custom Format rules (preferred/required/rejected terms, codecs, formats, languages) separately for each media type.

**Independent Test**: Create a Movies quality profile (`HD-1080p` with cutoff `Bluray-1080p` and a Custom Format boosting `HDR` and rejecting `CAM`) and a Music quality profile (`Lossless` with cutoff `FLAC`), and verify they exist in completely separate namespaces with domain-appropriate quality enums.

**Acceptance Scenarios**:
1. **Given** an enabled media type, **When** first initialized, **Then** sensible default Quality Definitions and starter Quality Profiles tailored to that media type are seeded automatically.
2. **Given** a Quality Profile with `upgrade_allowed=true` and `cutoff=Bluray-1080p`, **When** an item currently has `WEBDL-1080p` and a `Bluray-1080p` release appears, **Then** the decision engine approves the upgrade; once `Bluray-1080p` is acquired, lower or equal-quality releases (without a Custom Format score upgrade) are rejected.
3. **Given** a Release Profile with `must_not_contain=["HARDCODED", "KORSUB"]` and a Custom Format awarding `+100` for `FLAC 24bit`, **When** candidates are scored, **Then** candidates matching rejected terms are disqualified with an explicit rejection reason, and matching preferred formats receive deterministic additive scores.

---

### User Story 2 — Deterministic Release Evaluation & Interactive Search Explainability (Priority: P1)
As a User running an automatic or manual interactive search, I want every candidate evaluated against the item's Quality Profile, Custom Formats, Size Limits, Blocklist, Seeder/Age limits, and Existing File status—and I want the UI to show exact approval/rejection reasons for every single result.

**Independent Test**: Feed 10 diverse `ReleaseCandidate` fixtures (wrong item, below quality, already at cutoff, too large, blocklisted, insufficient seeders, valid upgrade, preferred custom format) through the Decision Engine and assert exact ordering, scores, and rejection reasons.

**Acceptance Scenarios**:
1. **Given** multiple approved candidates for a wanted item, **When** ranked by the Decision Engine, **Then** candidates are ordered deterministically by: Quality rank -> Custom Format score -> Protocol preference -> Proper/Repack -> Seeders/Age -> Size preference.
2. **Given** a candidate fails one or more rules (e.g., "Size 28 GB exceeds quality max 15 GB", "Release is on Blocklist", "Below minimum seeders (1 < 3)"), **When** returned to Interactive Search, **Then** every rejection reason is listed clearly—while still allowing an explicit "Force Manual Grab" override by the user.
3. **Given** an automatic search runs, **When** no approved candidates exist, **Then** nothing is queued and the summary is logged cleanly.

---

### User Story 3 — Safe Hardlink / Atomic-Move Import & Template Renaming (Priority: P1)
As a Homelab Curator, I want completed downloads to be automatically validated, hardlinked (for torrents so seeding stays intact) or moved (for usenet), and renamed into the media type's configured root folder structure without risking data corruption.

**Independent Test**: Place completed mock download files in a temporary downloads directory on the same filesystem (and simulate cross-filesystem fallback), run the Importer with a Movies naming template, and verify inode equality for torrent hardlinks, clean move for usenet, exact renamed path, and History entry creation.

**Acceptance Scenarios**:
1. **Given** a completed **Torrent** download on the same filesystem as the root folder and `use_hardlinks=true`, **When** imported, **Then** Media Harvester creates a hardlink at the formatted destination path (same inode), leaving the original file untouched for qBittorrent seeding.
2. **Given** a completed **Torrent** download on a different filesystem from the root folder, **When** imported, **Then** Media Harvester falls back to a safe copy (writing to a temporary `.partial` filename, verifying size, then atomically renaming into place) and leaves the seeding source intact.
3. **Given** a completed **Usenet** download, **When** imported, **Then** Media Harvester atomically moves the file (or copy-verify-delete if cross-filesystem) into the formatted destination path and cleans up empty leftover download subdirectories.
4. **Given** an upgrade import replaces an existing library file, **When** `recycle_bin_path` is configured, **Then** the previous file is moved to the recycle bin (not permanently deleted) before the new file takes its place, and an `Upgraded` History event links old and new quality.

---

### User Story 4 — Naming Templates, Disk Safety & Manual Import Fallback (Priority: P2)
As an Administrator, I want customizable per-media-type naming templates with live preview, pre-import disk space/permission checks, and a Manual Import workflow when an automated download cannot be unambiguously matched.

**Independent Test**: Preview a naming template containing illegal filesystem characters (`:`, `?`, `/`), verify sanitization rules; simulate low disk space below threshold and verify import pauses with warning; execute a Manual Import API call mapping an unmatched file to a library item.

**Acceptance Scenarios**:
1. **Given** a media title containing OS-illegal characters (e.g., `Mission: Impossible / Part 1?`), **When** the naming engine formats folder/file names, **Then** illegal characters are sanitized per user preference (colon replacement, unicode normalization, max path-length safety).
2. **Given** free disk space on the target root folder is below the configured safety buffer (`min_free_space_mb` + incoming file size), **When** an import is attempted, **Then** the import is aborted cleanly with an `import_blocked` status and a System Health warning.
3. **Given** a completed download contains unexpected/ambiguous files (e.g., multiple unmatched media files or sample-only video), **When** auto-import runs, **Then** it refuses to guess destructively, marks the queue item `manual_import_required`, and allows the user to inspect files and assign them via Manual Import.

---

## Edge Cases

- **Sample / Junk / Executable files**: Importer automatically ignores known sample/extra junk (e.g., `sample.*`, `*.nfo`, `*.txt`, `*.exe`, `*.lnk`) per media-type allowed-extension allowlist and rejects downloads containing only samples or suspicious executables.
- **Archives in Torrent downloads**: If a torrent contains packed `.rar`/`.zip` files and external unpacking isn't configured, importer surfaces a clear `manual_import_required` / archive-detected warning rather than silently failing.
- **Permission & Ownership preservation**: Configurable `chmod` file/folder modes (`file_chmod`, `folder_chmod`) applied post-import when enabled on Linux/Docker setups.
- **Partial/Active writes**: Importer verifies files are not still growing/locked before moving/linking.
- **Duplicate/Collision at destination**: If an identical destination filename already exists (not tracked as the current upgrade target), importer blocks with a conflict warning rather than blindly clobbering an untracked file.

---

## Requirements

### Functional Requirements
- **FR-001**: System MUST provide per-media-type **Quality Definitions** (quality ID, title, min/preferred/max size thresholds appropriate to the domain), **Quality Profiles** (ordered allowed qualities, quality groups, upgrade allowed, cutoff quality, upgrade-until custom format score), and **Custom Formats / Release Profiles**.
- **FR-002**: System MUST expose a pluggable `MediaParser` and `ImportStrategy` hook on each Media Module (`006`–`010`) so domain-specific parsing (e.g., S01E02 vs. ISBN vs. FLAC 24-bit) plugs cleanly into the shared Decision Engine and Importer.
- **FR-003**: Decision Engine MUST evaluate every candidate through a composable pipeline of specifications (Entity Match, Blocklist, Protocol/Client Availability, Quality Allowed, Upgrade/Cutoff Eligibility, Size Bounds, Custom Format Score Minimum, Seeder/Retention Limits, Release Profile Must/Must-Not) and return structured `DecisionResult(approved, score, rejections[])`.
- **FR-004**: System MUST provide a **Naming Template Engine** per media type supporting domain tokens, conditional formatting, character sanitization, and a live preview endpoint (`/api/v1/{media_type}/naming/preview`).
- **FR-005**: System MUST implement a **Safe File Transfer Engine** supporting: hardlink-with-copy-fallback (torrent default), atomic move-with-copy-verify-delete-fallback (usenet default), `.partial` staging on copies, pre-transfer free-space verification, optional recycle bin preservation on upgrades, and optional POSIX permissions (`chmod`).
- **FR-006**: System MUST support **Manual Import** (`/api/v1/{media_type}/manual-import`) to inspect a folder/download, preview parsed matches, allow user overrides, and trigger the exact same Safe File Transfer Engine.
- **FR-007**: System MUST record an immutable, filterable **History** audit log per media type (`grabbed`, `download_failed`, `imported`, `upgraded`, `renamed`, `deleted`, `ignored`) linked to the media item, release title, quality, custom formats, indexer, download client, and source/destination paths.
- **FR-008**: System MUST support an optional **Library Rename / Organize** action allowing users to preview and batch-rename existing library files when they change their naming template.

### Key Entities
- **QualityDefinition**: Media-type-scoped quality tier and size constraints.
- **QualityProfile**: Media-type-scoped ordered tier list, cutoff, upgrade flags, and custom format score weights.
- **CustomFormat / ReleaseProfile**: Reusable matching rules (regex on title, release group, codec, format, source, language, indexer flag) with score or must/must-not semantics.
- **DecisionResult**: Evaluation output for a `ReleaseCandidate` (`approved`, `quality`, `custom_formats`, `total_score`, `rejections`).
- **ImportPlan / ImportResult**: Validated list of file transfer operations (`source_path`, `dest_path`, `mode`, `replaces_file_id`, `status`).
- **HistoryEvent**: Immutable audit record scoped to a media type.

---

## Success Criteria

- **SC-001**: Decision Engine evaluates 500 release candidates in under 150ms in benchmark tests with 100% deterministic ordering.
- **SC-002**: Automated integration tests verify zero broken hardlinks (matching `st_ino` preserved) for torrent imports and zero data loss during simulated mid-copy failures or upgrades with recycle bin enabled.
- **SC-003**: Changing a naming template and running a dry-run preview accurately predicts 100% of resulting file paths before touching disk.

---

## Out of Scope
- Domain-specific parsers and default quality definitions for Movies, TV, Music, Books, and Audiobooks (implemented inside each dedicated media spec `006`–`010`).
- Post-import media server notifications (`011`).

---

## Technical Plan Hints (For `/speckit.plan`)

- **Specification Pattern**: Model Decision Engine rules as composable `ReleaseSpecification` classes returning `Rejection(reason_code, message, severity)` so unit tests and interactive UI badges stay 1:1.
- **Filesystem Ops**: Execute blocking `os.link`, `shutil.copy2`, `os.replace`, `os.statvfs` inside `asyncio.to_thread()` with a bounded I/O semaphore to avoid starving the async event loop or thrashing spinning NAS disks.
- **Template Engine**: Safe token parser (NOT Python `eval()` or unsafe `format()` allowing attribute traversal) supporting `{Token}`, `{Token:format}`, and optional separator blocks like `{[Edition Tags]}` that collapse cleanly when empty.
