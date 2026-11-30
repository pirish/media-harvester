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

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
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
    try {
      const data = (await response.json()) as { detail?: string };
      if (data.detail) detail = data.detail;
    } catch {
      // keep statusText
    }
    throw new ApiError(response.status, detail);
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
};
