import { type FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  apiClient,
  type ImportSettings,
  type LibraryRenamePreviewItem,
  type ManualImportCandidate,
  type MediaHistoryEvent,
  type MediaType,
  type NamingConfig,
  type NamingPreviewResponse,
} from "../api/client";

interface ImportPipelinePanelProps {
  mediaType: MediaType;
  displayName: string;
  isAdmin: boolean;
}

export function ImportPipelinePanel({
  mediaType,
  displayName,
  isAdmin,
}: ImportPipelinePanelProps) {
  const queryClient = useQueryClient();
  const [banner, setBanner] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Naming live preview state
  const [sampleTitle, setSampleTitle] = useState("Mission: Impossible / Part 1?");
  const [previewResult, setPreviewResult] = useState<NamingPreviewResponse | null>(null);

  // Admin-only Import Settings form state
  const [rootFolder, setRootFolder] = useState("");
  const [recycleBinPath, setRecycleBinPath] = useState("");
  const [minFreeSpaceMb, setMinFreeSpaceMb] = useState("");

  // Manual Import state
  const [scanPath, setScanPath] = useState("");
  const [scannedItems, setScannedItems] = useState<ManualImportCandidate[]>([]);

  // Library Rename state
  const [renamePreview, setRenamePreview] = useState<LibraryRenamePreviewItem[]>([]);

  const namingQuery = useQuery({
    queryKey: ["namingConfig", mediaType],
    queryFn: async (): Promise<NamingConfig | null> => {
      try {
        const res = await apiClient.fetchNamingConfig(mediaType);
        return res && typeof res.folder_format === "string" ? res : null;
      } catch {
        return null;
      }
    },
  });

  const importSettingsQuery = useQuery({
    queryKey: ["importSettings", mediaType],
    queryFn: async (): Promise<ImportSettings | null> => {
      try {
        const res = await apiClient.fetchImportSettings(mediaType);
        return res && typeof res.min_free_space_mb === "number" ? res : null;
      } catch {
        return null;
      }
    },
  });

  const historyQuery = useQuery({
    queryKey: ["mediaHistory", mediaType],
    queryFn: async (): Promise<MediaHistoryEvent[]> => {
      try {
        const res = await apiClient.fetchMediaHistory(mediaType);
        return Array.isArray(res) ? res : [];
      } catch {
        return [];
      }
    },
  });

  const previewNamingMutation = useMutation({
    mutationFn: () =>
      apiClient.previewNaming(mediaType, {
        title: sampleTitle.trim() || "Sample Release",
        year: 2024,
        quality_title: "Bluray-1080p",
        extension: ".mkv",
      }),
    onSuccess: (res) => {
      setErrorMsg(null);
      setPreviewResult(res);
    },
    onError: (err: unknown) => {
      setErrorMsg(err instanceof Error ? err.message : "Naming preview failed");
    },
  });

  const saveImportSettingsMutation = useMutation({
    mutationFn: () =>
      apiClient.updateImportSettings(mediaType, {
        ...(rootFolder.trim() ? { root_folder: rootFolder.trim() } : {}),
        ...(recycleBinPath.trim() ? { recycle_bin_path: recycleBinPath.trim() } : {}),
        ...(minFreeSpaceMb.trim()
          ? { min_free_space_mb: Number.parseInt(minFreeSpaceMb, 10) }
          : {}),
      }),
    onSuccess: () => {
      setErrorMsg(null);
      setBanner("Import Settings saved.");
      void queryClient.invalidateQueries({ queryKey: ["importSettings", mediaType] });
    },
    onError: (err: unknown) => {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save Import Settings");
    },
  });

  const scanMutation = useMutation({
    mutationFn: () => apiClient.scanManualImport(mediaType, scanPath.trim()),
    onSuccess: (items) => {
      setErrorMsg(null);
      setScannedItems(Array.isArray(items) ? items : []);
    },
    onError: (err: unknown) => {
      setErrorMsg(err instanceof Error ? err.message : "Manual Import scan failed");
    },
  });

  const executeManualMutation = useMutation({
    mutationFn: (cand: ManualImportCandidate) =>
      apiClient.executeManualImport(mediaType, {
        transfer_mode: "auto",
        items: [
          {
            source_path: cand.source_path,
            title: cand.suggested_title,
            year: cand.suggested_year,
            quality_id: cand.parsed_quality_id,
          },
        ],
      }),
    onSuccess: (res) => {
      setErrorMsg(null);
      setBanner(`Manual Import ${res.status}: ${res.imported_files.length} file(s) imported.`);
      void queryClient.invalidateQueries({ queryKey: ["mediaHistory", mediaType] });
    },
    onError: (err: unknown) => {
      setErrorMsg(err instanceof Error ? err.message : "Manual Import failed");
    },
  });

  const previewRenameMutation = useMutation({
    mutationFn: () => apiClient.previewLibraryRename(mediaType),
    onSuccess: (items) => {
      setErrorMsg(null);
      setRenamePreview(Array.isArray(items) ? items : []);
    },
  });

  const executeRenameMutation = useMutation({
    mutationFn: (ids: string[]) => apiClient.executeLibraryRename(mediaType, ids),
    onSuccess: (res) => {
      setErrorMsg(null);
      setBanner(`Library Rename complete: ${res.renamed_count} renamed, ${res.skipped_count} skipped.`);
      void queryClient.invalidateQueries({ queryKey: ["mediaHistory", mediaType] });
    },
  });

  const handleSaveImport = (e: FormEvent) => {
    e.preventDefault();
    saveImportSettingsMutation.mutate();
  };

  const history = Array.isArray(historyQuery.data) ? historyQuery.data : [];
  const cfg = importSettingsQuery.data;

  return (
    <div className="card" data-testid={`import-pipeline-${mediaType}`}>
      <h2>{displayName} Naming, Safe Import &amp; History</h2>
      {banner ? <p role="status">{banner}</p> : null}
      {errorMsg ? <p role="alert">{errorMsg}</p> : null}

      <h3>Naming Template &amp; Dry-Run Preview</h3>
      {namingQuery.data ? (
        <p style={{ fontSize: "0.85rem" }}>
          Folder: <code>{namingQuery.data.folder_format}</code> · File:{" "}
          <code>{namingQuery.data.file_format}</code>
        </p>
      ) : null}
      <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", alignItems: "center" }}>
        <input
          className="input"
          value={sampleTitle}
          onChange={(e) => setSampleTitle(e.target.value)}
          placeholder="Sample title for preview"
        />
        <button
          type="button"
          className="btn btn-secondary"
          disabled={previewNamingMutation.isPending}
          onClick={() => previewNamingMutation.mutate()}
        >
          Preview Naming
        </button>
      </div>
      {previewResult ? (
        <p data-testid="naming-preview-output" style={{ marginTop: "0.4rem" }}>
          Preview Path: <code>{previewResult.relative_path}</code>
        </p>
      ) : null}

      <h3 style={{ marginTop: "1rem" }}>Import Settings</h3>
      {cfg ? (
        <p style={{ fontSize: "0.85rem" }}>
          Root: <code>{cfg.root_folder || "(unset)"}</code> · Hardlinks:{" "}
          <strong>{cfg.use_hardlinks ? "On" : "Off"}</strong> · Free Space Buffer:{" "}
          <strong>{cfg.min_free_space_mb} MB</strong> · Recycle Bin:{" "}
          <code>{cfg.recycle_bin_path || "(disabled)"}</code>
        </p>
      ) : null}
      {isAdmin ? (
        <form onSubmit={handleSaveImport} className="form-stack">
          <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap" }}>
            <label className="form-stack">
              <span>Library Root Folder</span>
              <input
                className="input"
                placeholder={cfg?.root_folder || `/library/${mediaType}`}
                value={rootFolder}
                onChange={(e) => setRootFolder(e.target.value)}
              />
            </label>
            <label className="form-stack">
              <span>Recycle Bin Path</span>
              <input
                className="input"
                placeholder={cfg?.recycle_bin_path || "/recycle-bin"}
                value={recycleBinPath}
                onChange={(e) => setRecycleBinPath(e.target.value)}
              />
            </label>
            <label className="form-stack">
              <span>Min Free Space (MB)</span>
              <input
                type="number"
                min={0}
                className="input"
                placeholder={String(cfg?.min_free_space_mb ?? 500)}
                value={minFreeSpaceMb}
                onChange={(e) => setMinFreeSpaceMb(e.target.value)}
              />
            </label>
          </div>
          <div>
            <button
              type="submit"
              className="btn btn-secondary"
              disabled={saveImportSettingsMutation.isPending}
            >
              Save Import Settings
            </button>
          </div>
        </form>
      ) : (
        <p style={{ fontSize: "0.85rem", opacity: 0.85 }}>
          Import Settings are read-only for non-admin roles.
        </p>
      )}

      <h3 style={{ marginTop: "1rem" }}>Manual Import &amp; Library Rename</h3>
      <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", alignItems: "center" }}>
        <input
          className="input"
          placeholder="/downloads/completed/folder"
          value={scanPath}
          onChange={(e) => setScanPath(e.target.value)}
        />
        <button
          type="button"
          className="btn btn-secondary"
          disabled={!scanPath.trim() || scanMutation.isPending}
          onClick={() => scanMutation.mutate()}
        >
          Scan Folder
        </button>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={previewRenameMutation.isPending}
          onClick={() => previewRenameMutation.mutate()}
        >
          Preview Library Rename
        </button>
      </div>

      {scannedItems.length > 0 ? (
        <table style={{ marginTop: "0.5rem" }}>
          <thead>
            <tr>
              <th>File</th>
              <th>Classification</th>
              <th>Quality</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {scannedItems.map((item) => (
              <tr key={item.source_path}>
                <td>{item.file_name}</td>
                <td>{item.classification}</td>
                <td>{item.parsed_quality_title}</td>
                <td>
                  {item.classification === "media" ? (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => executeManualMutation.mutate(item)}
                    >
                      Import File
                    </button>
                  ) : (
                    <small>{item.warnings[0] || item.classification}</small>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}

      {renamePreview.length > 0 ? (
        <div style={{ marginTop: "0.5rem" }}>
          <button
            type="button"
            className="btn"
            onClick={() =>
              executeRenameMutation.mutate(
                renamePreview.filter((r) => r.will_change).map((r) => r.file_id),
              )
            }
          >
            Apply Rename ({renamePreview.filter((r) => r.will_change).length} changes)
          </button>
        </div>
      ) : null}

      <h3 style={{ marginTop: "1rem" }}>Media History</h3>
      {history.length > 0 ? (
        <table>
          <thead>
            <tr>
              <th>Event</th>
              <th>Release</th>
              <th>Quality</th>
              <th>Destination</th>
            </tr>
          </thead>
          <tbody>
            {history.map((evt) => (
              <tr key={evt.event_id}>
                <td>
                  <span className="badge badge-ok">{evt.event_type}</span>
                </td>
                <td>{evt.release_title}</td>
                <td>{evt.quality_id || "—"}</td>
                <td>
                  <code>{evt.destination_path || "—"}</code>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p>No history events recorded yet for {displayName}.</p>
      )}
    </div>
  );
}
