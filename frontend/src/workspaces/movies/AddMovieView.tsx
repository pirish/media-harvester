import { useState } from "react";
import {
  apiClient,
  type MinimumAvailability,
  type MovieLookupItem,
  type MoviesRootFolder,
  type QualityProfile,
} from "../../api/client";

interface AddMovieViewProps {
  profiles: QualityProfile[];
  rootFolders: MoviesRootFolder[];
  onAdded: (movieId: string) => Promise<void>;
}

export function AddMovieView({ profiles, rootFolders, onAdded }: AddMovieViewProps) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<MovieLookupItem[]>([]);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [selected, setSelected] = useState<MovieLookupItem | null>(null);
  const [profileId, setProfileId] = useState(profiles[0]?.profile_id ?? "");
  const [rootFolderId, setRootFolderId] = useState(rootFolders[0]?.root_folder_id ?? "");
  const [minAvail, setMinAvail] = useState<MinimumAvailability>("released");
  const [monitored, setMonitored] = useState(true);
  const [searchOnAdd, setSearchOnAdd] = useState(false);
  const [tags, setTags] = useState("");
  const [saving, setSaving] = useState(false);

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim()) return;
    setSearching(true);
    setError(null);
    try {
      const items = await apiClient.lookupMovies(query.trim());
      setResults(items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "TMDB lookup failed");
    } finally {
      setSearching(false);
    }
  };

  const handleAdd = async () => {
    if (!selected) return;
    setSaving(true);
    setError(null);
    try {
      const created = await apiClient.addMovie({
        tmdb_id: selected.tmdb_id,
        quality_profile_id: profileId || profiles[0]?.profile_id || null,
        root_folder_id: rootFolderId || rootFolders[0]?.root_folder_id || null,
        minimum_availability: minAvail,
        monitored,
        search_on_add: searchOnAdd,
        tags: tags
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
      });
      setSelected(null);
      await onAdded(created.movie_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add movie");
    } finally {
      setSaving(false);
    }
  };

  return (
    <section aria-label="Add Movie">
      <h3>Search TMDB / IMDB & Add Movie</h3>
      <form onSubmit={(e) => void handleSearch(e)} style={{ display: "flex", gap: "0.5rem", marginBottom: "1rem" }}>
        <input
          type="search"
          aria-label="Search TMDB or IMDB"
          placeholder="Search movie title, tmdb:603, or imdb:tt0133093..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          style={{ flex: 1 }}
        />
        <button type="submit" disabled={searching}>
          {searching ? "Searching..." : "Search TMDB"}
        </button>
      </form>

      {error && <p role="alert" style={{ color: "#f87171" }}>{error}</p>}

      {selected && (
        <div role="dialog" aria-label={`Add ${selected.title}`} style={{ border: "1px solid #f59e0b", padding: "1rem", borderRadius: "8px", marginBottom: "1rem" }}>
          <h4>Add {selected.title} {selected.year ? `(${selected.year})` : ""}</h4>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: "0.75rem" }}>
            <label>
              Root Folder
              <select value={rootFolderId} onChange={(e) => setRootFolderId(e.target.value)}>
                <option value="">Default Movies Root</option>
                {rootFolders.map((rf) => (
                  <option key={rf.root_folder_id} value={rf.root_folder_id}>{rf.label || rf.path}</option>
                ))}
              </select>
            </label>
            <label>
              Quality Profile
              <select value={profileId} onChange={(e) => setProfileId(e.target.value)}>
                {profiles.map((p) => (
                  <option key={p.profile_id} value={p.profile_id}>{p.name}</option>
                ))}
              </select>
            </label>
            <label>
              Minimum Availability
              <select value={minAvail} onChange={(e) => setMinAvail(e.target.value as MinimumAvailability)}>
                <option value="announced">Announced</option>
                <option value="in_cinemas">In Cinemas</option>
                <option value="released">Released</option>
              </select>
            </label>
            <label>
              Tags
              <input value={tags} onChange={(e) => setTags(e.target.value)} placeholder="sci-fi, 4k" />
            </label>
          </div>
          <div style={{ display: "flex", gap: "1rem", marginTop: "0.75rem" }}>
            <label>
              <input type="checkbox" checked={monitored} onChange={(e) => setMonitored(e.target.checked)} /> Monitored
            </label>
            <label>
              <input type="checkbox" checked={searchOnAdd} onChange={(e) => setSearchOnAdd(e.target.checked)} /> Start Search on Add
            </label>
          </div>
          <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.75rem" }}>
            <button type="button" disabled={saving} onClick={() => void handleAdd()}>
              {saving ? "Adding..." : "Confirm Add Movie"}
            </button>
            <button type="button" onClick={() => setSelected(null)}>Cancel</button>
          </div>
        </div>
      )}

      <div style={{ display: "grid", gap: "0.75rem" }}>
        {results.map((item) => (
          <article
            key={item.tmdb_id}
            style={{ display: "flex", gap: "1rem", border: "1px solid #334155", borderRadius: "8px", padding: "0.75rem", alignItems: "flex-start" }}
          >
            {item.poster_url ? (
              <img src={item.poster_url} alt={item.title} style={{ width: "64px", height: "96px", objectFit: "cover", borderRadius: "4px" }} />
            ) : (
              <div style={{ width: "64px", height: "96px", background: "#1e293b", borderRadius: "4px", display: "grid", placeItems: "center", fontSize: "0.7rem" }}>
                TMDB
              </div>
            )}
            <div style={{ flex: 1 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <strong>
                  {item.title} {item.year ? `(${item.year})` : ""}
                </strong>
                {item.in_library ? (
                  <span style={{ color: "#16a34a", fontWeight: 600 }}>Already in Library</span>
                ) : (
                  <button type="button" onClick={() => setSelected(item)}>
                    Add Movie
                  </button>
                )}
              </div>
              <small style={{ opacity: 0.75 }}>
                TMDB #{item.tmdb_id} {item.imdb_id ? `· ${item.imdb_id}` : ""}
              </small>
              <p style={{ margin: "0.4rem 0 0", fontSize: "0.85rem" }}>{item.overview || "No overview."}</p>
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}
