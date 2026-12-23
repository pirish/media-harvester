export type MediaType = "movies" | "audiobooks" | "tv" | "music" | "books";
export type Role = "admin" | "curator" | "readonly";
export type AuthMode = "forms" | "basic" | "external" | "none" | "oidc";
export type HealthSeverity = "ok" | "warning" | "error";

export interface WorkspaceDescriptor {
  media_type: MediaType;
  display_name: string;
  icon: string;
  accent_color: string;
  accent_name: string;
  route_prefix: string;
  settings_scope: string;
  workspace_path: string;
}

export interface PrincipalSummary {
  authenticated: boolean;
  user_id: string | null;
  username: string | null;
  auth_source: string | null;
  role: Role | null;
  allowed_media_types: MediaType[];
}

export interface BootstrapResponse {
  instance_id: string;
  instance_name: string;
  instance_mode: "single" | "multi";
  auth_mode: AuthMode;
  rbac_enabled: boolean;
  setup_required: boolean;
  oidc_enabled: boolean;
  local_admin_fallback_enabled: boolean;
  enabled_media_types: MediaType[];
  workspaces: WorkspaceDescriptor[];
  principal: PrincipalSummary;
  has_peers?: boolean;
}

export interface SystemStatusResponse {
  instance_id: string;
  instance_name: string;
  version: string;
  instance_mode: "single" | "multi";
  process_role: string;
  enabled_media_types: MediaType[];
  database_dialect: "sqlite" | "postgresql";
  db_schema: string | null;
  task_queue_backend: string;
  auth_mode: AuthMode;
  rbac_enabled: boolean;
  uptime_seconds: number;
  health_summary: HealthSeverity;
}

export interface HealthCheckItem {
  check_key: string;
  source: string;
  media_type: string;
  severity: HealthSeverity;
  code: string;
  message: string;
  remediation: string;
  checked_at: string;
}

export interface ScopedSettingItem {
  scope: string;
  key: string;
  value: unknown;
  is_secret: boolean;
  has_value: boolean;
  updated_at: string;
}

export interface ScopedSettingUpsert {
  key: string;
  value: unknown;
  is_secret?: boolean;
}

export interface ScheduledTaskItem {
  task_key: string;
  display_name: string;
  media_type: string;
  interval_seconds: number | null;
  singleton: boolean;
  enabled: boolean;
  max_attempts: number;
  next_run_at: string | null;
  last_run_at: string | null;
}

export interface TaskRunItem {
  run_id: string;
  task_key: string;
  media_type: string;
  trigger_source: string;
  attempt: number;
  max_attempts: number;
  status: string;
  worker_id: string | null;
  lease_expires_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  correlation_id: string;
  error_message: string | null;
  created_at: string;
}

export interface UserSummary {
  user_id: string;
  username: string;
  auth_source: string;
  is_active: boolean;
  role: Role;
  allowed_media_types: MediaType[];
  created_at: string;
}

export interface ApiKeySummary {
  key_id: string;
  label: string;
  key_prefix: string;
  is_revoked: boolean;
  role: Role;
  allowed_media_types: MediaType[];
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
}

export interface ApiKeyCreated {
  key_id: string;
  label: string;
  key_prefix: string;
  raw_key: string;
  created_at: string;
}

export type PluginCategory =
  | "indexers"
  | "download_clients"
  | "metadata"
  | "notifications"
  | "media_types"
  | "task_queues"
  | "api_compat";

export interface PluginDescriptor {
  plugin_id: string;
  name: string;
  version: string;
  api_version: number;
  category: PluginCategory;
  source: "builtin" | "package" | "local";
  source_location: string;
  load_status: "available" | "incompatible" | "error" | "collision";
  author: string;
  description: string;
  capabilities: Record<string, unknown>;
  load_error: string | null;
}

export interface UiFieldHint {
  key: string;
  label: string;
  field_type: "string" | "integer" | "number" | "boolean" | "enum" | "secret" | "string_list";
  order: number;
  required: boolean;
  secret: boolean;
  placeholder: string | null;
  help_text: string | null;
  default: unknown;
  options: string[] | null;
  visible_when: { field: string; equals: unknown } | null;
}

export interface PluginSchemaResponse {
  plugin_id: string;
  category: PluginCategory;
  api_version: number;
  json_schema: Record<string, unknown>;
  ui_fields: UiFieldHint[];
}

export interface PluginExecutionPolicy {
  timeout_seconds?: number | null;
  rate_limit_requests?: number | null;
  rate_limit_period_seconds?: number | null;
  circuit_failure_threshold?: number | null;
  circuit_base_cooldown_seconds?: number | null;
  circuit_max_cooldown_seconds?: number | null;
}

export interface PluginHealthState {
  instance_id: string;
  circuit_state: "closed" | "open" | "half_open";
  consecutive_failures: number;
  total_invocations: number;
  total_failures: number;
  cooldown_until: string | null;
  rate_limited_until: string | null;
  last_success_at: string | null;
  last_failure_at: string | null;
  last_error: string | null;
  last_latency_ms: number | null;
}

export interface PluginInstance {
  instance_id: string;
  plugin_id: string;
  category: PluginCategory;
  display_name: string;
  enabled: boolean;
  priority: number;
  media_types: MediaType[];
  tags: string[];
  settings: Record<string, unknown>;
  secret_fields_set: string[];
  execution_policy: PluginExecutionPolicy | null;
  status: "active" | "disabled" | "missing_plugin";
  health: PluginHealthState;
  managed_by?: string | null;
  sync_id?: string | null;
  locked_fields?: string[];
  created_at: string;
  updated_at: string;
}

export interface ConnectionTestResponse {
  ok: boolean;
  message: string;
  details: Record<string, unknown>;
  latency_ms: number | null;
}

export type IndexerProtocol = "torrent" | "usenet";

export interface IndexerCategory {
  id: string;
  name: string;
  parent_id: string | null;
  subcategories: IndexerCategory[];
}

export interface IndexerCapabilities {
  supports_search: boolean;
  supports_movie_search: boolean;
  supports_tv_search: boolean;
  supports_music_search: boolean;
  supports_book_search: boolean;
  supports_audio_search: boolean;
  supported_params: Record<string, string[]>;
  categories: IndexerCategory[];
  default_limit: number;
  max_limit: number;
  cached_at: string | null;
}

