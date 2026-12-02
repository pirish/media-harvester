import { useState } from "react";
import { DownloadActivityPanel } from "../../components/DownloadActivityPanel";
import { tvApi, type SeriesSummary } from "./api";

interface Props {
  series: SeriesSummary[];
  onImported: () => Promise<void>;
}

export function TvQueueView({ series, onImported }: Props) {
  const [sourcePath, setSourcePath] = useState("");
  const [seriesId, setSeriesId] = useState(series[0]?.id ?? "");
  const [seasonNum, setSeasonNum] = useState("1");
  const [episodesCsv, setEpisodesCsv] = useState("1");
  const [downloadId, setDownloadId] = useState("");
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleManualImport = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!sourcePath.trim() || !seriesId) return;
    const epNums = episodesCsv
      .split(",")
      .map((s) => Number(s.trim()))
      .filter((n) => Number.isFinite(n) && n > 0);
    if (epNums.length === 0) return;

    setError(null);
    setStatusMsg(null);
    try {
      const res = await tvApi.manualImport({
        tracked_download_id: downloadId.trim() || null,
        mappings: [
          {
            source_path: sourcePath.trim(),
            series_id: seriesId,
            season_number: Number(seasonNum || "1"),
            episode_numbers: epNums,
          },
        ],
      });
      setStatusMsg(
        `Manually imported ${res.imported_files} file(s); ${res.remaining_unmatched.length} unmatched file(s) remaining.`,
      );
      await onImported();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Manual import failed");
    }
  };

  return (
    <section aria-label="TV Queue, History, Blocklist and Manual Import">
      <div
        style={{
          border: "1px solid #334155",
          borderRadius: 8,
          padding: "0.75rem",
          marginBottom: "1rem",
        }}
      >
        <h4 style={{ marginTop: 0 }}>Manual Import (Unmatched Episode / Season Pack Files)</h4>
        <form
          onSubmit={handleManualImport}
          style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", alignItems: "center" }}
        >
          <input
            type="text"
            value={sourcePath}
            onChange={(e) => setSourcePath(e.target.value)}
            placeholder="Unmatched video file path..."
            style={{ flex: "1 1 240px" }}
          />
          <select value={seriesId} onChange={(e) => setSeriesId(e.target.value)}>
            <option value="">Select Series</option>
            {series.map((s) => (
              <option key={s.id} value={s.id}>
                {s.title}
              </option>
            ))}
          </select>
          <input
            type="number"
            value={seasonNum}
            onChange={(e) => setSeasonNum(e.target.value)}
            placeholder="Season"
            style={{ width: 80 }}
          />
          <input
            type="text"
            value={episodesCsv}
            onChange={(e) => setEpisodesCsv(e.target.value)}
            placeholder="Ep(s) e.g. 10 or 1,2"
            style={{ width: 130 }}
          />
          <input
            type="text"
            value={downloadId}
            onChange={(e) => setDownloadId(e.target.value)}
            placeholder="Optional Download ID"
            style={{ width: 150 }}
          />
          <button type="submit">Import File</button>
        </form>
        {statusMsg && (
          <p role="status" style={{ color: "#22d3ee", marginBottom: 0 }}>
            {statusMsg}
          </p>
        )}
        {error && (
          <p role="alert" style={{ color: "#f87171", marginBottom: 0 }}>
            {error}
          </p>
        )}
      </div>

      <DownloadActivityPanel mediaType="tv" displayName="TV Series" />
    </section>
  );
}
