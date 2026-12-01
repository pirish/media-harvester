import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  apiClient,
  ApiError,
  type BootstrapResponse,
  type ConnectionTestResponse,
  type MediaType,
  type PluginInstance,
} from "../api/client";
import { DynamicPluginForm } from "../components/DynamicPluginForm";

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
    mutationFn: (instanceId: string) => apiClient.testPluginInstance(instanceId),
    onSuccess: (res) => setFormBanner(`Test result: ${res.ok ? "OK" : "FAIL"} — ${res.message}`),
  });

  const resetCircuitMutation = useMutation({
    mutationFn: (instanceId: string) => apiClient.resetPluginCircuit(instanceId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["pluginInstances"] });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (instanceId: string) => apiClient.deletePluginInstance(instanceId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["pluginInstances"] });
    },
  });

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
            {(instancesQuery.data ?? []).map((inst) => (
              <tr key={inst.instance_id}>
                <td>{inst.display_name}</td>
                <td>
                  <code>{inst.plugin_id}</code>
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
                    onClick={() => savedTestMutation.mutate(inst.instance_id)}
                  >
                    Test
                  </button>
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
            ))}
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