export interface IndexerQuotaState {
  instance_id: string;
  queries_today: number;
  grabs_today: number;
  max_daily_queries: number | null;
  max_daily_grabs: number | null;
  quota_reset_at: string;
  paused_until: string | null;
  pause_reason: string | null;
}

export interface IndexerSyncState {
  instance_id: string;
  media_type: MediaType;
  last_seen_guid: string | null;
  last_seen_published_at: string | null;
  last_synced_at: string | null;
  last_item_count: number;
}

export interface IndexerSummary {
  instance_id: string;
  plugin_id: string;
  display_name: string;
  protocol: IndexerProtocol;
  enabled: boolean;
  priority: number;
  status: "active" | "disabled" | "missing_plugin";
  media_types: MediaType[];
  enable_rss: boolean;
  enable_automatic_search: boolean;
  enable_interactive_search: boolean;
  capabilities: IndexerCapabilities | null;
  quota: IndexerQuotaState;
  sync_states: IndexerSyncState[];
}

export interface IndexerTestResponse extends ConnectionTestResponse {
  capabilities: IndexerCapabilities | null;
}

export interface DecisionRejection {
  code: string;
  message: string;
  severity: "permanent" | "temporary";
}

export interface DecisionResult {
  approved: boolean;
  quality_id: string;
  quality_title: string;
  is_proper: boolean;
  is_repack: boolean;
  matched_custom_formats: string[];
  custom_format_score: number;
  release_profile_score: number;
  total_score: number;
  rejections: DecisionRejection[];
}

export interface MediaSearchRequest {
  mode?: "interactive" | "automatic";
  query_text?: string;
  external_ids?: Record<string, string>;
  season?: number | null;
  episode?: number | null;
  author?: string | null;
  artist?: string | null;
  album?: string | null;
  title?: string | null;
  year?: number | null;
  categories?: string[];
  bypass_cache?: boolean;
  limit?: number;
  evaluate?: boolean;
  sort_by_decision?: boolean;
  quality_profile_id?: string | null;
}

export interface IndexerSearchWarning {
  indexer_id: string;
  indexer_name: string;
  code: string;
  message: string;
}

export interface ReleaseCandidate {
  indexer_id: string;
  indexer_name: string;
  indexer_priority: number;
  guid: string;
  title: string;
  protocol: IndexerProtocol;
  size_bytes: number | null;
  published_at: string | null;
  age_hours: number | null;
  download_url: string | null;
  magnet_uri: string | null;
  info_hash: string | null;
  info_url: string | null;
  categories: string[];
  seeders: number | null;
  leechers: number | null;
  grabs: number | null;
  download_volume_factor: number | null;
  upload_volume_factor: number | null;
  minimum_seeders: number | null;
  seed_ratio: number | null;
  seed_time_minutes: number | null;
  flags: string[];
  raw_attributes: Record<string, unknown>;
  decision?: DecisionResult | null;
}

export interface MediaSearchResponse {
  media_type: MediaType;
  mode: "interactive" | "automatic";
  candidates: ReleaseCandidate[];
  warnings: IndexerSearchWarning[];
  notice: string | null;
  indexers_queried: number;
  indexers_succeeded: number;
  cache_hits: number;
  elapsed_ms: number;
}

export type DownloadProtocol = "torrent" | "usenet";

export type TrackedDownloadStatus =
  | "pending_delay"
  | "queued"
  | "downloading"
  | "paused"
  | "completed_pending_import"
  | "importing"
  | "imported"
  | "failed"
  | "import_blocked"
  | "manual_import_required"
  | "removed";

export type DownloadHistoryEventType =
  | "grabbed"
  | "completed"
  | "failed"
  | "removed"
  | "blocklisted";

export interface DownloadClientCapabilities {
  supports_categories: boolean;
  supports_tags: boolean;
  supports_priority: boolean;
  supports_paused_start: boolean;
  supports_seed_limits: boolean;
  supports_remove_with_data: boolean;
  supports_history: boolean;
}

export interface DownloadClientSummary {
  instance_id: string;
  plugin_id: string;
  display_name: string;
  protocol: DownloadProtocol;
  host: string;
  enabled: boolean;
  priority: number;
  status: "active" | "disabled" | "missing_plugin";
  media_types: MediaType[];
  remove_completed: boolean;
  remove_failed: boolean;
  remove_data: boolean;
  categories_by_media_type: Record<string, string>;
  capabilities: DownloadClientCapabilities;
}

export interface DownloadClientTestResponse extends ConnectionTestResponse {
  categories: string[];
}

export interface RemotePathMapping {
  mapping_id: string;
  host: string;
  remote_path: string;
  local_path: string;
  created_at: string;
  updated_at: string;
}

export interface RemotePathMappingCreate {
  host: string;
  remote_path: string;
  local_path: string;
}

export interface GrabReleaseRequest {
  indexer_id: string;
  guid: string;
  title: string;
  protocol: DownloadProtocol;
  download_url?: string | null;
  magnet_uri?: string | null;
  info_hash?: string | null;
  size_bytes?: number | null;
  seed_ratio?: number | null;
  seed_time_minutes?: number | null;
  media_item_id?: string | null;
  is_interactive?: boolean;
  is_highest_quality?: boolean;
  custom_format_score?: number | null;
  tags?: string[];
  force_bypass_blocklist?: boolean;
}

export interface TrackedDownload {
  download_id: string;
  media_type: MediaType;
  media_item_id: string | null;
  client_instance_id: string | null;
  client_name: string;
  external_download_id: string | null;
  protocol: DownloadProtocol;
  indexer_id: string | null;
  release_guid: string | null;
  info_hash: string | null;
  release_title: string;
  category: string;
  size_bytes: number | null;
  remaining_bytes: number | null;
  progress_percent: number;
  eta_seconds: number | null;
  status: TrackedDownloadStatus;
  remote_output_path: string | null;
  mapped_local_path: string | null;
  seeding_complete: boolean;
  is_orphan: boolean;
  delay_until: string | null;
  warnings: string[];
  failure_reason: string | null;
  created_at: string;
  updated_at: string;
}

