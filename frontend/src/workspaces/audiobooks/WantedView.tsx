import { useCallback, useEffect, useState } from "react";
import { audiobooksApi, type AudiobookSummary } from "./api";

interface Props {
  onOpenBook: (id: string) => void;
}

export function WantedView({ onOpenBook }: Props) {
  const [mode, setMode] = useState<"missing" | "cutoff_unmet">("missing");
  const [items, setItems] = useState<AudiobookSummary[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    const res =
      mode === "missing"
        ? await audiobooksApi.listWantedMissing().catch(() => [])
        : await audiobooksApi.listWantedCutoff().catch(() => []);
    setItems(Array.isArray(res) ? res : []);
    setSelected([]);
  }, [mode]);

  useEffect(() => {
    void load();
  }, [load]);

  const runSearch = async (ids?: string[]) => {
    const res = await audiobooksApi.wantedBatchSearch({
      audiobook_ids: ids,
      mode,
    });
    setStatusMsg(`Searched ${res.searched_count} audiobook(s); grabbed ${res.grabbed_count}.`);
  };

  return (
    <section aria-label="Audiobooks Wanted">
      <div style={{ display: "flex", gap: "0.5rem", marginBottom: "0.75rem", flexWrap: "wrap" }}>
        <button type="button" onClick={() => setMode("missing")}>
          Missing
        </button>
        <button type="button" onClick={() => setMode("cutoff_unmet")}>
          Cutoff Unmet
        </button>
        <button
          type="button"
          disabled={selected.length === 0}
          onClick={() => void runSearch(selected)}
        >
          Search Selected ({selected.length})
        </button>
        <button type="button" disabled={items.length === 0} onClick={() => void runSearch()}>
          Search All ({items.length})
        </button>
      </div>
      {statusMsg && <p role="status">{statusMsg}</p>}
      {items.length === 0 ? (
        <p>No audiobooks in {mode === "missing" ? "Missing" : "Cutoff Unmet"} queue.</p>
      ) : (
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead>
            <tr>
              <th align="left">Sel</th>
              <th align="left">Title</th>
              <th align="left">Author</th>
              <th align="left">Narrator(s)</th>
              <th align="left">Current Format</th>
            </tr>
          </thead>
          <tbody>
            {items.map((b) => (
              <tr key={b.id}>
                <td>
                  <input
                    type="checkbox"
                    checked={selected.includes(b.id)}
                    onChange={() =>
                      setSelected((prev) =>
                        prev.includes(b.id) ? prev.filter((x) => x !== b.id) : [...prev, b.id],
                      )
                    }
                  />
                </td>
                <td>
                  <button type="button" onClick={() => onOpenBook(b.id)}>
                    {b.title}
                  </button>
                </td>
                <td>{b.author_name}</td>
                <td>{b.narrators.join(", ") || "—"}</td>
                <td>{b.asset_quality_title || "Missing"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
