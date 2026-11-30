import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient, type BootstrapResponse } from "../api/client";

export function SystemStatusPage({ bootstrap }: { bootstrap: BootstrapResponse }) {
  const queryClient = useQueryClient();
  const isAdmin = !bootstrap.rbac_enabled || bootstrap.principal.role === "admin";

  const statusQuery = useQuery({
    queryKey: ["systemStatus"],
    queryFn: () => apiClient.fetchSystemStatus(),
  });
  const healthQuery = useQuery({
    queryKey: ["health"],
    queryFn: () => apiClient.fetchSystemHealth(),
  });
  const tasksQuery = useQuery({
    queryKey: ["tasks"],
    queryFn: () => apiClient.fetchTasks(),
  });
  const runsQuery = useQuery({
    queryKey: ["taskRuns"],
    queryFn: () => apiClient.fetchTaskRuns(25),
  });
  const logsQuery = useQuery({
    queryKey: ["logs"],
    queryFn: () => apiClient.fetchSystemLogs(100),
    enabled: isAdmin,
  });

  const runHealthMutation = useMutation({
    mutationFn: () => apiClient.runSystemHealth(),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["health"] });
      void queryClient.invalidateQueries({ queryKey: ["systemStatus"] });
    },
  });

  const triggerTaskMutation = useMutation({
    mutationFn: (taskKey: string) => apiClient.triggerTask(taskKey),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["taskRuns"] });
    },
  });

  const cancelRunMutation = useMutation({
    mutationFn: (runId: string) => apiClient.cancelTaskRun(runId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["taskRuns"] });
    },
  });

  const status = statusQuery.data;

  return (
    <section>
      <h1>System Status, Tasks &amp; Diagnostics</h1>

      <div className="card">
        <h2>Instance Identity</h2>
        {status ? (
          <ul>
            <li>
              <strong>Instance</strong>: {status.instance_name} (<code>{status.instance_id}</code>)
            </li>
            <li>
              <strong>Mode / Role</strong>: {status.instance_mode} / {status.process_role}
            </li>
            <li>
              <strong>Enabled Media Types</strong>: {status.enabled_media_types.join(", ")}
            </li>
            <li>
              <strong>Storage</strong>: {status.database_dialect}
              {status.db_schema ? ` (schema: ${status.db_schema})` : ""}
            </li>
            <li>
              <strong>Task Queue Backend</strong>: {status.task_queue_backend}
            </li>
          </ul>
        ) : (
          <p>Loading status...</p>
        )}
      </div>

      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h2>System Health Checks</h2>
          {isAdmin ? (
            <button
              type="button"
              className="btn"
              onClick={() => runHealthMutation.mutate()}
              disabled={runHealthMutation.isPending}
            >
              Run Health Checks
            </button>
          ) : null}
        </div>
        <table>
          <thead>
            <tr>
              <th>Component</th>
              <th>Severity</th>
              <th>Message</th>
              <th>Remediation</th>
            </tr>
          </thead>
          <tbody>
            {(healthQuery.data ?? []).map((item) => (
              <tr key={item.check_key}>
                <td>
                  <code>{item.check_key}</code>
                </td>
                <td>
                  <span className={`badge badge-${item.severity}`}>{item.severity}</span>
                </td>
                <td>{item.message}</td>
                <td>{item.remediation || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="card">
        <h2>Background Tasks</h2>
        <table>
          <thead>
            <tr>
              <th>Task</th>
              <th>Domain</th>
              <th>Interval (s)</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {(tasksQuery.data ?? []).map((task) => (
              <tr key={task.task_key}>
                <td>
                  <strong>{task.display_name}</strong> <small>({task.task_key})</small>
                </td>
                <td>{task.media_type}</td>
                <td>{task.interval_seconds ?? "manual"}</td>
                <td>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => triggerTaskMutation.mutate(task.task_key)}
                  >
                    Run Now
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>

        <h3>Recent Task Runs</h3>
        <table>
          <thead>
            <tr>
              <th>Task</th>
              <th>Status</th>
              <th>Attempt</th>
              <th>Duration (ms)</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {(runsQuery.data ?? []).map((run) => (
              <tr key={run.run_id}>
                <td>
                  <code>{run.task_key}</code>
                </td>
                <td>{run.status}</td>
                <td>
                  {run.attempt}/{run.max_attempts}
                </td>
                <td>{run.duration_ms ?? "—"}</td>
                <td>
                  {run.status === "queued" || run.status === "running" ? (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => cancelRunMutation.mutate(run.run_id)}
                    >
                      Cancel
                    </button>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {isAdmin ? (
        <div className="card">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h2>Redacted System Logs</h2>
            <a href="/api/v1/system/logs/download" className="btn btn-secondary">
              Download Logs
            </a>
          </div>
          <pre
            style={{
              maxHeight: "260px",
              overflow: "auto",
              background: "#0b1120",
              padding: "0.75rem",
              borderRadius: "0.5rem",
              fontSize: "0.8rem",
            }}
          >
            {(logsQuery.data ?? []).map((line) => JSON.stringify(line)).join("\n") || "No logs yet."}
          </pre>
        </div>
      ) : null}
    </section>
  );
}
