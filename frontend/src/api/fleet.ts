import type { MediaType } from "./client";

export type PeerHealthStatus = "healthy" | "degraded" | "unreachable" | "unknown";

export interface PeerHealthSnapshot {
  instance_id: string;
  display_name: string;
  media_types: MediaType[];
  public_url: string;
  accent_color: string;
  status: PeerHealthStatus;
  latency_ms: number | null;
  last_checked_at: string | null;
  detail: string | null;
}

export interface SharedSyncBinding {
  binding_id: string;
  sync_id: string;
  resource_type: "download_client" | "indexer" | "remote_path_mapping" | "notification";
  target_id: string;
  managed_by: string;
  locked_fields: string[];
  status: "active" | "disabled_missing" | "detached";
  last_synced_at: string;
}

export interface SharedSyncRun {
  run_id: string;
  source: string;
  trigger: "startup" | "scheduled" | "manual";
  status: "succeeded" | "failed" | "skipped";
  created_count: number;
  updated_count: number;
  unchanged_count: number;
  disabled_count: number;
  detached_count: number;
  deleted_count: number;
  skipped_count: number;
  error_message: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface SharedSyncStatus {
  enabled: boolean;
  source: string | null;
  interval_seconds: number;
  bindings_count: number;
  last_run: SharedSyncRun | null;
  bindings: SharedSyncBinding[];
}

async function requestFleetJson<T>(path: string, init?: RequestInit): Promise<T> {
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
    try {
      const body = (await resp.json()) as { detail?: string };
      if (typeof body.detail === "string") message = body.detail;
    } catch {
      // ignore non-JSON body
    }
    throw new Error(message);
  }
  return (await resp.json()) as T;
}

export const fleetApi = {
  listPeers(): Promise<PeerHealthSnapshot[]> {
    return requestFleetJson<PeerHealthSnapshot[]>("/api/v1/fleet/peers");
  },

  getSyncStatus(): Promise<SharedSyncStatus> {
    return requestFleetJson<SharedSyncStatus>("/api/v1/fleet/sync/status");
  },

  triggerSync(): Promise<SharedSyncRun> {
    return requestFleetJson<SharedSyncRun>("/api/v1/fleet/sync", { method: "POST" });
  },

  listSyncHistory(limit = 20): Promise<SharedSyncRun[]> {
    return requestFleetJson<SharedSyncRun[]>(`/api/v1/fleet/sync/history?limit=${limit}`);
  },
};
