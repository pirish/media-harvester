import { useState } from "react";
import type { QualityProfile } from "../../api/client";
import {
  booksApi,
  type BookMetadataProfile,
  type BookRootFolder,
  type LibraryImportScanResponse,
} from "./api";

interface Props {
  rootFolders: BookRootFolder[];
  qualityProfiles: QualityProfile[];
  metadataProfiles: BookMetadataProfile[];
  onImported: () => void;
}

export function LibraryImportView({
  rootFolders,
  qualityProfiles,
  metadataProfiles,
  onImported,
}: Props) {
  const [rootFolderId, setRootFolderId] = useState(rootFolders[0]?.id ?? "");
  const [qualityProfileId, setQualityProfileId] = useState(qualityProfiles[0]?.profile_id ?? "");
  const [metadataProfileId, setMetadataProfileId] = useState(metadataProfiles[0]?.id ?? "");
  const [allowLocalUnmatched, setAllowLocalUnmatched] = useState(false);
  const [scanResult, setScanResult] = useState<LibraryImportScanResponse | null>(null);
  const [selectedPaths, setSelectedPaths] = useState<string[]>([]);
  const [message, setMessage] = useState<string | null>(null);

  const handleScan = async () => {
    setMessage(null);
    const res = await booksApi.scanLibrary({ root_folder_id: rootFolderId || rootFolders[0]?.id });
    setScanResult(res);
    setSelectedPaths(
      res.candidates.filter((c) => c.match_status === "matched").map((c) => c.source_path),
    );
  };

  const handleCommit = async () => {
    if (!scanResult || !selectedPaths.length) return;
    const chosen = scanResult.candidates.filter((c) => selectedPaths.includes(c.source_path));
    const res = await booksApi.commitLibrary({
      root_folder_id: scanResult.root_folder_id || rootFolderId || rootFolders[0]?.id || "",
      quality_profile_id: qualityProfileId || undefined,
      metadata_profile_id: metadataProfileId || undefined,
      monitored: true,
      allow_local_unmatched: allowLocalUnmatched,
      items: chosen.map((c) => ({
        source_path: c.source_path,
        provider: c.proposed_provider,
        author_external_id: c.proposed_author_external_id,
        book_external_id: c.proposed_book_external_id,
        author_name: c.proposed_author_name || c.embedded_author,
        book_title: c.proposed_book_title || c.embedded_title,
        series_title: c.proposed_series_title,
        series_position: c.proposed_series_position,
        release_year: c.proposed_release_year,
        isbn13: c.proposed_isbn13 || c.embedded_isbn,
        language: c.proposed_language || "en",
        local_only: c.match_status === "unmatched",
      })),
    });
    setMessage(`Registered ${res.imported_count} book file(s) without modifying files on disk.`);
    onImported();
  };

  return (
    <section aria-label="Books Library Import Scanner">
      <h3>Two-Step Read-Only Existing eBook Library Scanner</h3>
      <p style={{ fontSize: "0.85rem", opacity: 0.8 }}>
        Step 1 inspects embedded EPUB/PDF/AZW3/MOBI/CBZ metadata strictly read-only without modifying
        files or writing sidecars. Step 2 registers confirmed matches cleanly.
      </p>

      <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.75rem" }}>
        <select value={rootFolderId} onChange={(e) => setRootFolderId(e.target.value)}>
          {rootFolders.map((rf) => (
            <option key={rf.id} value={rf.id}>
              {rf.label || rf.path}
            </option>
          ))}
        </select>
        <select value={qualityProfileId} onChange={(e) => setQualityProfileId(e.target.value)}>
          {qualityProfiles.map((qp) => (
            <option key={qp.profile_id} value={qp.profile_id}>
              {qp.name}
            </option>
          ))}
        </select>
        <select value={metadataProfileId} onChange={(e) => setMetadataProfileId(e.target.value)}>
          {metadataProfiles.map((mp) => (
            <option key={mp.id} value={mp.id}>
              {mp.name}
            </option>
          ))}
        </select>
        <label style={{ fontSize: "0.85rem" }}>
          <input
            type="checkbox"
            checked={allowLocalUnmatched}
            onChange={(e) => setAllowLocalUnmatched(e.target.checked)}
          />{" "}
          Allow Local Registration for Unmatched
        </label>
        <button type="button" onClick={() => void handleScan()}>
          Step 1: Scan Read-Only
        </button>
      </div>

      {message && <p style={{ color: "#10b981", fontSize: "0.85rem" }}>{message}</p>}

      {scanResult && (
        <div>
          <p style={{ fontSize: "0.85rem" }}>
            Found {scanResult.total_files} file(s): {scanResult.matched_count} matched,{" "}
            {scanResult.unmatched_count} unmatched, {scanResult.invalid_count} invalid.
          </p>
          <ul style={{ listStyle: "none", padding: 0, display: "grid", gap: "0.4rem" }}>
            {scanResult.candidates.map((c) => (
              <li
                key={c.source_path}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  padding: "0.5rem",
                  border: "1px solid #334155",
                  borderRadius: "6px",
                }}
              >
                <label style={{ display: "flex", gap: "0.4rem", alignItems: "center" }}>
                  <input
                    type="checkbox"
                    disabled={!c.valid || c.match_status === "already_tracked"}
                    checked={selectedPaths.includes(c.source_path)}
                    onChange={() =>
                      setSelectedPaths((prev) =>
                        prev.includes(c.source_path)
                          ? prev.filter((x) => x !== c.source_path)
                          : [...prev, c.source_path],
                      )
                    }
                  />
                  <span>
                    <strong>{c.proposed_book_title || c.embedded_title || c.relative_path}</strong>{" "}
                    ({c.format.toUpperCase()}) — {c.proposed_author_name || c.embedded_author || "Unknown"}
                  </span>
                </label>
                <span style={{ fontSize: "0.8rem" }}>{c.match_status}</span>
              </li>
            ))}
          </ul>
          <button
            type="button"
            disabled={selectedPaths.length === 0}
            onClick={() => void handleCommit()}
            style={{ marginTop: "0.5rem" }}
          >
            Step 2: Import Selected ({selectedPaths.length})
          </button>
        </div>
      )}
    </section>
  );
}
