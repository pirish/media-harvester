/**
 * Isolated typed API client for the Books (eBooks) Media Module (`/api/v1/books/*`).
 * Zero imports from sibling media workspaces (Constitution Principles III & IV).
 */

export type BookMonitorPolicy =
  | "all_books"
  | "future_books"
  | "specific_book"
  | "series_books"
  | "none";

export type MultiFormatPolicy = "import_best_format_only" | "import_all_allowed_formats";

export type BookStatus = "unreleased" | "downloading" | "owned" | "missing" | "unmonitored";

export interface BookRootFolder {
  id: string;
  path: string;
  label: string;
  is_default: boolean;
  accessible: boolean;
  free_space_bytes: number | null;
  total_space_bytes: number | null;
  created_at: string;
  updated_at: string;
}

export interface BookMetadataProfile {
  id: string;
  name: string;
  is_default: boolean;
  allowed_languages: string[];
  min_pages: number;
  skip_missing_isbn: boolean;
  skip_summaries: boolean;
  skip_box_sets: boolean;
  created_at: string;
  updated_at: string;
}

export interface BooksNamingConfig {
  rename_books: boolean;
  flat_folder_mode: boolean;
  author_folder_format: string;
  book_folder_format: string;
  book_file_format: string;
  illegal_char_replacement: string;
  multi_format_policy: MultiFormatPolicy;
  updated_at: string | null;
}

export interface BooksNamingPreview {
  standalone_book_path: string;
  series_book_path: string;
  flat_dropin_path: string;
  warnings: string[];
}

export interface BookLookupEdition {
  external_id: string | null;
  isbn10: string | null;
  isbn13: string | null;
  asin: string | null;
  title: string;
  edition_notes: string;
  language: string;
  publisher: string;
  page_count: number | null;
  publication_date: string | null;
  format_type: string;
  cover_url: string | null;
  completeness_score: number;
}

export interface BookLookupResult {
  provider: string;
  result_type: "book" | "author";
  external_id: string;
  author_external_id: string | null;
  author_name: string;
  title: string;
  overview: string;
  release_year: number | null;
  release_date: string | null;
  series_title: string | null;
  series_position: string | null;
  isbn10: string | null;
  isbn13: string | null;
  language: string;
  page_count: number | null;
  cover_url: string | null;
  in_library: boolean;
  existing_author_id: string | null;
  existing_book_id: string | null;
  editions: BookLookupEdition[];
}

export interface BookLookupResponse {
  query: string;
  provider_used: string | null;
  results: BookLookupResult[];
  warnings: string[];
}

export interface BookEdition {
  id: string;
  book_id: string;
  external_id: string | null;
  isbn10: string | null;
  isbn13: string | null;
  asin: string | null;
  title: string;
  edition_notes: string;
  language: string;
  publisher: string;
  page_count: number | null;
  publication_date: string | null;
  format_type: string;
  cover_url: string | null;
  completeness_score: number;
}

export interface BookFile {
  id: string;
  book_id: string;
  edition_id: string | null;
  root_folder_id: string;
  relative_path: string;
  size_bytes: number;
  format: string;
  quality_id: string;
  quality_title: string;
  release_group: string | null;
  embedded_metadata: Record<string, unknown>;
  imported_at: string;
}

export interface BookSummary {
  id: string;
  author_id: string;
  author_name: string;
  series_id: string | null;
  series_title: string | null;
  series_position: string | null;
  series_position_num: number | null;
  external_ids: Record<string, string>;
  local_only: boolean;
  title: string;
  sort_title: string;
  overview: string;
  release_date: string | null;
  release_year: number | null;
  is_omnibus: boolean;
  cover_url: string | null;
  monitored: boolean;
  selected_edition_id: string | null;
  selected_edition_isbn13: string | null;
  selected_edition_language: string;
  status: BookStatus;
  owned_formats: string[];
  best_quality_id: string | null;
  best_quality_title: string | null;
  cutoff_met: boolean;
  file_count: number;
  size_bytes: number;
  tags: string[];
}

export interface BookDetail extends BookSummary {
  editions: BookEdition[];
  files: BookFile[];
  history: Array<Record<string, unknown>>;
}

export interface BookSeries {
  id: string;
  author_id: string;
  external_id: string | null;
  title: string;
  description: string;
  monitored: boolean;
  book_count: number;
  owned_count: number;
  books: BookSummary[];
}