export interface QueueSyncResult {
  media_type: MediaType;
  clients_polled: number;
  promoted_from_delay: number;
  completed_ready: number;
  failed_handled: number;
  import_blocked: number;
  orphans_detected: number;
  warnings: string[];
}

export interface BlocklistEntry {
  entry_id: string;
  media_type: MediaType;
  indexer_id: string | null;
  release_guid: string | null;
  info_hash: string | null;
  release_title: string;
  size_bytes: number | null;
  protocol: DownloadProtocol;
  reason: string;
  source: "automatic" | "manual";
  created_at: string;
}

export interface DelayProfile {
  profile_id: string;
  media_type: MediaType;
  name: string;
  order_index: number;
  preferred_protocol: DownloadProtocol;
  usenet_delay_minutes: number;
  torrent_delay_minutes: number;
  bypass_if_highest_quality: boolean;
  bypass_if_above_custom_format_score: number | null;
  tags: string[];
  enabled: boolean;
  created_at: string;
  updated_at: string;
}

export interface DelayProfileCreate {
  name: string;
  order_index?: number;
  preferred_protocol?: DownloadProtocol;
  usenet_delay_minutes?: number;
  torrent_delay_minutes?: number;
  bypass_if_highest_quality?: boolean;
  bypass_if_above_custom_format_score?: number | null;
  tags?: string[];
  enabled?: boolean;
}

export interface DownloadHistoryEvent {
  event_id: string;
  media_type: MediaType;
  download_id: string | null;
  client_instance_id: string | null;
  event_type: DownloadHistoryEventType;
  release_title: string;
  protocol: DownloadProtocol;
  details: Record<string, unknown>;
  created_at: string;
}

export type SizingMode = "mb_per_minute" | "total_mb";
export type ColonReplacementMode =
  | "delete"
  | "dash"
  | "space_dash"
  | "space_dash_space"
  | "smart";

export interface QualityDefinition {
  definition_id: string;
  media_type: MediaType;
  quality_id: string;
  title: string;
  rank: number;
  sizing_mode: SizingMode;
  fallback_runtime_minutes: number | null;
  min_size: number;
  preferred_size: number;
  max_size: number;
}

export interface QualityProfileItem {
  id: string;
  name: string;
  allowed: boolean;
  quality_ids: string[];
}

export interface QualityProfile {
  profile_id: string;
  media_type: MediaType;
  name: string;
  is_default: boolean;
  upgrade_allowed: boolean;
  cutoff_quality_id: string;
  min_custom_format_score: number;
  upgrade_until_custom_format_score: number;
  min_upgrade_format_score: number;
  preferred_protocol: DownloadProtocol;
  items: QualityProfileItem[];
  format_scores: Record<string, number>;
}

export interface CustomFormatCondition {
  name: string;
  condition_type:
    | "release_title"
    | "release_group"
    | "source"
    | "resolution"
    | "codec"
    | "edition"
    | "language"
    | "indexer_flag"
    | "quality_modifier";
  pattern: string;
  negate: boolean;
  required: boolean;
}

export interface CustomFormat {
  format_id: string;
  media_type: MediaType;
  name: string;
  include_when_renaming: boolean;
  conditions: CustomFormatCondition[];
}

export interface ReleaseProfile {
  profile_id: string;
  media_type: MediaType;
  name: string;
  enabled: boolean;
  must_contain: string[];
  must_not_contain: string[];
  preferred: Array<{ term: string; score: number }>;
  tags: string[];
}

export interface NamingConfig {
  media_type: MediaType;
  rename_enabled: boolean;
  replace_illegal_characters: boolean;
  colon_replacement: ColonReplacementMode;
  folder_format: string;
  file_format: string;
}

export interface NamingPreviewResponse {
  folder_name: string;
  file_name: string;
  relative_path: string;
}

export type ImportExecutionMode = "builtin" | "media_cron";

export interface MediaCronOptions {
  validate_integrity: boolean;
  purge_junk: boolean;
  purge_samples: boolean;
  ebook_convert_epub: boolean;
  ebook_inject_opf_udc: boolean;
  relocate_seed_enabled: boolean;
  relocate_seed_target_path: string | null;
  relocate_seed_completion_tag: string | null;
  relocate_seed_completion_category: string | null;
  relocate_seed_pause: boolean;
  auto_add_untracked_adhoc: boolean;
  fallback_to_builtin_after_seconds: number | null;
  max_attempts: number;
  lease_seconds: number;
}

export interface ImportSettings {
  media_type: MediaType;
  root_folder: string;
  use_hardlinks: boolean;
  min_free_space_mb: number;
  recycle_bin_path: string;
  recycle_bin_cleanup_days: number;
  file_permissions: string;
  folder_permissions: string;
  allowed_extensions: string[];
  ignore_samples: boolean;
  execution_mode?: ImportExecutionMode;
  media_cron_options?: MediaCronOptions;
}

export interface ManualImportCandidate {
  source_path: string;
  file_name: string;
  size_bytes: number;
  classification: string;
  parsed_quality_id: string;
  parsed_quality_title: string;
  suggested_title: string;
  suggested_year: number | null;
  warnings: string[];
}

export interface ImportResult {
  status: string;
  imported_files: Array<Record<string, unknown>>;
  recycle_bin_paths: string[];
  warnings: string[];
  history_event_ids: string[];
}

export interface LibraryRenamePreviewItem {
  file_id: string;
  title: string;
  current_path: string;
  target_path: string;
  will_change: boolean;
}

export interface LibraryRenameResult {
  renamed_count: number;
  skipped_count: number;
  results: LibraryRenamePreviewItem[];
}

export interface MediaHistoryEvent {
  event_id: string;
  media_type: MediaType;
  event_type: string;
  media_item_id: string | null;
  file_id: string | null;
  release_title: string;
  quality_id: string | null;
  custom_formats: string[];
  indexer_id: string | null;
  download_client_id: string | null;
  source_path: string | null;
  destination_path: string | null;
  transfer_mode: string | null;
  details: Record<string, unknown>;
  created_at: string;
}

