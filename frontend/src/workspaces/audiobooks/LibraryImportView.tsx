import { useState } from "react";
import type { QualityProfile } from "../../api/client";
import {
  audiobooksApi,
  formatDurationSeconds,
  type AudiobookLibraryScanItem,
  type AudiobooksRootFolder,
} from "./api";

interface Props {
  rootFolders: AudiobooksRootFolder[];
  profiles: QualityProfile[];
  onCommitted: () => Promise<void>;
}

export function LibraryImportView({ rootFolders, profiles, onCommitted }: Props) {
  const [rootFolderId, setRootFolderId] = useState(rootFolders[0]?.id || "");
  const [qualityProfileId, setQualityProfileId] = useState(profiles[0]?.profile_id || "");
  const [monitored, setMonitored] = useState(true);
  const [candidates, setCandidates] = useState<AudiobookLibraryScanItem[]>([]);
  const [selectedKeys, setSelectedKeys] = useState<string[]>([]);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const runScan = async () => {
    if (!rootFolderId) return;
    setLoading(true);
    setStatusMsg(null);
    try {
      const res = await audiobooksApi.scanImport(rootFolderId);
      const list = Array.isArray(res.candidates) ? res.candidates : [];
      setCandidates(list);
      setSelectedKeys(list.map((c) => c.scan_key));
      setStatusMsg(`Previewed ${list.length} audiobook folder(s) read-only (zero disk changes).`);
    } finally {
      setLoading(false);
    }
  };

  const commitSelected = async () => {
    const chosen = candidates.filter((c) => selectedKeys.includes(c.scan_key));
    if (chosen.length === 0 || !rootFolderId) return;
    const res = await audiobooksApi.commitImport({
      root_folder_id: rootFolderId,
      quality_profile_id: qualityProfileId || null,
      monitored,
      items: chosen.map((c) => ({
        folder_path: c.folder_path,
        file_paths: c.files.map((f) => f.absolute_path),
        asin: c.proposed_match?.asin ?? null,
        title: c.proposed_match?.title ?? c.inferred_title,
        author_name: c.proposed_match?.authors[0] ?? c.inferred_author,
        narrators: c.proposed_match?.narrators ?? (c.inferred_narrator ? [c.inferred_narrator] : []),
        series_name: c.proposed_match?.series_name ?? c.inferred_series,
        series_position: c.proposed_match?.series_position ?? null,
        duration_minutes: c.proposed_match?.duration_minutes ?? null,
        is_abridged: c.proposed_match?.is_abridged ?? false,
      })),
    });
    setStatusMsg(`Imported ${res.imported_count} audiobook(s) into DB; skipped ${res.skipped_count}.`);
    setCandidates([]);
    setSelectedKeys([]);
    await onCommitted();
  };

  return (
    <section aria-label="Audiobooks Library Import Scanner">
      <h3>Existing Library Import Scanner (Read-Only)</h3>
      <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.75rem" }}>
        <select
          aria-label="Scan Root Folder"
          value={rootFolderId}
          onChange={(e) => setRootFolderId(e.target.value)}
        >
          <option value="">Select Audiobooks Root Folder...</option>
          {rootFolders.map((rf) => (
            <option key={rf.id} value={rf.id}>
              {rf.label || rf.path}
            </option>
          ))}
        </select>
        <button type="button" disabled={!rootFolderId || loading} onClick={() => void runScan()}>
          {loading ? "Scanning..." : "Scan Folder (Read-Only)"}
        </button>
        <select
          aria-label="Batch Quality Profile"
          value={qualityProfileId}
          onChange={(e) => setQualityProfileId(e.target.value)}
        >
          {profiles.map((p) => (
            <option key={p.profile_id} value={p.profile_id}>
              {p.name}
            </option>
          ))}
        </select>
        <label>
          <input
            type="checkbox"
            checked={monitored}
            onChange={(e) => setMonitored(e.target.checked)}
          />{" "}
          Monitor Imported
        </label>
        <button
          type="button"
          disabled={selectedKeys.length === 0}
          onClick={() => void commitSelected()}
        >
          Import Selected ({selectedKeys.length})
        </button>
      </div>

      {statusMsg && <p role="status">{statusMsg}</p>}

      {candidates.length > 0 && (
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead>
            <tr>
              <th align="left">Sel</th>
              <th align="left">Discovered Folder / Book</th>
              <th align="left">Files & Format</th>
              <th align="left">Aggregated Runtime</th>
              <th align="left">Proposed Match</th>
            </tr>
          </thead>
          <tbody>
            {candidates.map((c) => (
              <tr key={c.scan_key}>
                <td>
                  <input
                    type="checkbox"
                    checked={selectedKeys.includes(c.scan_key)}
                    onChange={() =>
                      setSelectedKeys((prev) =>
                        prev.includes(c.scan_key)
                          ? prev.filter((k) => k !== c.scan_key)
                          : [...prev, c.scan_key],
                      )
                    }
                  />
                </td>
                <td>
                  <strong>{c.inferred_title || c.relative_folder_path}</strong>
                  <div>
                    <small>{c.inferred_author || "Unknown Author"}</small>
                  </div>
                </td>
                <td>
                  {c.file_count} file(s) · {c.format}
                  {c.has_chapters ? ` (${c.chapter_count} ch)` : ""}
                </td>
                <td>{formatDurationSeconds(c.total_duration_seconds)}</td>
                <td>
                  {c.proposed_match
                    ? `${c.proposed_match.title} (${c.confidence})`
                    : `Manual (${c.confidence})`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