export interface AuthorSummary {
  id: string;
  external_ids: Record<string, string>;
  primary_provider: string;
  local_only: boolean;
  name: string;
  sort_name: string;
  bio: string;
  cover_url: string | null;
  monitored: boolean;
  monitor_policy: BookMonitorPolicy;
  quality_profile_id: string;
  metadata_profile_id: string;
  root_folder_id: string;
  folder_path: string;
  tags: string[];
  book_count: number;
  monitored_book_count: number;
  owned_book_count: number;
  total_size_bytes: number;
  last_refreshed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface AuthorDetail extends AuthorSummary {
  series: BookSeries[];
  standalone_books: BookSummary[];
  books: BookSummary[];
}

export interface EvaluatedReleaseCandidate {
  candidate: {
    indexer_id: string;
    indexer_name: string;
    guid: string;
    title: string;
    protocol: "torrent" | "usenet";
    size_bytes: number | null;
    download_url: string | null;
    magnet_uri: string | null;
    info_hash: string | null;
    seeders: number | null;
  };
  decision: {
    approved: boolean;
    quality_id: string;
    quality_title: string;
    total_score: number;
    rejections: Array<{ code: string; message: string; severity: string }>;
  };
}

export interface BookReleasesResponse {
  book_id: string;
  book_title: string;
  candidates: EvaluatedReleaseCandidate[];
}

export interface BookSearchResult {
  searched_books: number;
  candidates_found: number;
  grabbed_count: number;
  grabbed_titles: string[];
  messages: string[];
}

export interface BooksImportResult {
  imported: boolean;
  status: string;
  book_id: string;
  imported_files: BookFile[];
  replaced_files: string[];
  warnings: string[];
  rejection_code: string | null;
  message: string;
}

export interface BooksCalendarEntry {
  book_id: string;
  author_id: string;
  author_name: string;
  title: string;
  series_title: string | null;
  series_position: string | null;
  release_date: string;
  cover_url: string | null;
  monitored: boolean;
  status: BookStatus;
  owned_formats: string[];
}

export interface LibraryImportCandidate {
  source_path: string;
  relative_path: string;
  size_bytes: number;
  format: string;
  embedded_title: string | null;
  embedded_author: string | null;
  embedded_isbn: string | null;
  embedded_language: string | null;
  embedded_page_count: number | null;
  valid: boolean;
  validation_error: string | null;
  match_status: "matched" | "unmatched" | "already_tracked" | "invalid";
  proposed_provider: string | null;
  proposed_author_external_id: string | null;
  proposed_book_external_id: string | null;
  proposed_author_name: string | null;
  proposed_book_title: string | null;
  proposed_series_title: string | null;
  proposed_series_position: string | null;
  proposed_release_year: number | null;
  proposed_isbn13: string | null;
  proposed_language: string;
}

export interface LibraryImportScanResponse {
  root_folder_id: string | null;
  scanned_path: string;
  total_files: number;
  matched_count: number;
  unmatched_count: number;
  already_tracked_count: number;
  invalid_count: number;
  candidates: LibraryImportCandidate[];
}

export interface OrganizePreviewResponse {
  changes: Array<{
    book_file_id: string;
    book_id: string;
    book_title: string;
    current_relative_path: string;
    target_relative_path: string;
    changed: boolean;
  }>;
  changed_count: number;
}

export interface QueueItem {
  download_id: string;
  release_title: string;
  protocol: "torrent" | "usenet";
  status: string;
  progress_percent: number;
  media_item_id: string | null;
  mapped_local_path: string | null;
  remote_output_path: string | null;
  warnings: string[];
}

export interface PluginInstanceItem {
  instance_id: string;
  plugin_id: string;
  display_name: string;
  enabled: boolean;
  settings: Record<string, unknown>;
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(text || `HTTP ${resp.status}`);
  }
  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}

