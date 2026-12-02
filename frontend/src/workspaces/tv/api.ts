/**
 * Isolated typed API client for the TV Series Media Module (`/api/v1/tv/*`).
 */

export type SeriesType = "standard" | "daily" | "anime";
export type SeriesStatus = "continuing" | "ended" | "upcoming";
export type MonitoringPolicy =
  | "all"
  | "future"
  | "missing"
  | "existing"
  | "first_season"
  | "latest_season"
  | "pilot_only"
  | "none";
export type MonitorNewSeasonsPolicy = "all" | "none";
export type MultiEpisodeStyle = "extend" | "duplicate" | "repeat" | "scene" | "range";
export type TvCalendarStatus = "unaired" | "downloading" | "downloaded" | "missing";

export interface TvVideoMediaInfo {
  probed: boolean;
  probe_error?: string | null;
  resolution?: string | null;
  video_codec?: string | null;
  audio_codec?: string | null;
  audio_channels?: string | null;
  dynamic_range?: string | null;
  runtime_minutes?: number | null;
}

export interface TvLookupItem {
  provider: string;
  tvdb_id?: number | null;
  tmdb_id?: number | null;
  imdb_id?: string | null;
  title: string;
  year?: number | null;
  status: SeriesStatus;
  network: string;
  runtime_minutes?: number | null;
  season_count: number;
  overview: string;
  genres: string[];
  poster_url?: string | null;
  in_library: boolean;
  existing_series_id?: string | null;
}

export interface EpisodeFileDTO {
  id: string;
  series_id: string;
  season_number: number;
  relative_path: string;
  absolute_path: string;
  size_bytes: number;
  quality_id: string;
  quality_title: string;
  release_group?: string | null;
  release_title: string;
  edition?: string | null;
  custom_format_score: number;
  media_info: TvVideoMediaInfo;
  companion_subtitles: string[];
  linked_episode_ids: string[];
  imported_at: string;
}

export interface EpisodeDTO {
  id: string;
  series_id: string;
  season_id: string;
  season_number: number;
  episode_number: number;
  absolute_episode_number?: number | null;
  title: string;
  overview: string;
  air_date_utc?: string | null;
  runtime_minutes?: number | null;
  monitored: boolean;
  has_file: boolean;
  episode_file_id?: string | null;
  episode_file?: EpisodeFileDTO | null;
  status: TvCalendarStatus;
}

export interface SeasonDTO {
  id: string;
  series_id: string;
  season_number: number;
  title: string;
  overview: string;
  poster_url?: string | null;
  monitored: boolean;
  total_episodes: number;
  monitored_episodes: number;
  downloaded_episodes: number;
  percent_complete: number;
  size_bytes: number;
  episodes: EpisodeDTO[];
}

export interface SceneMappingDTO {
  id: string;
  series_id: string;
  scene_title?: string | null;
  scene_season?: number | null;
  target_season?: number | null;
  episode_offset: number;
  absolute_offset: number;
  note: string;
  created_at: string;
}

export interface SeriesSummary {
  id: string;
  tvdb_id?: number | null;
  tmdb_id?: number | null;
  imdb_id?: string | null;
  title: string;
  sort_title: string;
  year?: number | null;
  series_type: SeriesType;
  status: SeriesStatus;
  network: string;
  runtime_minutes?: number | null;
  overview: string;
  genres: string[];
  poster_url?: string | null;
  monitored: boolean;
  monitor_new_seasons: MonitorNewSeasonsPolicy;
  season_folder: boolean;
  quality_profile_id?: string | null;
  root_folder_id?: string | null;
  folder_path: string;
  tags: string[];
  season_count: number;
  total_episodes: number;
  monitored_episodes: number;
  downloaded_episodes: number;
  percent_complete: number;
  size_bytes: number;
  next_airing?: string | null;
  added_at: string;
}

export interface SeriesDetail extends SeriesSummary {
  alternate_titles: string[];
  seasons: SeasonDTO[];
  episode_files: EpisodeFileDTO[];
  scene_mappings: SceneMappingDTO[];
}

export interface TvInteractiveCandidate {
  indexer_id: string;
  indexer_name: string;
  title: string;
  protocol: "torrent" | "usenet";
  download_url: string;
  size_bytes: number;
  seeders?: number | null;
  quality_id: string;
  quality_title: string;
  numbering_kind: string;
  season_number?: number | null;
  episode_numbers: number[];
  absolute_episode_numbers: number[];
  is_season_pack: boolean;
  is_full_series_pack: boolean;
  subgroup?: string | null;
  dual_audio: boolean;
  dynamic_range?: string | null;
  release_group?: string | null;
  custom_format_score: number;
  matched_custom_formats: string[];
  approved: boolean;
  rejection_reasons: string[];
}

