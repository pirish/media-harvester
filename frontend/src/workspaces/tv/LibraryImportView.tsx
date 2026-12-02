import { useState } from "react";
import type { QualityProfile } from "../../api/client";
import {
  tvApi,
  type MonitoringPolicy,
  type TvLibraryScanResponse,
  type TvRootFolder,
} from "./api";

interface Props {
  rootFolders: TvRootFolder[];
  profiles: QualityProfile[];
  onImported: () => Promise<void>;
}

export function LibraryImportView({ rootFolders, profiles, onImported }: Props) {
  const [rootFolderId, setRootFolderId] = useState(rootFolders[0]?.id ?? "");
  const [customPath, setCustomPath] = useState("");
  const [scanResult, setScanResult] = useState<TvLibraryScanResponse | null>(null);
  const [selectedFolders, setSelectedFolders] = useState<string[]>([]);
  const [policy, setPolicy] = useState<MonitoringPolicy>("existing");
  const [profileId, setProfileId] = useState(profiles[0]?.profile_id ?? "");
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const runScan = async () => {
    setError(null);
    setStatusMsg(null);
    try {
      const res = await tvApi.scanLibrary(rootFolderId || undefined, customPath.trim() || undefined);
      setScanResult(res);
      setSelectedFolders(
        res.items.filter((i) => !i.already_tracked).map((i) => i.folder_path),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Scan failed");
    }
  };

  const commitSelected = async () => {
    if (!scanResult || selectedFolders.length === 0) return;
    setError(null);
    const chosen = scanResult.items.filter((i) => selectedFolders.includes(i.folder_path));
    const res = await tvApi.commitLibraryScan({
      root_folder_id: scanResult.root_folder_id,
      items: chosen.map((i) => ({
        folder_path: i.folder_path,
        tvdb_id: i.proposed_match?.tvdb_id ?? null,
        tmdb_id: i.proposed_match?.tmdb_id ?? null,
        title: i.proposed_match?.title ?? i.inferred_title,
        series_type: i.inferred_series_type,
        monitoring_policy: policy,
        season_folder: true,
        quality_profile_id: profileId || null,
      })),
    });
    setStatusMsg(
      `Imported ${res.imported_series} series (${res.linked_episode_files} existing episode file(s) linked untouched on disk).`,
    );
    await onImported();
  };

  return (
    <section aria-label="TV Library Import Scanner">
      <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.75rem" }}>
        <select value={rootFolderId} onChange={(e) => setRootFolderId(e.target.value)}>
          <option value="">Select TV Root Folder</option>
          {rootFolders.map((rf) => (
            <option key={rf.id} value={rf.id}>
              {rf.label || rf.path}
            </option>
          ))}
        </select>
        <input
          type="text"
          value={customPath}
          onChange={(e) => setCustomPath(e.target.value)}
          placeholder="Or custom folder path to scan read-only..."
          style={{ flex: "1 1 260px" }}
        />
        <button type="button" onClick={() => void runScan()}>
          Step 1: Read-Only Scan
        </button>
      </div>

      {statusMsg && (
        <p role="status" style={{ color: "#22d3ee" }}>
          {statusMsg}
        </p>
      )}
      {error && (
        <p role="alert" style={{ color: "#f87171" }}>
          {error}
        </p>
      )}

      {scanResult && (
        <div>
          <div
            style={{
              display: "flex",
              gap: "0.5rem",
              flexWrap: "wrap",
              alignItems: "center",
              marginBottom: "0.5rem",
            }}
          >
            <strong>
              Discovered {scanResult.total_folders} series folder(s) under{" "}
              {scanResult.root_folder_path}
            </strong>
            <select
              value={policy}
              onChange={(e) => setPolicy(e.target.value as MonitoringPolicy)}
            >
              <option value="existing">Monitor Existing</option>
              <option value="all">Monitor All</option>
              <option value="future">Monitor Future</option>
              <option value="none">Monitor None</option>
            </select>
            <select value={profileId} onChange={(e) => setProfileId(e.target.value)}>
              <option value="">Default Profile</option>
              {profiles.map((p) => (
                <option key={p.profile_id} value={p.profile_id}>
                  {p.name}
                </option>
              ))}
            </select>
            <button
              type="button"
              disabled={selectedFolders.length === 0}
              onClick={() => void commitSelected()}
            >
              Step 2: Import Selected ({selectedFolders.length})
            </button>
          </div>
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead>
              <tr>
                <th align="left">Import</th>
                <th align="left">Folder / Proposed Match</th>
                <th align="left">Type</th>
                <th align="left">Files</th>
                <th align="left">Seasons</th>
                <th align="left">Status</th>
              </tr>
            </thead>
            <tbody>
              {scanResult.items.map((item) => (
                <tr key={item.folder_path} style={{ borderTop: "1px solid #334155" }}>
                  <td>
                    <input
                      type="checkbox"
                      disabled={item.already_tracked}
                      checked={selectedFolders.includes(item.folder_path)}
                      onChange={() =>
                        setSelectedFolders((prev) =>
                          prev.includes(item.folder_path)
                            ? prev.filter((p) => p !== item.folder_path)
                            : [...prev, item.folder_path],
                        )
                      }
                    />
                  </td>
                  <td>
                    <strong>{item.proposed_match?.title ?? item.inferred_title}</strong>
                    <div style={{ fontSize: "0.8rem", opacity: 0.75 }}>{item.folder_path}</div>
                  </td>
                  <td>{item.inferred_series_type}</td>
                  <td>{item.episode_file_count}</td>
                  <td>{item.season_numbers_found.join(", ") || "—"}</td>
                  <td>{item.already_tracked ? "Already Tracked" : item.confidence}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
