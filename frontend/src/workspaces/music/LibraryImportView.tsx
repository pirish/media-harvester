import { useState } from "react";
import type { QualityProfile } from "../../api/client";
import {
  musicApi,
  type MusicLibraryScanAlbumItem,
  type MusicMetadataProfile,
  type MusicRootFolder,
} from "./api";

interface Props {
  rootFolders: MusicRootFolder[];
  qualityProfiles: QualityProfile[];
  metadataProfiles: MusicMetadataProfile[];
  onCommitted: () => void;
}

export function LibraryImportView({
  rootFolders,
  qualityProfiles,
  metadataProfiles,
  onCommitted,
}: Props) {
  const [rootFolderId, setRootFolderId] = useState(
    rootFolders.find((r) => r.is_default)?.id || rootFolders[0]?.id || ""
  );
  const [qualityProfileId, setQualityProfileId] = useState(
    qualityProfiles.find((p) => p.is_default)?.profile_id || qualityProfiles[0]?.profile_id || ""
  );
  const [metadataProfileId, setMetadataProfileId] = useState(
    metadataProfiles.find((p) => p.is_default)?.id || metadataProfiles[0]?.id || ""
  );
  const [items, setItems] = useState<MusicLibraryScanAlbumItem[]>([]);
  const [selectedPaths, setSelectedPaths] = useState<string[]>([]);
  const [localOptInPaths, setLocalOptInPaths] = useState<string[]>([]);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [scanning, setScanning] = useState(false);

  async function handleScan() {
    setScanning(true);
    setStatusMsg("Scanning Music Root Folder strictly read-only...");
    try {
      const res = await musicApi.scanLibrary({ root_folder_id: rootFolderId || undefined });
      setItems(res.items);
      setSelectedPaths(
        res.items.filter((i) => i.status === "matched").map((i) => i.folder_path)
      );
      setLocalOptInPaths([]);
      setStatusMsg(
        `Scanned ${res.total_folders_scanned} album folder(s): ${res.matched_count} matched, ${res.unmatched_count} unmatched, ${res.already_tracked_count} already tracked. Zero files were modified.`
      );
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Scan failed");
    } finally {
      setScanning(false);
    }
  }

  function togglePath(path: string) {
    setSelectedPaths((prev) =>
      prev.includes(path) ? prev.filter((p) => p !== path) : [...prev, path]
    );
  }

  function toggleLocalOptIn(path: string) {
    setLocalOptInPaths((prev) =>
      prev.includes(path) ? prev.filter((p) => p !== path) : [...prev, path]
    );
    setSelectedPaths((prev) => (prev.includes(path) ? prev : [...prev, path]));
  }

  async function handleCommit() {
    if (!rootFolderId || selectedPaths.length === 0) return;
    setStatusMsg("Registering confirmed albums (leaving files untouched on disk)...");
    const selections = items
      .filter((i) => selectedPaths.includes(i.folder_path))
      .map((i) => {
        const asLocal = localOptInPaths.includes(i.folder_path) || i.status === "unmatched";
        return {
          folder_path: i.folder_path,
          musicbrainz_artist_id: asLocal ? undefined : i.proposed_artist_mbid || undefined,
          musicbrainz_release_group_id: asLocal
            ? undefined
            : i.proposed_release_group_mbid || undefined,
          import_as_local: asLocal,
          artist_name: i.inferred_artist,
          album_title: i.inferred_album,
          is_various_artists: i.is_various_artists,
        };
      });

    try {
      const res = await musicApi.commitLibrary({
        root_folder_id: rootFolderId,
        quality_profile_id: qualityProfileId || undefined,
        metadata_profile_id: metadataProfileId || undefined,
        monitored: true,
        selections,
      });
      setStatusMsg(
        `Committed ${res.imported_albums} album(s) (${res.imported_track_files} track files, ${res.local_unlinked_albums} local tag-derived). Existing files on disk were not modified.`
      );
      onCommitted();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Commit failed");
    }
  }

  return (
    <section aria-label="Two-Step Read-Only Music Library Import">
      <h3 style={{ marginTop: 0 }}>Two-Step Read-Only Library Import Scanner</h3>
      <p style={{ fontSize: "0.85rem", opacity: 0.85 }}>
        Step 1 inspects embedded audio tags and directory structure strictly read-only. Step 2
        registers confirmed matches without touching files or tags on disk.
      </p>

      <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.75rem" }}>
        <select
          aria-label="Scan Root Folder"
          value={rootFolderId}
          onChange={(e) => setRootFolderId(e.target.value)}
        >
          {rootFolders.map((rf) => (
            <option key={rf.id} value={rf.id}>
              {rf.label || rf.path}
            </option>
          ))}
        </select>
        <select
          aria-label="Commit Quality Profile"
          value={qualityProfileId}
          onChange={(e) => setQualityProfileId(e.target.value)}
        >
          {qualityProfiles.map((qp) => (
            <option key={qp.profile_id} value={qp.profile_id}>
              {qp.name}
            </option>
          ))}
        </select>
        <select
          aria-label="Commit Metadata Profile"
          value={metadataProfileId}
          onChange={(e) => setMetadataProfileId(e.target.value)}
        >
          {metadataProfiles.map((mp) => (
            <option key={mp.id} value={mp.id}>
              {mp.name}
            </option>
          ))}
        </select>
        <button type="button" disabled={scanning} onClick={() => void handleScan()}>
          {scanning ? "Scanning..." : "Step 1: Read-Only Scan"}
        </button>
        <button
          type="button"
          disabled={selectedPaths.length === 0}
          onClick={() => void handleCommit()}
        >
          Step 2: Commit Selected ({selectedPaths.length})
        </button>
      </div>

      {statusMsg && <p style={{ color: "#10b981", fontSize: "0.85rem" }}>{statusMsg}</p>}

      <div style={{ display: "grid", gap: "0.5rem" }}>
        {items.map((item) => (
          <div
            key={item.folder_path}
            style={{
              padding: "0.6rem 0.75rem",
              border: "1px solid #334155",
              borderRadius: "6px",
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              gap: "0.5rem",
              flexWrap: "wrap",
            }}
          >
            <div>
              <label style={{ display: "flex", alignItems: "center", gap: "0.4rem" }}>
                <input
                  type="checkbox"
                  disabled={item.status === "already_tracked" || item.status === "unreadable"}
                  checked={selectedPaths.includes(item.folder_path)}
                  onChange={() => togglePath(item.folder_path)}
                />
                <strong>
                  {item.inferred_artist} — {item.inferred_album}
                </strong>
                <span style={{ fontSize: "0.8rem", opacity: 0.8 }}>
                  ({item.track_count} tracks, {item.disc_count} disc, {item.probed_quality_title})
                </span>
              </label>
              <div style={{ fontSize: "0.75rem", opacity: 0.75 }}>
                <code>{item.folder_path}</code> · Status: <strong>{item.status}</strong>
                {item.proposed_album_title
                  ? ` · MusicBrainz: ${item.proposed_artist_name} — ${item.proposed_album_title} (${Math.round(item.confidence * 100)}%)`
                  : ""}
              </div>
            </div>
            {item.status === "unmatched" && (
              <label style={{ fontSize: "0.8rem", display: "flex", alignItems: "center", gap: "0.3rem" }}>
                <input
                  type="checkbox"
                  checked={localOptInPaths.includes(item.folder_path)}
                  onChange={() => toggleLocalOptIn(item.folder_path)}
                />
                Import as Local Tag-Derived Album
              </label>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}
