import { useEffect, useState } from "react";
import {
  apiClient,
  type MediaHistoryEvent,
  type MovieDetail,
  type MovieInteractiveSearchCandidate,
  type MovieRenamePreviewItem,
} from "../../api/client";

interface MovieDetailViewProps {
  movieId: string;
  onBack: () => void;
  onDeleted: () => Promise<void>;
}

export function MovieDetailView({ movieId, onBack, onDeleted }: MovieDetailViewProps) {
  const [movie, setMovie] = useState<MovieDetail | null>(null);
  const [tab, setTab] = useState<"overview" | "search" | "files" | "history">("overview");
  const [candidates, setCandidates] = useState<MovieInteractiveSearchCandidate[]>([]);
  const [history, setHistory] = useState<MediaHistoryEvent[]>([]);
  const [renamePreview, setRenamePreview] = useState<MovieRenamePreviewItem[]>([]);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleteFiles, setDeleteFiles] = useState(false);
  const [addExclusion, setAddExclusion] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadDetail = async () => {
    const detail = await apiClient.fetchMovieDetail(movieId);
    setMovie(detail);
  };

  useEffect(() => {
    void loadDetail();
  }, [movieId]);

  const handleRefresh = async () => {
    setBusy(true);
    setStatusMsg(null);
    try {
      const updated = await apiClient.refreshMovie(movieId);
      setMovie(updated);
      setStatusMsg("Metadata refreshed from TMDB.");
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Refresh failed");
    } finally {
      setBusy(false);
    }
  };

  const handleAutoSearch = async () => {
    setBusy(true);
    setStatusMsg(null);
    try {
      const res = await apiClient.autoSearchMovie(movieId);
      setStatusMsg(res.message || `Auto search: ${res.status}`);
      await loadDetail();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Auto search failed");
    } finally {
      setBusy(false);
    }
  };

  const handleInteractiveSearch = async () => {
    setBusy(true);
    setStatusMsg(null);
    setTab("search");
    try {
      const res = await apiClient.interactiveSearchMovie(movieId);
      setCandidates(res.results);
      setStatusMsg(`Found ${res.total_results} release candidate(s).`);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Interactive search failed");
    } finally {
      setBusy(false);
    }
  };

  const handleGrab = async (cand: MovieInteractiveSearchCandidate, forceBypass = false) => {
    setBusy(true);
    setStatusMsg(null);
    try {
      const res = await apiClient.grabMovieRelease(movieId, {
        indexer_id: cand.indexer_id,
        release_title: cand.title,
        protocol: cand.protocol,
        download_url: cand.download_url,
        magnet_uri: cand.magnet_uri,
        info_hash: cand.info_hash,
        guid: cand.guid,
        size_bytes: cand.size_bytes,
        force_bypass_blocklist: forceBypass,
      });
      setStatusMsg(res.message);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Grab failed");
    } finally {
      setBusy(false);
    }
  };

  const handlePreviewRename = async () => {
    setBusy(true);
    try {
      setRenamePreview(await apiClient.previewMovieRename(movieId));
    } finally {
      setBusy(false);
    }
  };

  const handleApplyRename = async () => {
    setBusy(true);
    try {
      const res = await apiClient.applyMovieRename(movieId);
      setStatusMsg(`Renamed ${res.renamed_count} file(s).`);
      setRenamePreview([]);
      await loadDetail();
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async () => {
    setBusy(true);
    try {
      await apiClient.deleteMovie(movieId, {
        delete_files: deleteFiles,
        add_import_exclusion: addExclusion,
      });
      await onDeleted();
    } finally {
      setBusy(false);
    }
  };

  const openHistory = async () => {
    setTab("history");
    const all = await apiClient.fetchMediaHistory("movies", undefined, 100);
    setHistory(all.filter((h) => h.media_item_id === movieId));
  };

  if (!movie) {
    return <p>Loading movie details...</p>;
  }

  return (
    <section aria-label={`Movie Detail: ${movie.title}`}>
      <div style={{ display: "flex", gap: "0.5rem", marginBottom: "1rem", flexWrap: "wrap" }}>
        <button type="button" onClick={onBack}>← Back to Library</button>
        <button type="button" disabled={busy} onClick={() => void handleAutoSearch()}>Automatic Search</button>
        <button type="button" disabled={busy} onClick={() => void handleInteractiveSearch()}>Interactive Search</button>
        <button type="button" disabled={busy} onClick={() => void handleRefresh()}>Refresh Metadata</button>
        <button type="button" onClick={() => setDeleteOpen(true)} style={{ marginLeft: "auto", color: "#f87171" }}>
          Delete Movie
        </button>
      </div>

      {statusMsg && <p role="status">{statusMsg}</p>}

      {deleteOpen && (
        <div role="dialog" aria-label="Delete Movie Confirmation" style={{ border: "1px solid #ef4444", padding: "1rem", borderRadius: "8px", marginBottom: "1rem" }}>
          <h4>Remove {movie.title} from Movies Library?</h4>
          <label style={{ display: "block" }}>
            <input type="checkbox" checked={deleteFiles} onChange={(e) => setDeleteFiles(e.target.checked)} />{" "}
            Delete tracked video files on disk (unchecked keeps files untouched)
          </label>
          <label style={{ display: "block" }}>
            <input type="checkbox" checked={addExclusion} onChange={(e) => setAddExclusion(e.target.checked)} />{" "}
            Add Import Exclusion (prevent Collection auto-add)
          </label>
          <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.75rem" }}>
            <button type="button" disabled={busy} onClick={() => void handleDelete()}>Confirm Delete</button>
            <button type="button" onClick={() => setDeleteOpen(false)}>Cancel</button>
          </div>
        </div>
      )}

      <div style={{ display: "flex", gap: "1rem", marginBottom: "1rem" }}>
        {movie.poster_url && (
          <img src={movie.poster_url} alt={movie.title} style={{ width: "120px", height: "180px", objectFit: "cover", borderRadius: "8px" }} />
        )}
        <div>
          <h3 style={{ marginTop: 0 }}>
            {movie.title} {movie.year ? `(${movie.year})` : ""}
          </h3>
          <p style={{ opacity: 0.85 }}>{movie.overview || "No overview available."}</p>
          <small>
            Status: <strong>{movie.status}</strong> · Availability: {movie.minimum_availability} ·
            Runtime: {movie.runtime_minutes ? `${movie.runtime_minutes} min` : "—"} ·
            Certification: {movie.certification || "—"} {movie.collection_title ? `· Collection: ${movie.collection_title}` : ""}
          </small>
        </div>
      </div>

      <div role="tablist" style={{ display: "flex", gap: "0.5rem", marginBottom: "1rem" }}>
        <button type="button" role="tab" aria-selected={tab === "overview"} onClick={() => setTab("overview")}>Overview & MediaInfo</button>
        <button type="button" role="tab" aria-selected={tab === "search"} onClick={() => void handleInteractiveSearch()}>Interactive Search</button>
        <button type="button" role="tab" aria-selected={tab === "files"} onClick={() => setTab("files")}>Files & Rename</button>
        <button type="button" role="tab" aria-selected={tab === "history"} onClick={() => void openHistory()}>History</button>
      </div>

      {tab === "overview" && (
        <div>
          <h4>Technical MediaInfo</h4>
          {movie.movie_file ? (
            <dl style={{ display: "grid", gridTemplateColumns: "180px 1fr", gap: "0.25rem 0.75rem" }}>
              <dt>Quality</dt><dd>{movie.movie_file.quality_title}</dd>
              <dt>Resolution</dt><dd>{movie.movie_file.media_info.resolution ?? "—"}</dd>
              <dt>Video Codec</dt><dd>{movie.movie_file.media_info.video_codec ?? "—"}</dd>
              <dt>Dynamic Range</dt><dd>{movie.movie_file.media_info.video_dynamic_range ?? "—"}</dd>
              <dt>Audio</dt><dd>{movie.movie_file.media_info.audio_codec ?? "—"} {movie.movie_file.media_info.audio_channels ?? ""}</dd>
              <dt>Subtitles</dt><dd>{movie.movie_file.subtitle_paths.join(", ") || "None"}</dd>
            </dl>
          ) : (
            <p>No video file imported yet.</p>
          )}
        </div>
      )}

      {tab === "search" && (
        <div>
          <h4>Movies Interactive Search</h4>
          {candidates.length === 0 ? (
            <p>No candidates loaded yet. Click Interactive Search to query enabled Movies indexers.</p>
          ) : (
            <table style={{ width: "100%", borderCollapse: "collapse" }}>
              <thead>
                <tr>
                  <th>Protocol</th>
                  <th>Release Title</th>
                  <th>Quality</th>
                  <th>Seeders</th>
                  <th>CF Score</th>
                  <th>Decision</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {candidates.map((c, idx) => {
                  const approved = c.decision?.approved ?? true;
                  return (
                    <tr key={`${c.guid ?? c.title}-${idx}`}>
                      <td>{c.protocol}</td>
                      <td>{c.title}</td>
                      <td>{c.decision?.quality_title ?? "—"}</td>
                      <td>{c.seeders ?? "—"}</td>
                      <td>{c.decision?.custom_format_score ?? 0}</td>
                      <td>
                        {approved ? (
                          <span style={{ color: "#16a34a" }}>Approved</span>
                        ) : (
                          <span style={{ color: "#ef4444" }}>
                            Rejected: {(c.decision?.rejections ?? []).map((r) => r.message).join("; ")}
                          </span>
                        )}
                      </td>
                      <td>
                        {approved ? (
                          <button type="button" disabled={busy} onClick={() => void handleGrab(c, false)}>
                            Grab
                          </button>
                        ) : (
                          <button type="button" disabled={busy} onClick={() => void handleGrab(c, true)}>
                            Force Manual Grab
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      )}

      {tab === "files" && (
        <div>
          <h4>Tracked File & Organize / Rename</h4>
          {movie.movie_file ? (
            <>
              <p><strong>Relative Path:</strong> {movie.movie_file.relative_path}</p>
              <div style={{ display: "flex", gap: "0.5rem", marginBottom: "0.75rem" }}>
                <button type="button" disabled={busy} onClick={() => void handlePreviewRename()}>Preview Rename</button>
                {renamePreview.some((i) => i.will_change) && (
                  <button type="button" disabled={busy} onClick={() => void handleApplyRename()}>Apply Rename</button>
                )}
              </div>
              {renamePreview.map((item) => (
                <div key={item.movie_file_id} style={{ fontSize: "0.85rem" }}>
                  <code>{item.current_relative_path}</code> → <code>{item.target_relative_path}</code>
                </div>
              ))}
            </>
          ) : (
            <p>No file on disk for this movie.</p>
          )}
        </div>
      )}

      {tab === "history" && (
        <div>
          <h4>Movie History</h4>
          {history.length === 0 ? (
            <p>No history events recorded for this movie yet.</p>
          ) : (
            <ul>
              {history.map((h) => (
                <li key={h.event_id}>
                  <strong>{h.event_type}</strong> — {h.release_title} ({h.quality_id ?? "—"})
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
