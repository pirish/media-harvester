import { useState } from "react";
import type { QualityProfile } from "../../api/client";
import {
  audiobooksApi,
  formatDurationMinutes,
  type AudiobookLookupItem,
  type AudiobooksRootFolder,
  type MonitorMode,
} from "./api";

interface Props {
  profiles: QualityProfile[];
  rootFolders: AudiobooksRootFolder[];
  onAdded: () => Promise<void>;
  onOpenBook: (id: string) => void;
}

export function AddAudiobookView({ profiles, rootFolders, onAdded, onOpenBook }: Props) {
  const [query, setQuery] = useState("");
  const [searchKind, setSearchKind] = useState<"audiobook" | "author">("audiobook");
  const [results, setResults] = useState<AudiobookLookupItem[]>([]);
  const [qualityProfileId, setQualityProfileId] = useState(profiles[0]?.profile_id || "");
  const [rootFolderId, setRootFolderId] = useState(rootFolders[0]?.id || "");
  const [monitorMode, setMonitorMode] = useState<MonitorMode>("selected_book");
  const [searchOnAdd, setSearchOnAdd] = useState(false);
  const [loading, setLoading] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim()) return;
    setLoading(true);
    setError(null);
    setStatusMsg(null);
    try {
      const hits = await audiobooksApi.lookup(query.trim(), searchKind);
      setResults(Array.isArray(hits) ? hits : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Lookup failed");
    } finally {
      setLoading(false);
    }
  };

  const handleAdd = async (item: AudiobookLookupItem) => {
    setError(null);
    setStatusMsg(null);
    try {
      if (item.kind === "author") {
        await audiobooksApi.addAuthor({
          name: item.title,
          external_id: item.asin || item.external_id,
          monitor_mode: monitorMode === "selected_book" ? "all_books" : monitorMode,
          quality_profile_id: qualityProfileId || null,
          root_folder_id: rootFolderId || null,
          search_on_add: searchOnAdd,
        });
        setStatusMsg(`Added Author "${item.title}".`);
      } else {
        const created = await audiobooksApi.addAudiobook({
          asin: item.asin,
          isbn: item.isbn,
          openlibrary_key: item.openlibrary_key,
          title: item.title,
          author_name: item.authors[0] || "Unknown Author",
          narrators: item.narrators,
          series_name: item.series_name,
          series_position: item.series_position,
          duration_minutes: item.duration_minutes,
          is_abridged: item.is_abridged,
          release_date: item.release_date,
          quality_profile_id: qualityProfileId || null,
          root_folder_id: rootFolderId || null,
          monitor_mode: monitorMode,
          search_on_add: searchOnAdd,
        });
        setStatusMsg(`Added Audiobook "${created.title}".`);
      }
      await onAdded();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add item");
    }
  };

  return (
    <section aria-label="Add Audiobook or Author">
      <h3>Add Audiobook / Author / ASIN</h3>
      <form
        onSubmit={handleSearch}
        style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.75rem" }}
      >
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search title, author, narrator, or ASIN (e.g., B08G9PRS1K)..."
          style={{ flex: "1 1 280px" }}
        />
        <select
          aria-label="Search Kind"
          value={searchKind}
          onChange={(e) => setSearchKind(e.target.value as "audiobook" | "author")}
        >
          <option value="audiobook">Audiobook / ASIN</option>
          <option value="author">Author</option>
        </select>
        <button type="submit" disabled={loading}>
          {loading ? "Searching..." : "Search"}
        </button>
      </form>

      <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", marginBottom: "1rem" }}>
        <label>
          Root Folder:{" "}
          <select value={rootFolderId} onChange={(e) => setRootFolderId(e.target.value)}>
            <option value="">Default</option>
            {rootFolders.map((rf) => (
              <option key={rf.id} value={rf.id}>
                {rf.label || rf.path}
              </option>
            ))}
          </select>
        </label>
        <label>
          Quality Profile:{" "}
          <select value={qualityProfileId} onChange={(e) => setQualityProfileId(e.target.value)}>
            {profiles.map((p) => (
              <option key={p.profile_id} value={p.profile_id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Monitor Mode:{" "}
          <select
            aria-label="Monitor Mode"
            value={monitorMode}
            onChange={(e) => setMonitorMode(e.target.value as MonitorMode)}
          >
            <option value="selected_book">Selected Book Only</option>
            <option value="all_books">All Books</option>
            <option value="future_releases">Future Releases Only</option>
            <option value="none">None</option>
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

      {statusMsg && <p role="status">{statusMsg}</p>}
      {error && <p role="alert" style={{ color: "#dc2626" }}>{error}</p>}

      <div style={{ display: "grid", gap: "0.75rem" }}>
        {results.map((item) => (
          <article
            key={item.external_id}
            style={{
              display: "flex",
              gap: "0.75rem",
              padding: "0.75rem",
              border: "1px solid #334155",
              borderRadius: "8px",
            }}
          >
            {item.cover_url ? (
              <img
                src={item.cover_url}
                alt={item.title}
                style={{ width: 64, height: 64, objectFit: "cover", borderRadius: 6 }}
              />
            ) : (
              <div
                style={{
                  width: 64,
                  height: 64,
                  borderRadius: 6,
                  background: "#4c1d95",
                  display: "grid",
                  placeItems: "center",
                  color: "#fff",
                  fontSize: "0.75rem",
                }}
              >
                Audio
              </div>
            )}
            <div style={{ flex: 1 }}>
              <strong>{item.title}</strong>{" "}
              {item.release_year ? <span>({item.release_year})</span> : null}
              <div style={{ fontSize: "0.875rem", opacity: 0.85 }}>
                {item.authors.join(", ")}
                {item.narrators.length > 0 ? ` · Narrated by ${item.narrators.join(", ")}` : ""}
              </div>
              <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginTop: "0.25rem", fontSize: "0.8rem" }}>
                <span>Runtime: {formatDurationMinutes(item.duration_minutes)}</span>
                <span>{item.is_abridged ? "Abridged" : "Unabridged"}</span>
                {item.series_name && (
                  <span>
                    Series: {item.series_name}
                    {item.series_position ? ` #${item.series_position}` : ""}
                  </span>
                )}
                {item.asin && <span>ASIN: {item.asin}</span>}
                <span>Source: {item.source}</span>
              </div>
            </div>
            <div>
              {item.in_library && item.existing_id ? (
                <button type="button" onClick={() => onOpenBook(item.existing_id!)}>
                  In Library
                </button>
              ) : (
                <button type="button" onClick={() => void handleAdd(item)}>
                  Add {item.kind === "author" ? "Author" : "Audiobook"}
                </button>
              )}
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}
