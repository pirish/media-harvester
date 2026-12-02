import { useEffect, useState } from "react";
import {
  audiobooksApi,
  formatDurationSeconds,
  type AudiobookSeriesSummary,
} from "./api";

interface Props {
  onOpenBook: (id: string) => void;
  onOpenAuthor: (id: string) => void;
}

export function SeriesView({ onOpenBook, onOpenAuthor }: Props) {
  const [seriesList, setSeriesList] = useState<AudiobookSeriesSummary[]>([]);

  useEffect(() => {
    void audiobooksApi
      .listSeries()
      .then((res) => setSeriesList(Array.isArray(res) ? res : []))
      .catch(() => setSeriesList([]));
  }, []);

  return (
    <section aria-label="Audiobook Series">
      <h3>Series Continuity ({seriesList.length})</h3>
      {seriesList.length === 0 ? (
        <p>No audiobook series tracked yet.</p>
      ) : (
        <div style={{ display: "grid", gap: "0.75rem" }}>
          {seriesList.map((s) => (
            <article
              key={`${s.author_id}-${s.series_name}`}
              style={{
                border: "1px solid #334155",
                borderRadius: 8,
                padding: "0.75rem",
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap" }}>
                <div>
                  <strong>{s.series_name}</strong> by{" "}
                  <button type="button" onClick={() => onOpenAuthor(s.author_id)}>
                    {s.author_name}
                  </button>
                </div>
                <div>
                  <span>
                    {s.downloaded_books} / {s.total_books} downloaded
                  </span>{" "}
                  · <span>{formatDurationSeconds(s.total_owned_duration_seconds)} owned</span>
                </div>
              </div>
              {s.narrators.length > 0 && (
                <small>Narrators: {s.narrators.join(", ")}</small>
              )}
              <ol style={{ marginTop: "0.5rem" }}>
                {s.books.map((b) => (
                  <li key={b.id}>
                    <button type="button" onClick={() => onOpenBook(b.id)}>
                      {b.series_position ? `#${b.series_position} — ` : ""}
                      {b.title}
                    </button>{" "}
                    ({b.status}
                    {b.asset_format ? ` · ${b.asset_format}` : ""})
                  </li>
                ))}
              </ol>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
