import { useMemo, useState } from "react";
import type { QualityProfile } from "../../api/client";
import {
  musicApi,
  type MusicArtistSummary,
  type MusicMetadataProfile,
  type MusicRootFolder,
} from "./api";

interface Props {
  artists: MusicArtistSummary[];
  qualityProfiles: QualityProfile[];
  metadataProfiles: MusicMetadataProfile[];
  rootFolders: MusicRootFolder[];
  onSelectArtist: (artistId: string) => void;
  onRefresh: () => void;
}

export function ArtistLibraryView({
  artists,
  qualityProfiles,
  metadataProfiles,
  rootFolders,
  onSelectArtist,
  onRefresh,
}: Props) {
  const [viewMode, setViewMode] = useState<"grid" | "table">("grid");
  const [search, setSearch] = useState("");
  const [monitoredFilter, setMonitoredFilter] = useState<"all" | "monitored" | "unmonitored">("all");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [bulkQualityId, setBulkQualityId] = useState("");
  const [bulkMetadataId, setBulkMetadataId] = useState("");
  const [bulkRootId, setBulkRootId] = useState("");
  const [bulkMoveFiles, setBulkMoveFiles] = useState(false);
  const [bulkStatus, setBulkStatus] = useState<string | null>(null);

  const filtered = useMemo(() => {
    return artists.filter((a) => {
      if (search.trim() && !a.name.toLowerCase().includes(search.trim().toLowerCase())) {
        return false;
      }
      if (monitoredFilter === "monitored" && !a.monitored) return false;
      if (monitoredFilter === "unmonitored" && a.monitored) return false;
      return true;
    });
  }, [artists, search, monitoredFilter]);

  function toggleSelect(id: string) {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }

  async function applyBulkEdit() {
    if (selectedIds.length === 0) return;
    setBulkStatus("Applying atomic bulk edit...");
    try {
      const res = await musicApi.bulkEditArtists({
        artist_ids: selectedIds,
        quality_profile_id: bulkQualityId || undefined,
        metadata_profile_id: bulkMetadataId || undefined,
        root_folder_id: bulkRootId || undefined,
        move_files: bulkMoveFiles,
      });
      setBulkStatus(
        `Updated ${res.updated_count} artist(s) (${res.reevaluated_album_count} unowned album(s) re-evaluated).`
      );
      setSelectedIds([]);
      onRefresh();
    } catch (err) {
      setBulkStatus(err instanceof Error ? err.message : "Bulk edit failed");
    }
  }

  async function applyBulkDelete() {
    if (selectedIds.length === 0) return;
    setBulkStatus("Deleting selected artists (files on disk preserved)...");
    try {
      const res = await musicApi.bulkDeleteArtists(selectedIds, false);
      setBulkStatus(`Removed ${res.deleted_count} artist(s) from tracking.`);
      setSelectedIds([]);
      onRefresh();
    } catch (err) {
      setBulkStatus(err instanceof Error ? err.message : "Bulk delete failed");
    }
  }

  return (
    <section aria-label="Artist Library">
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: "0.5rem",
          marginBottom: "0.75rem",
        }}
      >
        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
          <input
            type="text"
            aria-label="Filter Artists"
            placeholder="Filter artists..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <select
            aria-label="Monitoring Filter"
            value={monitoredFilter}
            onChange={(e) =>
              setMonitoredFilter(e.target.value as "all" | "monitored" | "unmonitored")
            }
          >
            <option value="all">All Artists</option>
            <option value="monitored">Monitored</option>
            <option value="unmonitored">Unmonitored</option>
          </select>
        </div>
        <div style={{ display: "flex", gap: "0.4rem" }}>
          <button type="button" onClick={() => setViewMode("grid")} aria-pressed={viewMode === "grid"}>
            Poster Grid
          </button>
          <button type="button" onClick={() => setViewMode("table")} aria-pressed={viewMode === "table"}>
            Table
          </button>
        </div>
      </div>

      {selectedIds.length > 0 && (
        <div
          data-testid="music-bulk-toolbar"
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: "0.5rem",
            alignItems: "center",
            padding: "0.6rem",
            marginBottom: "0.75rem",
            border: "1px solid #10b981",
            borderRadius: "6px",
          }}
        >
          <strong>{selectedIds.length} selected</strong>
          <select
            aria-label="Bulk Quality Profile"
            value={bulkQualityId}
            onChange={(e) => setBulkQualityId(e.target.value)}
          >
            <option value="">Quality Profile (unchanged)</option>
            {qualityProfiles.map((p) => (
              <option key={p.profile_id} value={p.profile_id}>
                {p.name}
              </option>
            ))}
          </select>
          <select
            aria-label="Bulk Metadata Profile"
            value={bulkMetadataId}
            onChange={(e) => setBulkMetadataId(e.target.value)}
          >
            <option value="">Metadata Profile (unchanged)</option>
            {metadataProfiles.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
          <select
            aria-label="Bulk Root Folder"
            value={bulkRootId}
            onChange={(e) => setBulkRootId(e.target.value)}
          >
            <option value="">Root Folder (unchanged)</option>
            {rootFolders.map((r) => (
              <option key={r.id} value={r.id}>
                {r.label || r.path}
              </option>
            ))}
          </select>
          <label style={{ display: "flex", alignItems: "center", gap: "0.25rem", fontSize: "0.85rem" }}>
            <input
              type="checkbox"
              checked={bulkMoveFiles}
              onChange={(e) => setBulkMoveFiles(e.target.checked)}
            />
            Move files on disk
          </label>
          <button type="button" onClick={() => void applyBulkEdit()}>
            Apply Bulk Edit
          </button>
          <button type="button" onClick={() => void applyBulkDelete()}>
            Bulk Delete
          </button>
        </div>
      )}

      {bulkStatus && <p style={{ fontSize: "0.85rem", color: "#10b981" }}>{bulkStatus}</p>}

      {filtered.length === 0 ? (
        <p style={{ opacity: 0.75 }}>
          No artists in your Music library yet. Use Add Artist or Library Import to begin.
        </p>
      ) : viewMode === "grid" ? (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))",
            gap: "0.75rem",
          }}
        >
          {filtered.map((a) => (
            <div
              key={a.id}
              style={{
                border: "1px solid #334155",
                borderRadius: "8px",
                padding: "0.75rem",
                display: "flex",
                flexDirection: "column",
                gap: "0.4rem",
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <input
                  type="checkbox"
                  aria-label={`Select ${a.name}`}
                  checked={selectedIds.includes(a.id)}
                  onChange={() => toggleSelect(a.id)}
                />
                <span style={{ fontSize: "0.75rem", color: a.monitored ? "#10b981" : "#94a3b8" }}>
                  {a.monitored ? "Monitored" : "Unmonitored"}
                </span>
              </div>
              <button
                type="button"
                onClick={() => onSelectArtist(a.id)}
                style={{
                  background: "none",
                  border: "none",
                  textAlign: "left",
                  padding: 0,
                  cursor: "pointer",
                  fontWeight: 700,
                  fontSize: "1rem",
                  color: "inherit",
                }}
              >
                {a.name}
              </button>
              <div style={{ fontSize: "0.8rem", opacity: 0.8 }}>
                Albums: {a.owned_album_count}/{a.album_count} · Tracks: {a.owned_track_count}/
                {a.total_track_count}
              </div>
              {a.is_local_unlinked && (
                <span style={{ fontSize: "0.75rem", color: "#f59e0b" }}>Local Tag-Derived</span>
              )}
            </div>
          ))}
        </div>
      ) : (
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead>
            <tr>
              <th style={{ textAlign: "left" }}>Select</th>
              <th style={{ textAlign: "left" }}>Artist</th>
              <th style={{ textAlign: "left" }}>Status</th>
              <th style={{ textAlign: "left" }}>Albums</th>
              <th style={{ textAlign: "left" }}>Tracks</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((a) => (
              <tr key={a.id}>
                <td>
                  <input
                    type="checkbox"
                    aria-label={`Select ${a.name}`}
                    checked={selectedIds.includes(a.id)}
                    onChange={() => toggleSelect(a.id)}
                  />
                </td>
                <td>
                  <button type="button" onClick={() => onSelectArtist(a.id)}>
                    {a.name}
                  </button>
                </td>
                <td>{a.monitored ? "Monitored" : "Unmonitored"}</td>
                <td>
                  {a.owned_album_count}/{a.album_count}
                </td>
                <td>
                  {a.owned_track_count}/{a.total_track_count}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