export interface TvInteractiveSearchResponse {
  series_id: string;
  season_number?: number | null;
  episode_id?: string | null;
  categories_queried: string[];
  total_candidates: number;
  candidates: TvInteractiveCandidate[];
  warnings: string[];
}

export interface TvAutoSearchResult {
  series_id: string;
  searched: boolean;
  grabbed: boolean;
  grabbed_count: number;
  grabbed_titles: string[];
  reason: string;
  candidates_evaluated: number;
}

export interface TvRenamePreviewItem {
  episode_file_id: string;
  season_number: number;
  episode_numbers: number[];
  existing_path: string;
  new_path: string;
  changed: boolean;
}

export interface WantedEpisodeItem {
  episode_id: string;
  series_id: string;
  series_title: string;
  series_type: SeriesType;
  season_number: number;
  episode_number: number;
  absolute_episode_number?: number | null;
  episode_title: string;
  air_date_utc?: string | null;
  current_quality_title?: string | null;
  cutoff_quality_id?: string | null;
}

export interface TvCalendarEvent {
  episode_id: string;
  series_id: string;
  series_title: string;
  series_type: SeriesType;
  network: string;
  season_number: number;
  episode_number: number;
  absolute_episode_number?: number | null;
  episode_code: string;
  episode_title: string;
  air_date_utc: string;
  monitored: boolean;
  has_file: boolean;
  is_premiere: boolean;
  is_finale: boolean;
  status: TvCalendarStatus;
}

export interface TvRootFolder {
  id: string;
  path: string;
  label: string;
  is_default: boolean;
  accessible: boolean;
  free_space_bytes?: number | null;
  total_space_bytes?: number | null;
  series_count: number;
  created_at: string;
}

export interface TvPreferences {
  standard_episode_format: string;
  daily_episode_format: string;
  anime_episode_format: string;
  series_folder_format: string;
  season_folder_format: string;
  specials_folder_format: string;
  multi_episode_style: MultiEpisodeStyle;
  import_unmonitored_in_season_pack: boolean;
  season_pack_min_eligibility_percent: number;
  unmonitor_deleted_episodes: boolean;
  import_extra_subtitles: boolean;
  extra_subtitle_extensions: string[];
  tv_indexer_categories: string[];
  anime_indexer_categories: string[];
  updated_at: string;
}

export interface TvNamingPreview {
  series_folder: string;
  season_folder: string;
  specials_folder: string;
  standard_single: string;
  standard_multi: string;
  daily_episode: string;
  anime_single: string;
  anime_multi: string;
  multi_episode_style: MultiEpisodeStyle;
}

export interface TvScannedSeriesItem {
  folder_path: string;
  inferred_title: string;
  inferred_year?: number | null;
  inferred_series_type: SeriesType;
  confidence: "high" | "medium" | "low";
  already_tracked: boolean;
  existing_series_id?: string | null;
  proposed_match?: TvLookupItem | null;
  episode_file_count: number;
  season_numbers_found: number[];
  warnings: string[];
}

export interface TvLibraryScanResponse {
  root_folder_path: string;
  root_folder_id?: string | null;
  total_folders: number;
  items: TvScannedSeriesItem[];
  warnings: string[];
}

export interface TvHistoryItem {
  event_id: string;
  event_type: string;
  release_title: string;
  quality_id?: string | null;
  created_at: string;
}

async function tvRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`/api/v1/tv${path}`, {
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const body = (await resp.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail);
  }
  if (resp.status === 204) {
    return undefined as unknown as T;
  }
  return (await resp.json()) as T;
}

