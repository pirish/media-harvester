/** Isolated typed REST client for the lazy-loaded Audiobooks workspace (`007-media-audiobooks`). */

export type AudiobookStatus = "upcoming" | "missing" | "downloaded" | "upgraded";
export type MonitorMode = "selected_book" | "all_books" | "future_releases" | "none";
export type AuthorMonitorPolicy = "none" | "future" | "all";

export interface AudiobookEdition {
  id: string;
  audiobook_id: string;
  asin: string | null;
  isbn: string | null;
  openlibrary_key: string | null;
  title: string;
  narrators: string[];
  duration_minutes: number | null;
  is_abridged: boolean;
  language: string;
  publisher: string;
  release_date: string | null;
  cover_url: string | null;
}

export interface AudiobookManifestFile {
  part_number: number;
  relative_path: string;
  absolute_path: string;
  size_bytes: number;
  duration_seconds: number;
  codec: string;
  bitrate_kbps: number;
  sample_rate_hz: number | null;
  channels: number | null;
}

export interface AudiobookAsset {
  id: string;
  audiobook_id: string;
  edition_id: string | null;
  folder_path: string;
  relative_folder_path: string;
  format: string;
  codec: string;
  total_size_bytes: number;
  total_duration_seconds: number;
  avg_bitrate_kbps: number;
  file_count: number;
  has_chapters: boolean;
  chapter_count: number;
  quality_id: string;
  quality_title: string;
  release_group: string | null;
  release_title: string;
  custom_format_score: number;
  duration_mismatch_overridden: boolean;
  files: AudiobookManifestFile[];
  imported_at: string;
}

export interface AudiobookLookupItem {
  external_id: string;
  asin: string | null;
  isbn: string | null;
  openlibrary_key: string | null;
  source: "audnexus" | "audible" | "openlibrary";
  kind: "audiobook" | "author";
  title: string;
  subtitle: string;
  authors: string[];
  narrators: string[];
  series_name: string | null;
  series_position: string | null;
  release_date: string | null;
  release_year: number | null;
  duration_minutes: number | null;
  is_abridged: boolean;
  language: string;
  publisher: string;
  overview: string;
  cover_url: string | null;
  in_library: boolean;
  existing_id: string | null;
}

export interface AudiobookSummary {
  id: string;
  author_id: string;
  author_name: string;
  title: string;
  sort_title: string;
  series_name: string | null;
  series_position: string | null;
  release_date: string | null;
  release_year: number | null;
  status: AudiobookStatus;
  monitored: boolean;
  selected_edition_id: string | null;
  asin: string | null;
  narrators: string[];
  duration_minutes: number | null;
  is_abridged: boolean;
  cover_url: string | null;
  quality_profile_id: string | null;
  root_folder_id: string | null;
  folder_path: string;
  tags: string[];
  has_asset: boolean;
  asset_format: string | null;
  asset_file_count: number | null;
  asset_has_chapters: boolean | null;
  asset_quality_title: string | null;
  asset_total_size_bytes: number;
  asset_total_duration_seconds: number;
  added_at: string;
}

export interface AudiobookDetail extends AudiobookSummary {
  subtitle: string;
  overview: string;
  genres: string[];
  editions: AudiobookEdition[];
  asset: AudiobookAsset | null;
}

export interface AudiobookAuthorSummary {
  id: string;
  name: string;
  sort_name: string;
  monitored: boolean;
  monitor_new_books: AuthorMonitorPolicy;
  image_url: string | null;
  quality_profile_id: string | null;
  root_folder_id: string | null;
  tags: string[];
  total_books: number;
  downloaded_books: number;
  missing_books: number;
  total_duration_seconds: number;
  total_size_bytes: number;
}

export interface AudiobookAuthorDetail extends AudiobookAuthorSummary {
  overview: string;
  external_ids: Record<string, string>;
  folder_path: string;
  audiobooks: AudiobookSummary[];
}

export interface AudiobookSeriesSummary {
  series_name: string;
  author_id: string;
  author_name: string;
  total_books: number;
  downloaded_books: number;
  missing_books: number;
  upcoming_books: number;
  total_owned_duration_seconds: number;
  narrators: string[];
  books: AudiobookSummary[];
}

export interface AudiobookCalendarEvent {
  audiobook_id: string;
  title: string;
  author_name: string;
  series_name: string | null;
  series_position: string | null;
  narrators: string[];
  duration_minutes: number | null;
  release_date: string;
  status: AudiobookStatus;
  monitored: boolean;
  cover_url: string | null;
}

export interface AudiobooksRootFolder {
  id: string;
  path: string;
  label: string;
  is_default: boolean;
  accessible: boolean;
  free_space_bytes: number | null;
  total_space_bytes: number | null;
}

export interface AudiobooksPreferences {
  duration_tolerance_percent: number;
  multi_file_format: string;
  author_folder_format: string;
  default_monitor_mode: MonitorMode;
  prefer_unabridged: boolean;
}

