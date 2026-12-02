/**
 * Isolated typed API client for the Music Media Module (`/api/v1/music/*`).
 * Zero imports from sibling media workspaces (Constitution Principles III & IV).
 */

export type ArtistMonitorPolicy =
  | "all"
  | "future"
  | "missing"
  | "existing"
  | "first"
  | "latest"
  | "none";

export type AlbumStatus =
  | "unreleased"
  | "downloading"
  | "owned"
  | "partial"
  | "missing"
  | "unmonitored";

export type ColonReplacementMode = "delete" | "dash" | "space_dash" | "space_dash_space";

export interface MusicRootFolder {
  id: string;
  path: string;
  label: string;
  is_default: boolean;
  accessible: boolean;
  free_space_bytes: number;
  total_space_bytes: number;
  artist_count: number;
  created_at: string;
  updated_at: string;
}

export interface MusicMetadataProfile {
  id: string;
  name: string;
  primary_types: string[];
  allowed_secondary_types: string[];
  excluded_secondary_types: string[];
  is_default: boolean;
  artist_count: number;
  created_at: string;
  updated_at: string;
}

export interface MusicSettings {
  artist_folder_format: string;
  album_folder_format: string;
  standard_track_format: string;
  multi_disc_track_format: string;
  various_artists_track_format: string;
  colon_replacement: ColonReplacementMode;
  companion_file_extensions: string[];
  updated_at: string;
}

export interface MusicNamingPreviewItem {
  scenario: string;
  template_used: string;
  relative_path: string;
}

export interface MusicSearchResult {
  entity: "artist" | "album";
  musicbrainz_id: string;
  title: string;
  sort_name: string;
  disambiguation: string;
  artist_name: string;
  artist_mbid?: string | null;
  artist_type: string;
  primary_type: string;
  secondary_types: string[];
  release_year?: number | null;
  genres: string[];
  artwork_url?: string | null;
  already_in_library: boolean;
  existing_artist_id?: string | null;
  existing_album_id?: string | null;
  score: number;
}

export interface MusicTrackFile {
  id: string;
  artist_id: string;
  album_id: string;
  disc_number: number;
  track_number: number;
  relative_path: string;
  absolute_path: string;
  size_bytes: number;
  quality_id: string;
  quality_title: string;
  release_group: string;
  source_type: string;
  edition_tags: string[];
  codec: string;
  is_lossless: boolean;
  bitrate_kbps?: number | null;
  bitrate_mode?: string | null;
  sample_rate_hz?: number | null;
  bit_depth?: number | null;
  channels?: number | null;
  duration_ms: number;
  companion_files: string[];
  file_sha256: string;
  imported_at: string;
}

export interface MusicTrack {
  id: string;
  album_release_id: string;
  album_id: string;
  medium_number: number;
  medium_format: string;
  medium_title: string;
  track_number: number;
  title: string;
  track_artist: string;
  duration_ms: number;
  track_file_id?: string | null;
  track_file?: MusicTrackFile | null;
}

export interface MusicAlbumRelease {
  id: string;
  album_id: string;
  musicbrainz_release_id?: string | null;
  title: string;
  status: string;
  country: string;
  media_format: string;
  label: string;
  catalog_number: string;
  release_date?: string | null;
  medium_count: number;
  track_count: number;
  is_selected: boolean;
}

export interface MusicAlbumSummary {
  id: string;
  artist_id: string;
  artist_name: string;
  musicbrainz_release_group_id?: string | null;
  title: string;
  sort_title: string;
  disambiguation: string;
  primary_type: string;
  secondary_types: string[];
  group_label: string;
  release_date?: string | null;
  release_year?: number | null;
  artwork_url?: string | null;
  is_local_unlinked: boolean;
  monitored: boolean;
  selected_release_id?: string | null;
  status: AlbumStatus;
  total_track_count: number;
  owned_track_count: number;
  is_partial: boolean;
  size_on_disk_bytes: number;
  quality_summary?: string | null;
  cutoff_met: boolean;
}

