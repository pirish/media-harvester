import { useState } from "react";
import {
  apiClient,
  type LibraryImportCandidate,
  type MinimumAvailability,
  type MoviesRootFolder,
  type QualityProfile,
} from "../../api/client";

interface LibraryImportViewProps {
  rootFolders: MoviesRootFolder[];
  profiles: QualityProfile[];
  onImported: () => Promise<void>;
}

export function LibraryImportView({
  rootFolders,
  profiles,
  onImported,
}: LibraryImportViewProps) {
  const [rootFolderId, setRootFolderId] = useState(rootFolders[0]?.root_folder_id ?? "");
  const [candidates, setCandidates] = useState<LibraryImportCandidate[]>([]);
  const [ignoredCount, setIgnoredCount] = useState(0);
  const [tmdbOverrides, setTmdbOverrides] = useState<Record<string, string>>({});
  const [selectedPaths, setSelectedPaths] = useState<string[]>([]);
  const [profileId, setProfileId] = useState(profiles[0]?.profile_id ?? "");
  const [minAvail, setMinAvail] = useState<MinimumAvailability>("released");
  const [monitored, setMonitored] = useState(true);
  const [busy, setBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const handleScan = async () => {
    setBusy(true);
    setStatusMsg(null);
    try {
      const res = await apiClient.scanMoviesLibraryImport({
        root_folder_id: rootFolderId || rootFolders[0]?.root_folder_id || null,
      });
      setCandidates(res.candidates);
      setIgnoredCount(res.ignored_count);
      const overrides: Record<string, string> = {};
      const autoSelected: string[] = [];
      for (const c of res.candidates) {
        if (c.matched_tmdb_id) {
          overrides[c.file_path] = String(c.matched_tmdb_id);
          if (!c.already_in_library) autoSelected.push(c.file_path);
        }
      }
      setTmdbOverrides(overrides);
      setSelectedPaths(autoSelected);
      setStatusMsg(
        `Scanned ${res.candidates.length} candidate(s) (${res.ignored_count} extras/samples ignored). No files or DB rows modified.`,
      );
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Library scan failed");
    } finally {
      setBusy(false);
    }
  };

  const handleCommit = async () => {
    const targetRoot = rootFolderId || rootFolders[0]?.root_folder_id;
    if (!targetRoot) return;
    const items = selectedPaths
      .map((fp) => ({
        file_path: fp,
        tmdb_id: Number(tmdbOverrides[fp] ?? 0),
      }))
      .filter((i) => Number.isInteger(i.tmdb_id) && i.tmdb_id > 0);
    if (!items.length) {
      setStatusMsg("Select at least one candidate with a valid TMDB ID.");
      return;
    }
    setBusy(true);
    setStatusMsg(null);
    try {
      const res = await apiClient.commitMoviesLibraryImport({
        root_folder_id: targetRoot,
        quality_profile_id: profileId || profiles[0]?.profile_id || null,
        minimum_availability: minAvail,
        monitored,
        items,
      });
      setStatusMsg(
        `Imported ${res.imported_count} movie(s) into database (${res.skipped_count} skipped). Files remain untouched on disk until Organize/Rename.`,
      );
      setCandidates([]);
      setSelectedPaths([]);
      await onImported();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Library import commit failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-label="Movies Library Import Scanner">
      <h3>Existing Library Import Scanner (Read-Only Preview)</h3>
      <p style={{ fontSize: "0.85rem", opacity: 0.85 }}>
        Step 1 scans a Movies Root Folder read-only and previews TMDB matches and probed codecs without touching disk or database. Step 2 commits selected items while leaving files in place.
      </p>

      <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "1rem", alignItems: "center" }}>
        <select
          aria-label="Scan root folder"
          value={rootFolderId}
          onChange={(e) => setRootFolderId(e.target.value)}
        >
          {rootFolders.map((rf) => (
            <option key={rf.root_folder_id} value={rf.root_folder_id}>
              {rf.label || rf.path}
            </option>
          ))}
        </select>
        <button type="button" disabled={busy || rootFolders.length === 0} onClick={() => void handleScan()}>
          {busy ? "Scanning..." : "Scan Root Folder"}
        </button>
      </div>

      {statusMsg && <p role="status">{statusMsg}</p>}

      {candidates.length > 0 && (
        <div>
          <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", marginBottom: "0.75rem", alignItems: "center" }}>
            <label>
              Batch Profile{" "}
              <select value={profileId} onChange={(e) => setProfileId(e.target.value)}>
                {profiles.map((p) => (
                  <option key={p.profile_id} value={p.profile_id}>{p.name}</option>
                ))}
              </select>
            </label>
            <label>
              Availability{" "}
              <select value={minAvail} onChange={(e) => setMinAvail(e.target.value as MinimumAvailability)}>
                <option value="announced">Announced</option>
                <option value="in_cinemas">In Cinemas</option>
                <option value="released">Released</option>
              </select>
            </label>
            <label>
              <input type="checkbox" checked={monitored} onChange={(e) => setMonitored(e.target.checked)} /> Monitored
            </label>
            <button type="button" disabled={busy} onClick={() => void handleCommit()}>
              Import Selected ({selectedPaths.length})
            </button>
            <small>Ignored extras/samples: {ignoredCount}</small>
          </div>

          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead>
              <tr>
                <th />
                <th>File</th>
                <th>Parsed Quality</th>
                <th>Matched Movie</th>
                <th>TMDB ID Override</th>
                <th>Confidence</th>
              </tr>
            </thead>
            <tbody>
              {candidates.map((c) => (
                <tr key={c.file_path}>
                  <td>
                    <input
                      type="checkbox"
                      aria-label={`Import ${c.relative_path}`}
                      disabled={c.already_in_library}
                      checked={selectedPaths.includes(c.file_path)}
                      onChange={() =>
                        setSelectedPaths((prev) =>
                          prev.includes(c.file_path)
                            ? prev.filter((x) => x !== c.file_path)
                            : [...prev, c.file_path],
                        )
                      }
                    />
                  </td>
                  <td>{c.relative_path}</td>
                  <td>{c.parsed_quality_title}</td>
                  <td>{c.matched_title ? `${c.matched_title} (${c.matched_year ?? "—"})` : "Unmatched"}</td>
                  <td>
                    <input
                      type="number"
                      aria-label={`TMDB ID for ${c.relative_path}`}
                      value={tmdbOverrides[c.file_path] ?? ""}
                      onChange={(e) =>
                        setTmdbOverrides((prev) => ({ ...prev, [c.file_path]: e.target.value }))
                      }
                      style={{ width: "90px" }}
                    />
                  </td>
                  <td>{c.already_in_library ? "Already in Library" : c.confidence}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
