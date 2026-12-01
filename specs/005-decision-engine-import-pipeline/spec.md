# Feature Specification: Decision Engine, Quality Profiles & File Import Pipeline

**Feature Branch**: `005-decision-engine-import-pipeline`

**Created**: 2026-12-01

**Status**: Draft

**Input**: User description: "Work on 005 from the roadmap (docs/speckit/specs/005-decision-engine-and-import-pipeline.md): Decision Engine, Quality Profiles & File Import Pipeline"

## Clarifications

### Session 2026-12-01

- Q: How should Quality Definition size limits (minimum, preferred, and maximum) be stored and evaluated across different media types? → A: Support a per-media-type sizing mode (`mb_per_minute` for duration-based domains like movies/tv/music/audiobooks with a configurable fallback runtime when duration is unknown, and `total_mb` for non-duration domains like books).
- Q: When a Custom Format contains multiple match conditions, what combination rule determines whether that Custom Format matches a release? → A: All conditions marked `required` must match AND (if any non-required conditions exist) at least one non-required condition must match, with individual `negate` support on any condition.
- Q: How should Interactive Search deliver Decision Engine evaluations and handle rejected releases when a user clicks Grab? → A: Attach Decision Engine evaluation inline to every Interactive Search candidate by default AND provide a standalone evaluation action; rejected candidates require an explicit "Force Manual Grab" action (which also permits bypassing blocklist and quality rejections).
- Q: When a recycle bin is configured for upgrades, how should superseded files be organized inside the recycle bin and when should old recycled files be purged? → A: Preserve the library relative folder path under the recycle bin (adding a timestamp suffix on collision), with automatic recycle bin purging disabled by default (`0` days) unless the operator explicitly configures a positive retention period in days.
- Q: When role-based access control (RBAC) is enabled, which roles should be allowed to modify filesystem-sensitive Import Settings versus managing Quality Profiles, Naming Templates, Manual Import, and Library Rename? → A: `admin`-only write for Import Settings (read allowed for permitted media types); `admin` and media-scoped `curator` write access for Quality Definitions/Profiles, Custom Formats, Release Profiles, Naming Templates, Manual Import, and Library Rename; `readonly` users get read, preview, and history access for their permitted media types.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Configure Per-Media-Type Quality & Release Profiles (Priority: P1)

As a Homelab Curator, I want to define independent Quality Definitions (size bounds), Quality Profiles (ordered quality tiers, quality groups, and upgrade cutoffs), Custom Formats (weighted scoring rules), and Release Profiles (required/preferred/rejected terms) separately for each enabled media type so every media domain enforces rules tailored to its format without leaking settings across domains.

**Why this priority**: Every automated evaluation and interactive search ranking depends on per-media-type quality and preference rules. Without isolated profiles and sensible starter defaults, the decision engine cannot score or filter releases.

**Independent Test**: Enable two distinct media types (for example, Movies and Audiobooks or Music), verify each seeds its own isolated starter Quality Definitions and Quality Profiles on first initialization, create domain-specific Quality Profiles, Custom Formats, and Release Profiles in each domain, and confirm complete namespace isolation and deterministic scoring behavior.

**Acceptance Scenarios**:

1. **Given** an enabled media type is initialized for the first time, **When** an operator views its Quality Definitions and Quality Profiles, **Then** sensible domain-appropriate starter Quality Definitions and Quality Profiles are pre-seeded automatically, while disabled media types seed no records and expose no configuration views or endpoints.
2. **Given** a Quality Profile with upgrades enabled and a defined quality cutoff tier, **When** an item currently holds a lower quality tier and a higher allowed tier becomes available, **Then** the decision engine approves the upgrade; once the cutoff tier is met, equal or lower quality candidates without a Custom Format score upgrade are rejected.
3. **Given** a Quality Profile with an "upgrade until Custom Format score" target and a Custom Format awarding positive points for a preferred trait, **When** an item already meets its quality cutoff but a candidate achieves a strictly higher Custom Format score up to that target, **Then** the candidate is approved as a format upgrade.
4. **Given** a Release Profile with rejected terms (for example, watermarked or camera recordings) and required terms, alongside weighted Custom Formats, **When** candidates are evaluated, **Then** candidates violating required or rejected term rules are disqualified with explicit human-readable reasons, and matching Custom Formats contribute deterministic additive scores.

