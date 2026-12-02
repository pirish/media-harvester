import { useCallback, useEffect, useState } from "react";
import { musicApi, type MusicAlbumDetail, type MusicSearchCandidate } from "./api";

interface Props {
  albumId: string;
  onBack: () => void;
}

function formatDuration(ms: number): string {
  const totalSec = Math.floor(ms / 1000);
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  return `${mins}:${secs.toString().padStart(2, "0")}`;
}

export function AlbumDetailView({ albumId, onBack }: Props) {
  const [album, setAlbum] = useState<MusicAlbumDetail | null>(null);
  const [candidates, setCandidates] = useState<MusicSearchCandidate[] | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    const detail = await musicApi.getAlbum(albumId);
    setAlbum(detail);
  }, [albumId]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!album) {
    return <p>Loading album tracklist...</p>;
  }

  async function handleEditionChange(releaseId: string) {
    const updated = await musicApi.updateAlbum(albumId, { selected_release_id: releaseId });
    setAlbum(updated);
    setMessage("Switched active Album Release edition.");
  }

  async function handleAutoSearch() {
    setMessage("Running automatic search...");
    const res = await musicApi.autoSearchAlbum(albumId);
    setMessage(res.message);
  }

  async function handleInteractiveSearch() {
    setMessage("Searching Music indexers...");
    const res = await musicApi.interactiveSearchAlbum(albumId);
    setCandidates(res.candidates);
    setMessage(`Found ${res.candidates.length} release candidate(s).`);
  }

  async function handleGrab(c: MusicSearchCandidate) {
    const res = await musicApi.grabAlbum(albumId, {
      guid: c.guid,
      title: c.title,
      indexer_id: c.indexer_id,
      protocol: c.protocol,
      download_url: c.download_url,
      size_bytes: c.size_bytes,
      release_group: c.release_group,
      quality_id: c.quality_id,
    });
    setMessage(res.message);
  }

  const discs = Array.from(new Set(album.tracks.map((t) => t.medium_number))).sort((a, b) => a - b);

  return (
    <section aria-label="Album Detail">
      <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
        <div>
          <button type="button" onClick={onBack}>
            ← Back to Artist
          </button>
          <h3 style={{ margin: "0.5rem 0 0.2rem" }}>
            {album.title} {album.release_year ? `(${album.release_year})` : ""}
          </h3>
          <div style={{ fontSize: "0.85rem", opacity: 0.85 }}>
            {album.artist_name} · {album.primary_type} · Status: <strong>{album.status}</strong> ·
            Tracks: {album.owned_track_count}/{album.total_track_count}
          </div>
        </div>
        <div style={{ display: "flex", gap: "0.4rem", alignItems: "center" }}>
          <button type="button" onClick={() => void handleAutoSearch()}>
            Automatic Search
          </button>
          <button type="button" onClick={() => void handleInteractiveSearch()}>
            Interactive Search
          </button>
        </div>
      </div>

      {album.releases.length > 0 && (
        <div style={{ margin: "0.75rem 0" }}>
          <label>
            Album Release Edition:{" "}
            <select
              aria-label="Album Release Edition"
              value={album.selected_release_id || ""}
              onChange={(e) => void handleEditionChange(e.target.value)}
            >
              {album.releases.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.title} ({r.media_format}, {r.medium_count} disc, {r.track_count} tracks
                  {r.country ? `, ${r.country}` : ""})
                </option>
              ))}
            </select>
          </label>
        </div>
      )}

      {message && <p style={{ color: "#10b981", fontSize: "0.85rem" }}>{message}</p>}

      {candidates !== null && (
        <div
          style={{
            border: "1px solid #10b981",
            borderRadius: "6px",
            padding: "0.75rem",
            marginBottom: "1rem",
          }}
        >
          <h4>Interactive Search Candidates ({candidates.length})</h4>
          {candidates.map((c) => (
            <div
              key={c.guid}
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                padding: "0.4rem 0",
                borderBottom: "1px solid #334155",
              }}
            >
              <div>
                <strong>{c.title}</strong>
                <div style={{ fontSize: "0.8rem", opacity: 0.8 }}>
                  {c.quality_title} · {c.protocol.toUpperCase()} · {c.indexer_name} · Score:{" "}
                  {c.score}
                  {c.rejections.length > 0 ? ` · Rejected: ${c.rejections.join("; ")}` : ""}
                </div>
              </div>
              <button type="button" onClick={() => void handleGrab(c)}>
                Grab
              </button>
            </div>
          ))}
        </div>
      )}

      {discs.map((discNo) => (
        <div key={discNo} style={{ marginTop: "0.75rem" }}>
          <h4>Disc {discNo}</h4>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.9rem" }}>
            <thead>
              <tr>
                <th style={{ textAlign: "left" }}>#</th>
                <th style={{ textAlign: "left" }}>Track</th>
                <th style={{ textAlign: "left" }}>Artist</th>
                <th style={{ textAlign: "left" }}>Duration</th>
                <th style={{ textAlign: "left" }}>Probed Quality</th>
              </tr>
            </thead>
            <tbody>
              {album.tracks
                .filter((t) => t.medium_number === discNo)
                .map((t) => (
                  <tr key={t.id}>
                    <td>{t.track_number}</td>
                    <td>{t.title}</td>
                    <td>{t.track_artist}</td>
                    <td>{formatDuration(t.duration_ms)}</td>
                    <td>
                      {t.track_file ? (
                        <span style={{ color: "#10b981" }}>
                          {t.track_file.quality_title} ({t.track_file.codec.toUpperCase()}
                          {t.track_file.bit_depth ? ` ${t.track_file.bit_depth}bit` : ""}
                          {t.track_file.sample_rate_hz
                            ? `/${Math.round(t.track_file.sample_rate_hz / 1000)}kHz`
                            : ""}
                          )
                        </span>
                      ) : (
                        <span style={{ opacity: 0.6 }}>Missing</span>
                      )}
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      ))}
    </section>
  );
}
