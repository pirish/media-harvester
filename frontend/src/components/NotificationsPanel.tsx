import { useCallback, useEffect, useMemo, useState } from "react";
import type { ConnectionTestResponse, MediaType, PluginSchemaResponse } from "../api/client";
import {
  NotificationApiError,
  notificationsApi,
  type DeliveryStatus,
  type NotificationCatalogEntry,
  type NotificationDelivery,
  type NotificationTarget,
  type NotificationTrigger,
  type PathMapping,
} from "../api/notifications";
import { DynamicPluginForm } from "./DynamicPluginForm";

const TRIGGER_LABELS: Record<NotificationTrigger, string> = {
  on_grab: "On Grab",
  on_import: "On Import",
  on_upgrade: "On Upgrade",
  on_rename: "On Rename",
  on_delete: "On Delete",
  on_download_failed: "On Download Failed",
  on_manual_interaction_required: "On Manual Interaction Required",
  on_health_issue: "On Health Issue",
  on_health_restored: "On Health Restored",
};

export interface NotificationsPanelProps {
  mediaType?: MediaType;
  enabledMediaTypes?: MediaType[];
  isAdmin?: boolean;
  canMutate?: boolean;
}

export function NotificationsPanel({
  mediaType,
  enabledMediaTypes,
  isAdmin = true,
  canMutate = true,
}: NotificationsPanelProps) {
  const [catalog, setCatalog] = useState<NotificationCatalogEntry[]>([]);
  const [targets, setTargets] = useState<NotificationTarget[]>([]);
  const [deliveries, setDeliveries] = useState<NotificationDelivery[]>([]);
  const [domainFilter, setDomainFilter] = useState<"" | MediaType>("");
  const [statusFilter, setStatusFilter] = useState<"" | DeliveryStatus>("");
  const [loading, setLoading] = useState(true);
  const [statusBanner, setStatusBanner] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  // Add / Edit form state
  const [showForm, setShowForm] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [selectedPluginId, setSelectedPluginId] = useState<string>("");
  const [displayName, setDisplayName] = useState("");
  const [enabled, setEnabled] = useState(true);
  const [selectedMediaTypes, setSelectedMediaTypes] = useState<MediaType[]>(
    mediaType ? [mediaType] : [],
  );
  const [selectedTriggers, setSelectedTriggers] = useState<NotificationTrigger[]>([]);
  const [tagsInput, setTagsInput] = useState("");
  const [debounceSeconds, setDebounceSeconds] = useState<string>("5");
  const [pathMappings, setPathMappings] = useState<PathMapping[]>([]);
  const [initialSettings, setInitialSettings] = useState<Record<string, unknown>>({});
  const [secretFieldsSet, setSecretFieldsSet] = useState<string[]>([]);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const [submitting, setSubmitting] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<ConnectionTestResponse | null>(null);

  const scopeOptions = useMemo<MediaType[]>(() => {
    if (mediaType) return [mediaType];
    if (enabledMediaTypes && enabledMediaTypes.length > 0) return enabledMediaTypes;
    return [];
  }, [mediaType, enabledMediaTypes]);

  const effectiveMediaFilter: MediaType | undefined = mediaType ?? (domainFilter || undefined);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [cat, tgts, delivs] = await Promise.all([
        notificationsApi.listCatalog().catch(() => []),
        notificationsApi.listTargets(effectiveMediaFilter).catch(() => []),
        notificationsApi
          .listDeliveries({
            media_type: effectiveMediaFilter,
            status: statusFilter || undefined,
            limit: 50,
          })
          .catch(() => []),
      ]);
      setCatalog(Array.isArray(cat) ? cat : []);
      setTargets(Array.isArray(tgts) ? tgts : []);
      setDeliveries(Array.isArray(delivs) ? delivs : []);
    } finally {
      setLoading(false);
    }
  }, [effectiveMediaFilter, statusFilter]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const selectedCatalogEntry = useMemo(
    () => catalog.find((c) => c.plugin_id === selectedPluginId) ?? null,
    [catalog, selectedPluginId],
  );

  const dynamicSchema = useMemo<PluginSchemaResponse | null>(() => {
    if (!selectedCatalogEntry) return null;
    return {
      plugin_id: selectedCatalogEntry.plugin_id,
      category: "notifications",
      api_version: selectedCatalogEntry.api_version ?? 1,
      json_schema: selectedCatalogEntry.config_schema,
      ui_fields: selectedCatalogEntry.ui_fields,
    };
  }, [selectedCatalogEntry]);

  const startCreate = (pluginId?: string) => {
    const firstAvailable =
      (pluginId ? catalog.find((c) => c.plugin_id === pluginId) : null) ??
      catalog.find((c) => c.available) ??
      catalog[0] ??
      null;
    setEditingId(null);
    setSelectedPluginId(firstAvailable?.plugin_id ?? "");
    setDisplayName(firstAvailable ? firstAvailable.name : "");
    setEnabled(true);
    setSelectedMediaTypes(mediaType ? [mediaType] : []);
    setSelectedTriggers(firstAvailable ? [...firstAvailable.default_triggers] : []);
    setTagsInput("");
    setDebounceSeconds(String(firstAvailable?.default_debounce_seconds ?? 5));
    setPathMappings([]);
    setInitialSettings({});
    setSecretFieldsSet([]);
    setFieldErrors({});
    setTestResult(null);
    setErrorBanner(null);
    setShowForm(true);
  };

  const handleSelectPlugin = (pluginId: string) => {
    setSelectedPluginId(pluginId);
    const entry = catalog.find((c) => c.plugin_id === pluginId);
    if (entry && !editingId) {
      setDisplayName(entry.name);
      setSelectedTriggers([...entry.default_triggers]);
      setDebounceSeconds(String(entry.default_debounce_seconds));
      if (!entry.supports_path_mapping) {
        setPathMappings([]);
      }
      setInitialSettings({});
      setSecretFieldsSet([]);
      setFieldErrors({});
      setTestResult(null);
    }
  };

  const startEdit = (target: NotificationTarget) => {
    setEditingId(target.instance_id);
    setSelectedPluginId(target.plugin_id);
    setDisplayName(target.display_name);
    setEnabled(target.enabled);
    setSelectedMediaTypes(target.media_types);
    setSelectedTriggers([...target.triggers]);
    setTagsInput(target.tags.join(", "));
    setDebounceSeconds(String(target.debounce_seconds));
    setPathMappings(target.path_mappings.map((m) => ({ ...m })));
    setInitialSettings({ ...target.settings });
    setSecretFieldsSet([...target.secret_fields_set]);
    setFieldErrors({});
    setTestResult(null);
    setErrorBanner(null);
    setShowForm(true);
  };

  const parsedTags = () =>
    tagsInput
      .split(",")
      .map((t) => t.trim())
      .filter(Boolean);

  const cleanedMappings = () =>
    pathMappings
      .map((m) => ({
        from_prefix: m.from_prefix.trim(),
        to_prefix: m.to_prefix.trim(),
      }))
      .filter((m) => m.from_prefix.length > 0 && m.to_prefix.length > 0);

  const handleDraftTest = async (settingsValues: Record<string, unknown>) => {
    if (!selectedPluginId) return;
    setTesting(true);
    setErrorBanner(null);
    setTestResult(null);
    try {
      const res = await notificationsApi.testDraft({
        plugin_id: selectedPluginId,
        settings: settingsValues,
        path_mappings: cleanedMappings(),
        existing_instance_id: editingId,
        media_types: mediaType ? [mediaType] : selectedMediaTypes,
      });
      setTestResult(res);
    } catch (err) {
      if (err instanceof NotificationApiError) {
        setFieldErrors(err.fieldErrors);
        setTestResult({ ok: false, message: err.message, details: {}, latency_ms: null });
      } else {
        setTestResult({
          ok: false,
          message: err instanceof Error ? err.message : "Draft test failed",
          details: {},
          latency_ms: null,
        });
      }
    } finally {
      setTesting(false);
    }
  };

  const handleSave = async (settingsValues: Record<string, unknown>) => {
    if (!selectedPluginId) return;
    setSubmitting(true);
    setErrorBanner(null);
    setFieldErrors({});
    try {
      const debounceNum = Number.parseFloat(debounceSeconds);
      const safeDebounce = Number.isFinite(debounceNum) && debounceNum >= 0 ? debounceNum : 5;
      const scope = mediaType ? [mediaType] : selectedMediaTypes;

      if (editingId) {
        await notificationsApi.updateTarget(editingId, {
          display_name: displayName.trim() || selectedCatalogEntry?.name || selectedPluginId,
          enabled,
          media_types: scope,
          triggers: selectedTriggers,
          tags: parsedTags(),
          path_mappings: cleanedMappings(),
          debounce_seconds: safeDebounce,
          settings: settingsValues,
        });
        setStatusBanner(`Updated notification target "${displayName.trim()}".`);
      } else {
        await notificationsApi.createTarget({
          plugin_id: selectedPluginId,
          display_name: displayName.trim() || selectedCatalogEntry?.name || selectedPluginId,
          enabled,
          media_types: scope,
          triggers: selectedTriggers,
          tags: parsedTags(),
          path_mappings: cleanedMappings(),
          debounce_seconds: safeDebounce,
          settings: settingsValues,
        });
        setStatusBanner(`Created notification target "${displayName.trim()}".`);
      }
      setShowForm(false);
      setEditingId(null);
      await loadAll();
    } catch (err) {
      if (err instanceof NotificationApiError) {
        setFieldErrors(err.fieldErrors);
        setErrorBanner(err.message);
      } else {
        setErrorBanner(err instanceof Error ? err.message : "Failed to save notification target.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleTestSaved = async (target: NotificationTarget) => {
    setErrorBanner(null);
    setStatusBanner(null);
    try {
      const res = await notificationsApi.testSaved(target.instance_id);
      if (res.ok) {
        setStatusBanner(
          `Test passed for "${target.display_name}": ${res.message}${
            res.latency_ms !== null ? ` (${res.latency_ms} ms)` : ""
          }`,
        );
      } else {
        setErrorBanner(`Test failed for "${target.display_name}": ${res.message}`);
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Test request failed.");
    }
  };

  const handleDelete = async (target: NotificationTarget) => {
    setErrorBanner(null);
    try {
      await notificationsApi.deleteTarget(target.instance_id);
      setStatusBanner(`Deleted notification target "${target.display_name}".`);
      await loadAll();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to delete target.");
    }
  };

  const handleRetryDelivery = async (delivery: NotificationDelivery) => {
    setErrorBanner(null);
    try {
      const updated = await notificationsApi.retryDelivery(delivery.delivery_id);
      setStatusBanner(
        `Retried delivery for "${delivery.target_name}": status is now "${updated.status}".`,
      );
      await loadAll();
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to retry delivery.");
    }
  };

  const toggleTrigger = (trigger: NotificationTrigger) => {
    setSelectedTriggers((prev) =>
      prev.includes(trigger) ? prev.filter((t) => t !== trigger) : [...prev, trigger],
    );
  };

  const toggleMediaScope = (mt: MediaType) => {
    setSelectedMediaTypes((prev) =>
      prev.includes(mt) ? prev.filter((x) => x !== mt) : [...prev, mt],
    );
  };

  const heading = mediaType
    ? `Notifications & Media Server Hooks (${mediaType})`
    : "Notifications & Media Server Refresh Hooks";

  return (
    <section className="card" aria-label={heading}>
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
          <h2 style={{ margin: 0 }}>{heading}</h2>
          <p style={{ margin: "0.25rem 0 0", opacity: 0.8, fontSize: "0.9rem" }}>
            Configure read-only media server scan triggers, webhooks, messaging alerts, and inspect
            persisted delivery history.
          </p>
        </div>
        {canMutate && (
          <button
            type="button"
            className="btn"
            onClick={() => (showForm ? setShowForm(false) : startCreate())}
          >
            {showForm ? "Cancel" : "Add Notification Target"}
          </button>
        )}
      </div>

      {statusBanner && (
        <p role="status" style={{ color: "#16a34a", marginTop: "0.75rem" }}>
          {statusBanner}
        </p>
      )}
      {errorBanner && (
        <p role="alert" style={{ color: "#dc2626", marginTop: "0.75rem" }}>
          {errorBanner}
        </p>
      )}

      {showForm && (
        <div
          style={{
            border: "1px solid #334155",
            borderRadius: "8px",
            padding: "1rem",
            marginTop: "1rem",
          }}
        >
          <h3 style={{ marginTop: 0 }}>
            {editingId ? "Edit Notification Target" : "New Notification Target"}
          </h3>

          <div className="form-stack" style={{ marginBottom: "1rem" }}>
            <label className="form-stack">
              <span>Notification Plugin</span>
              <select
                className="input"
                aria-label="Notification Plugin"
                value={selectedPluginId}
                disabled={Boolean(editingId)}
                onChange={(e) => handleSelectPlugin(e.target.value)}
              >
                {catalog.map((entry) => (
                  <option
                    key={entry.plugin_id}
                    value={entry.plugin_id}
                    disabled={!entry.available && !editingId}
                  >
                    {entry.name} ({entry.source})
                    {!entry.available ? " — Disabled" : ""}
                  </option>
                ))}
              </select>
            </label>

            {selectedCatalogEntry?.unavailable_reason && (
              <p role="note" style={{ color: "#d97706", margin: 0, fontSize: "0.85rem" }}>
                {selectedCatalogEntry.unavailable_reason}
              </p>
            )}

            <label className="form-stack">
              <span>Display Name</span>
              <input
                className="input"
                aria-label="Target Display Name"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="e.g. Living Room Plex"
                required
              />
            </label>

            <label style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
              <input
                type="checkbox"
                checked={enabled}
                onChange={(e) => setEnabled(e.target.checked)}
              />
              <span>Enabled</span>
            </label>

            {!mediaType && scopeOptions.length > 0 && (
              <fieldset style={{ border: "1px solid #334155", borderRadius: "6px", padding: "0.6rem" }}>
                <legend>Media Domains (leave all unchecked for All Enabled Domains)</legend>
                <div style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem" }}>
                  {scopeOptions.map((mt) => (
                    <label key={mt} style={{ display: "flex", alignItems: "center", gap: "0.3rem" }}>
                      <input
                        type="checkbox"
                        checked={selectedMediaTypes.includes(mt)}
                        onChange={() => toggleMediaScope(mt)}
                      />
                      <span>{mt}</span>
                    </label>
                  ))}
                </div>
              </fieldset>
            )}

            {selectedCatalogEntry && (
              <fieldset style={{ border: "1px solid #334155", borderRadius: "6px", padding: "0.6rem" }}>
                <legend>Event Triggers</legend>
                <div style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem" }}>
                  {selectedCatalogEntry.supported_triggers.map((trig) => (
                    <label
                      key={trig}
                      style={{ display: "flex", alignItems: "center", gap: "0.3rem" }}
                    >
                      <input
                        type="checkbox"
                        checked={selectedTriggers.includes(trig)}
                        onChange={() => toggleTrigger(trig)}
                      />
                      <span>{TRIGGER_LABELS[trig] ?? trig}</span>
                    </label>
                  ))}
                </div>
              </fieldset>
            )}

            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.75rem" }}>
              <label className="form-stack">
                <span>Tag Filters (comma-separated, optional)</span>
                <input
                  className="input"
                  aria-label="Tag Filters"
                  value={tagsInput}
                  onChange={(e) => setTagsInput(e.target.value)}
                  placeholder="4k, kids, anime"
                />
              </label>

              <label className="form-stack">
                <span>Burst Debounce Window (seconds)</span>
                <input
                  className="input"
                  type="number"
                  min={0}
                  max={300}
                  step="0.5"
                  aria-label="Burst Debounce Window"
                  value={debounceSeconds}
                  onChange={(e) => setDebounceSeconds(e.target.value)}
                />
              </label>
            </div>

            {selectedCatalogEntry?.supports_path_mapping && (
              <fieldset style={{ border: "1px solid #334155", borderRadius: "6px", padding: "0.6rem" }}>
                <legend>Remote Path Mappings (Harvester Path -&gt; Media Server Path)</legend>
                {pathMappings.map((pm, idx) => (
                  <div
                    key={idx}
                    style={{
                      display: "grid",
                      gridTemplateColumns: "1fr 1fr auto",
                      gap: "0.5rem",
                      marginBottom: "0.5rem",
                    }}
                  >
                    <input
                      className="input"
                      placeholder="/data/media/movies"
                      aria-label={`From Prefix ${idx + 1}`}
                      value={pm.from_prefix}
                      onChange={(e) =>
                        setPathMappings((prev) =>
                          prev.map((row, i) =>
                            i === idx ? { ...row, from_prefix: e.target.value } : row,
                          ),
                        )
                      }
                    />
                    <input
                      className="input"
                      placeholder="/movies"
                      aria-label={`To Prefix ${idx + 1}`}
                      value={pm.to_prefix}
                      onChange={(e) =>
                        setPathMappings((prev) =>
                          prev.map((row, i) =>
                            i === idx ? { ...row, to_prefix: e.target.value } : row,
                          ),
                        )
                      }
                    />
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() =>
                        setPathMappings((prev) => prev.filter((_, i) => i !== idx))
                      }
                    >
                      Remove
                    </button>
                  </div>
                ))}
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() =>
                    setPathMappings((prev) => [...prev, { from_prefix: "", to_prefix: "" }])
                  }
                >
                  Add Path Mapping
                </button>
              </fieldset>
            )}
          </div>

          {dynamicSchema && (
            <DynamicPluginForm
              schema={dynamicSchema}
              initialValues={initialSettings}
              secretFieldsSet={secretFieldsSet}
              fieldErrors={fieldErrors}
              submitting={submitting}
              testing={testing}
              testResult={testResult}
              submitLabel={editingId ? "Update Target" : "Save Target"}
              onTestConnection={handleDraftTest}
              onSubmit={handleSave}
            />
          )}
        </div>
      )}

      <div style={{ marginTop: "1rem" }}>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: "0.5rem",
            marginBottom: "0.5rem",
          }}
        >
          <h3 style={{ margin: 0 }}>Configured Targets ({targets.length})</h3>
          {!mediaType && scopeOptions.length > 0 && (
            <select
              className="input"
              aria-label="Filter Targets by Media Domain"
              value={domainFilter}
              onChange={(e) => setDomainFilter(e.target.value as "" | MediaType)}
            >
              <option value="">All Enabled Domains</option>
              {scopeOptions.map((mt) => (
                <option key={mt} value={mt}>
                  {mt}
                </option>
              ))}
            </select>
          )}
        </div>
        {loading ? (
          <p>Loading notification targets...</p>
        ) : targets.length === 0 ? (
          <p style={{ opacity: 0.75 }}>No notification targets configured yet.</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Plugin</th>
                <th>Scope</th>
                <th>Triggers</th>
                <th>Debounce</th>
                <th>Health</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {targets.map((t) => {
                const canEditRow = canMutate && (isAdmin || !t.requires_admin);
                return (
                  <tr key={t.instance_id}>
                    <td>
                      <strong>{t.display_name}</strong>
                      {!t.enabled && <span style={{ marginLeft: "0.4rem", opacity: 0.7 }}>(disabled)</span>}
                    </td>
                    <td>{t.plugin_name}</td>
                    <td>{t.media_types.length > 0 ? t.media_types.join(", ") : "All enabled"}</td>
                    <td>{t.triggers.length}</td>
                    <td>{t.debounce_seconds}s</td>
                    <td>
                      <span>{t.circuit_state}</span>
                      {t.last_error && (
                        <div style={{ fontSize: "0.78rem", color: "#dc2626" }}>{t.last_error}</div>
                      )}
                    </td>
                    <td style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap" }}>
                      {canEditRow && (
                        <>
                          <button
                            type="button"
                            className="btn btn-secondary"
                            onClick={() => void handleTestSaved(t)}
                          >
                            Test
                          </button>
                          <button
                            type="button"
                            className="btn btn-secondary"
                            onClick={() => startEdit(t)}
                          >
                            Edit
                          </button>
                          <button
                            type="button"
                            className="btn btn-secondary"
                            onClick={() => void handleDelete(t)}
                          >
                            Delete
                          </button>
                        </>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      <div style={{ marginTop: "1.5rem" }}>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: "0.5rem",
            marginBottom: "0.5rem",
          }}
        >
          <h3 style={{ margin: 0 }}>Delivery History ({deliveries.length})</h3>
          <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
            <select
              className="input"
              aria-label="Filter Delivery Status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as "" | DeliveryStatus)}
            >
              <option value="">All Statuses</option>
              <option value="delivered">Delivered</option>
              <option value="retrying">Retrying</option>
              <option value="failed">Failed</option>
              <option value="pending">Pending</option>
            </select>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => void loadAll()}
            >
              Refresh
            </button>
          </div>
        </div>

        {deliveries.length === 0 ? (
          <p style={{ opacity: 0.75 }}>No notification deliveries recorded yet.</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Target</th>
                <th>Trigger</th>
                <th>Domain</th>
                <th>Items</th>
                <th>Status</th>
                <th>Attempts</th>
                <th>Latency</th>
                <th>Error</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {deliveries.map((d) => (
                <tr key={d.delivery_id}>
                  <td>{d.target_name}</td>
                  <td>
                    <code>{d.trigger}</code>
                  </td>
                  <td>{d.media_type}</td>
                  <td>{d.coalesced_count}</td>
                  <td>{d.status}</td>
                  <td>
                    {d.attempt_count}/{d.max_attempts}
                  </td>
                  <td>{d.latency_ms !== null ? `${d.latency_ms} ms` : "-"}</td>
                  <td style={{ color: "#dc2626", fontSize: "0.82rem" }}>
                    {d.error_message ?? "-"}
                  </td>
                  <td>
                    {canMutate && (d.status === "failed" || d.status === "retrying") && (
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() => void handleRetryDelivery(d)}
                      >
                        Retry
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}
