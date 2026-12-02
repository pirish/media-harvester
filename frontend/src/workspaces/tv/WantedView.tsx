import { useCallback, useEffect, useState } from "react";
import { tvApi, type WantedEpisodeItem } from "./api";

export function WantedView() {
  const [tab, setTab] = useState<"missing" | "cutoff_unmet">("missing");
  const [items, setItems] = useState<WantedEpisodeItem[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    const data =
      tab === "missing"
        ? await tvApi.listWantedMissing().catch(() => [])
        : await tvApi.listWantedCutoffUnmet().catch(() => []);
    setItems(Array.isArray(data) ? data : []);
    setSelected([]);
  }, [tab]);

  useEffect(() => {
    void load();
  }, [load]);

  const toggle = (id: string) => {
    setSelected((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const runSearch = async (ids?: string[]) => {
    const res = await tvApi.searchWanted(tab, ids);
    setStatusMsg(`Searched ${res.searched} episode(s); grabbed ${res.grabbed}.`);
  };

  return (
    <section aria-label="Wanted TV Episodes">
      <div style={{ display: "flex", gap: "0.5rem", marginBottom: "0.75rem", flexWrap: "wrap" }}>
        <button
          type="button"
          onClick={() => setTab("missing")}
          style={{ border: tab === "missing" ? "1px solid #06b6d4" : "1px solid #334155" }}
        >
          Missing Episodes
        </button>
        <button
          type="button"
          onClick={() => setTab("cutoff_unmet")}
          style={{ border: tab === "cutoff_unmet" ? "1px solid #06b6d4" : "1px solid #334155" }}
        >
          Cutoff Unmet
        </button>
        <button
          type="button"
          disabled={selected.length === 0}
          onClick={() => void runSearch(selected)}
        >
          Search Selected ({selected.length})
        </button>
        <button type="button" onClick={() => void runSearch()}>
          Search All
        </button>
      </div>

      {statusMsg && (
        <p role="status" style={{ color: "#22d3ee" }}>
          {statusMsg}
        </p>
      )}

      {items.length === 0 ? (
        <p>No {tab === "missing" ? "missing" : "cutoff-unmet"} episodes found.</p>
      ) : (
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead>
            <tr>
              <th align="left">Sel</th>
              <th align="left">Series</th>
              <th align="left">Episode</th>
              <th align="left">Title</th>
              <th align="left">Air Date</th>
              {tab === "cutoff_unmet" && <th align="left">Current Quality</th>}
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.episode_id} style={{ borderTop: "1px solid #334155" }}>
                <td>
                  <input
                    type="checkbox"
                    checked={selected.includes(item.episode_id)}
                    onChange={() => toggle(item.episode_id)}
                  />
                </td>
                <td>{item.series_title}</td>
                <td>
                  S{String(item.season_number).padStart(2, "0")}E
                  {String(item.episode_number).padStart(2, "0")}
                </td>
                <td>{item.episode_title}</td>
                <td>
                  {item.air_date_utc ? new Date(item.air_date_utc).toLocaleDateString() : "TBA"}
                </td>
                {tab === "cutoff_unmet" && <td>{item.current_quality_title ?? "—"}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
