import { useCallback, useEffect, useState } from "react";
import { booksApi, type AuthorDetail } from "./api";

interface Props {
  authorId: string;
  onBack: () => void;
  onSelectBook: (bookId: string) => void;
}

export function AuthorDetailView({ authorId, onBack, onSelectBook }: Props) {
  const [detail, setDetail] = useState<AuthorDetail | null>(null);
  const [groupBy, setGroupBy] = useState<"series" | "chronological">("series");
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    const res = await booksApi.getAuthorDetail(authorId);
    setDetail(res);
  }, [authorId]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!detail) return <p>Loading author...</p>;

  const handleRefresh = async () => {
    const updated = await booksApi.refreshAuthor(authorId);
    setDetail(updated);
    setMessage("Metadata refreshed.");
  };

  const handleSearchMissing = async () => {
    const res = await booksApi.searchAuthor(authorId);
    setMessage(`Searched ${res.searched_books} book(s); grabbed ${res.grabbed_count}.`);
  };

  const handleOrganize = async () => {
    const preview = await booksApi.previewOrganize({ author_id: authorId });
    if (preview.changed_count === 0) {
      setMessage("All tracked book files already match Books naming templates.");
      return;
    }
    const applied = await booksApi.applyOrganize({ author_id: authorId });
    setMessage(`Renamed ${applied.renamed_count} book file(s).`);
    await load();
  };

  const handleDelete = async () => {
    await booksApi.deleteAuthor(authorId, false);
    onBack();
  };

  return (
    <section aria-label="Author Detail">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem" }}>
        <div>
          <button type="button" onClick={onBack}>
            ← Back to Authors
          </button>
          <h3 style={{ margin: "0.5rem 0 0.2rem" }}>{detail.name}</h3>
          <p style={{ margin: 0, fontSize: "0.85rem", opacity: 0.8 }}>
            {detail.owned_book_count} / {detail.book_count} books owned · Folder: {detail.folder_path}
          </p>
        </div>
        <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
          <button type="button" onClick={() => void handleRefresh()}>
            Refresh Metadata
          </button>
          <button type="button" onClick={() => void handleSearchMissing()}>
            Search Missing
          </button>
          <button type="button" onClick={() => void handleOrganize()}>
            Organize / Rename
          </button>
          <button type="button" onClick={() => void handleDelete()}>
            Safe Delete
          </button>
        </div>
      </div>

      {message && <p style={{ color: "#10b981", fontSize: "0.85rem" }}>{message}</p>}

      <div style={{ display: "flex", gap: "0.5rem", margin: "0.75rem 0" }}>
        <button
          type="button"
          onClick={() => setGroupBy("series")}
          aria-pressed={groupBy === "series"}
        >
          Group by Series
        </button>
        <button
          type="button"
          onClick={() => setGroupBy("chronological")}
          aria-pressed={groupBy === "chronological"}
        >
          Chronological Publication Date
        </button>
      </div>

      {groupBy === "series" ? (
        <div style={{ display: "grid", gap: "1rem" }}>
          {detail.series.map((s) => (
            <div key={s.id} style={{ border: "1px solid #334155", borderRadius: "8px", padding: "0.75rem" }}>
              <h4 style={{ margin: "0 0 0.5rem" }}>
                {s.title} ({s.owned_count}/{s.book_count} owned)
              </h4>
              <ul style={{ listStyle: "none", padding: 0, margin: 0, display: "grid", gap: "0.4rem" }}>
                {s.books.map((b) => (
                  <li key={b.id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <button
                      type="button"
                      onClick={() => onSelectBook(b.id)}
                      style={{ background: "none", border: "none", color: "inherit", cursor: "pointer", textAlign: "left" }}
                    >
                      {b.series_position ? `#${b.series_position} — ` : ""}
                      <strong>{b.title}</strong> {b.release_year ? `(${b.release_year})` : ""}
                    </button>
                    <span style={{ fontSize: "0.8rem" }}>
                      {b.selected_edition_language.toUpperCase()} · {b.status}
                      {b.owned_formats.length > 0 ? ` · ${b.owned_formats.join(", ").toUpperCase()}` : ""}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
          {detail.standalone_books.length > 0 && (
            <div style={{ border: "1px solid #334155", borderRadius: "8px", padding: "0.75rem" }}>
              <h4 style={{ margin: "0 0 0.5rem" }}>Standalone Books</h4>
              <ul style={{ listStyle: "none", padding: 0, margin: 0, display: "grid", gap: "0.4rem" }}>
                {detail.standalone_books.map((b) => (
                  <li key={b.id} style={{ display: "flex", justifyContent: "space-between" }}>
                    <button
                      type="button"
                      onClick={() => onSelectBook(b.id)}
                      style={{ background: "none", border: "none", color: "inherit", cursor: "pointer" }}
                    >
                      <strong>{b.title}</strong> {b.release_year ? `(${b.release_year})` : ""}
                    </button>
                    <span style={{ fontSize: "0.8rem" }}>
                      {b.selected_edition_language.toUpperCase()} · {b.status}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      ) : (
        <ul style={{ listStyle: "none", padding: 0, display: "grid", gap: "0.45rem" }}>
          {detail.books.map((b) => (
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
              <button
                type="button"
                onClick={() => onSelectBook(b.id)}
                style={{ background: "none", border: "none", color: "inherit", cursor: "pointer" }}
              >
                {b.release_date || b.release_year || "Undated"} — <strong>{b.title}</strong>
              </button>
              <span style={{ fontSize: "0.8rem" }}>
                {b.selected_edition_language.toUpperCase()} · {b.status}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