export const booksApi = {
  lookup(q: string, mode: "auto" | "isbn" | "title" | "author" = "auto") {
    return requestJson<BookLookupResponse>(
      `/api/v1/books/lookup?q=${encodeURIComponent(q)}&mode=${mode}`,
    );
  },

  listRootFolders() {
    return requestJson<BookRootFolder[]>("/api/v1/books/root-folders");
  },
  createRootFolder(payload: { path: string; label?: string; is_default?: boolean }) {
    return requestJson<BookRootFolder>("/api/v1/books/root-folders", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  deleteRootFolder(id: string) {
    return requestJson<void>(`/api/v1/books/root-folders/${id}`, { method: "DELETE" });
  },

  listMetadataProfiles() {
    return requestJson<BookMetadataProfile[]>("/api/v1/books/metadata-profiles");
  },
  createMetadataProfile(payload: Omit<BookMetadataProfile, "id" | "created_at" | "updated_at">) {
    return requestJson<BookMetadataProfile>("/api/v1/books/metadata-profiles", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  updateMetadataProfile(id: string, payload: Partial<BookMetadataProfile>) {
    return requestJson<BookMetadataProfile>(`/api/v1/books/metadata-profiles/${id}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },
  deleteMetadataProfile(id: string) {
    return requestJson<void>(`/api/v1/books/metadata-profiles/${id}`, { method: "DELETE" });
  },

  getNamingConfig() {
    return requestJson<BooksNamingConfig>("/api/v1/books/naming");
  },
  updateNamingConfig(payload: Partial<BooksNamingConfig>) {
    return requestJson<BooksNamingConfig>("/api/v1/books/naming", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },
  previewNaming(payload: {
    flat_folder_mode: boolean;
    author_folder_format: string;
    book_folder_format: string;
    book_file_format: string;
    illegal_char_replacement: string;
  }) {
    return requestJson<BooksNamingPreview>("/api/v1/books/naming/preview", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  listAuthors(params?: { search?: string; monitored?: boolean }) {
    const qs = new URLSearchParams();
    if (params?.search) qs.set("search", params.search);
    if (params?.monitored !== undefined) qs.set("monitored", String(params.monitored));
    const s = qs.toString();
    return requestJson<AuthorSummary[]>(`/api/v1/books/authors${s ? `?${s}` : ""}`);
  },
  addAuthorOrBook(payload: {
    provider?: string;
    author_external_id?: string | null;
    book_external_id?: string | null;
    isbn?: string | null;
    author_name?: string | null;
    book_title?: string | null;
    root_folder_id?: string | null;
    quality_profile_id?: string | null;
    metadata_profile_id?: string | null;
    monitored?: boolean;
    monitor_policy?: BookMonitorPolicy;
    selected_series_title?: string | null;
    search_on_add?: boolean;
    tags?: string[];
  }) {
    return requestJson<AuthorDetail>("/api/v1/books/authors", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  getAuthorDetail(authorId: string) {
    return requestJson<AuthorDetail>(`/api/v1/books/authors/${authorId}`);
  },
  updateAuthor(
    authorId: string,
    payload: {
      monitored?: boolean;
      monitor_policy?: BookMonitorPolicy;
      quality_profile_id?: string;
      metadata_profile_id?: string;
      root_folder_id?: string;
      move_files?: boolean;
      tags?: string[];
    },
  ) {
    return requestJson<AuthorDetail>(`/api/v1/books/authors/${authorId}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },
  deleteAuthor(authorId: string, deleteFiles = false) {
    return requestJson<void>(
      `/api/v1/books/authors/${authorId}?delete_files=${String(deleteFiles)}`,
      { method: "DELETE" },
    );
  },
  refreshAuthor(authorId: string) {
    return requestJson<AuthorDetail>(`/api/v1/books/authors/${authorId}/refresh`, {
      method: "POST",
    });
  },
  searchAuthor(authorId: string) {
    return requestJson<BookSearchResult>(`/api/v1/books/authors/${authorId}/search`, {
      method: "POST",
    });
  },
  bulkEditAuthors(payload: {
    author_ids: string[];
    quality_profile_id?: string;
    metadata_profile_id?: string;
    root_folder_id?: string;
    move_files?: boolean;
    monitored?: boolean;
  }) {
    return requestJson<{ updated_count: number }>("/api/v1/books/authors/bulk", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },
  bulkDeleteAuthors(authorIds: string[], deleteFiles = false) {
    return requestJson<{ deleted_count: number }>("/api/v1/books/authors/bulk", {
      method: "DELETE",
      body: JSON.stringify({ author_ids: authorIds, delete_files: deleteFiles }),
    });
  },

  listBooks(params?: { search?: string; status?: BookStatus; format?: string }) {
    const qs = new URLSearchParams();
    if (params?.search) qs.set("search", params.search);
    if (params?.status) qs.set("status", params.status);
    if (params?.format) qs.set("format", params.format);
    const s = qs.toString();
    return requestJson<BookSummary[]>(`/api/v1/books/books${s ? `?${s}` : ""}`);
  },
  getBookDetail(bookId: string) {
    return requestJson<BookDetail>(`/api/v1/books/books/${bookId}`);
  },
  updateBook(
    bookId: string,
    payload: { monitored?: boolean; selected_edition_id?: string; is_omnibus?: boolean },
  ) {
    return requestJson<BookDetail>(`/api/v1/books/books/${bookId}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },
  deleteBook(bookId: string, deleteFiles = false) {
    return requestJson<void>(`/api/v1/books/books/${bookId}?delete_files=${String(deleteFiles)}`, {
      method: "DELETE",
    });
  },
  bulkEditBooks(payload: { book_ids: string[]; monitored?: boolean }) {
    return requestJson<{ updated_count: number }>("/api/v1/books/books/bulk", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },
  getBookReleases(bookId: string) {
    return requestJson<BookReleasesResponse>(`/api/v1/books/books/${bookId}/releases`);
  },
  searchBook(bookId: string) {
    return requestJson<BookSearchResult>(`/api/v1/books/books/${bookId}/search`, {
      method: "POST",
    });
  },
  grabBookRelease(
    bookId: string,
    payload: {
      guid: string;
      indexer_id: string;
      title: string;
      protocol: "torrent" | "usenet";
      download_url?: string | null;
      magnet_uri?: string | null;
      info_hash?: string | null;
      size_bytes?: number | null;
    },
  ) {
    return requestJson<Record<string, unknown>>(`/api/v1/books/books/${bookId}/grab`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  manualImport(payload: {
    source_path: string;
    book_id: string;
    edition_id?: string | null;
    tracked_download_id?: string | null;
    protocol?: "torrent" | "usenet";
    override_validation?: boolean;
    override_reason?: string | null;
  }) {
    return requestJson<BooksImportResult>("/api/v1/books/manual-import", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  previewOrganize(payload: { author_id?: string; book_id?: string }) {
    return requestJson<OrganizePreviewResponse>("/api/v1/books/organize/preview", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  applyOrganize(payload: { author_id?: string; book_id?: string }) {
    return requestJson<{ renamed_count: number; skipped_count: number; errors: string[] }>(
      "/api/v1/books/organize/apply",
      { method: "POST", body: JSON.stringify(payload) },
    );
  },

  scanLibrary(payload: { root_folder_id?: string; path?: string }) {
    return requestJson<LibraryImportScanResponse>("/api/v1/books/library-import/scan", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  commitLibrary(payload: {
    root_folder_id: string;
    quality_profile_id?: string;
    metadata_profile_id?: string;
    monitored: boolean;
    allow_local_unmatched: boolean;
    items: Array<{
      source_path: string;
      provider?: string | null;
      author_external_id?: string | null;
      book_external_id?: string | null;
      author_name?: string | null;
      book_title?: string | null;
      series_title?: string | null;
      series_position?: string | null;
      release_year?: number | null;
      isbn13?: string | null;
      language?: string;
      local_only?: boolean;
    }>;
  }) {
    return requestJson<{ imported_count: number; skipped_count: number; errors: string[] }>(
      "/api/v1/books/library-import/commit",
      { method: "POST", body: JSON.stringify(payload) },
    );
  },
  runDiskSync() {
    return requestJson<{ checked_files: number; removed_orphans: number }>(
      "/api/v1/books/disk-sync",
      { method: "POST" },
    );
  },

  listCalendar(params?: { start?: string; end?: string; monitored_only?: boolean }) {
    const qs = new URLSearchParams();
    if (params?.start) qs.set("start", params.start);
    if (params?.end) qs.set("end", params.end);
    if (params?.monitored_only !== undefined) qs.set("monitored_only", String(params.monitored_only));
    const s = qs.toString();
    return requestJson<BooksCalendarEntry[]>(`/api/v1/books/calendar${s ? `?${s}` : ""}`);
  },
  listWantedMissing() {
    return requestJson<BookSummary[]>("/api/v1/books/wanted/missing");
  },
  listWantedCutoffUnmet() {
    return requestJson<BookSummary[]>("/api/v1/books/wanted/cutoff-unmet");
  },
  searchWanted(payload: { book_ids?: string[]; search_all?: boolean; mode: "missing" | "cutoff_unmet" }) {
    return requestJson<BookSearchResult>("/api/v1/books/wanted/search", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  listQueue() {
    return requestJson<QueueItem[]>("/api/v1/books/queue");
  },
  listHistory() {
    return requestJson<Array<Record<string, unknown>>>("/api/v1/books/history");
  },
  listBlocklist() {
    return requestJson<Array<Record<string, unknown>>>("/api/v1/books/blocklist");
  },
  listMetadataProviderInstances() {
    return requestJson<PluginInstanceItem[]>("/api/v1/plugins/instances?category=metadata");
  },
  updatePluginInstance(
    instanceId: string,
    payload: { display_name?: string; enabled?: boolean; settings?: Record<string, unknown> },
  ) {
    return requestJson<PluginInstanceItem>(`/api/v1/plugins/instances/${instanceId}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },
};
