import type { MediaType, UiFieldHint } from "./client";

export type NotificationTrigger =
  | "on_grab"
  | "on_import"
  | "on_upgrade"
  | "on_rename"
  | "on_delete"
  | "on_download_failed"
  | "on_manual_interaction_required"
  | "on_health_issue"
  | "on_health_restored";

export type DeliveryStatus = "pending" | "retrying" | "delivered" | "failed";

export interface PathMapping {
  from_prefix: string;
  to_prefix: string;
}

export interface NotificationCatalogEntry {
  plugin_id: string;
  name: string;
  version: string;
  author: string;
  description: string;
  source: string;
  api_version: number;
  config_schema: Record<string, unknown>;
  ui_fields: UiFieldHint[];
  supported_triggers: NotificationTrigger[];
  default_triggers: NotificationTrigger[];
  default_debounce_seconds: number;
  supports_path_mapping: boolean;
  requires_admin: boolean;
  available: boolean;
  unavailable_reason: string | null;
}

export interface NotificationTarget {
  instance_id: string;
  plugin_id: string;
  plugin_name: string;
  display_name: string;
  enabled: boolean;
  media_types: MediaType[];
  triggers: NotificationTrigger[];
  tags: string[];
  path_mappings: PathMapping[];
  debounce_seconds: number;
  supports_path_mapping: boolean;
  requires_admin: boolean;
  settings: Record<string, unknown>;
  secret_fields_set: string[];
  circuit_state: "closed" | "open" | "half_open";
  last_error: string | null;
  created_at: string;
  updated_at: string;
}

export interface NotificationTargetCreatePayload {
  plugin_id: string;
  display_name: string;
  enabled: boolean;
  media_types: MediaType[];
  triggers: NotificationTrigger[];
  tags: string[];
  path_mappings: PathMapping[];
  debounce_seconds: number;
  settings: Record<string, unknown>;
}

export interface NotificationTargetUpdatePayload {
  display_name?: string;
  enabled?: boolean;
  media_types?: MediaType[];
  triggers?: NotificationTrigger[];
  tags?: string[];
  path_mappings?: PathMapping[];
  debounce_seconds?: number;
  settings?: Record<string, unknown>;
}

export interface NotificationDraftTestPayload {
  plugin_id: string;
  settings: Record<string, unknown>;
  path_mappings?: PathMapping[];
  existing_instance_id?: string | null;
  media_types?: MediaType[] | null;
}

export interface NotificationTestResult {
  ok: boolean;
  message: string;
  latency_ms: number | null;
  details: Record<string, unknown>;
}

export interface NotificationDelivery {
  delivery_id: string;
  instance_id: string;
  target_name: string;
  plugin_id: string;
  event_id: string;
  trigger: string;
  media_type: string;
  coalesce_key: string | null;
  coalesced_count: number;
  status: DeliveryStatus;
  attempt_count: number;
  max_attempts: number;
  next_retry_at: string | null;
  latency_ms: number | null;
  error_message: string | null;
  created_at: string;
  completed_at: string | null;
}

export class NotificationApiError extends Error {
  status: number;
  fieldErrors: Record<string, string[]>;

  constructor(status: number, message: string, fieldErrors: Record<string, string[]> = {}) {
    super(message);
    this.status = status;
    this.fieldErrors = fieldErrors;
  }
}

async function requestNotificationJson<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, {
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  if (!resp.ok) {
    let message = `Request failed (${resp.status})`;
    let fieldErrors: Record<string, string[]> = {};
    try {
      const body = (await resp.json()) as {
        detail?: string | { message?: string; field_errors?: Record<string, string[]> };
      };
      if (typeof body.detail === "string") {
        message = body.detail;
      } else if (body.detail && typeof body.detail === "object") {
        if (body.detail.message) message = body.detail.message;
        if (body.detail.field_errors) fieldErrors = body.detail.field_errors;
      }
    } catch {
      // ignore non-JSON error bodies
    }
    throw new NotificationApiError(resp.status, message, fieldErrors);
  }
  if (resp.status === 204) {
    return undefined as unknown as T;
  }
  return (await resp.json()) as T;
}

export const notificationsApi = {
  listCatalog(): Promise<NotificationCatalogEntry[]> {
    return requestNotificationJson<NotificationCatalogEntry[]>("/api/v1/notifications/catalog");
  },

  listTargets(mediaType?: MediaType): Promise<NotificationTarget[]> {
    const qs = mediaType ? `?media_type=${encodeURIComponent(mediaType)}` : "";
    return requestNotificationJson<NotificationTarget[]>(`/api/v1/notifications/targets${qs}`);
  },

  createTarget(payload: NotificationTargetCreatePayload): Promise<NotificationTarget> {
    return requestNotificationJson<NotificationTarget>("/api/v1/notifications/targets", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateTarget(
    instanceId: string,
    payload: NotificationTargetUpdatePayload,
  ): Promise<NotificationTarget> {
    return requestNotificationJson<NotificationTarget>(
      `/api/v1/notifications/targets/${encodeURIComponent(instanceId)}`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      },
    );
  },

  deleteTarget(instanceId: string): Promise<void> {
    return requestNotificationJson<void>(
      `/api/v1/notifications/targets/${encodeURIComponent(instanceId)}`,
      { method: "DELETE" },
    );
  },

  testDraft(payload: NotificationDraftTestPayload): Promise<NotificationTestResult> {
    return requestNotificationJson<NotificationTestResult>(
      "/api/v1/notifications/targets/test-draft",
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },

  testSaved(instanceId: string): Promise<NotificationTestResult> {
    return requestNotificationJson<NotificationTestResult>(
      `/api/v1/notifications/targets/${encodeURIComponent(instanceId)}/test`,
      { method: "POST" },
    );
  },

  listDeliveries(params?: {
    instance_id?: string;
    status?: DeliveryStatus;
    media_type?: string;
    limit?: number;
  }): Promise<NotificationDelivery[]> {
    const search = new URLSearchParams();
    if (params?.instance_id) search.set("instance_id", params.instance_id);
    if (params?.status) search.set("status", params.status);
    if (params?.media_type) search.set("media_type", params.media_type);
    if (params?.limit) search.set("limit", String(params.limit));
    const qs = search.toString() ? `?${search.toString()}` : "";
    return requestNotificationJson<NotificationDelivery[]>(
      `/api/v1/notifications/deliveries${qs}`,
    );
  },

  retryDelivery(deliveryId: string): Promise<NotificationDelivery> {
    return requestNotificationJson<NotificationDelivery>(
      `/api/v1/notifications/deliveries/${encodeURIComponent(deliveryId)}/retry`,
      { method: "POST" },
    );
  },
};
