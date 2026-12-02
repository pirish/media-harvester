import { useCallback, useEffect, useState } from "react";
import type { QualityProfile } from "../../api/client";
import { AlbumDetailView } from "./AlbumDetailView";
import {
  musicApi,
  type MusicArtistDetail,
  type MusicMetadataProfile,
  type MusicOrganizePreviewResponse,
} from "./api";

interface Props {
  artistId: string;
  qualityProfiles: QualityProfile[];
  metadataProfiles: MusicMetadataProfile[];
  onBack: () => void;
  onDeleted: () => void;
}

export function ArtistDetailView({
  artistId,
  qualityProfiles,
  metadataProfiles,
  onBack,
  onDeleted,
}: Props) {
  const [artist, setArtist] = useState<MusicArtistDetail | null>(null);
  const [selectedAlbumId, setSelectedAlbumId] = useState<string | null>(null);
  const [organizePreview, setOrganizePreview] = useState<MusicOrganizePreviewResponse | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const detail = await musicApi.getArtist(artistId);
      setArtist(detail);
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Failed loading artist");
    }
  }, [artistId]);

  useEffect(() => {
    void load();
  }, [load]);

  if (selectedAlbumId) {
    return (
      <AlbumDetailView
        albumId={selectedAlbumId}
        onBack={() => {
          setSelectedAlbumId(null);
          void load();
        }}
      />
    );
  }

  if (!artist) {
    return <p>{message || "Loading artist discography..."}</p>;
  }

  async function handleRefresh() {
    setMessage("Refreshing artist discography from MusicBrainz...");
    const updated = await musicApi.refreshArtist(artistId);
    setArtist(updated);
    setMessage("Discography refreshed.");
  }

  async function handleSearchMissing() {
    setMessage("Searching indexers for monitored missing albums...");
    const res = await musicApi.searchArtist(artistId);
    setMessage(`Searched ${res.searched_albums} album(s), grabbed ${res.grabbed_count}.`);
  }

  async function handleMetadataProfileChange(newId: string) {
    const updated = await musicApi.updateArtist(artistId, { metadata_profile_id: newId });
    setArtist(updated);
    setMessage("Metadata Profile updated; existing unowned albums re-evaluated.");
  }

  async function handleQualityProfileChange(newId: string) {
    const updated = await musicApi.updateArtist(artistId, { quality_profile_id: newId });
    setArtist(updated);
    setMessage("Quality Profile updated.");
  }

  async function handlePreviewOrganize() {
    const preview = await musicApi.previewOrganize({ artist_id: artistId });
    setOrganizePreview(preview);
  }

  async function handleApplyOrganize() {
    const res = await musicApi.applyOrganize({ artist_id: artistId });
    setOrganizePreview(null);
    setMessage(`Renamed ${res.renamed_count} track file(s).`);
    await load();
  }

  async function handleDelete() {
    await musicApi.deleteArtist(artistId, false);
    onDeleted();
  }

  async function toggleAlbumMonitored(albumId: string, current: boolean) {
    await musicApi.updateAlbum(albumId, { monitored: !current });
    await load();
  }

  return (
    <section aria-label="Artist Detail">
      <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
        <div>
          <button type="button" onClick={onBack}>
            ← Back to Artists
          </button>
          <h3 style={{ margin: "0.5rem 0 0.2rem" }}>
            {artist.name}{" "}
            {artist.disambiguation ? <small>({artist.disambiguation})</small> : null}
          </h3>
          <div style={{ fontSize: "0.85rem", opacity: 0.8 }}>
            Path: <code>{artist.folder_path}</code>
          </div>
        </div>
        <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap", alignItems: "center" }}>
          <button type="button" onClick={() => void handleRefresh()}>
            Refresh Metadata
          </button>
          <button type="button" onClick={() => void handleSearchMissing()}>
            Search Missing
          </button>
          <button type="button" onClick={() => void handlePreviewOrganize()}>
            Organize / Rename
          </button>
          <button type="button" onClick={() => void handleDelete()}>
            Delete (Keep Files)
          </button>
        </div>
      </div>

      <div style={{ display: "flex", gap: "1rem", flexWrap: "wrap", margin: "0.75rem 0" }}>
        <label>
          Metadata Profile:{" "}
          <select
            value={artist.metadata_profile_id}
            onChange={(e) => void handleMetadataProfileChange(e.target.value)}
          >
            {metadataProfiles.map((mp) => (
              <option key={mp.id} value={mp.id}>
                {mp.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Quality Profile:{" "}
          <select
            value={artist.quality_profile_id}
            onChange={(e) => void handleQualityProfileChange(e.target.value)}
          >
            {qualityProfiles.map((qp) => (
              <option key={qp.profile_id} value={qp.profile_id}>
                {qp.name}
              </option>
            ))}
          </select>
        </label>
      </div>

      {message && <p style={{ color: "#10b981", fontSize: "0.85rem" }}>{message}</p>}

      {organizePreview && (
        <div
          style={{
            border: "1px solid #10b981",
            borderRadius: "6px",
            padding: "0.75rem",
            marginBottom: "1rem",
          }}
        >
          <h4>
            Organize / Rename Preview ({organizePreview.changed_count} of{" "}
            {organizePreview.total_files} changed)
          </h4>
          <ul>
            {organizePreview.items
              .filter((i) => i.changed)
              .slice(0, 20)
              .map((i) => (
                <li key={i.track_file_id} style={{ fontSize: "0.8rem" }}>
                  <code>{i.current_path}</code> → <code>{i.target_path}</code>
                </li>
              ))}
          </ul>
          <button type="button" onClick={() => void handleApplyOrganize()}>
            Apply Rename
          </button>{" "}
          <button type="button" onClick={() => setOrganizePreview(null)}>
            Cancel
          </button>
        </div>
      )}

      {Object.entries(artist.discography_groups).map(([groupName, groupAlbums]) => (
        <div key={groupName} style={{ marginTop: "1rem" }}>
          <h4 style={{ borderBottom: "1px solid #334155", paddingBottom: "0.25rem" }}>
            {groupName} ({groupAlbums.length})
          </h4>
          <div style={{ display: "grid", gap: "0.5rem" }}>
            {groupAlbums.map((alb) => (
              <div
                key={alb.id}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  padding: "0.5rem 0.75rem",
                  border: "1px solid #334155",
                  borderRadius: "6px",
                }}
              >
                <div>
                  <button
                    type="button"
                    onClick={() => setSelectedAlbumId(alb.id)}
                    style={{
                      background: "none",
                      border: "none",
                      padding: 0,
                      fontWeight: 600,
                      cursor: "pointer",
                      color: "inherit",
                    }}
                  >
                    {alb.title}
                  </button>{" "}
                  {alb.release_year ? <span>({alb.release_year})</span> : null}
                  <div style={{ fontSize: "0.8rem", opacity: 0.8 }}>
                    Status: {alb.status} · Tracks: {alb.owned_track_count}/{alb.total_track_count}
                    {alb.quality_summary ? ` · ${alb.quality_summary}` : ""}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => void toggleAlbumMonitored(alb.id, alb.monitored)}
                >
                  {alb.monitored ? "Monitored" : "Unmonitored"}
                </button>
              </div>
            ))}
          </div>
        </div>
      ))}
    </section>
  );
}