---

### User Story 2 - Deterministic Release Evaluation & Interactive Search Explainability (Priority: P1)

As a User running an automatic or interactive release search, I want every discovered candidate evaluated against the item's Quality Profile, Custom Formats, Release Profiles, Size Bounds, Blocklist, Seeder/Age limits, Download Client availability, and Existing Library File status—and I want interactive search results to display clear approval badges, total scores, and exact rejection reasons for every candidate.

**Why this priority**: Transparent, deterministic candidate evaluation bridges release discovery (Feature 003) and download delegation (Feature 004), ensuring automated grabs pick the best release reliably while giving users complete visibility and manual override control during interactive searches.

**Independent Test**: Submit a diverse set of candidate releases (wrong item match, disallowed quality, already at cutoff, exceeds maximum size, on blocklist, insufficient seeders, rejected term, valid upgrade, preferred Custom Format match) to the decision engine and verify 100% deterministic ranking order, computed scores, and exact human-readable rejection reasons for every rejected candidate.

**Acceptance Scenarios**:

1. **Given** multiple approved candidates for a wanted item, **When** ranked by the decision engine, **Then** candidates are ordered deterministically by: Quality tier rank, then Custom Format score, then Protocol preference, then Proper/Repack revision priority, then Seeder count or release age, then Size preference.
2. **Given** a candidate fails one or more evaluation checks (such as exceeding maximum quality size, appearing on the media domain's Blocklist, having fewer seeders than required, or falling below the minimum Custom Format score), **When** returned in Interactive Search, **Then** every failed rule is listed as a clear human-readable rejection reason while still permitting the user to trigger an explicit "Force Manual Grab" override.
3. **Given** an automatic search evaluates available candidates and none pass all eligibility checks, **When** evaluation finishes, **Then** no download is submitted and a concise evaluation summary is recorded.
4. **Given** two candidates with identical metadata are evaluated repeatedly in any input order, **When** the decision engine runs, **Then** the resulting approval status, score, rejection reasons, and ranked order are identical every time.

---

### User Story 3 - Safe Hardlink / Atomic-Move Import & Template Renaming (Priority: P1)

As a Homelab Curator, I want completed downloads to be automatically validated, hardlinked (for torrents so active seeding stays intact) or atomically moved (for usenet), and organized into my media domain's configured root folder using its naming template—without risking corrupted transfers, broken seeding, or silent data loss.

**Why this priority**: Safe, deterministic, non-destructive import completes the core end-to-end acquisition workflow while upholding Media Harvester's strict file-organization boundary and data-safety guarantees.

**Independent Test**: Place completed mock Torrent and Usenet download files on the same storage volume (and simulate a cross-volume boundary), execute the import pipeline with a configured naming template and optional recycle bin, and verify same-volume torrent hardlinking preserves the source file for seeding, cross-volume copy stages safely before finalizing, usenet move cleans up empty leftover subdirectories, upgrades preserve replaced files in the recycle bin, and immutable History records are created.

**Acceptance Scenarios**:

1. **Given** a completed Torrent download located on the same storage volume as the target root folder with hardlinking enabled, **When** the import pipeline processes it, **Then** the file is hardlinked into the formatted library destination leaving the original download untouched for active client seeding, and download orchestration is notified that import succeeded.
2. **Given** a completed Torrent download located on a different storage volume from the target root folder, **When** the import pipeline processes it, **Then** the system falls back to a safe staged copy (writing to a temporary partial filename, verifying full transfer integrity/size, then atomically renaming into the final path) while leaving the seeding source file intact.
3. **Given** a completed Usenet download, **When** the import pipeline processes it, **Then** the file is atomically moved into the formatted library destination (or safely copied, verified, and source-removed if crossing volumes), empty leftover download subdirectories are removed, and download orchestration is notified that import succeeded.
4. **Given** an upgrade import replaces an existing tracked library file and a recycle bin directory is configured, **When** the upgrade is imported, **Then** the superseded file is moved safely into the recycle bin before the new file is placed, and an immutable `upgraded` History event records both the prior and newly imported quality and paths.
5. **Given** any file import completes, **When** the destination folder is inspected, **Then** Media Harvester writes ONLY the organized media file(s) and NEVER creates sidecar metadata files, exports artwork, or mutates embedded file tags.

---

### User Story 4 - Naming Templates, Disk Safety, Library Rename & Manual Import Fallback (Priority: P2)

As an Administrator, I want customizable per-media-type naming templates with live dry-run preview, pre-import disk space and permission checks, a Library Rename / Organize preview-and-apply workflow, and a Manual Import workflow when an automated download cannot be matched unambiguously.

**Why this priority**: Real-world downloads contain messy filenames, packed archives, special characters, and occasional storage constraints; safe fallbacks, previews, and manual import prevent destructive guesses and give operators full control over library layout.

**Independent Test**: Preview a naming template containing OS-illegal characters and empty optional tokens to verify clean sanitization and exact path prediction; simulate free disk space below the configured safety buffer to confirm import pauses with a health warning; run Manual Import on an ambiguous folder to assign and import a file safely; and preview then apply a Library Rename after changing the naming template.

**Acceptance Scenarios**:

1. **Given** a media title containing illegal filesystem characters (such as colons, question marks, slashes, or trailing dots) and a naming template with optional conditional blocks (such as edition tags), **When** an operator requests a live naming preview or runs an import, **Then** illegal characters are sanitized according to configured rules, empty optional blocks collapse cleanly without stray separators, path lengths stay within safe filesystem limits, and the dry-run preview matches the exact path produced on disk.
2. **Given** available free space on the target root folder is below the configured minimum free space buffer plus the incoming transfer size, **When** an import is attempted, **Then** no transfer begins, the tracked download is marked `import_blocked` with an actionable reason, and a System Health warning is raised.
3. **Given** a completed download contains ambiguous files (for example, multiple unmatched media files, only sample clips, or packed archive files when automatic unpacking is unavailable), **When** automated import inspects the folder, **Then** it refuses to guess destructively, marks the download as requiring manual import with clear warnings, and allows an authorized operator to inspect candidate files, override item/quality assignments, and execute the import through the Manual Import workflow.
4. **Given** an operator updates a media domain's naming template and runs Library Rename / Organize, **When** they request a preview and then confirm execution, **Then** the system first shows exact current-to-target path diffs without modifying disk, and upon confirmation safely renames only the selected tracked library files and records `renamed` History events.

---

### Edge Cases

- **Sample, Junk & Suspicious Executable Files**: Importer automatically ignores known sample clips and non-media extras (such as sample video clips, text/info files, and unsupported extensions) based on each media type's allowed file extensions, and rejects downloads containing only samples or suspicious executable/shortcut files with an explicit warning.
- **Packed Archives in Completed Downloads**: When a completed download contains packed archive files (such as `.rar` or `.zip`) rather than extracted media files, the importer does not silently discard the download; it flags the item as requiring manual import with an archive-detected warning.
- **In-Progress or Locked File Writes**: Before linking, copying, or moving any file, the importer verifies the file is readable and no longer actively growing in size; files still being written are deferred cleanly to a later retry rather than partially imported.
- **Destination File Collision**: If a file already exists at the formatted destination path and is NOT the explicitly tracked file being upgraded, the importer blocks with a destination-conflict warning instead of overwriting an untracked file.
- **Mid-Transfer Failure Cleanup**: If a cross-volume copy is interrupted or fails size verification, any temporary `.partial` staging file at the destination is removed cleanly so no half-written media files pollute the library.
- **Custom File & Folder Permissions**: When optional file or folder permission modes are configured by the administrator (for example, shared network storage or containerized setups), they are applied safely after transfer without failing on unsupported platforms.
- **Cross-Media Isolation & Disabled Domains**: Quality Definitions, Quality Profiles, Custom Formats, Release Profiles, Naming Templates, Import Settings, Manual Import, Library Rename, and History are strictly scoped per enabled media type; disabled media types expose no routes, no UI panels, no seeded defaults, and no background import jobs.
- **Role-Based Access Control**: When RBAC is enabled, `readonly` users may inspect profiles, naming previews, rename previews, import settings, and history for their permitted media types; `admin` and media-scoped `curator` users may execute interactive searches (including Force Manual Grab), Manual Import, Library Rename, and updates to Quality Definitions, Quality Profiles, Custom Formats, Release Profiles, and Naming Templates for their permitted media types; modifying filesystem-sensitive Import Settings (recycle bin path, permission modes, allowed extensions, free-space buffer) is restricted strictly to `admin`.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST provide isolated per-media-type **Quality Definitions** (quality identifier, display title, minimum/preferred/maximum size thresholds using a per-media sizing mode: megabytes-per-minute with a configurable domain fallback runtime when duration is unknown for duration-based domains like movies, TV, music, and audiobooks, and absolute total megabytes for non-duration domains like books), **Quality Profiles** (ordered allowed quality tiers, optional quality groups, upgrade-allowed toggle, cutoff quality tier, minimum Custom Format score, upgrade-until Custom Format score, and per-Custom-Format weights), **Custom Formats** (reusable scoring rules matching title text, release group, codec/format/source/edition traits, language, or indexer flags), and **Release Profiles** (must-contain terms, must-not-contain terms, preferred-term scores, and tag scoping).
- **FR-002**: System MUST automatically seed sensible starter Quality Definitions and a default Quality Profile for each enabled media type upon initialization, while seeding nothing for disabled media types.
- **FR-003**: System MUST provide clean extension points on each media domain module for domain-specific release title parsing and domain-specific file validation/import mapping so dedicated media modules (`006`–`010`) plug into the shared Decision Engine and File Import Pipeline without modifying core logic, while shipping functional baseline parsing and import behavior so Feature 005 is independently testable end-to-end.
- **FR-004**: The **Decision Engine** MUST evaluate every candidate release through a composable set of independent rule checks—Item Match, Per-Media Blocklist, Protocol & Download Client Availability, Quality Allowed, Upgrade & Cutoff Eligibility, Quality Size Bounds, Custom Format Minimum Score, Release Profile Must/Must-Not Terms, and Seeder/Age/Retention Limits—and return a structured decision containing approval status, parsed quality, matched Custom Formats, deterministic total score, and a complete list of human-readable rejections (each with a machine-readable code, explanation message, and severity).
- **FR-005**: The **Decision Engine** MUST rank approved candidates deterministically by: Quality tier rank → Custom Format score → Protocol preference → Proper/Repack revision priority → Seeder count / release age → Size preference, MUST attach Decision Engine evaluations inline to Interactive Search results by default (using the requested Quality Profile or the domain's default profile) alongside a standalone batch evaluation capability, and MUST gate rejected candidates behind an explicit "Force Manual Grab" override that permits bypassing quality and blocklist rejections when intentionally invoked by an authorized user.
- **FR-006**: System MUST provide a safe, per-media-type **Naming Template Engine** supporting domain metadata tokens, formatting modifiers, optional conditional separator blocks that collapse cleanly when empty, configurable illegal-character sanitization (including colon handling and maximum path-length enforcement), and a dry-run **Naming Preview** capability that predicts exact output paths without modifying disk.
- **FR-007**: System MUST implement a **Safe File Transfer & Import Pipeline** that validates completed local downloads (from Feature 004's completion handoff or manual triggers), enforces per-media allowed extensions and sample/junk/executable filtering, checks file write stability and pre-transfer free disk space against a configurable safety buffer, prevents blind destination collisions, and transfers files using:
  - Hardlink by default for **Torrent** downloads on the same volume (falling back to staged `.partial` copy + size verification + atomic rename across volumes, always leaving seeding source files untouched);
  - Atomic move by default for **Usenet** downloads on the same volume (falling back to staged `.partial` copy + size verification + atomic rename + source removal across volumes, plus cleanup of empty leftover download folders).
- **FR-008**: When an import upgrades an existing tracked library file, the importer MUST preserve the previous file in a configurable recycle bin directory (when configured, preserving the relative library subfolder path and appending a timestamp suffix on filename collision, with automatic recycle bin purging disabled at `0` days by default unless the operator opts into a positive retention period in days) before placing the upgraded file, MUST apply optional post-import file/folder permissions when configured, MUST notify download orchestration (`importing` → `imported`) so opt-in post-import client cleanup can proceed safely, and MUST NEVER write sidecar metadata files or mutate embedded media tags (Constitution Principle II).
- **FR-009**: When pre-import validation detects insufficient disk space, unreadable/unmapped paths, destination file collisions, or ambiguous/archive-only contents, the importer MUST abort cleanly without partial writes, update download status (`import_blocked` or `manual_import_required`) with actionable warnings, and surface storage/import blockers through the System Health Check engine.
- **FR-010**: System MUST provide a per-media-type **Manual Import** workflow allowing authorized operators to scan a local folder or completed download path, inspect detected media files with parsed quality/match suggestions and warnings, override item/quality assignments, and execute the exact same Safe File Transfer Engine.
- **FR-011**: System MUST maintain an immutable, filterable per-media-type **History** audit log recording lifecycle events (`grabbed`, `download_failed`, `imported`, `upgraded`, `renamed`, `deleted`, `ignored`) linked to the media item, release title, quality, matched Custom Formats, indexer, download client, source path, destination path, and transfer mode.
- **FR-012**: System MUST provide an optional per-media-type **Library Rename / Organize** workflow allowing operators to generate a dry-run preview of tracked library files whose current paths differ from the active naming template, and selectively apply safe renames with `renamed` History audit records.
- **FR-013**: The Web UI MUST expose per-media-type Quality Profiles, Custom Formats, Release Profiles, Naming Template (with live preview), Import Settings (read-only for non-admin roles when RBAC is enabled, writable strictly by `admin`), Manual Import, Library Rename preview/apply, and History views strictly inside each enabled media domain's isolated workspace, and MUST display Decision Engine approval/rejection badges and scores (with Force Manual Grab) inside Interactive Search.

### Key Entities *(include if feature involves data)*

- **Quality Definition**: Media-type-scoped definition of a quality tier (quality identifier, display title, source/resolution/format tier metadata, sizing mode of megabytes-per-minute or total megabytes, optional fallback runtime in minutes for duration-based domains, and minimum, preferred, and maximum size thresholds).
- **Quality Profile**: Media-type-scoped policy containing an ordered list of allowed quality tiers and optional quality groups, an upgrade-allowed toggle, cutoff quality tier, minimum Custom Format score, upgrade-until Custom Format score, and per-Custom-Format point weights.
- **Custom Format**: Media-type-scoped reusable scoring rule composed of one or more match conditions (title pattern, release group, quality/codec/source/edition trait, language, or indexer flag, each with optional negation and required flags); a Custom Format matches when all required conditions match and (if any non-required conditions exist) at least one non-required condition matches.
- **Release Profile**: Media-type-scoped filter set defining required terms, rejected terms, preferred scored terms, tag filters, and enabled state.
- **Naming Configuration**: Media-type-scoped naming template configuration (folder format, file format, colon and illegal-character replacement rule, rename toggle, and optional media-specific formatting preferences).
- **Import Settings**: Media-type-scoped file transfer safety configuration (hardlink preference, minimum free disk space buffer, recycle bin directory and retention period, optional file and folder permission modes, allowed media file extensions, and sample-clip filtering toggle).
- **Decision Result**: Structured evaluation output for a candidate release (approval status, parsed quality tier, matched Custom Formats, total score, deterministic ranking tuple, and list of rejection reasons with codes and severity).
- **Tracked Library File**: Media-type-scoped record of an imported library file (file identifier, associated media item, relative and full paths, quality tier, matched Custom Formats, file size, source release title, and import timestamp) enabling safe upgrade replacement, recycle-bin preservation, and Library Rename previews.
- **Import Plan & Result**: Validated list of planned file transfers (source path, target path, transfer mode, superseded library file reference, warnings) and execution outcome (final status, transferred file records, recycle bin destination if upgraded, and created History records).
- **Media History Event**: Immutable per-media-type audit record (event type, media item reference, release title, quality tier, matched Custom Formats, indexer reference, download client reference, source path, destination path, structured details, and timestamp).

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: The Decision Engine evaluates and ranks **500 release candidates in under 150 milliseconds** with **100% deterministic ordering** across repeated runs and shuffled input orderings.
- **SC-002**: Automated end-to-end verification demonstrates **100% hardlink integrity** (source and destination reference the exact same underlying file with zero duplicated storage and the original seeding file untouched) for same-volume torrent imports, **zero orphaned partial files** after simulated mid-copy failures, and **100% preservation of superseded files** in the configured recycle bin during upgrades.
- **SC-003**: Dry-run Naming Preview and Library Rename Preview predict **100% of final destination file paths identically** to actual import and rename execution across titles containing illegal characters, Unicode characters, and empty optional template blocks.
- **SC-004**: Pre-import safety checks block **100% of transfers** when free disk space falls below the configured safety buffer, when an untracked destination file would be clobbered, or when a download contains only sample, junk, archive, or executable files—raising actionable health or manual-import notices with zero destructive writes.
- **SC-005**: Zero sidecar metadata files or embedded tag modifications occur during any import or rename operation, and zero profiles, templates, history records, routes, or workspace controls are exposed for disabled media domains.

## Assumptions

- **Starter Baseline & Future Domain Specialization**: Dedicated domain parsers and rich quality taxonomies for Movies (`006`), Audiobooks (`007`), TV Series (`008`), Music (`009`), and Books (`010`) will specialize the per-media parsing and import extension points introduced here; Feature `005` ships clean, working starter Quality Definitions, Quality Profiles, Naming Templates, and baseline pattern-matching and file-extension parsers for each media domain so the entire pipeline works end-to-end immediately.
- **Feature 003 & 004 Integration**: Feature `005` consumes canonical release candidates from Feature `003`'s interactive and automatic search orchestration and subscribes to Feature `004`'s completed-download handoff (updating download status as importing and then imported, and honoring Feature `004`'s per-media Blocklist).
- **No Built-In Archive Unpacking**: Unpacking compressed archives (`.rar`/`.zip`) is delegated to external download clients (such as SABnzbd or external unpack hooks); if archives remain in a completed download folder, the importer safely flags manual import required rather than running embedded archive extraction.
- **Zero Sidecar / Tag Writes (Principle II)**: Media Harvester performs read-only inspection (file extension, file size, readability, and write-stability checks) and organizes media files cleanly into root folders; downstream media servers own all metadata, artwork, and tags.
- **Safe Template Grammar**: Naming templates use a strictly parsed token grammar (`{Token}`, `{Token:modifier}`, and optional collapsing blocks `{[Optional Token]}`) without arbitrary expression evaluation, eliminating code-injection risks.
