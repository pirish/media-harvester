import { useEffect, useState } from "react";
import { booksApi, type BookStatus, type BookSummary } from "./api";

interface Props {
  onSelectBook: (bookId: string) => void;
}

export function BookShelfView({ onSelectBook }: Props) {
  const [books, setBooks] = useState<BookSummary[]>([]);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);

  const load = async () => {
    const list = await booksApi.listBooks({
      search: search.trim() || undefined,
      status: (statusFilter || undefined) as BookStatus | undefined,
    });
    setBooks(list);
  };

  useEffect(() => {
    void load();
  }, [statusFilter]);

  const toggleMonitorBulk = async (monitored: boolean) => {
    if (!selectedIds.length) return;
    await booksApi.bulkEditBooks({ book_ids: selectedIds, monitored });
    setSelectedIds([]);
    await load();
  };

  return (
    <section aria-label="Book Shelf">
      <div style={{ display: "flex", gap: "0.5rem", marginBottom: "0.75rem", flexWrap: "wrap" }}>
        <input
          type="text"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search shelf..."
        />
        <button type="button" onClick={() => void load()}>
          Filter
        </button>
        <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
          <option value="">All Statuses</option>
          <option value="owned">Owned</option>
          <option value="missing">Missing</option>
          <option value="unreleased">Unreleased</option>
          <option value="downloading">Downloading</option>
        </select>
        {selectedIds.length > 0 && (
          <>
            <button type="button" onClick={() => void toggleMonitorBulk(true)}>
              Monitor ({selectedIds.length})
            </button>
            <button type="button" onClick={() => void toggleMonitorBulk(false)}>
              Unmonitor ({selectedIds.length})
            </button>
          </>
        )}
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))", gap: "0.75rem" }}>
        {books.map((b) => (
          <div key={b.id} style={{ padding: "0.75rem", border: "1px solid #334155", borderRadius: "8px" }}>
            <div style={{ display: "flex", justifyContent: "space-between", gap: "0.4rem" }}>
              <input
                type="checkbox"
                checked={selectedIds.includes(b.id)}
                onChange={() =>
                  setSelectedIds((prev) =>
                    prev.includes(b.id) ? prev.filter((x) => x !== b.id) : [...prev, b.id],
                  )
                }
              />
              <button
                type="button"
                onClick={() => onSelectBook(b.id)}
                style={{ flex: 1, textAlign: "left", background: "none", border: "none", color: "inherit", fontWeight: 700, cursor: "pointer" }}
              >
                {b.title}
              </button>
            </div>
            <div style={{ fontSize: "0.8rem", opacity: 0.8 }}>{b.author_name}</div>
            {b.series_title && (
              <div style={{ fontSize: "0.75rem", opacity: 0.75 }}>
                {b.series_title} {b.series_position ? `#${b.series_position}` : ""}
              </div>
            )}
            <div style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap", marginTop: "0.4rem", fontSize: "0.75rem" }}>
              <span>{b.status}</span>
              <span>{b.selected_edition_language.toUpperCase()}</span>
              {b.owned_formats.map((f) => (
                <span key={f} style={{ padding: "0.1rem 0.35rem", border: "1px solid #ea580c", borderRadius: "4px" }}>
                  {f.toUpperCase()}
                </span>
              ))}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
