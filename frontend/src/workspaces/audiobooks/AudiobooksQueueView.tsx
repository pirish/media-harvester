import { useState } from "react";
import { DownloadActivityPanel } from "../../components/DownloadActivityPanel";
import { audiobooksApi, type AudiobookSummary } from "./api";

interface Props {
  books: AudiobookSummary[];
  onImported: () => Promise<void>;
}

export function AudiobooksQueueView({ books, onImported }: Props) {
  const [sourcePath, setSourcePath] = useState("");
  const [audiobookId, setAudiobookId] = useState(books[0]?.id || "");
  const [overrideDuration, setOverrideDuration] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleManualImport = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!audiobookId || !sourcePath.trim()) return;
    setError(null);
    setStatusMsg(null);
    try {
      const res = await audiobooksApi.manualImport({
        source_path: sourcePath.trim(),
        audiobook_id: audiobookId,
        override_duration_mismatch: overrideDuration,
      });
      setStatusMsg(
        `Manual Import: ${res.status} (${res.file_count} file(s)${
          res.duration_mismatch_overridden ? ", duration mismatch overridden" : ""
        }).`,
      );
      await onImported();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Manual import failed");
    }
  };

  return (
    <section aria-label="Audiobooks Queue and Manual Import">
      <div
        style={{
          border: "1px solid #334155",
          borderRadius: 8,
          padding: "0.75rem",
          marginBottom: "1rem",
        }}
      >
        <h4 style={{ marginTop: 0 }}>Manual Import & Duration Mismatch Override</h4>
        <form
          onSubmit={handleManualImport}
          style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", alignItems: "center" }}
        >
          <input
            type="text"
            value={sourcePath}
            onChange={(e) => setSourcePath(e.target.value)}
            placeholder="Completed download folder or .m4b path..."
            style={{ flex: "1 1 260px" }}
          />
          <select
            aria-label="Target Audiobook"
            value={audiobookId}
            onChange={(e) => setAudiobookId(e.target.value)}
          >
            <option value="">Select Audiobook...</option>
            {books.map((b) => (
              <option key={b.id} value={b.id}>
                {b.title} — {b.author_name}
              </option>
            ))}
          </select>
          <label>
            <input
              type="checkbox"
              checked={overrideDuration}
              onChange={(e) => setOverrideDuration(e.target.checked)}
            />{" "}
            Override Duration Mismatch
          </label>
          <button type="submit">Run Manual Import</button>
        </form>
        {statusMsg && <p role="status">{statusMsg}</p>}
        {error && <p role="alert" style={{ color: "#dc2626" }}>{error}</p>}
      </div>

      <DownloadActivityPanel mediaType="audiobooks" displayName="Audiobooks" />
    </section>
  );
}
