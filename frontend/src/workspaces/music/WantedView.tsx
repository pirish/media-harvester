import { useCallback, useEffect, useState } from "react";
import { musicApi, type MusicAlbumSummary } from "./api";

export function WantedView() {
  const [mode, setMode] = useState<"missing" | "cutoff_unmet">("missing");
  const [items, setItems] = useState<MusicAlbumSummary[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await musicApi.getWanted(mode, 1);
      setItems(res.items);
      setSelected([]);
    } catch {
      setItems([]);
    }
  }, [mode]);

  useEffect(() => {
    void load();
  }, [load]);

  function toggle(id: string) {
    setSelected((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }

  async function runBatchSearch(searchAll: boolean) {
    setStatusMsg("Searching indexers for eligible albums...");
    const res = await musicApi.searchWanted({
      mode,
      album_ids: searchAll ? undefined : selected,
      search_all: searchAll,
    });
    setStatusMsg(`Searched ${res.searched_albums} album(s), grabbed ${res.grabbed_count}.`);
  }

  return (
    <section aria-label="Wanted Music Albums">
      <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
        <div style={{ display: "flex", gap: "0.4rem" }}>
          <button
            type="button"
            onClick={() => setMode("missing")}
            aria-pressed={mode === "missing"}
          >
            Missing Albums
          </button>
          <button
            type="button"
            onClick={() => setMode("cutoff_unmet")}
            aria-pressed={mode === "cutoff_unmet"}
          >
            Cutoff Unmet
          </button>
        </div>
        <div style={{ display: "flex", gap: "0.4rem" }}>
          <button
            type="button"
            disabled={selected.length === 0}
            onClick={() => void runBatchSearch(false)}
          >
            Search Selected ({selected.length})
          </button>
          <button
            type="button"
            disabled={items.length === 0}
            onClick={() => void runBatchSearch(true)}
          >
            Search All
          </button>
        </div>
      </div>

      {statusMsg && <p style={{ color: "#10b981", fontSize: "0.85rem" }}>{statusMsg}</p>}

      {items.length === 0 ? (
        <p style={{ opacity: 0.75, marginTop: "0.75rem" }}>
          No {mode === "missing" ? "missing" : "cutoff-unmet"} monitored albums found.
        </p>
      ) : (
        <div style={{ display: "grid", gap: "0.4rem", marginTop: "0.75rem" }}>
          {items.map((alb) => (
            <label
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
              <span style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
                <input
                  type="checkbox"
                  checked={selected.includes(alb.id)}
                  onChange={() => toggle(alb.id)}
                />
                <span>
                  <strong>{alb.artist_name}</strong> — {alb.title}{" "}
                  {alb.release_year ? `(${alb.release_year})` : ""}
                </span>
              </span>
              <span style={{ fontSize: "0.8rem", opacity: 0.85 }}>
                {alb.quality_summary || alb.status}
              </span>
            </label>
          ))}
        </div>
      )}
    </section>
  );
}