export interface AudiobooksNamingPreview {
  author_folder: string;
  book_folder: string;
  single_file_path: string;
  multi_file_sample_paths: string[];
}

export interface AudiobookLibraryScanItem {
  scan_key: string;
  folder_path: string;
  relative_folder_path: string;
  inferred_author: string | null;
  inferred_title: string | null;
  inferred_series: string | null;
  inferred_narrator: string | null;
  file_count: number;
  format: string;
  codec: string;
  total_size_bytes: number;
  total_duration_seconds: number;
  avg_bitrate_kbps: number;
  has_chapters: boolean;
  chapter_count: number;
  confidence: "high" | "medium" | "low";
  warnings: string[];
  proposed_match: AudiobookLookupItem | null;
  files: AudiobookManifestFile[];
}

export interface AudiobookRenamePreviewItem {
  part_number: number;
  current_relative_path: string;
  proposed_relative_path: string;
  changed: boolean;
}

export interface AudiobookInteractiveCandidate {
  guid: string;
  title: string;
  indexer_id: string;
  indexer_name?: string;
  protocol: "torrent" | "usenet";
  size_bytes: number | null;
  seeders: number | null;
  age_hours: number | null;
  download_url: string | null;
  magnet_uri: string | null;
  info_hash: string | null;
  parsed?: {
    format?: string;
    bitrate_tier?: string;
    chaptered?: boolean;
    abridged?: boolean;
    unabridged?: boolean;
    narrator?: string | null;
    asin?: string | null;
  };
  decision: {
    approved: boolean;
    quality_id: string;
    quality_title: string;
    matched_custom_formats: string[];
    total_score: number;
    rejections: Array<{ code: string; message: string }>;
  };
}

export function formatDurationMinutes(minutes: number | null | undefined): string {
  if (!minutes || minutes <= 0) return "—";
  const hrs = Math.floor(minutes / 60);
  const mins = Math.round(minutes % 60);
  if (hrs > 0 && mins > 0) return `${hrs}h ${String(mins).padStart(2, "0")}m`;
  if (hrs > 0) return `${hrs}h`;
  return `${mins}m`;
}

export function formatDurationSeconds(seconds: number | null | undefined): string {
  if (!seconds || seconds <= 0) return "—";
  return formatDurationMinutes(Math.round(seconds / 60));
}

export function formatBytes(bytes: number | null | undefined): string {
  if (!bytes || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let val = bytes;
  let idx = 0;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx += 1;
  }
  return `${val.toFixed(idx >= 2 ? 1 : 0)} ${units[idx]}`;
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    credentials: "include",
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!resp.ok) {
    const text = await resp.text().catch(() => resp.statusText);
    throw new Error(text || `HTTP ${resp.status}`);
  }
  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}

