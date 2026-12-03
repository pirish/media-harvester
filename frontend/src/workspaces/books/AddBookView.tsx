import { useState } from "react";
import type { QualityProfile } from "../../api/client";
import {
  booksApi,
  type BookLookupResult,
  type BookMetadataProfile,
  type BookMonitorPolicy,
  type BookRootFolder,
} from "./api";

interface Props {
  qualityProfiles: QualityProfile[];
  metadataProfiles: BookMetadataProfile[];
  rootFolders: BookRootFolder[];
  onAdded: (authorId: string) => void;
}

export function AddBookView({ qualityProfiles, metadataProfiles, rootFolders, onAdded }: Props) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<BookLookupResult[]>([]);
  const [providerUsed, setProviderUsed] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [monitorPolicy, setMonitorPolicy] = useState<BookMonitorPolicy>("specific_book");
  const [rootFolderId, setRootFolderId] = useState(rootFolders[0]?.id ?? "");
  const [qualityProfileId, setQualityProfileId] = useState(qualityProfiles[0]?.profile_id ?? "");
  const [metadataProfileId, setMetadataProfileId] = useState(metadataProfiles[0]?.id ?? "");
  const [searchOnAdd, setSearchOnAdd] = useState(false);

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const res = await booksApi.lookup(query.trim());
      setResults(res.results);
      setProviderUsed(res.provider_used);
      setWarnings(res.warnings);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Lookup failed");
    } finally {
      setLoading(false);
    }
  };

  const handleAdd = async (item: BookLookupResult) => {
    setError(null);
    try {
      const created = await booksApi.addAuthorOrBook({
        provider: item.provider,
        author_external_id: item.author_external_id,
        book_external_id: item.external_id,
        isbn: item.isbn13 || item.isbn10,
        author_name: item.author_name,
        book_title: item.title,
        root_folder_id: rootFolderId || rootFolders[0]?.id || null,
        quality_profile_id: qualityProfileId || qualityProfiles[0]?.profile_id || null,
        metadata_profile_id: metadataProfileId || metadataProfiles[0]?.id || null,
        monitor_policy: monitorPolicy,
        selected_series_title: item.series_title,
        search_on_add: searchOnAdd,
      });
      onAdded(created.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add book");
    }
  };

  return (
    <section aria-label="Add Author or Book">
      <h3>Search &amp; Add Author, Book, or ISBN</h3>
      <form onSubmit={handleSearch} style={{ display: "flex", gap: "0.5rem", marginBottom: "0.75rem" }}>
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search by Author, Book Title, or ISBN (e.g., 978-0441172719)..."
          aria-label="Search Books"
          style={{ flex: 1, padding: "0.45rem" }}
        />
        <button type="submit" disabled={loading}>
          {loading ? "Searching..." : "Search"}
        </button>
      </form>

      <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", marginBottom: "1rem", fontSize: "0.85rem" }}>
        <label>
          Monitor Policy:{" "}
          <select
            value={monitorPolicy}
            onChange={(e) => setMonitorPolicy(e.target.value as BookMonitorPolicy)}
          >
            <option value="specific_book">Specific Book Only</option>
            <option value="series_books">Series Books</option>
            <option value="all_books">All Books</option>
            <option value="future_books">Future Books</option>
            <option value="none">None</option>
          </select>
        </label>
        <label>
          Quality Profile:{" "}
          <select value={qualityProfileId} onChange={(e) => setQualityProfileId(e.target.value)}>
            {qualityProfiles.map((qp) => (
              <option key={qp.profile_id} value={qp.profile_id}>
                {qp.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Metadata Profile:{" "}
          <select value={metadataProfileId} onChange={(e) => setMetadataProfileId(e.target.value)}>
            {metadataProfiles.map((mp) => (
              <option key={mp.id} value={mp.id}>
                {mp.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Root Folder:{" "}
          <select value={rootFolderId} onChange={(e) => setRootFolderId(e.target.value)}>
            {rootFolders.map((rf) => (
              <option key={rf.id} value={rf.id}>
                {rf.label || rf.path}
              </option>
            ))}
          </select>
        </label>
        <label>
          <input
            type="checkbox"
            checked={searchOnAdd}
            onChange={(e) => setSearchOnAdd(e.target.checked)}
          />{" "}
          Search on Add
        </label>
      </div>

      {providerUsed && (
        <p style={{ fontSize: "0.8rem", opacity: 0.75 }}>Metadata provider: {providerUsed}</p>
      )}
      {warnings.map((w, idx) => (
        <p key={idx} style={{ color: "#f59e0b", fontSize: "0.85rem" }}>
          {w}
        </p>
      ))}
      {error && <p style={{ color: "#ef4444" }}>{error}</p>}

      <div style={{ display: "grid", gap: "0.75rem" }}>
        {results.map((item) => (
          <div
            key={`${item.provider}:${item.external_id}`}
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              padding: "0.75rem",
              border: "1px solid #334155",
              borderRadius: "8px",
              gap: "1rem",
            }}
          >
            <div>
              <strong>{item.title}</strong>{" "}
              {item.release_year ? <span>({item.release_year})</span> : null}
              <div style={{ fontSize: "0.85rem", opacity: 0.85 }}>
                Author: {item.author_name}
                {item.series_title
                  ? ` · ${item.series_title}${item.series_position ? ` #${item.series_position}` : ""}`
                  : ""}
              </div>
              <div style={{ fontSize: "0.8rem", opacity: 0.7 }}>
                Language: {item.language.toUpperCase()}
                {item.isbn13 ? ` · ISBN-13: ${item.isbn13}` : ""}
                {item.page_count ? ` · ${item.page_count} pages` : ""}
              </div>
            </div>
            <div>
              {item.in_library ? (
                <span style={{ color: "#10b981", fontWeight: 600 }}>In Library</span>
              ) : (
                <button type="button" onClick={() => void handleAdd(item)}>
                  Add Book
                </button>
              )}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
