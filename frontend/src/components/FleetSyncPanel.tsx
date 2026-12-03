import { useCallback, useEffect, useState } from "react";
import { fleetApi, type SharedSyncStatus } from "../api/fleet";

export function FleetSyncPanel() {
  const [status, setStatus] = useState<SharedSyncStatus | null>(null);
  const [syncing, setSyncing] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadStatus = useCallback(async () => {
    try {
      const data = await fleetApi.getSyncStatus();
      setStatus(data);
    } catch {
      setStatus(null);
    }
  }, []);

  useEffect(() => {
    void loadStatus();
  }, [loadStatus]);

  const handleSyncNow = async () => {
    setSyncing(true);
    setBanner(null);
    setError(null);
    try {
      const run = await fleetApi.triggerSync();
      if (run.status === "succeeded") {
        setBanner(
          `Shared Config Sync succeeded: created ${run.created_count}, updated ${run.updated_count}, unchanged ${run.unchanged_count}, disabled ${run.disabled_count}.`,
        );
      } else {
        setError(`Shared Config Sync ${run.status}: ${run.error_message ?? "Unknown error"}`);
      }
      await loadStatus();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to trigger shared config sync.");
    } finally {
      setSyncing(false);
    }
  };

  return (
    <section className="card" aria-label="Shared Infrastructure Config Sync">
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: "0.75rem",
          flexWrap: "wrap",
        }}
      >
        <div>
          <h2 style={{ margin: 0 }}>Shared Infrastructure Config Sync</h2>
          <p style={{ margin: "0.25rem 0 0", opacity: 0.8, fontSize: "0.9rem" }}>
            Declarative fleet reconciliation for shared Download Clients, Indexers, Remote Path
            Mappings, and Notifications.
          </p>
        </div>
        {status?.enabled && (
          <button
            type="button"
            className="btn"
            disabled={syncing}
            onClick={() => void handleSyncNow()}
          >
            {syncing ? "Syncing..." : "Sync Now"}
          </button>
        )}
      </div>

      {banner && (
        <p role="status" style={{ color: "#16a34a", marginTop: "0.75rem" }}>
          {banner}
        </p>
      )}
      {error && (
        <p role="alert" style={{ color: "#dc2626", marginTop: "0.75rem" }}>
          {error}
        </p>
      )}

      {!status || !status.enabled ? (
        <p style={{ opacity: 0.75, marginTop: "0.75rem" }}>
          Shared declarative config sync is not configured on this instance. Set{" "}
          <code>HARVESTER_SHARED_CONFIG_SOURCE</code> to enable fleet reconciliation.
        </p>
      ) : (
        <div style={{ marginTop: "0.75rem" }}>
          <p style={{ margin: "0 0 0.5rem" }}>
            <strong>Source:</strong> <code>{status.source}</code> &middot;{" "}
            <strong>Interval:</strong> {status.interval_seconds}s &middot;{" "}
            <strong>Managed Resources:</strong> {status.bindings_count}
          </p>

          {status.last_run && (
            <p style={{ margin: "0 0 0.75rem", fontSize: "0.9rem" }}>
              <strong>Last Run ({status.last_run.trigger}):</strong> {status.last_run.status} (
              +{status.last_run.created_count} created, ~{status.last_run.updated_count} updated, =
              {status.last_run.unchanged_count} unchanged)
              {status.last_run.error_message ? ` — ${status.last_run.error_message}` : ""}
            </p>
          )}

          {status.bindings.length > 0 && (
            <table>
              <thead>
                <tr>
                  <th>Sync ID</th>
                  <th>Resource Type</th>
                  <th>Status</th>
                  <th>Locked Fields</th>
                </tr>
              </thead>
              <tbody>
                {status.bindings.map((b) => (
                  <tr key={b.binding_id}>
                    <td>
                      <code>{b.sync_id}</code>
                    </td>
                    <td>{b.resource_type}</td>
                    <td>{b.status}</td>
                    <td>{b.locked_fields.join(", ") || "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </section>
  );
}
