import { useCallback, useEffect, useState } from "react";
import {
  audiobooksApi,
  formatBytes,
  formatDurationMinutes,
  formatDurationSeconds,
  type AudiobookDetail,
  type AudiobookInteractiveCandidate,
  type AudiobookRenamePreviewItem,
} from "./api";

interface Props {
  audiobookId: string;
  onBack: () => void;
  onOpenAuthor: (authorId: string) => void;
  onDeleted: () => Promise<void>;
}

export function AudiobookDetailView({ audiobookId, onBack, onOpenAuthor, onDeleted }: Props) {
  const [book, setBook] = useState<AudiobookDetail | null>(null);
  const [tab, setTab] = useState<"overview" | "search" | "rename">("overview");
  const [candidates, setCandidates] = useState<AudiobookInteractiveCandidate[]>([]);
  const [renameItems, setRenameItems] = useState<AudiobookRenamePreviewItem[]>([]);
  const [deleteFiles, setDeleteFiles] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const data = await audiobooksApi.getAudiobook(audiobookId);
      setBook(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load audiobook");
    }
  }, [audiobookId]);

  useEffect(() => {
    void load();
  }, [load]);

  if (error) return <p role="alert">{error}</p>;
  if (!book) return <p>Loading audiobook...</p>;

  const runInteractiveSearch = async () => {
    setTab("search");
    setMessage("Searching Audiobooks indexers (cat 3030)...");
    try {
      const res = await audiobooksApi.interactiveSearch(book.id);
      setCandidates(Array.isArray(res.candidates) ? res.candidates : []);
      setMessage(`Found ${res.total_candidates} candidate(s).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Interactive search failed");
    }
  };

  const loadRenamePreview = async () => {
    setTab("rename");
    const items = await audiobooksApi.renamePreview(book.id);
    setRenameItems(Array.isArray(items) ? items : []);
  };

  return (
    <section aria-label="Audiobook Detail">
      <button type="button" onClick={onBack}>
        ← Back to Library
      </button>

      <div style={{ display: "flex", gap: "1rem", marginTop: "0.75rem", flexWrap: "wrap" }}>
        {book.cover_url ? (
          <img
            src={book.cover_url}
            alt={book.title}
            style={{ width: 120, height: 120, objectFit: "cover", borderRadius: 8 }}
          />
        ) : null}
        <div style={{ flex: 1 }}>
          <h3 style={{ margin: 0 }}>{book.title}</h3>
          <p style={{ margin: "0.25rem 0" }}>
            By{" "}
            <button type="button" onClick={() => onOpenAuthor(book.author_id)}>
              {book.author_name}
            </button>
            {book.series_name
              ? ` · ${book.series_name}${book.series_position ? ` #${book.series_position}` : ""}`
              : ""}
          </p>
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", fontSize: "0.85rem" }}>
            <span>Status: {book.status}</span>
            <span>Narrator: {book.narrators.join(", ") || "—"}</span>
            <span>Expected Runtime: {formatDurationMinutes(book.duration_minutes)}</span>
            <span>{book.is_abridged ? "Abridged" : "Unabridged"}</span>
            {book.asin && <span>ASIN: {book.asin}</span>}
          </div>
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginTop: "0.75rem" }}>
            <button
              type="button"
              onClick={async () => {
                const res = await audiobooksApi.autoSearch(book.id);
                setMessage(res.message);
              }}
            >
              Auto Search
            </button>
            <button type="button" onClick={() => void runInteractiveSearch()}>
              Interactive Search
            </button>
            <button
              type="button"
              onClick={async () => {
                const refreshed = await audiobooksApi.refreshAudiobook(book.id);
                setBook(refreshed);
                setMessage("Metadata refreshed.");
              }}
            >
              Refresh Metadata
            </button>
            <button type="button" onClick={() => void loadRenamePreview()}>
              Organize / Rename
            </button>
            <label>
              <input
                type="checkbox"
                checked={deleteFiles}
                onChange={(e) => setDeleteFiles(e.target.checked)}
              />{" "}
              Delete Audio Files
            </label>
            <button
              type="button"
              onClick={async () => {
                await audiobooksApi.deleteAudiobook(book.id, deleteFiles);
                await onDeleted();
              }}
            >
              Delete
            </button>
          </div>
        </div>
      </div>

      {message && <p role="status">{message}</p>}

      <div style={{ display: "flex", gap: "0.5rem", margin: "1rem 0" }}>
        <button type="button" onClick={() => setTab("overview")}>
          Editions & Audio Files
        </button>
        <button type="button" onClick={() => void runInteractiveSearch()}>
          Interactive Search ({candidates.length})
        </button>
        <button type="button" onClick={() => void loadRenamePreview()}>
          Organize / Rename
        </button>
      </div>

      {tab === "overview" && (
        <div>
          {book.overview && <p>{book.overview}</p>}

          <h4>Editions ({book.editions.length})</h4>
          <table style={{ width: "100%", borderCollapse: "collapse", marginBottom: "1rem" }}>
            <thead>
              <tr>
                <th align="left">Selected</th>
                <th align="left">Narrator(s)</th>
                <th align="left">Duration</th>
                <th align="left">Abridgment</th>
                <th align="left">Publisher</th>
                <th align="left">ASIN</th>
              </tr>
            </thead>
            <tbody>
              {book.editions.map((ed) => {
                const isSelected = ed.id === book.selected_edition_id;
                return (
                  <tr key={ed.id}>
                    <td>
                      <button
                        type="button"
                        disabled={isSelected}
                        onClick={async () => {
                          const updated = await audiobooksApi.selectEdition(book.id, ed.id);
                          setBook(updated);
                        }}
                      >
                        {isSelected ? "Active" : "Select Edition"}
                      </button>
                    </td>
                    <td>{ed.narrators.join(", ") || "—"}</td>
                    <td>{formatDurationMinutes(ed.duration_minutes)}</td>
                    <td>{ed.is_abridged ? "Abridged" : "Unabridged"}</td>
                    <td>{ed.publisher || "—"}</td>
                    <td>{ed.asin || ed.isbn || "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>

          <h4>Audio Asset & File Manifest</h4>
          {book.asset ? (
            <div>
              <p>
                <strong>{book.asset.format}</strong> ({book.asset.codec}) ·{" "}
                {book.asset.file_count} file(s) ·{" "}
                {formatDurationSeconds(book.asset.total_duration_seconds)} ·{" "}
                {book.asset.avg_bitrate_kbps} kbps · {formatBytes(book.asset.total_size_bytes)} ·{" "}
                {book.asset.has_chapters
                  ? `${book.asset.chapter_count} Chapters`
                  : "Unchaptered"}
                {book.asset.duration_mismatch_overridden ? " · Duration Override Logged" : ""}
              </p>
              <ul>
                {book.asset.files.map((f) => (
                  <li key={f.part_number}>
                    Part {f.part_number}: <code>{f.relative_path}</code> (
                    {formatDurationSeconds(f.duration_seconds)}, {f.bitrate_kbps} kbps)
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            <p>No audio files imported yet.</p>
          )}
        </div>
      )}

      {tab === "search" && (
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead>
            <tr>
              <th align="left">Protocol</th>
              <th align="left">Release</th>
              <th align="left">Quality</th>
              <th align="left">Traits</th>
              <th align="left">Score</th>
              <th align="left">Action</th>
            </tr>
          </thead>
          <tbody>
            {candidates.map((c) => (
              <tr key={c.guid}>
                <td>{c.protocol}</td>
                <td>{c.title}</td>
                <td>{c.decision.quality_title}</td>
                <td>
                  {c.parsed?.chaptered ? "Chaptered " : ""}
                  {c.parsed?.abridged ? "Abridged " : c.parsed?.unabridged ? "Unabridged " : ""}
                  {c.parsed?.narrator ? `(${c.parsed.narrator})` : ""}
                </td>
                <td>{c.decision.total_score}</td>
                <td>
                  <button
                    type="button"
                    onClick={async () => {
                      await audiobooksApi.grabRelease(book.id, {
                        guid: c.guid,
                        title: c.title,
                        indexer_id: c.indexer_id,
                        protocol: c.protocol,
                        download_url: c.download_url,
                        magnet_uri: c.magnet_uri,
                        info_hash: c.info_hash,
                        size_bytes: c.size_bytes,
                        force: !c.decision.approved,
                      });
                      setMessage(`Grabbed "${c.title}".`);
                    }}
                  >
                    {c.decision.approved ? "Grab" : "Force Grab"}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {tab === "rename" && (
        <div>
          <p>{renameItems.length} file(s) evaluated for Organize / Rename.</p>
          <ul>
            {renameItems.map((item) => (
              <li key={item.part_number}>
                <code>{item.current_relative_path}</code> → <code>{item.proposed_relative_path}</code>{" "}
                {item.changed ? "(will rename)" : "(unchanged)"}
              </li>
            ))}
          </ul>
          <button
            type="button"
            disabled={!renameItems.some((r) => r.changed)}
            onClick={async () => {
              const res = await audiobooksApi.applyRename(book.id);
              setMessage(`Renamed ${res.files_renamed} file(s).`);
              await load();
              await loadRenamePreview();
            }}
          >
            Apply Rename
          </button>
        </div>
      )}
    </section>
  );
}