export class ApiError extends Error {
  status: number;
  fieldErrors?: Record<string, string[]>;
  constructor(status: number, message: string, fieldErrors?: Record<string, string[]>) {
    super(message);
    this.status = status;
    this.fieldErrors = fieldErrors;
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  if (!response.ok) {
    let detail = response.statusText;
    let fieldErrors: Record<string, string[]> | undefined;
    try {
      const data = (await response.json()) as {
        detail?: string;
        field_errors?: Record<string, string[]>;
      };
      if (data.detail) detail = data.detail;
      if (data.field_errors) fieldErrors = data.field_errors;
    } catch {
      // keep statusText
    }
    throw new ApiError(response.status, detail, fieldErrors);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export const apiClient = {
  fetchBootstrap: () => requestJson<BootstrapResponse>("/api/v1/system/bootstrap"),
  fetchSystemStatus: () => requestJson<SystemStatusResponse>("/api/v1/system/status"),
  fetchSystemHealth: () => requestJson<HealthCheckItem[]>("/api/v1/system/health"),
  runSystemHealth: () =>
    requestJson<HealthCheckItem[]>("/api/v1/system/health", { method: "POST" }),
  fetchSystemLogs: (limit = 100) =>
    requestJson<Array<Record<string, unknown>>>(`/api/v1/system/logs?limit=${limit}`),
  fetchScopedSettings: (scope: string) =>
    requestJson<ScopedSettingItem[]>(`/api/v1/settings/${encodeURIComponent(scope)}`),
  upsertScopedSettings: (scope: string, items: ScopedSettingUpsert[]) =>
    requestJson<ScopedSettingItem[]>(`/api/v1/settings/${encodeURIComponent(scope)}`, {
      method: "PUT",
      body: JSON.stringify(items),
    }),
  fetchTasks: () => requestJson<ScheduledTaskItem[]>("/api/v1/tasks"),
  triggerTask: (taskKey: string) =>
    requestJson<TaskRunItem>(`/api/v1/tasks/${encodeURIComponent(taskKey)}/trigger`, {
      method: "POST",
    }),
  fetchTaskRuns: (limit = 50) =>
    requestJson<TaskRunItem[]>(`/api/v1/tasks/runs?limit=${limit}`),
  cancelTaskRun: (runId: string) =>
    requestJson<TaskRunItem>(`/api/v1/tasks/runs/${encodeURIComponent(runId)}/cancel`, {
      method: "POST",
    }),
  completeSetup: (username: string, password: string) =>
    requestJson<PrincipalSummary>("/api/v1/auth/setup", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  login: (username: string, password: string) =>
    requestJson<PrincipalSummary>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  logout: () => requestJson<void>("/api/v1/auth/logout", { method: "POST" }),
  fetchUsers: () => requestJson<UserSummary[]>("/api/v1/auth/users"),
  createUser: (payload: {
    username: string;
    password: string;
    role: Role;
    allowed_media_types?: MediaType[] | null;
  }) =>
    requestJson<UserSummary>("/api/v1/auth/users", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  fetchApiKeys: () => requestJson<ApiKeySummary[]>("/api/v1/auth/api-keys"),
  createApiKey: (payload: {
    label: string;
    role?: Role;
    allowed_media_types?: MediaType[] | null;
  }) =>
    requestJson<ApiKeyCreated>("/api/v1/auth/api-keys", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  rotateApiKey: (keyId: string) =>
    requestJson<ApiKeyCreated>(`/api/v1/auth/api-keys/${encodeURIComponent(keyId)}/rotate`, {
      method: "POST",
    }),
  revokeApiKey: (keyId: string) =>
    requestJson<void>(`/api/v1/auth/api-keys/${encodeURIComponent(keyId)}`, {
      method: "DELETE",
    }),
  fetchPlugins: (category?: PluginCategory) =>
    requestJson<PluginDescriptor[]>(
      category ? `/api/v1/plugins?category=${encodeURIComponent(category)}` : "/api/v1/plugins",
    ),
  fetchPluginSchema: (pluginId: string) =>
    requestJson<PluginSchemaResponse>(`/api/v1/plugins/${encodeURIComponent(pluginId)}/schema`),
  fetchPluginInstances: (category?: PluginCategory) =>
    requestJson<PluginInstance[]>(
      category
        ? `/api/v1/plugins/instances?category=${encodeURIComponent(category)}`
        : "/api/v1/plugins/instances",
    ),
  createPluginInstance: (payload: {
    plugin_id: string;
    display_name: string;
    enabled?: boolean;
    priority?: number;
    media_types?: MediaType[];
    tags?: string[];
    settings: Record<string, unknown>;
    execution_policy?: PluginExecutionPolicy | null;
  }) =>
    requestJson<PluginInstance>("/api/v1/plugins/instances", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updatePluginInstance: (
    instanceId: string,
    payload: {
      display_name?: string;
      enabled?: boolean;
      priority?: number;
      media_types?: MediaType[];
      tags?: string[];
      settings?: Record<string, unknown>;
      execution_policy?: PluginExecutionPolicy | null;
    },
  ) =>
    requestJson<PluginInstance>(`/api/v1/plugins/instances/${encodeURIComponent(instanceId)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  deletePluginInstance: (instanceId: string) =>
    requestJson<void>(`/api/v1/plugins/instances/${encodeURIComponent(instanceId)}`, {
      method: "DELETE",
    }),
  testPluginDraft: (
    pluginId: string,
    payload: {
      settings: Record<string, unknown>;
      instance_id?: string | null;
      media_types?: MediaType[] | null;
      execution_policy?: PluginExecutionPolicy | null;
    },
  ) =>
    requestJson<ConnectionTestResponse>(`/api/v1/plugins/${encodeURIComponent(pluginId)}/test`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  testPluginInstance: (instanceId: string) =>
    requestJson<ConnectionTestResponse>(
      `/api/v1/plugins/instances/${encodeURIComponent(instanceId)}/test`,
      { method: "POST" },
    ),
  resetPluginCircuit: (instanceId: string) =>
    requestJson<PluginHealthState>(
      `/api/v1/plugins/instances/${encodeURIComponent(instanceId)}/reset-circuit`,
      { method: "POST" },
    ),
  fetchIndexers: (mediaType?: MediaType) =>
    requestJson<IndexerSummary[]>(
      mediaType
        ? `/api/v1/indexers?media_type=${encodeURIComponent(mediaType)}`
        : "/api/v1/indexers",
    ),
  testIndexer: (instanceId: string) =>
    requestJson<IndexerTestResponse>(
      `/api/v1/indexers/${encodeURIComponent(instanceId)}/test`,
      { method: "POST" },
    ),
  refreshIndexerCapabilities: (instanceId: string) =>
    requestJson<IndexerCapabilities>(
      `/api/v1/indexers/${encodeURIComponent(instanceId)}/refresh-capabilities`,
      { method: "POST" },
    ),
  searchMediaReleases: (mediaType: MediaType, payload: MediaSearchRequest) =>
    requestJson<MediaSearchResponse>(`/api/v1/${encodeURIComponent(mediaType)}/search`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  fetchDownloadClients: (mediaType?: MediaType) =>
    requestJson<DownloadClientSummary[]>(
      mediaType
        ? `/api/v1/download-clients?media_type=${encodeURIComponent(mediaType)}`
        : "/api/v1/download-clients",
    ),
  testDownloadClient: (instanceId: string) =>
    requestJson<DownloadClientTestResponse>(
      `/api/v1/download-clients/${encodeURIComponent(instanceId)}/test`,
      { method: "POST" },
    ),
  fetchDownloadClientCategories: (instanceId: string) =>
    requestJson<string[]>(
      `/api/v1/download-clients/${encodeURIComponent(instanceId)}/categories`,
    ),
  fetchRemotePathMappings: () =>
    requestJson<RemotePathMapping[]>("/api/v1/remote-path-mappings"),
  createRemotePathMapping: (payload: RemotePathMappingCreate) =>
    requestJson<RemotePathMapping>("/api/v1/remote-path-mappings", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteRemotePathMapping: (mappingId: string) =>
    requestJson<void>(`/api/v1/remote-path-mappings/${encodeURIComponent(mappingId)}`, {
      method: "DELETE",
    }),
  grabMediaRelease: (mediaType: MediaType, payload: GrabReleaseRequest) =>
    requestJson<TrackedDownload>(`/api/v1/${encodeURIComponent(mediaType)}/grab`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  fetchMediaQueue: (mediaType: MediaType, includeFinished = false) =>
    requestJson<TrackedDownload[]>(
      `/api/v1/${encodeURIComponent(mediaType)}/queue?include_finished=${includeFinished ? "true" : "false"}`,
    ),
  syncMediaQueue: (mediaType: MediaType) =>
    requestJson<QueueSyncResult>(`/api/v1/${encodeURIComponent(mediaType)}/queue/sync`, {
      method: "POST",
    }),
  removeMediaQueueItem: (
    mediaType: MediaType,
    downloadId: string,
    opts?: { blocklist?: boolean; search_for_replacement?: boolean; delete_files?: boolean },
  ) => {
    const params = new URLSearchParams();
    if (opts?.blocklist) params.set("blocklist", "true");
    if (opts?.search_for_replacement) params.set("search_for_replacement", "true");
    if (opts?.delete_files) params.set("delete_files", "true");
    const qs = params.toString();
    return requestJson<void>(
      `/api/v1/${encodeURIComponent(mediaType)}/queue/${encodeURIComponent(downloadId)}${qs ? `?${qs}` : ""}`,
      { method: "DELETE" },
    );
  },
  fetchMediaBlocklist: (mediaType: MediaType) =>
    requestJson<BlocklistEntry[]>(`/api/v1/${encodeURIComponent(mediaType)}/blocklist`),
  deleteMediaBlocklistEntry: (mediaType: MediaType, entryId: string) =>
    requestJson<void>(
      `/api/v1/${encodeURIComponent(mediaType)}/blocklist/${encodeURIComponent(entryId)}`,
      { method: "DELETE" },
    ),
  fetchMediaDelayProfiles: (mediaType: MediaType) =>
    requestJson<DelayProfile[]>(`/api/v1/${encodeURIComponent(mediaType)}/delay-profiles`),
  createMediaDelayProfile: (mediaType: MediaType, payload: DelayProfileCreate) =>
    requestJson<DelayProfile>(`/api/v1/${encodeURIComponent(mediaType)}/delay-profiles`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteMediaDelayProfile: (mediaType: MediaType, profileId: string) =>
    requestJson<void>(
      `/api/v1/${encodeURIComponent(mediaType)}/delay-profiles/${encodeURIComponent(profileId)}`,
      { method: "DELETE" },
    ),
  fetchMediaDownloadHistory: (mediaType: MediaType, limit = 100) =>
    requestJson<DownloadHistoryEvent[]>(
      `/api/v1/${encodeURIComponent(mediaType)}/download-history?limit=${limit}`,
    ),
  evaluateMediaDecisions: (mediaType: MediaType, payload: Record<string, unknown>) =>
    requestJson<Record<string, unknown>>(
      `/api/v1/${encodeURIComponent(mediaType)}/decisions/evaluate`,
      { method: "POST", body: JSON.stringify(payload) },
    ),
  fetchQualityDefinitions: (mediaType: MediaType) =>
    requestJson<QualityDefinition[]>(
      `/api/v1/${encodeURIComponent(mediaType)}/quality-definitions`,
    ),
  updateQualityDefinition: (
    mediaType: MediaType,
    qualityId: string,
    payload: {
      min_size: number;
      preferred_size: number;
      max_size: number;
      sizing_mode?: SizingMode;
      fallback_runtime_minutes?: number | null;
    },
  ) =>
    requestJson<QualityDefinition>(
      `/api/v1/${encodeURIComponent(mediaType)}/quality-definitions/${encodeURIComponent(qualityId)}`,
      { method: "PUT", body: JSON.stringify(payload) },
    ),
  fetchQualityProfiles: (mediaType: MediaType) =>
    requestJson<QualityProfile[]>(`/api/v1/${encodeURIComponent(mediaType)}/quality-profiles`),
  createQualityProfile: (mediaType: MediaType, payload: Omit<QualityProfile, "profile_id" | "media_type">) =>
    requestJson<QualityProfile>(`/api/v1/${encodeURIComponent(mediaType)}/quality-profiles`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteQualityProfile: (mediaType: MediaType, profileId: string) =>
    requestJson<void>(
      `/api/v1/${encodeURIComponent(mediaType)}/quality-profiles/${encodeURIComponent(profileId)}`,
      { method: "DELETE" },
    ),
  fetchCustomFormats: (mediaType: MediaType) =>
    requestJson<CustomFormat[]>(`/api/v1/${encodeURIComponent(mediaType)}/custom-formats`),
  createCustomFormat: (mediaType: MediaType, payload: Omit<CustomFormat, "format_id" | "media_type">) =>
    requestJson<CustomFormat>(`/api/v1/${encodeURIComponent(mediaType)}/custom-formats`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteCustomFormat: (mediaType: MediaType, formatId: string) =>
    requestJson<void>(
      `/api/v1/${encodeURIComponent(mediaType)}/custom-formats/${encodeURIComponent(formatId)}`,
      { method: "DELETE" },
    ),
  fetchReleaseProfiles: (mediaType: MediaType) =>
    requestJson<ReleaseProfile[]>(`/api/v1/${encodeURIComponent(mediaType)}/release-profiles`),
  createReleaseProfile: (
    mediaType: MediaType,
    payload: Omit<ReleaseProfile, "profile_id" | "media_type">,
  ) =>
    requestJson<ReleaseProfile>(`/api/v1/${encodeURIComponent(mediaType)}/release-profiles`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteReleaseProfile: (mediaType: MediaType, profileId: string) =>
    requestJson<void>(
      `/api/v1/${encodeURIComponent(mediaType)}/release-profiles/${encodeURIComponent(profileId)}`,
      { method: "DELETE" },
    ),
  fetchNamingConfig: (mediaType: MediaType) =>
    requestJson<NamingConfig>(`/api/v1/${encodeURIComponent(mediaType)}/naming`),
  updateNamingConfig: (mediaType: MediaType, payload: Omit<NamingConfig, "media_type">) =>
    requestJson<NamingConfig>(`/api/v1/${encodeURIComponent(mediaType)}/naming`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  previewNaming: (mediaType: MediaType, payload: Record<string, unknown>) =>
    requestJson<NamingPreviewResponse>(`/api/v1/${encodeURIComponent(mediaType)}/naming/preview`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  fetchImportSettings: (mediaType: MediaType) =>
    requestJson<ImportSettings>(`/api/v1/${encodeURIComponent(mediaType)}/import-settings`),
  updateImportSettings: (mediaType: MediaType, payload: Partial<Omit<ImportSettings, "media_type">>) =>
    requestJson<ImportSettings>(`/api/v1/${encodeURIComponent(mediaType)}/import-settings`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  scanManualImport: (mediaType: MediaType, path: string) =>
    requestJson<ManualImportCandidate[]>(
      `/api/v1/${encodeURIComponent(mediaType)}/manual-import/scan`,
      { method: "POST", body: JSON.stringify({ path }) },
    ),
  executeManualImport: (
    mediaType: MediaType,
    payload: { transfer_mode?: "auto" | "hardlink" | "copy" | "move"; items: Array<Record<string, unknown>> },
  ) =>
    requestJson<ImportResult>(`/api/v1/${encodeURIComponent(mediaType)}/manual-import`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  previewLibraryRename: (mediaType: MediaType, fileIds?: string[]) =>
    requestJson<LibraryRenamePreviewItem[]>(
      `/api/v1/${encodeURIComponent(mediaType)}/library/rename/preview`,
      { method: "POST", body: JSON.stringify({ file_ids: fileIds ?? [] }) },
    ),
  executeLibraryRename: (mediaType: MediaType, fileIds: string[]) =>
    requestJson<LibraryRenameResult>(`/api/v1/${encodeURIComponent(mediaType)}/library/rename`, {
      method: "POST",
      body: JSON.stringify({ file_ids: fileIds }),
    }),
  fetchMediaHistory: (mediaType: MediaType, eventType?: string, limit = 100) => {
    const params = new URLSearchParams({ limit: String(limit) });
    if (eventType) params.set("event_type", eventType);
    return requestJson<MediaHistoryEvent[]>(
      `/api/v1/${encodeURIComponent(mediaType)}/history?${params.toString()}`,
    );
  },

  // --- Feature 006: Movies Media Module API ---

  lookupMovies: (q: string) =>
    requestJson<MovieLookupItem[]>(`/api/v1/movies/lookup?q=${encodeURIComponent(q)}`),
  fetchMoviesLibrary: (params?: {
    search?: string;
    status?: MovieStatus;
    monitored?: boolean;
    quality_profile_id?: string;
    root_folder_id?: string;
    collection_id?: string;
    tag?: string;
    sort_by?: "sort_title" | "year" | "added_at" | "status" | "size_bytes";
    sort_dir?: "asc" | "desc";
  }) => {
    const qs = new URLSearchParams();
    if (params?.search) qs.set("search", params.search);
    if (params?.status) qs.set("status", params.status);
    if (params?.monitored !== undefined) qs.set("monitored", String(params.monitored));
    if (params?.quality_profile_id) qs.set("quality_profile_id", params.quality_profile_id);
    if (params?.root_folder_id) qs.set("root_folder_id", params.root_folder_id);
    if (params?.collection_id) qs.set("collection_id", params.collection_id);
    if (params?.tag) qs.set("tag", params.tag);
    if (params?.sort_by) qs.set("sort_by", params.sort_by);
    if (params?.sort_dir) qs.set("sort_dir", params.sort_dir);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson<MovieSummary[]>(`/api/v1/movies/library${suffix}`);
  },
  addMovie: (payload: MovieCreateRequest) =>
    requestJson<MovieDetail>("/api/v1/movies/library", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  fetchMovieDetail: (movieId: string) =>
    requestJson<MovieDetail>(`/api/v1/movies/library/${encodeURIComponent(movieId)}`),
  updateMovie: (movieId: string, payload: MovieUpdateRequest) =>
    requestJson<MovieDetail>(`/api/v1/movies/library/${encodeURIComponent(movieId)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  deleteMovie: (
    movieId: string,
    opts?: { delete_files?: boolean; add_import_exclusion?: boolean },
  ) => {
    const qs = new URLSearchParams();
    if (opts?.delete_files) qs.set("delete_files", "true");
    if (opts?.add_import_exclusion) qs.set("add_import_exclusion", "true");
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson<void>(`/api/v1/movies/library/${encodeURIComponent(movieId)}${suffix}`, {
      method: "DELETE",
    });
  },
  refreshMovie: (movieId: string) =>
    requestJson<MovieDetail>(`/api/v1/movies/library/${encodeURIComponent(movieId)}/refresh`, {
      method: "POST",
    }),
  bulkEditMovies: (payload: MovieBulkEditRequest) =>
    requestJson<MovieBulkActionResponse>("/api/v1/movies/library/bulk-edit", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  bulkDeleteMovies: (payload: {
    movie_ids: string[];
    delete_files?: boolean;
    add_import_exclusion?: boolean;
  }) =>
    requestJson<MovieBulkActionResponse>("/api/v1/movies/library/bulk-delete", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  autoSearchMovie: (movieId: string) =>
    requestJson<MovieAutoSearchResult>(
      `/api/v1/movies/library/${encodeURIComponent(movieId)}/search/auto`,
      { method: "POST" },
    ),
  interactiveSearchMovie: (movieId: string) =>
    requestJson<MovieInteractiveSearchResponse>(
      `/api/v1/movies/library/${encodeURIComponent(movieId)}/search/interactive`,
      { method: "POST" },
    ),
  grabMovieRelease: (movieId: string, payload: MovieGrabRequest) =>
    requestJson<MovieAutoSearchResult>(
      `/api/v1/movies/library/${encodeURIComponent(movieId)}/grab`,
      { method: "POST", body: JSON.stringify(payload) },
    ),
  previewMovieRename: (movieId: string) =>
    requestJson<MovieRenamePreviewItem[]>(
      `/api/v1/movies/library/${encodeURIComponent(movieId)}/rename/preview`,
      { method: "POST" },
    ),
  applyMovieRename: (movieId: string) =>
    requestJson<{ renamed_count: number; items: MovieRenamePreviewItem[] }>(
      `/api/v1/movies/library/${encodeURIComponent(movieId)}/rename`,
      { method: "POST" },
    ),
  fetchMoviesRootFolders: () =>
    requestJson<MoviesRootFolder[]>("/api/v1/movies/root-folders"),
  createMoviesRootFolder: (payload: { path: string; label?: string; is_default?: boolean }) =>
    requestJson<MoviesRootFolder>("/api/v1/movies/root-folders", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteMoviesRootFolder: (rootFolderId: string) =>
    requestJson<void>(`/api/v1/movies/root-folders/${encodeURIComponent(rootFolderId)}`, {
      method: "DELETE",
    }),
  scanMoviesLibraryImport: (payload: { root_folder_id?: string | null; path?: string | null }) =>
    requestJson<LibraryImportScanResponse>("/api/v1/movies/library-import/scan", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  commitMoviesLibraryImport: (payload: LibraryImportCommitRequest) =>
    requestJson<LibraryImportCommitResponse>("/api/v1/movies/library-import/commit", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  fetchMovieCollections: () =>
    requestJson<MovieCollection[]>("/api/v1/movies/collections"),
  updateMovieCollection: (
    collectionId: string,
    payload: {
      monitored?: boolean | null;
      search_on_add?: boolean | null;
      quality_profile_id?: string | null;
      root_folder_id?: string | null;
      minimum_availability?: MinimumAvailability | null;
    },
  ) =>
    requestJson<MovieCollection>(`/api/v1/movies/collections/${encodeURIComponent(collectionId)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  addMissingCollectionMovies: (collectionId: string) =>
    requestJson<{
      collection_id: string;
      added_count: number;
      skipped_excluded_count: number;
      movie_ids: string[];
    }>(`/api/v1/movies/collections/${encodeURIComponent(collectionId)}/add-missing`, {
      method: "POST",
    }),
  fetchWantedMissingMovies: () =>
    requestJson<MovieSummary[]>("/api/v1/movies/wanted/missing"),
  fetchWantedCutoffUnmetMovies: () =>
    requestJson<MovieSummary[]>("/api/v1/movies/wanted/cutoff-unmet"),
  batchSearchWantedMovies: (payload: {
    movie_ids?: string[];
    scope?: "selected" | "missing" | "cutoff_unmet";
  }) =>
    requestJson<{
      searched_count: number;
      grabbed_count: number;
      results: MovieAutoSearchResult[];
    }>("/api/v1/movies/wanted/search", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  fetchMoviesCalendar: (params?: { start?: string; end?: string; unmonitored?: boolean }) => {
    const qs = new URLSearchParams();
    if (params?.start) qs.set("start", params.start);
    if (params?.end) qs.set("end", params.end);
    if (params?.unmonitored) qs.set("unmonitored", "true");
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson<MovieCalendarEvent[]>(`/api/v1/movies/calendar${suffix}`);
  },
  fetchMoviesPreferences: () =>
    requestJson<MoviesPreferences>("/api/v1/movies/settings/preferences"),
  updateMoviesPreferences: (payload: Partial<MoviesPreferences>) =>
    requestJson<MoviesPreferences>("/api/v1/movies/settings/preferences", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
};

export type MinimumAvailability = "announced" | "in_cinemas" | "released";
export type MovieStatus =
  | "announced"
  | "in_cinemas"
  | "released"
  | "missing"
  | "downloaded"
  | "upgraded";

export interface VideoMediaInfo {
  probe_status: "ok" | "unavailable" | "failed";
  resolution: string | null;
  width: number | null;
  height: number | null;
  video_codec: string | null;
  video_bit_depth: number | null;
  video_dynamic_range: string | null;
  audio_codec: string | null;
  audio_channels: string | null;
  audio_languages: string[];
  subtitle_languages: string[];
  runtime_seconds: number | null;
  container: string | null;
}

export interface MovieLookupItem {
  tmdb_id: number;
  imdb_id: string | null;
  title: string;
  original_title: string;
  year: number | null;
  overview: string;
  runtime_minutes: number | null;
  poster_url: string | null;
  backdrop_url: string | null;
  vote_average: number | null;
  in_library: boolean;
  existing_movie_id: string | null;
}

export interface MovieFile {
  movie_file_id: string;
  relative_path: string;
  absolute_path: string;
  size_bytes: number;
  quality_id: string;
  quality_title: string;
  edition: string | null;
  release_group: string | null;
  media_info: VideoMediaInfo;
  subtitle_paths: string[];
  imported_at: string;
}

export interface MovieSummary {
  movie_id: string;
  tmdb_id: number;
  imdb_id: string | null;
  title: string;
  sort_title: string;
  year: number | null;
  runtime_minutes: number | null;
  certification: string;
  genres: string[];
  status: MovieStatus;
  minimum_availability: MinimumAvailability;
  is_available: boolean;
  cutoff_unmet: boolean;
  monitored: boolean;
  quality_profile_id: string;
  root_folder_id: string | null;
  folder_path: string;
  collection_id: string | null;
  poster_url: string | null;
  backdrop_url: string | null;
  has_file: boolean;
  size_bytes: number;
  file_quality_title: string | null;
  in_cinemas_at: string | null;
  digital_release_at: string | null;
  physical_release_at: string | null;
  tags: string[];
  added_at: string;
}

export interface MovieDetail extends MovieSummary {
  original_title: string;
  alternate_titles: string[];
  overview: string;
  ratings: Record<string, unknown>;
  tmdb_status: string;
  collection_title: string | null;
  movie_file: MovieFile | null;
  last_refreshed_at: string | null;
}

export interface MovieCreateRequest {
  tmdb_id: number;
  quality_profile_id?: string | null;
  root_folder_id?: string | null;
  minimum_availability?: MinimumAvailability;
  monitored?: boolean;
  search_on_add?: boolean;
  tags?: string[];
}

export interface MovieUpdateRequest {
  monitored?: boolean | null;
  quality_profile_id?: string | null;
  root_folder_id?: string | null;
  move_files?: boolean;
  minimum_availability?: MinimumAvailability | null;
  tags?: string[] | null;
}

export interface MovieBulkEditRequest {
  movie_ids: string[];
  monitored?: boolean | null;
  quality_profile_id?: string | null;
  root_folder_id?: string | null;
  move_files?: boolean;
  minimum_availability?: MinimumAvailability | null;
  tags?: string[] | null;
  tag_mode?: "replace" | "add" | "remove";
}

export interface MovieBulkActionResponse {
  affected_count: number;
  movie_ids: string[];
  warnings: string[];
}

export interface MovieAutoSearchResult {
  movie_id: string;
  status:
    | "grabbed"
    | "no_approved_candidates"
    | "skipped_unavailable"
    | "skipped_unmonitored"
    | "error";
  candidates_evaluated: number;
  grabbed_title: string | null;
  download_id: string | null;
  message: string;
}

export interface MovieInteractiveSearchCandidate {
  title: string;
  indexer_id: string;
  indexer_name?: string;
  protocol: "torrent" | "usenet";
  size_bytes?: number | null;
  seeders?: number | null;
  peers?: number | null;
  publish_date?: string | null;
  download_url?: string | null;
  magnet_uri?: string | null;
  info_hash?: string | null;
  guid?: string | null;
  decision?: DecisionResult;
}

export interface MovieInteractiveSearchResponse {
  movie_id: string;
  title: string;
  year: number | null;
  imdb_id: string | null;
  tmdb_id: number;
  total_results: number;
  results: MovieInteractiveSearchCandidate[];
  indexer_errors: Array<Record<string, unknown>>;
}

export interface MovieGrabRequest {
  indexer_id: string;
  release_title: string;
  protocol: "torrent" | "usenet";
  download_url?: string | null;
  magnet_uri?: string | null;
  info_hash?: string | null;
  guid?: string | null;
  size_bytes?: number | null;
  force_bypass_blocklist?: boolean;
}

export interface MovieRenamePreviewItem {
  movie_file_id: string;
  current_relative_path: string;
  target_relative_path: string;
  will_change: boolean;
}

export interface MoviesRootFolder {
  root_folder_id: string;
  path: string;
  label: string;
  is_default: boolean;
  accessible: boolean;
  free_space_bytes: number | null;
  total_space_bytes: number | null;
  movie_count: number;
}

export interface LibraryImportCandidate {
  file_path: string;
  relative_path: string;
  folder_name: string;
  size_bytes: number;
  parsed_title: string;
  parsed_year: number | null;
  parsed_quality_id: string;
  parsed_quality_title: string;
  parsed_edition: string | null;
  parsed_release_group: string | null;
  matched_tmdb_id: number | null;
  matched_title: string | null;
  matched_year: number | null;
  matched_poster_url: string | null;
  confidence: "high" | "medium" | "low" | "unmatched";
  already_in_library: boolean;
  media_info: VideoMediaInfo;
  warnings: string[];
}

export interface LibraryImportScanResponse {
  root_folder_id: string | null;
  root_path: string;
  candidates: LibraryImportCandidate[];
  ignored_count: number;
}

export interface LibraryImportCommitRequest {
  root_folder_id: string;
  quality_profile_id?: string | null;
  minimum_availability?: MinimumAvailability;
  monitored?: boolean;
  tags?: string[];
  items: Array<{
    file_path: string;
    tmdb_id: number;
    quality_id?: string | null;
    edition?: string | null;
    release_group?: string | null;
  }>;
}

export interface LibraryImportCommitResponse {
  imported_count: number;
  skipped_count: number;
  movie_ids: string[];
  warnings: string[];
}

export interface MovieCollectionPart {
  tmdb_id: number;
  title: string;
  year: number | null;
  overview: string;
  poster_url: string | null;
  in_library: boolean;
  movie_id: string | null;
  status: string | null;
  excluded: boolean;
}

export interface MovieCollection {
  collection_id: string;
  tmdb_collection_id: number;
  title: string;
  overview: string;
  poster_url: string | null;
  backdrop_url: string | null;
  monitored: boolean;
  search_on_add: boolean;
  quality_profile_id: string | null;
  root_folder_id: string | null;
  minimum_availability: MinimumAvailability;
  owned_count: number;
  missing_count: number;
  parts: MovieCollectionPart[];
}

export interface MovieCalendarEvent {
  movie_id: string;
  tmdb_id: number;
  title: string;
  year: number | null;
  milestone: "in_cinemas" | "digital" | "physical";
  date: string;
  status: MovieStatus;
  monitored: boolean;
  has_file: boolean;
  poster_url: string | null;
}

export interface MoviesPreferences {
  release_delay_days: number;
  import_extra_subtitles: boolean;
  extra_subtitle_extensions: string[];
  download_client_category: string;
  default_indexer_categories: string[];
}
