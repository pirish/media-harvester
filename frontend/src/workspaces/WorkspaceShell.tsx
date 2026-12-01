import { type FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient, type WorkspaceDescriptor } from "../api/client";
import { DownloadActivityPanel } from "../components/DownloadActivityPanel";
import { ImportPipelinePanel } from "../components/ImportPipelinePanel";
import { InteractiveSearchPanel } from "../components/InteractiveSearchPanel";
import { QualityProfilesPanel } from "../components/QualityProfilesPanel";
import { SecretField } from "../components/SecretField";

interface WorkspaceShellProps {
  workspace: WorkspaceDescriptor;
  tagline: string;
  hierarchyHint: string;
  isAdmin?: boolean;
}

export function WorkspaceShell({
  workspace,
  tagline,
  hierarchyHint,
  isAdmin = true,
}: WorkspaceShellProps) {
  const queryClient = useQueryClient();
  const scope = workspace.settings_scope;

  const settingsQuery = useQuery({
    queryKey: ["settings", scope],
    queryFn: () => apiClient.fetchScopedSettings(scope),
  });

  const [rootFolder, setRootFolder] = useState("");
  const [clientCategory, setClientCategory] = useState("");
  const [providerKey, setProviderKey] = useState("");
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const existingRoot = settingsQuery.data?.find((s) => s.key === "root_folder")?.value;
  const existingCategory = settingsQuery.data?.find((s) => s.key === "client_category")?.value;
  const existingSecret = settingsQuery.data?.find((s) => s.key === "metadata_api_key");

  const saveMutation = useMutation({
    mutationFn: () =>
      apiClient.upsertScopedSettings(scope, [
        { key: "root_folder", value: rootFolder || existingRoot || "" },
        { key: "client_category", value: clientCategory || existingCategory || workspace.media_type },
        ...(providerKey
          ? [{ key: "metadata_api_key", value: providerKey, is_secret: true }]
          : []),
      ]),
    onSuccess: () => {
      setStatusMsg(`Saved isolated settings for ${scope}`);
      setProviderKey("");
      void queryClient.invalidateQueries({ queryKey: ["settings", scope] });
    },
    onError: (err: Error) => {
      setStatusMsg(`Failed to save: ${err.message}`);
    },
  });

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    saveMutation.mutate();
  };

  return (
    <section data-testid={`workspace-${workspace.media_type}`}>
      <div className="card">
        <h1>{workspace.display_name} Workspace</h1>
        <p>{tagline}</p>
        <small>
          Domain hierarchy: {hierarchyHint} &middot; Scope: <code>{scope}</code> &middot; Accent:{" "}
          <code>{workspace.accent_name}</code>
        </small>
      </div>

      <div className="card">
        <h2>{workspace.display_name} Isolated Settings</h2>
        <form onSubmit={handleSubmit} className="form-stack">
          <label className="form-stack">
            <span>Root Folder</span>
            <input
              className="input"
              placeholder={typeof existingRoot === "string" && existingRoot ? existingRoot : `/media/${workspace.media_type}`}
              value={rootFolder}
              onChange={(e) => setRootFolder(e.target.value)}
            />
          </label>
          <label className="form-stack">
            <span>Download Client Category</span>
            <input
              className="input"
              placeholder={typeof existingCategory === "string" && existingCategory ? existingCategory : workspace.media_type}
              value={clientCategory}
              onChange={(e) => setClientCategory(e.target.value)}
            />
          </label>
          <SecretField
            id={`${workspace.media_type}-secret`}
            label="Metadata Provider Secret"
            hasValue={Boolean(existingSecret?.has_value)}
            onChange={setProviderKey}
          />
          <div>
            <button type="submit" className="btn" disabled={saveMutation.isPending}>
              {saveMutation.isPending ? "Saving..." : `Save ${workspace.display_name} Settings`}
            </button>
          </div>
          {statusMsg ? <p role="status">{statusMsg}</p> : null}
        </form>
      </div>

      <InteractiveSearchPanel
        mediaType={workspace.media_type}
        displayName={workspace.display_name}
      />

      <DownloadActivityPanel
        mediaType={workspace.media_type}
        displayName={workspace.display_name}
      />

      <QualityProfilesPanel
        mediaType={workspace.media_type}
        displayName={workspace.display_name}
      />

      <ImportPipelinePanel
        mediaType={workspace.media_type}
        displayName={workspace.display_name}
        isAdmin={isAdmin}
      />
    </section>
  );
}
