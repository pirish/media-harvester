import { useCallback, useEffect, useState } from "react";
import {
  audiobooksApi,
  formatDurationSeconds,
  type AudiobookAuthorDetail,
  type AuthorMonitorPolicy,
} from "./api";

interface Props {
  authorId: string;
  onBack: () => void;
  onOpenBook: (id: string) => void;
  onChanged: () => Promise<void>;
}

export function AuthorDetailView({ authorId, onBack, onOpenBook, onChanged }: Props) {
  const [author, setAuthor] = useState<AudiobookAuthorDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [deleteFiles, setDeleteFiles] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await audiobooksApi.getAuthor(authorId);
      setAuthor(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load author");
    }
  }, [authorId]);

  useEffect(() => {
    void load();
  }, [load]);

  if (error) return <p role="alert">{error}</p>;
  if (!author) return <p>Loading author...</p>;

  const updatePolicy = async (policy: AuthorMonitorPolicy) => {
    const updated = await audiobooksApi.updateAuthor(author.id, {
      monitor_new_books: policy,
      monitored: policy !== "none",
    });
    setAuthor(updated);
    await onChanged();
  };

  return (
    <section aria-label="Author Detail">
      <button type="button" onClick={onBack}>
        ← Back to Library
      </button>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: "0.75rem" }}>
        <div>
          <h3 style={{ margin: 0 }}>{author.name}</h3>
          <small>
            {author.downloaded_books} / {author.total_books} owned ·{" "}
            {formatDurationSeconds(author.total_duration_seconds)} listening time
          </small>
        </div>
        <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
          <label>
            Monitor New Books:{" "}
            <select
              value={author.monitor_new_books}
              onChange={(e) => void updatePolicy(e.target.value as AuthorMonitorPolicy)}
            >
              <option value="none">None</option>
              <option value="future">Future Releases Only</option>
              <option value="all">All Books</option>
            </select>
          </label>
          <button
            type="button"
            onClick={async () => {
              const refreshed = await audiobooksApi.refreshAuthor(author.id);
              setAuthor(refreshed);
              await onChanged();
            }}
          >
            Refresh Author
          </button>
          <label>
            <input
              type="checkbox"
              checked={deleteFiles}
              onChange={(e) => setDeleteFiles(e.target.checked)}
            />{" "}
            Delete Files
          </label>
          <button
            type="button"
            onClick={async () => {
              await audiobooksApi.deleteAuthor(author.id, deleteFiles);
              await onChanged();
              onBack();
            }}
          >
            Delete Author
          </button>
        </div>
      </div>

      {author.overview && <p>{author.overview}</p>}

      <h4>Audiobooks ({author.audiobooks.length})</h4>
      <table style={{ width: "100%", borderCollapse: "collapse" }}>
        <thead>
          <tr>
            <th align="left">Title</th>
            <th align="left">Series</th>
            <th align="left">Narrator(s)</th>
            <th align="left">Format</th>
            <th align="left">Status</th>
          </tr>
        </thead>
        <tbody>
          {author.audiobooks.map((b) => (
            <tr key={b.id}>
              <td>
                <button type="button" onClick={() => onOpenBook(b.id)}>
                  {b.title}
                </button>
              </td>
              <td>
                {b.series_name
                  ? `${b.series_name}${b.series_position ? ` #${b.series_position}` : ""}`
                  : "Standalone"}
              </td>
              <td>{b.narrators.join(", ") || "—"}</td>
              <td>
                {b.asset_format
                  ? `${b.asset_format}${b.asset_has_chapters ? " (Chaptered)" : ""}`
                  : "—"}
              </td>
              <td>{b.status}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