export interface MusicAlbumDetail extends MusicAlbumSummary {
  overview: string;
  genres: string[];
  releases: MusicAlbumRelease[];
  selected_release?: MusicAlbumRelease | null;
  tracks: MusicTrack[];
  track_files: MusicTrackFile[];
  history: Array<Record<string, unknown>>;
}

export interface MusicArtistSummary {
  id: string;
  musicbrainz_artist_id?: string | null;
  name: string;
  sort_name: string;
  disambiguation: string;
  artist_type: string;
  status: string;
  genres: string[];
  tags: string[];
  is_various_artists: boolean;
  is_local_unlinked: boolean;
  monitored: boolean;
  monitor_policy: string;
  quality_profile_id: string;
  metadata_profile_id: string;
  root_folder_id: string;
  folder_path: string;
  artwork_url?: string | null;
  album_count: number;
  monitored_album_count: number;
  owned_album_count: number;
  total_track_count: number;
  owned_track_count: number;
  size_on_disk_bytes: number;
  last_metadata_refresh_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface MusicArtistDetail extends MusicArtistSummary {
  overview: string;
  albums: MusicAlbumSummary[];
  discography_groups: Record<string, MusicAlbumSummary[]>;
}

export interface MusicSearchCandidate {
  guid: string;
  title: string;
  indexer_id: string;
  indexer_name: string;
  protocol: "torrent" | "usenet";
  download_url: string;
  size_bytes: number;
  seeders?: number | null;
  leechers?: number | null;
  quality_id: string;
  quality_title: string;
  is_lossless: boolean;
  source_type: string;
  bit_depth?: number | null;
  sample_rate_hz?: number | null;
  edition_tags: string[];
  release_group: string;
  approved: boolean;
  score: number;
  custom_format_score: number;
  rejections: string[];
}

export interface MusicInteractiveSearchResponse {
  album_id: string;
  candidates: MusicSearchCandidate[];
  warnings: string[];
}

export interface MusicGrabResponse {
  grabbed: boolean;
  album_id: string;
  download_id?: string | null;
  title: string;
  message: string;
}

export interface MusicCalendarEvent {
  album_id: string;
  artist_id: string;
  artist_name: string;
  album_title: string;
  primary_type: string;
  secondary_types: string[];
  release_date: string;
  artwork_url?: string | null;
  monitored: boolean;
  status: AlbumStatus;
}

export interface MusicWantedListResponse {
  items: MusicAlbumSummary[];
  total: number;
  page: number;
  page_size: number;
}

export interface MusicLibraryScanAlbumItem {
  folder_path: string;
  inferred_artist: string;
  inferred_album: string;
  inferred_year?: number | null;
  is_various_artists: boolean;
  disc_count: number;
  track_count: number;
  probed_quality_id: string;
  probed_quality_title: string;
  probed_codec: string;
  status: "matched" | "unmatched" | "already_tracked" | "unreadable";
  proposed_artist_mbid?: string | null;
  proposed_artist_name?: string | null;
  proposed_release_group_mbid?: string | null;
  proposed_album_title?: string | null;
  confidence: number;
  sample_tracks: string[];
  warnings: string[];
}

export interface MusicLibraryScanResponse {
  root_folder_id?: string | null;
  scan_path: string;
  total_folders_scanned: number;
  matched_count: number;
  unmatched_count: number;
  already_tracked_count: number;
  items: MusicLibraryScanAlbumItem[];
}

export interface MusicOrganizePreviewResponse {
  total_files: number;
  changed_count: number;
  items: Array<{
    track_file_id: string;
    album_id: string;
    current_path: string;
    target_path: string;
    changed: boolean;
  }>;
}

export interface MusicQueueItem {
  download_id: string;
  release_title: string;
  status: string;
  protocol: string;
  progress: number;
  warning_message?: string | null;
  media_item_id?: string | null;
  mapped_local_path?: string | null;
  remote_output_path?: string | null;
}

export interface MusicHistoryItem {
  event_id: string;
  event_type: string;
  release_title: string;
  quality_id?: string | null;
  created_at: string;
  details: Record<string, unknown>;
}

export interface MusicBlocklistItem {
  entry_id: string;
  release_title: string;
  reason: string;
  created_at: string;
}

export interface PluginInstanceSummary {
  instance_id: string;
  plugin_id: string;
  display_name: string;
  category: string;
  enabled: boolean;
  settings: Record<string, unknown>;
}

async function reqJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
  });
  if (!resp.ok) {
    let msg = `${resp.status} ${resp.statusText}`;
    try {
      const data = (await resp.json()) as { detail?: string };
      if (data?.detail) msg = data.detail;
    } catch {
      // ignore
    }
    throw new Error(msg);
  }
  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}

