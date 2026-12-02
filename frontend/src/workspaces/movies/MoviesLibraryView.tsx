import { useMemo, useState } from "react";
import {
  apiClient,
  type MinimumAvailability,
  type MovieStatus,
  type MovieSummary,
  type MoviesRootFolder,
  type QualityProfile,
} from "../../api/client";

interface MoviesLibraryViewProps {
  movies: MovieSummary[];
  profiles: QualityProfile[];
  rootFolders: MoviesRootFolder[];
  onSelectMovie: (movieId: string) => void;
  onRefresh: () => Promise<void>;
  onNavigateAdd: () => void;
}

const STATUS_COLORS: Record<MovieStatus, string> = {
  downloaded: "#16a34a",
  upgraded: "#0d9488",
  missing: "#dc2626",
  in_cinemas: "#d97706",
  announced: "#6366f1",
  released: "#64748b",
};

export function MoviesLibraryView({
  movies,
  profiles,
  rootFolders,
  onSelectMovie,
  onRefresh,
  onNavigateAdd,
}: MoviesLibraryViewProps) {
  const [viewMode, setViewMode] = useState<"poster" | "table" | "overview">("poster");
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [monitoredFilter, setMonitoredFilter] = useState<string>("all");
  const [sortBy, setSortBy] = useState<"sort_title" | "year" | "added_at" | "size_bytes">("sort_title");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);

  // Bulk Edit modal state
  const [bulkOpen, setBulkOpen] = useState(false);
  const [bulkMonitored, setBulkMonitored] = useState<string>("unchanged");
  const [bulkProfileId, setBulkProfileId] = useState<string>("");
  const [bulkRootId, setBulkRootId] = useState<string>("");
  const [bulkMoveFiles, setBulkMoveFiles] = useState(false);
  const [bulkAvail, setBulkAvail] = useState<string>("");
  const [bulkTags, setBulkTags] = useState("");
  const [bulkTagMode, setBulkTagMode] = useState<"replace" | "add" | "remove">("add");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const profileName = useMemo(
    () => Object.fromEntries(profiles.map((p) => [p.profile_id, p.name])),
    [profiles],
  );

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = movies.filter((m) => {
      if (q && !m.title.toLowerCase().includes(q) && !(m.imdb_id ?? "").toLowerCase().includes(q)) {
        return false;
      }
      if (statusFilter && m.status !== statusFilter) return false;
      if (monitoredFilter === "monitored" && !m.monitored) return false;
      if (monitoredFilter === "unmonitored" && m.monitored) return false;
      return true;
    });
    list.sort((a, b) => {
      if (sortBy === "year") return (b.year ?? 0) - (a.year ?? 0);
      if (sortBy === "size_bytes") return b.size_bytes - a.size_bytes;
      if (sortBy === "added_at") return b.added_at.localeCompare(a.added_at);
      return a.sort_title.localeCompare(b.sort_title);
    });
    return list;
  }, [movies, search, statusFilter, monitoredFilter, sortBy]);

  const toggleSelect = (movieId: string) => {
    setSelectedIds((prev) =>
      prev.includes(movieId) ? prev.filter((id) => id !== movieId) : [...prev, movieId],
    );
  };

  const toggleSelectAll = () => {
    if (selectedIds.length === filtered.length) {
      setSelectedIds([]);
    } else {
      setSelectedIds(filtered.map((m) => m.movie_id));
    }
  };

  const applyBulkEdit = async () => {
    if (!selectedIds.length) return;
    setBusy(true);
    setNotice(null);
    try {
      const res = await apiClient.bulkEditMovies({
        movie_ids: selectedIds,
        monitored:
          bulkMonitored === "unchanged" ? null : bulkMonitored === "true",
        quality_profile_id: bulkProfileId || null,
        root_folder_id: bulkRootId || null,
        move_files: bulkMoveFiles,
        minimum_availability: (bulkAvail || null) as MinimumAvailability | null,
        tags: bulkTags.trim()
          ? bulkTags
              .split(",")
              .map((t) => t.trim())
              .filter(Boolean)
          : null,
        tag_mode: bulkTagMode,
      });
      setNotice(`Updated ${res.affected_count} movie(s).`);
      setBulkOpen(false);
      setSelectedIds([]);
      await onRefresh();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Bulk edit failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-label="Movies Library">
      <div className="panel-toolbar" style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", marginBottom: "1rem", alignItems: "center" }}>
        <input
          type="search"
          aria-label="Filter movies"
          placeholder="Filter by title or IMDB ID..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select aria-label="Filter by status" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
          <option value="">All Statuses</option>
          <option value="downloaded">Downloaded</option>
          <option value="upgraded">Upgraded</option>
          <option value="missing">Missing</option>
          <option value="in_cinemas">In Cinemas</option>
          <option value="announced">Announced</option>
        </select>
        <select aria-label="Filter by monitored" value={monitoredFilter} onChange={(e) => setMonitoredFilter(e.target.value)}>
          <option value="all">All Monitoring</option>
          <option value="monitored">Monitored</option>
          <option value="unmonitored">Unmonitored</option>
        </select>
        <select
          aria-label="Sort movies"
          value={sortBy}
          onChange={(e) => setSortBy(e.target.value as typeof sortBy)}
        >
          <option value="sort_title">Sort: Title</option>
          <option value="year">Sort: Year</option>
          <option value="added_at">Sort: Added</option>
          <option value="size_bytes">Sort: Size</option>
        </select>
        <div role="group" aria-label="View mode" style={{ display: "flex", gap: "0.25rem" }}>
          <button type="button" onClick={() => setViewMode("poster")} aria-pressed={viewMode === "poster"}>
            Poster Grid
          </button>
          <button type="button" onClick={() => setViewMode("table")} aria-pressed={viewMode === "table"}>
            Table
          </button>
          <button type="button" onClick={() => setViewMode("overview")} aria-pressed={viewMode === "overview"}>
            Overview
          </button>
        </div>
        <button type="button" onClick={toggleSelectAll}>
          {selectedIds.length === filtered.length && filtered.length > 0 ? "Clear Selection" : "Select All"}
        </button>
        {selectedIds.length > 0 && (
          <button type="button" onClick={() => setBulkOpen(true)}>
            Bulk Edit ({selectedIds.length})
          </button>
        )}
        <button type="button" onClick={onNavigateAdd} style={{ marginLeft: "auto" }}>
          + Add Movie
        </button>
      </div>

      {notice && <p role="status">{notice}</p>}

      {bulkOpen && (
        <div role="dialog" aria-label="Bulk Edit Movies" style={{ border: "1px solid #f59e0b", padding: "1rem", borderRadius: "8px", marginBottom: "1rem" }}>
          <h4>Bulk Edit {selectedIds.length} Selected Movies</h4>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: "0.75rem" }}>
            <label>
              Monitored
              <select value={bulkMonitored} onChange={(e) => setBulkMonitored(e.target.value)}>
                <option value="unchanged">Unchanged</option>
                <option value="true">Monitored</option>
                <option value="false">Unmonitored</option>
              </select>
            </label>
            <label>
              Quality Profile
              <select value={bulkProfileId} onChange={(e) => setBulkProfileId(e.target.value)}>
                <option value="">Unchanged</option>
                {profiles.map((p) => (
                  <option key={p.profile_id} value={p.profile_id}>{p.name}</option>
                ))}
              </select>
            </label>
            <label>
              Minimum Availability
              <select value={bulkAvail} onChange={(e) => setBulkAvail(e.target.value)}>
                <option value="">Unchanged</option>
                <option value="announced">Announced</option>
                <option value="in_cinemas">In Cinemas</option>
                <option value="released">Released</option>
              </select>
            </label>
            <label>
              Root Folder
              <select value={bulkRootId} onChange={(e) => setBulkRootId(e.target.value)}>
                <option value="">Unchanged</option>
                {rootFolders.map((rf) => (
                  <option key={rf.root_folder_id} value={rf.root_folder_id}>{rf.label || rf.path}</option>
                ))}
              </select>
            </label>
            <label>
              Tags (comma-separated)
              <input value={bulkTags} onChange={(e) => setBulkTags(e.target.value)} placeholder="4k, favorite" />
            </label>
            <label>
              Tag Mode
              <select value={bulkTagMode} onChange={(e) => setBulkTagMode(e.target.value as typeof bulkTagMode)}>
                <option value="add">Add</option>
                <option value="replace">Replace</option>
                <option value="remove">Remove</option>
              </select>
            </label>
          </div>
          {bulkRootId && (
            <label style={{ display: "block", marginTop: "0.5rem" }}>
              <input
                type="checkbox"
                checked={bulkMoveFiles}
                onChange={(e) => setBulkMoveFiles(e.target.checked)}
              />{" "}
              Move existing files on disk to new Root Folder (unchecked leaves files untouched)
            </label>
          )}
          <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.75rem" }}>
            <button type="button" disabled={busy} onClick={() => void applyBulkEdit()}>
              {busy ? "Applying..." : "Apply Bulk Edit"}
            </button>
            <button type="button" onClick={() => setBulkOpen(false)}>Cancel</button>
          </div>
        </div>
      )}

      {filtered.length === 0 ? (
        <div style={{ padding: "2rem", textAlign: "center", border: "1px dashed #334155", borderRadius: "8px" }}>
          <p>No movies match the current filter.</p>
          <button type="button" onClick={onNavigateAdd}>Search TMDB & Add Movie</button>
        </div>
      ) : viewMode === "poster" ? (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(170px, 1fr))", gap: "1rem" }}>
          {filtered.map((m) => (
            <article
              key={m.movie_id}
              style={{ border: "1px solid #334155", borderRadius: "8px", padding: "0.75rem", display: "flex", flexDirection: "column", gap: "0.4rem" }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <input
                  type="checkbox"
                  aria-label={`Select ${m.title}`}
                  checked={selectedIds.includes(m.movie_id)}
                  onChange={() => toggleSelect(m.movie_id)}
                />
                <span style={{ fontSize: "0.75rem", fontWeight: 600, color: STATUS_COLORS[m.status] }}>
                  {m.status}
                </span>
              </div>
              {m.poster_url ? (
                <img
                  src={m.poster_url}
                  alt={`${m.title} poster`}
                  style={{ width: "100%", height: "210px", objectFit: "cover", borderRadius: "6px" }}
                />
              ) : (
                <div style={{ width: "100%", height: "210px", background: "#1e293b", borderRadius: "6px", display: "grid", placeItems: "center", fontSize: "0.8rem" }}>
                  No Poster
                </div>
              )}
              <button
                type="button"
                onClick={() => onSelectMovie(m.movie_id)}
                style={{ textAlign: "left", background: "transparent", border: "none", padding: 0, cursor: "pointer", fontWeight: 600, color: "inherit" }}
              >
                {m.title} {m.year ? `(${m.year})` : ""}
              </button>
              <small style={{ opacity: 0.75 }}>
                {m.file_quality_title ?? profileName[m.quality_profile_id] ?? "Profile"}
              </small>
            </article>
          ))}
        </div>
      ) : viewMode === "table" ? (
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead>
            <tr>
              <th />
              <th>Title</th>
              <th>Year</th>
              <th>Status</th>
              <th>Quality Profile</th>
              <th>File Quality</th>
              <th>Monitored</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((m) => (
              <tr key={m.movie_id}>
                <td>
                  <input
                    type="checkbox"
                    aria-label={`Select ${m.title}`}
                    checked={selectedIds.includes(m.movie_id)}
                    onChange={() => toggleSelect(m.movie_id)}
                  />
                </td>
                <td>
                  <button type="button" onClick={() => onSelectMovie(m.movie_id)}>{m.title}</button>
                </td>
                <td>{m.year ?? "—"}</td>
                <td style={{ color: STATUS_COLORS[m.status] }}>{m.status}</td>
                <td>{profileName[m.quality_profile_id] ?? m.quality_profile_id}</td>
                <td>{m.file_quality_title ?? "Missing"}</td>
                <td>{m.monitored ? "Yes" : "No"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
          {filtered.map((m) => (
            <article key={m.movie_id} style={{ border: "1px solid #334155", borderRadius: "8px", padding: "0.75rem" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <button type="button" onClick={() => onSelectMovie(m.movie_id)} style={{ fontWeight: 700 }}>
                  {m.title} {m.year ? `(${m.year})` : ""}
                </button>
                <span style={{ color: STATUS_COLORS[m.status] }}>{m.status}</span>
              </div>
              <p style={{ margin: "0.35rem 0", fontSize: "0.85rem", opacity: 0.85 }}>
                Availability: {m.minimum_availability} · Profile: {profileName[m.quality_profile_id] ?? m.quality_profile_id} · Folder: {m.folder_path || "Unassigned"}
              </p>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