export const tvApi = {
  lookup(q: string): Promise<TvLookupItem[]> {
    return tvRequest<TvLookupItem[]>(`/lookup?q=${encodeURIComponent(q)}`);
  },
  listSeries(params?: URLSearchParams): Promise<SeriesSummary[]> {
    const qs = params && params.toString() ? `?${params.toString()}` : "";
    return tvRequest<SeriesSummary[]>(`/series${qs}`);
  },
  getSeries(seriesId: string): Promise<SeriesDetail> {
    return tvRequest<SeriesDetail>(`/series/${encodeURIComponent(seriesId)}`);
  },
  addSeries(payload: {
    tvdb_id?: number | null;
    tmdb_id?: number | null;
    imdb_id?: string | null;
    title?: string | null;
    year?: number | null;
    series_type: SeriesType;
    monitoring_policy: MonitoringPolicy;
    monitor_new_seasons?: MonitorNewSeasonsPolicy | null;
    season_folder: boolean;
    quality_profile_id?: string | null;
    root_folder_id?: string | null;
    tags?: string[];
    search_on_add?: boolean;
  }): Promise<SeriesDetail> {
    return tvRequest<SeriesDetail>("/series", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  updateSeries(seriesId: string, payload: Record<string, unknown>): Promise<SeriesDetail> {
    return tvRequest<SeriesDetail>(`/series/${encodeURIComponent(seriesId)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },
  deleteSeries(seriesId: string, deleteFiles = false): Promise<void> {
    return tvRequest<void>(
      `/series/${encodeURIComponent(seriesId)}?delete_files=${String(deleteFiles)}`,
      { method: "DELETE" },
    );
  },
  refreshSeries(seriesId: string): Promise<SeriesDetail> {
    return tvRequest<SeriesDetail>(`/series/${encodeURIComponent(seriesId)}/refresh`, {
      method: "POST",
    });
  },
  toggleSeasonMonitor(
    seriesId: string,
    seasonNumber: number,
    monitored: boolean,
  ): Promise<SeriesDetail> {
    return tvRequest<SeriesDetail>(
      `/series/${encodeURIComponent(seriesId)}/seasons/${seasonNumber}/monitor`,
      { method: "PUT", body: JSON.stringify({ monitored }) },
    );
  },
  toggleEpisodeMonitor(episodeId: string, monitored: boolean): Promise<EpisodeDTO> {
    return tvRequest<EpisodeDTO>(`/episodes/${encodeURIComponent(episodeId)}/monitor`, {
      method: "PUT",
      body: JSON.stringify({ monitored }),
    });
  },
  createSceneMapping(
    seriesId: string,
    payload: {
      scene_title?: string | null;
      scene_season?: number | null;
      target_season?: number | null;
      episode_offset: number;
      absolute_offset: number;
      note: string;
    },
  ): Promise<SceneMappingDTO> {
    return tvRequest<SceneMappingDTO>(
      `/series/${encodeURIComponent(seriesId)}/scene-mappings`,
      { method: "POST", body: JSON.stringify(payload) },
    );
  },
  deleteSceneMapping(seriesId: string, mappingId: string): Promise<void> {
    return tvRequest<void>(
      `/series/${encodeURIComponent(seriesId)}/scene-mappings/${encodeURIComponent(mappingId)}`,
      { method: "DELETE" },
    );
  },
  searchSeries(seriesId: string, seasonNumber?: number): Promise<TvAutoSearchResult> {
    const qs = seasonNumber !== undefined ? `?season_number=${seasonNumber}` : "";
    return tvRequest<TvAutoSearchResult>(
      `/series/${encodeURIComponent(seriesId)}/search${qs}`,
      { method: "POST" },
    );
  },
  searchEpisode(episodeId: string): Promise<TvAutoSearchResult> {
    return tvRequest<TvAutoSearchResult>(
      `/episodes/${encodeURIComponent(episodeId)}/search`,
      { method: "POST" },
    );
  },
  interactiveSearch(
    seriesId: string,
    opts?: { seasonNumber?: number; episodeId?: string },
  ): Promise<TvInteractiveSearchResponse> {
    const p = new URLSearchParams();
    if (opts?.seasonNumber !== undefined) p.set("season_number", String(opts.seasonNumber));
    if (opts?.episodeId) p.set("episode_id", opts.episodeId);
    const qs = p.toString() ? `?${p.toString()}` : "";
    return tvRequest<TvInteractiveSearchResponse>(
      `/series/${encodeURIComponent(seriesId)}/interactive-search${qs}`,
    );
  },
  grabRelease(
    seriesId: string,
    payload: {
      indexer_id: string;
      title: string;
      protocol: "torrent" | "usenet";
      download_url: string;
      size_bytes: number;
      season_number?: number | null;
      episode_id?: string | null;
      force?: boolean;
    },
  ): Promise<Record<string, unknown>> {
    return tvRequest<Record<string, unknown>>(
      `/series/${encodeURIComponent(seriesId)}/grab`,
      { method: "POST", body: JSON.stringify(payload) },
    );
  },
  renamePreview(seriesId: string, seasonNumber?: number): Promise<TvRenamePreviewItem[]> {
    const qs = seasonNumber !== undefined ? `?season_number=${seasonNumber}` : "";
    return tvRequest<TvRenamePreviewItem[]>(
      `/series/${encodeURIComponent(seriesId)}/rename-preview${qs}`,
    );
  },
  renameApply(
    seriesId: string,
    seasonNumber?: number,
  ): Promise<{ renamed: number; skipped: number }> {
    const qs = seasonNumber !== undefined ? `?season_number=${seasonNumber}` : "";
    return tvRequest<{ renamed: number; skipped: number }>(
      `/series/${encodeURIComponent(seriesId)}/rename${qs}`,
      { method: "POST" },
    );
  },
  bulkEdit(payload: Record<string, unknown>): Promise<{ affected: number }> {
    return tvRequest<{ affected: number }>("/series/bulk-edit", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  bulkDelete(seriesIds: string[], deleteFiles = false): Promise<{ affected: number }> {
    return tvRequest<{ affected: number }>("/series/bulk-delete", {
      method: "POST",
      body: JSON.stringify({ series_ids: seriesIds, delete_files: deleteFiles }),
    });
  },
  listCalendar(params?: URLSearchParams): Promise<TvCalendarEvent[]> {
    const qs = params && params.toString() ? `?${params.toString()}` : "";
    return tvRequest<TvCalendarEvent[]>(`/calendar${qs}`);
  },
  listWantedMissing(): Promise<WantedEpisodeItem[]> {
    return tvRequest<WantedEpisodeItem[]>("/wanted/missing");
  },
  listWantedCutoffUnmet(): Promise<WantedEpisodeItem[]> {
    return tvRequest<WantedEpisodeItem[]>("/wanted/cutoff-unmet");
  },
  searchWanted(
    kind: "missing" | "cutoff_unmet",
    episodeIds?: string[],
  ): Promise<{ searched: number; grabbed: number }> {
    return tvRequest<{ searched: number; grabbed: number }>("/wanted/search", {
      method: "POST",
      body: JSON.stringify({ kind, episode_ids: episodeIds ?? null }),
    });
  },
  scanLibrary(rootFolderId?: string, path?: string): Promise<TvLibraryScanResponse> {
    return tvRequest<TvLibraryScanResponse>("/import-scan", {
      method: "POST",
      body: JSON.stringify({ root_folder_id: rootFolderId ?? null, path: path ?? null }),
    });
  },
  commitLibraryScan(payload: {
    root_folder_id?: string | null;
    items: Array<{
      folder_path: string;
      tvdb_id?: number | null;
      tmdb_id?: number | null;
      title?: string | null;
      series_type: SeriesType;
      monitoring_policy: MonitoringPolicy;
      season_folder: boolean;
      quality_profile_id?: string | null;
    }>;
  }): Promise<{ imported_series: number; linked_episode_files: number }> {
    return tvRequest<{ imported_series: number; linked_episode_files: number }>(
      "/import-commit",
      { method: "POST", body: JSON.stringify(payload) },
    );
  },
  manualImport(payload: {
    tracked_download_id?: string | null;
    mappings: Array<{
      source_path: string;
      series_id: string;
      season_number: number;
      episode_numbers: number[];
    }>;
  }): Promise<{ imported_files: number; remaining_unmatched: string[] }> {
    return tvRequest<{ imported_files: number; remaining_unmatched: string[] }>(
      "/manual-import",
      { method: "POST", body: JSON.stringify(payload) },
    );
  },
  listRootFolders(): Promise<TvRootFolder[]> {
    return tvRequest<TvRootFolder[]>("/root-folders");
  },
  createRootFolder(path: string, label: string): Promise<TvRootFolder> {
    return tvRequest<TvRootFolder>("/root-folders", {
      method: "POST",
      body: JSON.stringify({ path, label }),
    });
  },
  deleteRootFolder(id: string): Promise<void> {
    return tvRequest<void>(`/root-folders/${encodeURIComponent(id)}`, { method: "DELETE" });
  },
  getPreferences(): Promise<TvPreferences> {
    return tvRequest<TvPreferences>("/preferences");
  },
  updatePreferences(payload: Partial<TvPreferences>): Promise<TvPreferences> {
    return tvRequest<TvPreferences>("/preferences", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },
  previewNaming(payload: Partial<TvPreferences>): Promise<TvNamingPreview> {
    return tvRequest<TvNamingPreview>("/preferences/naming-preview", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  listHistory(): Promise<TvHistoryItem[]> {
    return tvRequest<TvHistoryItem[]>("/history").catch(() => []);
  },
};
