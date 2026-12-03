import { useCallback, useEffect, useState } from "react";
import { booksApi, type BookSummary } from "./api";

export function WantedView() {
  const [mode, setMode] = useState<"missing" | "cutoff_unmet">("missing");
  const [items, setItems] = useState<BookSummary[]>([]);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    const data =
      mode === "missing"
        ? await booksApi.listWantedMissing().catch(() => [])
        : await booksApi.listWantedCutoffUnmet().catch(() => []);
    setItems(data);
    setSelectedIds([]);
  }, [mode]);

  useEffect(() => {
    void load();
  }, [load]);

  const triggerSearch = async (searchAll: boolean) => {
    const res = await booksApi.searchWanted({
      book_ids: searchAll ? [] : selectedIds,
      search_all: searchAll,
      mode,
    });
    setMessage(`Searched ${res.searched_books} book(s); grabbed ${res.grabbed_count}.`);
  };

  return (
    <section aria-label="Wanted Books">
      <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem", marginBottom: "0.75rem" }}>
        <div style={{ display: "flex", gap: "0.4rem" }}>
          <button type="button" onClick={() => setMode("missing")} aria-pressed={mode === "missing"}>
            Missing Books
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
            disabled={selectedIds.length === 0}
            onClick={() => void triggerSearch(false)}
          >
            Search Selected ({selectedIds.length})
          </button>
          <button type="button" onClick={() => void triggerSearch(true)}>
            Search All
          </button>
        </div>
      </div>

      {message && <p style={{ color: "#10b981", fontSize: "0.85rem" }}>{message}</p>}

      {items.length === 0 ? (
        <p style={{ opacity: 0.75 }}>No {mode === "missing" ? "missing" : "cutoff-unmet"} books.</p>
      ) : (
        <ul style={{ listStyle: "none", padding: 0, display: "grid", gap: "0.4rem" }}>
          {items.map((b) => (
            <li
              key={b.id}
              style={{
                display: "flex",
                justifyContent: "space-between",
                padding: "0.5rem",
                border: "1px solid #334155",
                borderRadius: "6px",
              }}
            >
              <label style={{ display: "flex", gap: "0.4rem", alignItems: "center" }}>
                <input
                  type="checkbox"
                  checked={selectedIds.includes(b.id)}
                  onChange={() =>
                    setSelectedIds((prev) =>
                      prev.includes(b.id) ? prev.filter((x) => x !== b.id) : [...prev, b.id],
                    )
                  }
                />
                <span>
                  <strong>{b.title}</strong> — {b.author_name}
                </span>
              </label>
              <span style={{ fontSize: "0.8rem" }}>
                {b.best_quality_title || "Missing"} · {b.selected_edition_language.toUpperCase()}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
