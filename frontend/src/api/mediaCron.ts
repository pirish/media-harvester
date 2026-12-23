import type { MediaType } from "./client";

export type DelegatedJobStatus =
  | "pending"
  | "leased"
  | "completed"
  | "failed"
  | "canceled"
  | "fallback_builtin";

export interface RegisteredWorker {
  worker_id: string;
  hostname: string;
  version: string;
  mode: "cron" | "listener" | "poll";
  supported_media_types: MediaType[];
  capabilities: string[];
  active_job_ids: string[];
  stale: boolean;
  last_seen_at: string;
}

export interface DelegatedJobSummary {
  job_id: string;
  job_type: "import_download" | "post_process" | "relocate_seed";
  media_type: MediaType;
  tracked_download_id: string | null;
  media_item_id: string | null;
  title: string;
  status: DelegatedJobStatus;
  attempt_count: number;
  max_attempts: number;
  worker_id: string | null;
  lease_expires_at: string | null;
  next_retry_at: string | null;
  progress: Record<string, unknown>;
  failure_code: string | null;
  failure_message: string | null;
  quarantine_path: string | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

export interface ExternalReviewItem {
  id: string;
  review_item_id: string;
  worker_id: string;
  event_type: "unrecognized" | "corrupt_container";
  media_type_guess: MediaType | null;
  source_path: string;
  review_path: string;
  reason: string;
  detected_hints: Record<string, unknown>;
  status: "open" | "resolved" | "dismissed";
  resolution_action: string | null;
  created_at: string;
  resolved_at: string | null;
}

export interface MediaCronAdminStatus {
  enabled_media_types: MediaType[];
  delegated_media_types: MediaType[];
  workers: RegisteredWorker[];
  queue_counts: Record<string, Record<string, number>>;
  open_review_count: number;
}

export interface JobActionResponse {
  ok: boolean;
  job_id: string;
  status: DelegatedJobStatus;
  message: string;
  skipped_directives: string[];
}

async function requestMediaCronJson<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, {
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      "X-Integration-Protocol": "1",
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

export const mediaCronApi = {
  getStatus(): Promise<MediaCronAdminStatus> {
    return requestMediaCronJson<MediaCronAdminStatus>("/api/v1/integrations/media-cron/status");
  },
  listJobs(limit = 50): Promise<DelegatedJobSummary[]> {
    return requestMediaCronJson<DelegatedJobSummary[]>(
      `/api/v1/integrations/media-cron/jobs?limit=${limit}`,
    );
  },
  retryJob(jobId: string): Promise<JobActionResponse> {
    return requestMediaCronJson<JobActionResponse>(
      `/api/v1/integrations/media-cron/jobs/${encodeURIComponent(jobId)}/retry`,
      { method: "POST" },
    );
  },
  fallbackJobBuiltin(jobId: string): Promise<JobActionResponse> {
    return requestMediaCronJson<JobActionResponse>(
      `/api/v1/integrations/media-cron/jobs/${encodeURIComponent(jobId)}/fallback-builtin`,
      { method: "POST" },
    );
  },
  listReviewItems(status = "open"): Promise<ExternalReviewItem[]> {
    return requestMediaCronJson<ExternalReviewItem[]>(
      `/api/v1/integrations/media-cron/review-items?status=${encodeURIComponent(status)}`,
    );
  },
  dismissReviewItem(itemId: string): Promise<ExternalReviewItem> {
    return requestMediaCronJson<ExternalReviewItem>(
      `/api/v1/integrations/media-cron/review-items/${encodeURIComponent(itemId)}/dismiss`,
      { method: "POST" },
    );
  },
};