export const musicApi = {
  searchMetadata(q: string, entity: "artist" | "album" = "artist") {
    const params = new URLSearchParams({ q, entity });
    return reqJson<MusicSearchResult[]>(`/api/v1/music/search?${params.toString()}`);
  },
  listArtists(params?: Record<string, string>) {
    const qs = params ? `?${new URLSearchParams(params).toString()}` : "";
    return reqJson<MusicArtistSummary[]>(`/api/v1/music/artists${qs}`);
  },
  addArtist(body: {
    musicbrainz_artist_id: string;
    quality_profile_id?: string;
    metadata_profile_id?: string;
    root_folder_id?: string;
    monitored?: boolean;
    monitor_policy?: ArtistMonitorPolicy;
    tags?: string[];
    search_for_missing?: boolean;
    target_release_group_mbid?: string;
  }) {
    return reqJson<MusicArtistDetail>("/api/v1/music/artists", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  getArtist(artistId: string) {
    return reqJson<MusicArtistDetail>(`/api/v1/music/artists/${encodeURIComponent(artistId)}`);
  },
  updateArtist(
    artistId: string,
    body: {
      monitored?: boolean;
      monitor_policy?: ArtistMonitorPolicy;
      quality_profile_id?: string;
      metadata_profile_id?: string;
      root_folder_id?: string;
      move_files?: boolean;
      tags?: string[];
    }
  ) {
    return reqJson<MusicArtistDetail>(`/api/v1/music/artists/${encodeURIComponent(artistId)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    });
  },
  deleteArtist(artistId: string, deleteFiles = false) {
    return reqJson<void>(
      `/api/v1/music/artists/${encodeURIComponent(artistId)}?delete_files=${String(deleteFiles)}`,
      { method: "DELETE" }
    );
  },
  refreshArtist(artistId: string) {
    return reqJson<MusicArtistDetail>(
      `/api/v1/music/artists/${encodeURIComponent(artistId)}/refresh`,
      { method: "POST" }
    );
  },
  searchArtist(artistId: string) {
    return reqJson<{ searched_albums: number; grabbed_count: number }>(
      `/api/v1/music/artists/${encodeURIComponent(artistId)}/search`,
      { method: "POST" }
    );
  },
  bulkEditArtists(body: {
    artist_ids: string[];
    monitored?: boolean;
    quality_profile_id?: string;
    metadata_profile_id?: string;
    root_folder_id?: string;
    move_files?: boolean;
    tags_add?: string[];
    tags_remove?: string[];
  }) {
    return reqJson<{ updated_count: number; reevaluated_album_count: number }>(
      "/api/v1/music/artists/bulk-edit",
      { method: "POST", body: JSON.stringify(body) }
    );
  },
  bulkDeleteArtists(artistIds: string[], deleteFiles = false) {
    return reqJson<{ deleted_count: number }>("/api/v1/music/artists/bulk-delete", {
      method: "POST",
      body: JSON.stringify({ artist_ids: artistIds, delete_files: deleteFiles }),
    });
  },
  getAlbum(albumId: string) {
    return reqJson<MusicAlbumDetail>(`/api/v1/music/albums/${encodeURIComponent(albumId)}`);
  },
  updateAlbum(albumId: string, body: { monitored?: boolean; selected_release_id?: string }) {
    return reqJson<MusicAlbumDetail>(`/api/v1/music/albums/${encodeURIComponent(albumId)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    });
  },
  deleteTrackFile(albumId: string, trackFileId: string, deleteFromDisk = false) {
    return reqJson<void>(
      `/api/v1/music/albums/${encodeURIComponent(albumId)}/files/${encodeURIComponent(trackFileId)}?delete_from_disk=${String(deleteFromDisk)}`,
      { method: "DELETE" }
    );
  },
  autoSearchAlbum(albumId: string) {
    return reqJson<MusicGrabResponse>(
      `/api/v1/music/albums/${encodeURIComponent(albumId)}/search`,
      { method: "POST" }
    );
  },
  interactiveSearchAlbum(albumId: string) {
    return reqJson<MusicInteractiveSearchResponse>(
      `/api/v1/music/albums/${encodeURIComponent(albumId)}/interactive-search`
    );
  },
  grabAlbum(
    albumId: string,
    body: {
      guid: string;
      title: string;
      indexer_id: string;
      protocol: "torrent" | "usenet";
      download_url: string;
      size_bytes: number;
      release_group?: string;
      quality_id?: string;
    }
  ) {
    return reqJson<MusicGrabResponse>(`/api/v1/music/albums/${encodeURIComponent(albumId)}/grab`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  manualImport(body: {
    source_path: string;
    artist_id?: string;
    album_id?: string;
    album_release_id?: string;
    download_id?: string;
    allow_partial_import?: boolean;
    allow_quality_override?: boolean;
    import_as_local?: boolean;
  }) {
    return reqJson<{
      imported: boolean;
      imported_track_count: number;
      expected_track_count: number;
      is_partial: boolean;
      effective_quality_title: string;
    }>("/api/v1/music/manual-import", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  scanLibrary(body: { root_folder_id?: string; path?: string }) {
    return reqJson<MusicLibraryScanResponse>("/api/v1/music/library-import/scan", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  commitLibrary(body: {
    root_folder_id: string;
    quality_profile_id?: string;
    metadata_profile_id?: string;
    monitored?: boolean;
    selections: Array<{
      folder_path: string;
      musicbrainz_artist_id?: string;
      musicbrainz_release_group_id?: string;
      import_as_local?: boolean;
      artist_name?: string;
      album_title?: string;
      is_various_artists?: boolean;
    }>;
  }) {
    return reqJson<{
      imported_artists: number;
      imported_albums: number;
      imported_track_files: number;
      local_unlinked_albums: number;
      errors: string[];
    }>("/api/v1/music/library-import/commit", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  previewOrganize(body: { artist_id?: string; album_id?: string }) {
    return reqJson<MusicOrganizePreviewResponse>("/api/v1/music/organize/preview", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  applyOrganize(body: { artist_id?: string; album_id?: string }) {
    return reqJson<{ renamed_count: number; unchanged_count: number; errors: string[] }>(
      "/api/v1/music/organize/apply",
      { method: "POST", body: JSON.stringify(body) }
    );
  },
  getCalendar(params?: { start?: string; end?: string; monitored_only?: boolean }) {
    const sp = new URLSearchParams();
    if (params?.start) sp.set("start", params.start);
    if (params?.end) sp.set("end", params.end);
    if (params?.monitored_only !== undefined) sp.set("monitored_only", String(params.monitored_only));
    const qs = sp.toString() ? `?${sp.toString()}` : "";
    return reqJson<MusicCalendarEvent[]>(`/api/v1/music/calendar${qs}`);
  },
  getWanted(mode: "missing" | "cutoff_unmet", page = 1) {
    const slug = mode === "missing" ? "missing" : "cutoff-unmet";
    return reqJson<MusicWantedListResponse>(`/api/v1/music/wanted/${slug}?page=${page}`);
  },
  searchWanted(body: { album_ids?: string[]; mode: "missing" | "cutoff_unmet"; search_all?: boolean }) {
    return reqJson<{ searched_albums: number; grabbed_count: number }>(
      "/api/v1/music/wanted/search",
      { method: "POST", body: JSON.stringify(body) }
    );
  },
  listRootFolders() {
    return reqJson<MusicRootFolder[]>("/api/v1/music/root-folders");
  },
  createRootFolder(body: { path: string; label?: string; is_default?: boolean; create_if_missing?: boolean }) {
    return reqJson<MusicRootFolder>("/api/v1/music/root-folders", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  deleteRootFolder(folderId: string) {
    return reqJson<void>(`/api/v1/music/root-folders/${encodeURIComponent(folderId)}`, {
      method: "DELETE",
    });
  },
  listMetadataProfiles() {
    return reqJson<MusicMetadataProfile[]>("/api/v1/music/metadata-profiles");
  },
  createMetadataProfile(body: {
    name: string;
    primary_types: string[];
    allowed_secondary_types: string[];
    excluded_secondary_types: string[];
    is_default?: boolean;
  }) {
    return reqJson<MusicMetadataProfile>("/api/v1/music/metadata-profiles", {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  updateMetadataProfile(
    profileId: string,
    body: {
      name?: string;
      primary_types?: string[];
      allowed_secondary_types?: string[];
      excluded_secondary_types?: string[];
      is_default?: boolean;
    }
  ) {
    return reqJson<MusicMetadataProfile>(
      `/api/v1/music/metadata-profiles/${encodeURIComponent(profileId)}`,
      { method: "PATCH", body: JSON.stringify(body) }
    );
  },
  deleteMetadataProfile(profileId: string) {
    return reqJson<void>(`/api/v1/music/metadata-profiles/${encodeURIComponent(profileId)}`, {
      method: "DELETE",
    });
  },
  getSettings() {
    return reqJson<MusicSettings>("/api/v1/music/settings");
  },
  updateSettings(body: Partial<MusicSettings>) {
    return reqJson<MusicSettings>("/api/v1/music/settings", {
      method: "PATCH",
      body: JSON.stringify(body),
    });
  },
  previewNaming(body?: Partial<MusicSettings>) {
    return reqJson<{ examples: MusicNamingPreviewItem[] }>("/api/v1/music/naming/preview", {
      method: "POST",
      body: JSON.stringify(body || {}),
    });
  },
  listQueue() {
    return reqJson<MusicQueueItem[]>("/api/v1/music/queue");
  },
  removeQueueItem(downloadId: string, blocklist = true) {
    return reqJson<void>(
      `/api/v1/music/queue/${encodeURIComponent(downloadId)}?blocklist=${String(blocklist)}`,
      { method: "DELETE" }
    );
  },
  listHistory() {
    return reqJson<MusicHistoryItem[]>("/api/v1/music/history");
  },
  listBlocklist() {
    return reqJson<MusicBlocklistItem[]>("/api/v1/music/blocklist");
  },
  deleteBlocklistEntry(entryId: string) {
    return reqJson<void>(`/api/v1/music/blocklist/${encodeURIComponent(entryId)}`, {
      method: "DELETE",
    });
  },
  listPluginInstances() {
    return reqJson<PluginInstanceSummary[]>("/api/v1/plugins/instances");
  },
  updatePluginInstance(instanceId: string, settings: Record<string, unknown>) {
    return reqJson<PluginInstanceSummary>(
      `/api/v1/plugins/instances/${encodeURIComponent(instanceId)}`,
      {
        method: "PUT",
        body: JSON.stringify({ settings }),
      }
    );
  },
};
