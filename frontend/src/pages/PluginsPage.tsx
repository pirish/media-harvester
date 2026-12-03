import { type FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  apiClient,
  ApiError,
  type BootstrapResponse,
  type ConnectionTestResponse,
  type DownloadClientSummary,
  type IndexerCapabilities,
  type IndexerSummary,
  type MediaType,
  type PluginInstance,
  type RemotePathMapping,
} from "../api/client";
import { DynamicPluginForm } from "../components/DynamicPluginForm";

function summarizeCapabilityModes(caps: IndexerCapabilities): string {
  const modes: string[] = [];
  if (caps.supports_search) modes.push("search");
  if (caps.supports_movie_search) modes.push("movie");
  if (caps.supports_tv_search) modes.push("tv");
  if (caps.supports_music_search) modes.push("music");
  if (caps.supports_book_search) modes.push("book");
  if (caps.supports_audio_search) modes.push("audio");
  return modes.join(", ") || "search";
}

export function PluginsPage({ bootstrap }: { bootstrap: BootstrapResponse }) {
  const queryClient = useQueryClient();
  const isAdmin = !bootstrap.rbac_enabled || bootstrap.principal.role === "admin";
  const canCreateAny = isAdmin || bootstrap.principal.role === "curator";
  const selectableMedia = isAdmin
    ? bootstrap.enabled_media_types
    : bootstrap.principal.allowed_media_types;

  const pluginsQuery = useQuery({
    queryKey: ["plugins"],
    queryFn: () => apiClient.fetchPlugins(),
  });
  const instancesQuery = useQuery({
    queryKey: ["pluginInstances"],
    queryFn: () => apiClient.fetchPluginInstances(),
  });
  const indexersQuery = useQuery({
    queryKey: ["indexers"],
    queryFn: async (): Promise<IndexerSummary[]> => {
      try {
        const res = await apiClient.fetchIndexers();
        return Array.isArray(res) ? res : [];
      } catch {
        return [];
      }
    },
  });
  const indexerMap = new Map<string, IndexerSummary>(
    (Array.isArray(indexersQuery.data) ? indexersQuery.data : []).map((item) => [
      item.instance_id,
      item,
    ]),
  );

  const downloadClientsQuery = useQuery({
    queryKey: ["downloadClients"],
    queryFn: async (): Promise<DownloadClientSummary[]> => {
      try {
        const res = await apiClient.fetchDownloadClients();
        return Array.isArray(res) ? res : [];
      } catch {
        return [];
      }
    },
  });
  const downloadClientMap = new Map<string, DownloadClientSummary>(
    (Array.isArray(downloadClientsQuery.data) ? downloadClientsQuery.data : []).map((item) => [
      item.instance_id,
      item,
    ]),
  );

  const remotePathMappingsQuery = useQuery({
    queryKey: ["remotePathMappings"],
    queryFn: async (): Promise<RemotePathMapping[]> => {
      try {
        const res = await apiClient.fetchRemotePathMappings();
        return Array.isArray(res) ? res : [];
      } catch {
        return [];
      }
    },
  });
  const remoteMappings = Array.isArray(remotePathMappingsQuery.data)
    ? remotePathMappingsQuery.data
    : [];

  const [rpmHost, setRpmHost] = useState("");
  const [rpmRemotePath, setRpmRemotePath] = useState("");
  const [rpmLocalPath, setRpmLocalPath] = useState("");
  const [rpmMessage, setRpmMessage] = useState<string | null>(null);

  const [selectedPluginId, setSelectedPluginId] = useState<string | null>(null);
  const [editingInstance, setEditingInstance] = useState<PluginInstance | null>(null);
  const [displayName, setDisplayName] = useState("");
  const [priority, setPriority] = useState(25);
  const [enabled, setEnabled] = useState(true);
  const [tagsText, setTagsText] = useState("");
  const [mediaTypes, setMediaTypes] = useState<MediaType[]>(
    isAdmin ? [] : selectableMedia.slice(0, 1),
  );
  const [timeoutOverride, setTimeoutOverride] = useState("");
  const [thresholdOverride, setThresholdOverride] = useState("");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const [formBanner, setFormBanner] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<ConnectionTestResponse | null>(null);

  const activePluginId = editingInstance?.plugin_id ?? selectedPluginId;
  const schemaQuery = useQuery({
    queryKey: ["pluginSchema", activePluginId],
    queryFn: () => apiClient.fetchPluginSchema(activePluginId!),
    enabled: Boolean(activePluginId),
  });

  const buildPolicy = () => {
    const t = timeoutOverride.trim() ? Number(timeoutOverride) : null;
    const f = thresholdOverride.trim() ? Number.parseInt(thresholdOverride, 10) : null;
    if (t === null && f === null) return null;
    return {
      timeout_seconds: t,
      circuit_failure_threshold: f,
    };
  };

  const openCreate = (pluginId: string) => {
    setEditingInstance(null);
    setSelectedPluginId(pluginId);
    setDisplayName(pluginId);
    setPriority(25);
    setEnabled(true);
    setTagsText("");
    setMediaTypes(isAdmin ? [] : selectableMedia.slice(0, 1));
    setTimeoutOverride("");
    setThresholdOverride("");
    setFieldErrors({});
    setFormBanner(null);
    setTestResult(null);
  };

  const openEdit = (inst: PluginInstance) => {
    setSelectedPluginId(inst.plugin_id);
    setEditingInstance(inst);
    setDisplayName(inst.display_name);
    setPriority(inst.priority);
    setEnabled(inst.enabled);
    setTagsText(inst.tags.join(", "));
    setMediaTypes(inst.media_types);
    setTimeoutOverride(
      inst.execution_policy?.timeout_seconds != null
        ? String(inst.execution_policy.timeout_seconds)
        : "",
    );
    setThresholdOverride(
      inst.execution_policy?.circuit_failure_threshold != null
        ? String(inst.execution_policy.circuit_failure_threshold)
        : "",
    );
    setFieldErrors({});
    setFormBanner(null);
    setTestResult(null);
  };

  const saveMutation = useMutation({
    mutationFn: async (settings: Record<string, unknown>) => {
      const tags = tagsText
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean);
      const execution_policy = buildPolicy();
      if (editingInstance) {
        return apiClient.updatePluginInstance(editingInstance.instance_id, {
          display_name: displayName,
          enabled,
          priority,
          media_types: mediaTypes,
          tags,
          settings,
          execution_policy,
        });
      }
      return apiClient.createPluginInstance({
        plugin_id: activePluginId!,
        display_name: displayName,
        enabled,
        priority,
        media_types: mediaTypes,
        tags,
        settings,
        execution_policy,
      });
    },
    onSuccess: () => {
      setFieldErrors({});
      setFormBanner("Plugin instance saved.");
      setSelectedPluginId(null);
      setEditingInstance(null);
      void queryClient.invalidateQueries({ queryKey: ["pluginInstances"] });
      void queryClient.invalidateQueries({ queryKey: ["indexers"] });
      void queryClient.invalidateQueries({ queryKey: ["downloadClients"] });
    },
    onError: (err: unknown) => {
      if (err instanceof ApiError && err.fieldErrors) {
        setFieldErrors(err.fieldErrors);
        setFormBanner(err.message);
      } else if (err instanceof Error) {
        setFormBanner(err.message);
      }
    },
  });

  const draftTestMutation = useMutation({
    mutationFn: (settings: Record<string, unknown>) =>
      apiClient.testPluginDraft(activePluginId!, {
        settings,
        instance_id: editingInstance?.instance_id ?? null,
        media_types: mediaTypes,
        execution_policy: buildPolicy(),
      }),
    onSuccess: (res) => {
      setFieldErrors({});
      setTestResult(res);
    },
    onError: (err: unknown) => {
      if (err instanceof ApiError && err.fieldErrors) {
        setFieldErrors(err.fieldErrors);
      }
      setTestResult({
        ok: false,
        message: err instanceof Error ? err.message : "Test failed",
        details: {},
        latency_ms: null,
      });
    },
  });

  const savedTestMutation = useMutation({
    mutationFn: (inst: PluginInstance) =>
      inst.category === "indexers"
        ? apiClient.testIndexer(inst.instance_id)
        : inst.category === "download_clients"
          ? apiClient.testDownloadClient(inst.instance_id)
          : apiClient.testPluginInstance(inst.instance_id),
    onSuccess: (res) => {
      setFormBanner(`Test result: ${res.ok ? "OK" : "FAIL"} — ${res.message}`);
      void queryClient.invalidateQueries({ queryKey: ["indexers"] });
      void queryClient.invalidateQueries({ queryKey: ["downloadClients"] });
    },
  });

  const refreshCapsMutation = useMutation({
    mutationFn: (instanceId: string) => apiClient.refreshIndexerCapabilities(instanceId),
    onSuccess: (caps) => {
      setFormBanner(
        `Capabilities refreshed: ${caps.categories.length} categories (${summarizeCapabilityModes(caps)}).`,
      );
      void queryClient.invalidateQueries({ queryKey: ["indexers"] });
    },
    onError: (err: unknown) => {
      setFormBanner(err instanceof Error ? `Refresh failed: ${err.message}` : "Refresh failed");
    },
  });

  const resetCircuitMutation = useMutation({
    mutationFn: (instanceId: string) => apiClient.resetPluginCircuit(instanceId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["pluginInstances"] });
      void queryClient.invalidateQueries({ queryKey: ["indexers"] });
      void queryClient.invalidateQueries({ queryKey: ["downloadClients"] });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (instanceId: string) => apiClient.deletePluginInstance(instanceId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["pluginInstances"] });
      void queryClient.invalidateQueries({ queryKey: ["indexers"] });
      void queryClient.invalidateQueries({ queryKey: ["downloadClients"] });
    },
  });

  const createRpmMutation = useMutation({
    mutationFn: () =>
      apiClient.createRemotePathMapping({
        host: rpmHost.trim(),
        remote_path: rpmRemotePath.trim(),
        local_path: rpmLocalPath.trim(),
      }),
    onSuccess: () => {
      setRpmHost("");
      setRpmRemotePath("");
      setRpmLocalPath("");
      setRpmMessage("Remote Path Mapping saved.");
      void queryClient.invalidateQueries({ queryKey: ["remotePathMappings"] });
    },
    onError: (err: unknown) => {
      setRpmMessage(err instanceof Error ? err.message : "Failed to save Remote Path Mapping.");
    },
  });

  const deleteRpmMutation = useMutation({
    mutationFn: (mappingId: string) => apiClient.deleteRemotePathMapping(mappingId),
    onSuccess: () => {
      setRpmMessage("Remote Path Mapping removed.");
      void queryClient.invalidateQueries({ queryKey: ["remotePathMappings"] });
    },
  });

  const handleRpmSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!rpmHost.trim() || !rpmRemotePath.trim() || !rpmLocalPath.trim()) {
      setRpmMessage("Host, remote path, and local path are required.");
      return;
    }
    createRpmMutation.mutate();
  };

  return (
    <section data-testid="plugins-page">
      <h1>Plugins &amp; Integrations</h1>
      {formBanner ? <p role="status">{formBanner}</p> : null}

      <div className="card">
        <h2>Configured Plugin Instances</h2>
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Plugin</th>
              <th>Priority</th>
              <th>Scope</th>
              <th>Status / Circuit</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {(instancesQuery.data ?? []).map((inst) => {
              const indexerInfo =
                inst.category === "indexers" ? indexerMap.get(inst.instance_id) : undefined;
              const downloadClientInfo =
                inst.category === "download_clients"
                  ? downloadClientMap.get(inst.instance_id)
                  : undefined;
              return (
                <tr key={inst.instance_id}>
                  <td>
                    <div>{inst.display_name}</div>
                    {downloadClientInfo ? (
                      <div
                        data-testid={`download-client-meta-${inst.instance_id}`}
                        style={{ fontSize: "0.82rem", marginTop: "0.25rem", opacity: 0.9 }}
                      >
                        <span className="badge badge-ok" style={{ marginRight: "0.35rem" }}>
                          {downloadClientInfo.protocol}
                        </span>
                        <span>Host: {downloadClientInfo.host || "—"}</span>
                        {" · "}
                        <span>
                          Categories:{" "}
                          {Object.entries(downloadClientInfo.categories_by_media_type ?? {})
                            .map(([mt, cat]) => `${mt}=${cat}`)
                            .join(", ") || "default"}
                        </span>
                        {" · "}
                        <span>
                          Cleanup:{" "}
                          {downloadClientInfo.remove_completed ? "completed:on" : "completed:off"}
                          {" / "}
                          {downloadClientInfo.remove_failed ? "failed:on" : "failed:off"}
                        </span>
                      </div>
                    ) : null}
                    {indexerInfo ? (
                      <div
                        data-testid={`indexer-meta-${inst.instance_id}`}
                        style={{ fontSize: "0.82rem", marginTop: "0.25rem", opacity: 0.9 }}
                      >
                        <span className="badge badge-ok" style={{ marginRight: "0.35rem" }}>
                          {indexerInfo.protocol}
                        </span>
                        <span>
                          Caps:{" "}
                          {indexerInfo.capabilities
                            ? `${indexerInfo.capabilities.categories.length} cats (${summarizeCapabilityModes(indexerInfo.capabilities)})`
                            : "Not cached"}
                        </span>
                        {" · "}
                        <span>
                          Quota: {indexerInfo.quota.queries_today}
                          {indexerInfo.quota.max_daily_queries != null
                            ? `/${indexerInfo.quota.max_daily_queries}`
                            : ""}{" "}
                          q, {indexerInfo.quota.grabs_today}
                          {indexerInfo.quota.max_daily_grabs != null
                            ? `/${indexerInfo.quota.max_daily_grabs}`
                            : ""}{" "}
                          grabs
                        </span>
                        {indexerInfo.sync_states.length > 0 ? (
                          <span>
                            {" · "}RSS:{" "}
                            {indexerInfo.sync_states
                              .map((s) => `${s.media_type} (${s.last_item_count})`)
                              .join(", ")}
                          </span>
                        ) : null}
                      </div>
                    ) : null}
                  </td>
                  <td>
                    <code>{inst.plugin_id}</code>
                    {inst.managed_by === "shared_sync" ? (
                      <div style={{ marginTop: "0.25rem" }}>
                        <span
                          className="badge badge-warning"
                          data-testid={`managed-sync-badge-${inst.instance_id}`}
                          title={
                            inst.locked_fields && inst.locked_fields.length > 0
                              ? `Locked fields: ${inst.locked_fields.join(", ")}`
                              : "Managed by Shared Sync"
                          }
                        >
                          Managed by Shared Sync
                        </span>
                      </div>
                    ) : null}
                  </td>
                  <td>{inst.priority}</td>
                  <td>{inst.media_types.length > 0 ? inst.media_types.join(", ") : "global"}</td>
                  <td>
                    <span
                      className={`badge ${
                        inst.status === "missing_plugin" || inst.health.circuit_state === "open"
                          ? "badge-error"
                          : inst.status === "disabled"
                            ? "badge-warning"
                            : "badge-ok"
                      }`}
                    >
                      {inst.status} / {inst.health.circuit_state}
                    </span>
                  </td>
                  <td style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => savedTestMutation.mutate(inst)}
                    >
                      Test
                    </button>
                    {inst.category === "indexers" ? (
                      <button
                        type="button"
                        className="btn btn-secondary"
                        disabled={refreshCapsMutation.isPending}
                        onClick={() => refreshCapsMutation.mutate(inst.instance_id)}
                      >
                        Refresh Capabilities
                      </button>
                    ) : null}
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => openEdit(inst)}
                    >
                      Edit
                    </button>
                    {inst.health.circuit_state !== "closed" ? (
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() => resetCircuitMutation.mutate(inst.instance_id)}
                      >
                        Reset Circuit
                      </button>
                    ) : null}
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => deleteMutation.mutate(inst.instance_id)}
                    >
                      Delete
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {activePluginId && schemaQuery.data ? (
        <div className="card" data-testid="plugin-config-drawer">
          <h2>
            {editingInstance ? `Edit ${editingInstance.display_name}` : `Configure ${activePluginId}`}
          </h2>
          <div className="form-stack" style={{ marginBottom: "1rem" }}>
            <label className="form-stack">
              <span>Display Name</span>
              <input
                className="input"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
              />
            </label>
            <label className="form-stack">
              <span>Priority (1 highest – 100 lowest)</span>
              <input
                type="number"
                min={1}
                max={100}
                className="input"
                value={priority}
                onChange={(e) => setPriority(Number.parseInt(e.target.value || "25", 10))}
              />
            </label>
            <label style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
              <input
                type="checkbox"
                checked={enabled}
                onChange={(e) => setEnabled(e.target.checked)}
              />
              <span>Enabled</span>
            </label>
            <label className="form-stack">
              <span>Tags (comma-separated)</span>
              <input
                className="input"
                value={tagsText}
                onChange={(e) => setTagsText(e.target.value)}
              />
            </label>
            <div>
              <small>Media Scope ({isAdmin ? "leave empty for global" : "select permitted domains"})</small>
              <div>
                {selectableMedia.map((mt) => (
                  <label key={mt} style={{ marginRight: "0.75rem" }}>
                    <input
                      type="checkbox"
                      checked={mediaTypes.includes(mt)}
                      onChange={(e) =>
                        setMediaTypes((prev) =>
                          e.target.checked ? [...prev, mt] : prev.filter((x) => x !== mt),
                        )
                      }
                    />{" "}
                    {mt}
                  </label>
                ))}
              </div>
            </div>
            <details>
              <summary>Advanced Execution Policy Overrides</summary>
              <div className="form-stack" style={{ marginTop: "0.5rem" }}>
                <label className="form-stack">
                  <span>Timeout Override (seconds)</span>
                  <input
                    type="number"
                    step="any"
                    className="input"
                    value={timeoutOverride}
                    onChange={(e) => setTimeoutOverride(e.target.value)}
                  />
                </label>
                <label className="form-stack">
                  <span>Circuit Failure Threshold</span>
                  <input
                    type="number"
                    min={1}
                    className="input"
                    value={thresholdOverride}
                    onChange={(e) => setThresholdOverride(e.target.value)}
                  />
                </label>
              </div>
            </details>
          </div>

          <DynamicPluginForm
            schema={schemaQuery.data}
            initialValues={editingInstance?.settings}
            secretFieldsSet={editingInstance?.secret_fields_set ?? []}
            fieldErrors={fieldErrors}
            submitting={saveMutation.isPending}
            testing={draftTestMutation.isPending}
            testResult={testResult}
            submitLabel={editingInstance ? "Update Instance" : "Create Instance"}
            onSubmit={(vals) => saveMutation.mutate(vals)}
            onTestConnection={(vals) => draftTestMutation.mutate(vals)}
          />
        </div>
      ) : null}

      <div className="card" data-testid="remote-path-mappings-card">
        <h2>Remote Path Mappings</h2>
        <p style={{ marginTop: 0, opacity: 0.85 }}>
          Translate external download client paths (Docker volumes, remote hosts) into local paths
          accessible by Media Harvester.
        </p>
        {rpmMessage ? <p role="status">{rpmMessage}</p> : null}
        {remoteMappings.length > 0 ? (
          <table>
            <thead>
              <tr>
                <th>Client Host</th>
                <th>Remote Path</th>
                <th>Local Path</th>
                {isAdmin ? <th>Action</th> : null}
              </tr>
            </thead>
            <tbody>
              {remoteMappings.map((mapping) => (
                <tr key={mapping.mapping_id}>
                  <td>
                    <code>{mapping.host}</code>
                  </td>
                  <td>
                    <code>{mapping.remote_path}</code>
                  </td>
                  <td>
                    <code>{mapping.local_path}</code>
                  </td>
                  {isAdmin ? (
                    <td>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() => deleteRpmMutation.mutate(mapping.mapping_id)}
                      >
                        Delete Mapping
                      </button>
                    </td>
                  ) : null}
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p>No Remote Path Mappings configured.</p>
        )}

        {isAdmin ? (
          <form onSubmit={handleRpmSubmit} className="form-stack" style={{ marginTop: "0.75rem" }}>
            <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap" }}>
              <label className="form-stack">
                <span>Client Host</span>
                <input
                  className="input"
                  placeholder="qbittorrent"
                  value={rpmHost}
                  onChange={(e) => setRpmHost(e.target.value)}
                />
              </label>
              <label className="form-stack">
                <span>Remote Path</span>
                <input
                  className="input"
                  placeholder="/downloads/"
                  value={rpmRemotePath}
                  onChange={(e) => setRpmRemotePath(e.target.value)}
                />
              </label>
              <label className="form-stack">
                <span>Local Path</span>
                <input
                  className="input"
                  placeholder="/mnt/nas/downloads/"
                  value={rpmLocalPath}
                  onChange={(e) => setRpmLocalPath(e.target.value)}
                />
              </label>
            </div>
            <div>
              <button type="submit" className="btn" disabled={createRpmMutation.isPending}>
                {createRpmMutation.isPending ? "Saving..." : "Add Path Mapping"}
              </button>
            </div>
          </form>
        ) : null}
      </div>

      <div className="card">
        <h2>Discovered Plugin Catalog</h2>
        <table>
          <thead>
            <tr>
              <th>Plugin</th>
              <th>Category</th>
              <th>Source</th>
              <th>Status</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {(pluginsQuery.data ?? []).map((plugin) => (
              <tr key={`${plugin.plugin_id}-${plugin.source}-${plugin.load_status}`}>
                <td>
                  <strong>{plugin.name}</strong> <small>({plugin.plugin_id} v{plugin.version})</small>
                </td>
                <td>{plugin.category}</td>
                <td>{plugin.source}</td>
                <td>
                  <span
                    className={`badge ${
                      plugin.load_status === "available" ? "badge-ok" : "badge-warning"
                    }`}
                  >
                    {plugin.load_status}
                  </span>
                </td>
                <td>
                  {plugin.load_status === "available" && canCreateAny ? (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => openCreate(plugin.plugin_id)}
                    >
                      Add Instance
                    </button>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
