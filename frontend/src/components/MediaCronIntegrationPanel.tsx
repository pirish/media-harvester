import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { mediaCronApi } from "../api/mediaCron";

export function MediaCronIntegrationPanel() {
  const queryClient = useQueryClient();
  const [notice, setNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const statusQuery = useQuery({
    queryKey: ["mediaCron", "status"],
    queryFn: () => mediaCronApi.getStatus(),
  });
  const jobsQuery = useQuery({
    queryKey: ["mediaCron", "jobs"],
    queryFn: () => mediaCronApi.listJobs(50),
  });
  const reviewsQuery = useQuery({
    queryKey: ["mediaCron", "reviews"],
    queryFn: () => mediaCronApi.listReviewItems("open"),
  });

  const retryMutation = useMutation({
    mutationFn: (jobId: string) => mediaCronApi.retryJob(jobId),
    onSuccess: (res) => {
      setErrorMsg(null);
      setNotice(res.message);
      void queryClient.invalidateQueries({ queryKey: ["mediaCron"] });
    },
    onError: (err: unknown) => {
      setErrorMsg(err instanceof Error ? err.message : "Failed to retry delegated job.");
    },
  });

  const fallbackMutation = useMutation({
    mutationFn: (jobId: string) => mediaCronApi.fallbackJobBuiltin(jobId),
    onSuccess: (res) => {
      setErrorMsg(null);
      setNotice(res.message);
      void queryClient.invalidateQueries({ queryKey: ["mediaCron"] });
    },
    onError: (err: unknown) => {
      setErrorMsg(err instanceof Error ? err.message : "Built-in fallback failed.");
    },
  });

  const dismissMutation = useMutation({
    mutationFn: (itemId: string) => mediaCronApi.dismissReviewItem(itemId),
    onSuccess: (item) => {
      setErrorMsg(null);
      setNotice(`Dismissed external review item ${item.review_item_id}.`);
      void queryClient.invalidateQueries({ queryKey: ["mediaCron"] });
    },
    onError: (err: unknown) => {
      setErrorMsg(err instanceof Error ? err.message : "Failed to dismiss review item.");
    },
  });

  const statusData = statusQuery.data;
  const workers = statusData?.workers ?? [];
  const jobs = jobsQuery.data ?? [];
  const reviews = reviewsQuery.data ?? [];

  return (
    <div className="card" data-testid="media-cron-integration-panel">
      <h2>Media-Cron Delegated Processing &amp; Ad-Hoc Integration</h2>
      <p className="muted">
        Monitor connected Media-Cron workers, inspect delegated post-download jobs, trigger
        Principle-II-safe built-in fallback, and triage external quarantine or unrecognized items.
      </p>

      {notice ? <p role="status">{notice}</p> : null}
      {errorMsg ? <p role="alert">{errorMsg}</p> : null}

      {statusData ? (
        <div>
          <p style={{ fontSize: "0.85rem" }}>
            Delegated Domains:{" "}
            <strong>
              {statusData.delegated_media_types.length > 0
                ? statusData.delegated_media_types.join(", ")
                : "None (Standalone Mode)"}
            </strong>{" "}
            · Open External Reviews: <strong>{statusData.open_review_count}</strong>
          </p>
          {Object.keys(statusData.queue_counts).length > 0 ? (
            <p style={{ fontSize: "0.85rem" }} data-testid="media-cron-queue-counts">
              Per-Domain Queue Counts:{" "}
              {Object.entries(statusData.queue_counts).map(([domain, counts]) => (
                <span key={domain} style={{ marginRight: "0.75rem" }}>
                  <strong>{domain}</strong> (pending: {counts.pending ?? 0}, leased:{" "}
                  {counts.leased ?? 0}, failed: {counts.failed ?? 0}, completed:{" "}
                  {counts.completed ?? 0})
                </span>
              ))}
            </p>
          ) : null}
        </div>
      ) : null}

      <h3>Connected Media-Cron Workers</h3>
      <table className="table">
        <thead>
          <tr>
            <th>Worker ID</th>
            <th>Host</th>
            <th>Mode</th>
            <th>Domains</th>
            <th>Capabilities</th>
            <th>Active Leases</th>
            <th>Status</th>
            <th>Last Seen</th>
          </tr>
        </thead>
        <tbody>
          {workers.length === 0 ? (
            <tr>
              <td colSpan={8} className="muted">
                No Media-Cron workers have checked in yet.
              </td>
            </tr>
          ) : (
            workers.map((w) => (
              <tr key={w.worker_id}>
                <td>
                  <code>{w.worker_id}</code>
                </td>
                <td>{w.hostname || "—"}</td>
                <td>{w.mode}</td>
                <td>{w.supported_media_types.join(", ") || "All"}</td>
                <td>{w.capabilities.join(", ") || "—"}</td>
                <td>{w.active_job_ids.length}</td>
                <td>{w.stale ? "Stale" : "Healthy"}</td>
                <td>{w.last_seen_at}</td>
              </tr>
            ))
          )}
        </tbody>
      </table>

      <h3>Delegated Import Jobs</h3>
      <table className="table">
        <thead>
          <tr>
            <th>Job ID</th>
            <th>Domain</th>
            <th>Title</th>
            <th>Status</th>
            <th>Attempts</th>
            <th>Worker</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          {jobs.length === 0 ? (
            <tr>
              <td colSpan={7} className="muted">
                No delegated jobs queued.
              </td>
            </tr>
          ) : (
            jobs.map((job) => (
              <tr key={job.job_id}>
                <td>
                  <code>{job.job_id}</code>
                </td>
                <td>{job.media_type}</td>
                <td>{job.title || "—"}</td>
                <td>{job.status}</td>
                <td>
                  {job.attempt_count}/{job.max_attempts}
                </td>
                <td>{job.worker_id || "—"}</td>
                <td>
                  {(job.status === "failed" || job.status === "canceled") && (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={retryMutation.isPending}
                      onClick={() => retryMutation.mutate(job.job_id)}
                    >
                      Retry
                    </button>
                  )}{" "}
                  {(job.status === "pending" ||
                    job.status === "leased" ||
                    job.status === "failed") && (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={fallbackMutation.isPending}
                      onClick={() => fallbackMutation.mutate(job.job_id)}
                    >
                      Fallback to Built-In
                    </button>
                  )}
                </td>
              </tr>
            ))
          )}
        </tbody>
      </table>

      <h3>External Review &amp; Quarantine Triage</h3>
      <table className="table">
        <thead>
          <tr>
            <th>Review ID</th>
            <th>Type</th>
            <th>Domain Guess</th>
            <th>Reason</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          {reviews.length === 0 ? (
            <tr>
              <td colSpan={5} className="muted">
                No open external review items.
              </td>
            </tr>
          ) : (
            reviews.map((item) => (
              <tr key={item.id}>
                <td>
                  <code>{item.review_item_id}</code>
                </td>
                <td>{item.event_type}</td>
                <td>{item.media_type_guess || "—"}</td>
                <td>{item.reason || item.source_path}</td>
                <td>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={dismissMutation.isPending}
                    onClick={() => dismissMutation.mutate(item.id)}
                  >
                    Dismiss
                  </button>
                </td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