export const audiobooksApi = {
  lookup: (q: string, kind: "audiobook" | "author" = "audiobook") =>
    requestJson<AudiobookLookupItem[]>(
      `/api/v1/audiobooks/lookup?q=${encodeURIComponent(q)}&kind=${kind}`,
    ),
  listLibrary: (params?: Record<string, string>) => {
    const qs = params ? new URLSearchParams(params).toString() : "";
    return requestJson<AudiobookSummary[]>(`/api/v1/audiobooks/library${qs ? `?${qs}` : ""}`);
  },
  getAudiobook: (id: string) =>
    requestJson<AudiobookDetail>(`/api/v1/audiobooks/library/${encodeURIComponent(id)}`),
  addAudiobook: (body: Record<string, unknown>) =>
    requestJson<AudiobookDetail>("/api/v1/audiobooks/library", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateAudiobook: (id: string, body: Record<string, unknown>) =>
    requestJson<AudiobookDetail>(`/api/v1/audiobooks/library/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  deleteAudiobook: (id: string, deleteFiles = false) =>
    requestJson<void>(
      `/api/v1/audiobooks/library/${encodeURIComponent(id)}?delete_files=${deleteFiles}`,
      { method: "DELETE" },
    ),
  selectEdition: (id: string, editionId: string) =>
    requestJson<AudiobookDetail>(`/api/v1/audiobooks/library/${encodeURIComponent(id)}/edition`, {
      method: "PUT",
      body: JSON.stringify({ edition_id: editionId }),
    }),
  refreshAudiobook: (id: string) =>
    requestJson<AudiobookDetail>(`/api/v1/audiobooks/library/${encodeURIComponent(id)}/refresh`, {
      method: "POST",
    }),
  autoSearch: (id: string) =>
    requestJson<{ grabbed: boolean; message: string; grabbed_title?: string }>(
      `/api/v1/audiobooks/library/${encodeURIComponent(id)}/search`,
      { method: "POST" },
    ),
  interactiveSearch: (id: string, bypassCache = false) =>
    requestJson<{
      audiobook_id: string;
      total_candidates: number;
      candidates: AudiobookInteractiveCandidate[];
    }>(
      `/api/v1/audiobooks/library/${encodeURIComponent(id)}/interactive-search?bypass_cache=${bypassCache}`,
    ),
  grabRelease: (id: string, body: Record<string, unknown>) =>
    requestJson<Record<string, unknown>>(
      `/api/v1/audiobooks/library/${encodeURIComponent(id)}/grab`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  renamePreview: (id: string) =>
    requestJson<AudiobookRenamePreviewItem[]>(
      `/api/v1/audiobooks/library/${encodeURIComponent(id)}/rename-preview`,
    ),
  applyRename: (id: string) =>
    requestJson<{ files_renamed: number; new_folder_path: string }>(
      `/api/v1/audiobooks/library/${encodeURIComponent(id)}/rename`,
      { method: "POST" },
    ),
  bulkEdit: (body: Record<string, unknown>) =>
    requestJson<{ affected_count: number }>("/api/v1/audiobooks/library/bulk-edit", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  bulkDelete: (body: Record<string, unknown>) =>
    requestJson<{ affected_count: number }>("/api/v1/audiobooks/library/bulk-delete", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  listAuthors: () => requestJson<AudiobookAuthorSummary[]>("/api/v1/audiobooks/authors"),
  getAuthor: (id: string) =>
    requestJson<AudiobookAuthorDetail>(`/api/v1/audiobooks/authors/${encodeURIComponent(id)}`),
  addAuthor: (body: Record<string, unknown>) =>
    requestJson<AudiobookAuthorDetail>("/api/v1/audiobooks/authors", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateAuthor: (id: string, body: Record<string, unknown>) =>
    requestJson<AudiobookAuthorDetail>(`/api/v1/audiobooks/authors/${encodeURIComponent(id)}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  refreshAuthor: (id: string) =>
    requestJson<AudiobookAuthorDetail>(
      `/api/v1/audiobooks/authors/${encodeURIComponent(id)}/refresh`,
      { method: "POST" },
    ),
  deleteAuthor: (id: string, deleteFiles = false) =>
    requestJson<void>(
      `/api/v1/audiobooks/authors/${encodeURIComponent(id)}?delete_files=${deleteFiles}`,
      { method: "DELETE" },
    ),
  listSeries: () => requestJson<AudiobookSeriesSummary[]>("/api/v1/audiobooks/series"),
  listWantedMissing: () => requestJson<AudiobookSummary[]>("/api/v1/audiobooks/wanted/missing"),
  listWantedCutoff: () =>
    requestJson<AudiobookSummary[]>("/api/v1/audiobooks/wanted/cutoff-unmet"),
  wantedBatchSearch: (body: { audiobook_ids?: string[]; mode: "missing" | "cutoff_unmet" }) =>
    requestJson<{ searched_count: number; grabbed_count: number }>(
      "/api/v1/audiobooks/wanted/search",
      { method: "POST", body: JSON.stringify(body) },
    ),
  listCalendar: (includeUnmonitored = false) =>
    requestJson<AudiobookCalendarEvent[]>(
      `/api/v1/audiobooks/calendar?include_unmonitored=${includeUnmonitored}`,
    ),
  listRootFolders: () => requestJson<AudiobooksRootFolder[]>("/api/v1/audiobooks/root-folders"),
  createRootFolder: (body: { path: string; label?: string; is_default?: boolean }) =>
    requestJson<AudiobooksRootFolder>("/api/v1/audiobooks/root-folders", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deleteRootFolder: (id: string) =>
    requestJson<void>(`/api/v1/audiobooks/root-folders/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  getPreferences: () => requestJson<AudiobooksPreferences>("/api/v1/audiobooks/preferences"),
  updatePreferences: (body: Partial<AudiobooksPreferences>) =>
    requestJson<AudiobooksPreferences>("/api/v1/audiobooks/preferences", {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  previewNaming: (body: Record<string, unknown>) =>
    requestJson<AudiobooksNamingPreview>("/api/v1/audiobooks/preferences/naming-preview", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  scanImport: (rootFolderId: string) =>
    requestJson<{
      root_folder_id: string;
      root_folder_path: string;
      candidates: AudiobookLibraryScanItem[];
    }>("/api/v1/audiobooks/import-scan", {
      method: "POST",
      body: JSON.stringify({ root_folder_id: rootFolderId }),
    }),
  commitImport: (body: Record<string, unknown>) =>
    requestJson<{ imported_count: number; skipped_count: number; warnings: string[] }>(
      "/api/v1/audiobooks/import-commit",
      { method: "POST", body: JSON.stringify(body) },
    ),
  manualImport: (body: Record<string, unknown>) =>
    requestJson<{
      status: string;
      audiobook_id: string;
      file_count: number;
      duration_mismatch_overridden: boolean;
      warnings: string[];
    }>("/api/v1/audiobooks/manual-import", {
      method: "POST",
      body: JSON.stringify(body),
    }),
};
