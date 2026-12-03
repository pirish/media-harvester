import { useCallback, useEffect, useState } from "react";
import { booksApi, type BookDetail, type EvaluatedReleaseCandidate } from "./api";

interface Props {
  bookId: string;
  onBack: () => void;
}

export function BookDetailView({ bookId, onBack }: Props) {
  const [detail, setDetail] = useState<BookDetail | null>(null);
  const [releases, setReleases] = useState<EvaluatedReleaseCandidate[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    const d = await booksApi.getBookDetail(bookId);
    setDetail(d);
  }, [bookId]);

  useEffect(() => {
    void load();
  }, [load]);

  if (!detail) return <p>Loading book details...</p>;

  const handleSelectEdition = async (editionId: string) => {
    const updated = await booksApi.updateBook(bookId, { selected_edition_id: editionId });
    setDetail(updated);
    setStatusMsg("Preferred edition updated.");
  };

  const handleInteractiveSearch = async () => {
    setSearching(true);
    try {
      const res = await booksApi.getBookReleases(bookId);
      setReleases(res.candidates);
    } finally {
      setSearching(false);
    }
  };

  const handleGrab = async (item: EvaluatedReleaseCandidate) => {
    await booksApi.grabBookRelease(bookId, {
      guid: item.candidate.guid,
      indexer_id: item.candidate.indexer_id,
      title: item.candidate.title,
      protocol: item.candidate.protocol,
      download_url: item.candidate.download_url,
      magnet_uri: item.candidate.magnet_uri,
      info_hash: item.candidate.info_hash,
      size_bytes: item.candidate.size_bytes,
    });
    setStatusMsg(`Grabbed '${item.candidate.title}'.`);
  };

  return (
    <section aria-label="Book Detail">
      <button type="button" onClick={onBack}>
        ← Back
      </button>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem", marginTop: "0.5rem" }}>
        <div>
          <h3 style={{ margin: 0 }}>{detail.title}</h3>
          <p style={{ margin: "0.2rem 0 0", fontSize: "0.85rem", opacity: 0.8 }}>
            {detail.author_name}
            {detail.series_title ? ` · ${detail.series_title} #${detail.series_position || "?"}` : ""}
            {detail.release_year ? ` · ${detail.release_year}` : ""}
          </p>
        </div>
        <div style={{ display: "flex", gap: "0.4rem" }}>
          <button type="button" onClick={() => void handleInteractiveSearch()} disabled={searching}>
            {searching ? "Searching..." : "Interactive Search"}
          </button>
          <button
            type="button"
            onClick={async () => {
              const res = await booksApi.searchBook(bookId);
              setStatusMsg(res.messages[0] || "Automatic search completed.");
            }}
          >
            Automatic Search
          </button>
        </div>
      </div>

      {statusMsg && <p style={{ color: "#10b981", fontSize: "0.85rem" }}>{statusMsg}</p>}

      <h4>Editions ({detail.editions.length})</h4>
      <ul style={{ listStyle: "none", padding: 0, display: "grid", gap: "0.4rem" }}>
        {detail.editions.map((ed) => (
          <li
            key={ed.id}
            style={{
              display: "flex",
              justifyContent: "space-between",
              padding: "0.5rem",
              border: `1px solid ${ed.id === detail.selected_edition_id ? "#ea580c" : "#334155"}`,
              borderRadius: "6px",
            }}
          >
            <div>
              <strong>{ed.title}</strong> ({ed.language.toUpperCase()})
              <div style={{ fontSize: "0.8rem", opacity: 0.75 }}>
                {ed.isbn13 ? `ISBN-13: ${ed.isbn13}` : ed.isbn10 ? `ISBN-10: ${ed.isbn10}` : "No ISBN"}
                {ed.publisher ? ` · ${ed.publisher}` : ""}
                {ed.page_count ? ` · ${ed.page_count}p` : ""}
              </div>
            </div>
            <button
              type="button"
              disabled={ed.id === detail.selected_edition_id}
              onClick={() => void handleSelectEdition(ed.id)}
            >
              {ed.id === detail.selected_edition_id ? "Selected" : "Use Edition"}
            </button>
          </li>
        ))}
      </ul>

      <h4>Owned Files ({detail.files.length})</h4>
      {detail.files.length === 0 ? (
        <p style={{ opacity: 0.75, fontSize: "0.85rem" }}>No files imported yet.</p>
      ) : (
        <ul style={{ listStyle: "none", padding: 0 }}>
          {detail.files.map((f) => (
            <li key={f.id} style={{ padding: "0.45rem", border: "1px solid #334155", borderRadius: "6px", marginBottom: "0.35rem" }}>
              <strong>{f.format.toUpperCase()}</strong> · {f.relative_path} ({Math.round(f.size_bytes / 1024)} KB)
            </li>
          ))}
        </ul>
      )}

      {releases !== null && (
        <div style={{ marginTop: "1rem" }}>
          <h4>Interactive Search Releases ({releases.length})</h4>
          {releases.length === 0 ? (
            <p style={{ opacity: 0.75 }}>No candidates returned by Books indexers.</p>
          ) : (
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.85rem" }}>
              <thead>
                <tr>
                  <th align="left">Title</th>
                  <th align="left">Format</th>
                  <th align="left">Status / Rejections</th>
                  <th align="left">Action</th>
                </tr>
              </thead>
              <tbody>
                {releases.map((ev) => (
                  <tr key={ev.candidate.guid}>
                    <td>{ev.candidate.title}</td>
                    <td>{ev.decision.quality_title}</td>
                    <td>
                      {ev.decision.approved ? (
                        <span style={{ color: "#10b981" }}>Approved</span>
                      ) : (
                        <span style={{ color: "#f87171" }}>
                          {ev.decision.rejections.map((r) => r.message).join("; ")}
                        </span>
                      )}
                    </td>
                    <td>
                      <button type="button" onClick={() => void handleGrab(ev)}>
                        Grab
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </section>
  );
}
