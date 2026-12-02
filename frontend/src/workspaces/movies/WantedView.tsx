import { useEffect, useState } from "react";
import { apiClient, type MovieSummary } from "../../api/client";

interface WantedViewProps {
  onSelectMovie: (movieId: string) => void;
}

export function WantedView({ onSelectMovie }: WantedViewProps) {
  const [subTab, setSubTab] = useState<"missing" | "cutoff_unmet">("missing");
  const [items, setItems] = useState<MovieSummary[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const load = async (which: "missing" | "cutoff_unmet") => {
    const data =
      which === "missing"
        ? await apiClient.fetchWantedMissingMovies()
        : await apiClient.fetchWantedCutoffUnmetMovies();
    setItems(data);
    setSelected([]);
  };

  useEffect(() => {
    void load(subTab);
  }, [subTab]);

  const runSearch = async (scope: "selected" | "missing" | "cutoff_unmet") => {
    setBusy(true);
    setStatusMsg(null);
    try {
      const res = await apiClient.batchSearchWantedMovies({
        scope,
        movie_ids: scope === "selected" ? selected : [],
      });
      setStatusMsg(`Searched ${res.searched_count} movie(s); grabbed ${res.grabbed_count}.`);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Wanted search failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-label="Movies Wanted">
      <div style={{ display: "flex", gap: "0.5rem", marginBottom: "1rem", flexWrap: "wrap" }}>
        <button type="button" aria-pressed={subTab === "missing"} onClick={() => setSubTab("missing")}>
          Missing
        </button>
        <button type="button" aria-pressed={subTab === "cutoff_unmet"} onClick={() => setSubTab("cutoff_unmet")}>
          Cutoff Unmet
        </button>
        <button
          type="button"
          disabled={busy || selected.length === 0}
          onClick={() => void runSearch("selected")}
          style={{ marginLeft: "auto" }}
        >
          Search Selected ({selected.length})
        </button>
        <button
          type="button"
          disabled={busy || items.length === 0}
          onClick={() => void runSearch(subTab)}
        >
          Search All
        </button>
      </div>

      {statusMsg && <p role="status">{statusMsg}</p>}

      {items.length === 0 ? (
        <p>No {subTab === "missing" ? "missing" : "cutoff-unmet"} movies right now.</p>
      ) : (
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead>
            <tr>
              <th />
              <th>Movie</th>
              <th>Year</th>
              <th>Status</th>
              <th>Current Quality</th>
            </tr>
          </thead>
          <tbody>
            {items.map((m) => (
              <tr key={m.movie_id}>
                <td>
                  <input
                    type="checkbox"
                    aria-label={`Select wanted ${m.title}`}
                    checked={selected.includes(m.movie_id)}
                    onChange={() =>
                      setSelected((prev) =>
                        prev.includes(m.movie_id)
                          ? prev.filter((id) => id !== m.movie_id)
                          : [...prev, m.movie_id],
                      )
                    }
                  />
                </td>
                <td>
                  <button type="button" onClick={() => onSelectMovie(m.movie_id)}>{m.title}</button>
                </td>
                <td>{m.year ?? "—"}</td>
                <td>{m.status}</td>
                <td>{m.file_quality_title ?? "Missing"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
