import { useMemo, useState } from "react";
import type { QualityProfile } from "../../api/client";
import {
  audiobooksApi,
  formatDurationMinutes,
  formatDurationSeconds,
  type AudiobookAuthorSummary,
  type AudiobooksRootFolder,
  type AudiobookSummary,
} from "./api";

interface Props {
  books: AudiobookSummary[];
  authors: AudiobookAuthorSummary[];
  profiles: QualityProfile[];
  rootFolders: AudiobooksRootFolder[];
  onOpenBook: (id: string) => void;
  onOpenAuthor: (id: string) => void;
  onChanged: () => Promise<void>;
}

export function AudiobooksLibraryView({
  books,
  authors,
  profiles,
  rootFolders,
  onOpenBook,
  onOpenAuthor,
  onChanged,
}: Props) {
  const [viewMode, setViewMode] = useState<"grid" | "table" | "authors">("grid");
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [formatFilter, setFormatFilter] = useState("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [bulkProfileId, setBulkProfileId] = useState("");
  const [bulkRootId, setBulkRootId] = useState("");
  const [bulkMoveFiles, setBulkMoveFiles] = useState(false);
  const [bulkDeleteFiles, setBulkDeleteFiles] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return books.filter((b) => {
      if (statusFilter && b.status !== statusFilter) return false;
      if (formatFilter && (b.asset_format || "").toUpperCase() !== formatFilter) return false;
      if (
        q &&
        !b.title.toLowerCase().includes(q) &&
        !b.author_name.toLowerCase().includes(q) &&
        !(b.series_name || "").toLowerCase().includes(q) &&
        !b.narrators.some((n) => n.toLowerCase().includes(q))
      ) {
        return false;
      }
      return true;
    });
  }, [books, search, statusFilter, formatFilter]);

  const toggleSelect = (id: string) => {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
    );
  };

  const applyBulkEdit = async (monitored?: boolean) => {
    if (selectedIds.length === 0) return;
    const body: Record<string, unknown> = {
      audiobook_ids: selectedIds,
      move_files: bulkMoveFiles,
    };
    if (monitored !== undefined) body.monitored = monitored;
    if (bulkProfileId) body.quality_profile_id = bulkProfileId;
    if (bulkRootId) body.root_folder_id = bulkRootId;
    const res = await audiobooksApi.bulkEdit(body);
    setMsg(`Updated ${res.affected_count} audiobook(s).`);
    setSelectedIds([]);
    await onChanged();
  };

  const applyBulkDelete = async () => {
    if (selectedIds.length === 0) return;
    const res = await audiobooksApi.bulkDelete({
      audiobook_ids: selectedIds,
      delete_files: bulkDeleteFiles,
    });
    setMsg(`Deleted ${res.affected_count} audiobook(s).`);
    setSelectedIds([]);
    await onChanged();
  };

  return (
    <section aria-label="Audiobooks Library">
      <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.75rem" }}>
        <input
          type="text"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Filter by title, author, narrator, series..."
          style={{ flex: "1 1 220px" }}
        />
        <select
          aria-label="Status Filter"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
        >
          <option value="">All Statuses</option>
          <option value="downloaded">Downloaded</option>
          <option value="upgraded">Upgraded</option>
          <option value="missing">Missing</option>
          <option value="upcoming">Upcoming</option>
        </select>
        <select
          aria-label="Format Filter"
          value={formatFilter}
          onChange={(e) => setFormatFilter(e.target.value)}
        >
          <option value="">All Formats</option>
          <option value="M4B">M4B</option>
          <option value="MP3">MP3</option>
          <option value="FLAC">FLAC</option>
          <option value="OPUS">OPUS</option>
        </select>
        <button type="button" onClick={() => setViewMode("grid")}>
          Grid
        </button>
        <button type="button" onClick={() => setViewMode("table")}>
          Table
        </button>
        <button type="button" onClick={() => setViewMode("authors")}>
          Authors ({authors.length})
        </button>
      </div>

      {selectedIds.length > 0 && (
        <div
          style={{
            padding: "0.5rem",
            border: "1px solid #8b5cf6",
            borderRadius: 6,
            marginBottom: "0.75rem",
            display: "flex",
            gap: "0.5rem",
            flexWrap: "wrap",
            alignItems: "center",
          }}
        >
          <strong>{selectedIds.length} selected</strong>
          <select value={bulkProfileId} onChange={(e) => setBulkProfileId(e.target.value)}>
            <option value="">Keep Quality Profile</option>
            {profiles.map((p) => (
              <option key={p.profile_id} value={p.profile_id}>
                {p.name}
              </option>
            ))}
          </select>
          <select value={bulkRootId} onChange={(e) => setBulkRootId(e.target.value)}>
            <option value="">Keep Root Folder</option>
            {rootFolders.map((r) => (
              <option key={r.id} value={r.id}>
                {r.label || r.path}
              </option>
            ))}
          </select>
          <label>
            <input
              type="checkbox"
              checked={bulkMoveFiles}
              onChange={(e) => setBulkMoveFiles(e.target.checked)}
            />{" "}
            Move Files
          </label>
          <button type="button" onClick={() => void applyBulkEdit()}>
            Apply Bulk Edit
          </button>
          <button type="button" onClick={() => void applyBulkEdit(true)}>
            Monitor
          </button>
          <button type="button" onClick={() => void applyBulkEdit(false)}>
            Unmonitor
          </button>
          <label>
            <input
              type="checkbox"
              checked={bulkDeleteFiles}
              onChange={(e) => setBulkDeleteFiles(e.target.checked)}
            />{" "}
            Delete Files
          </label>
          <button type="button" onClick={() => void applyBulkDelete()}>
            Bulk Delete
          </button>
        </div>
      )}

      {msg && <p role="status">{msg}</p>}

      {viewMode === "authors" ? (
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead>
            <tr>
              <th align="left">Author</th>
              <th align="left">Books Owned</th>
              <th align="left">Listening Time</th>
              <th align="left">Monitor Policy</th>
            </tr>
          </thead>
          <tbody>
            {authors.map((a) => (
              <tr key={a.id}>
                <td>
                  <button type="button" onClick={() => onOpenAuthor(a.id)}>
                    {a.name}
                  </button>
                </td>
                <td>
                  {a.downloaded_books} / {a.total_books}
                </td>
                <td>{formatDurationSeconds(a.total_duration_seconds)}</td>
                <td>{a.monitor_new_books}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : viewMode === "table" ? (
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead>
            <tr>
              <th align="left">Sel</th>
              <th align="left">Title</th>
              <th align="left">Author</th>
              <th align="left">Narrator(s)</th>
              <th align="left">Runtime</th>
              <th align="left">Format</th>
              <th align="left">Status</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((b) => (
              <tr key={b.id}>
                <td>
                  <input
                    type="checkbox"
                    aria-label={`Select ${b.title}`}
                    checked={selectedIds.includes(b.id)}
                    onChange={() => toggleSelect(b.id)}
                  />
                </td>
                <td>
                  <button type="button" onClick={() => onOpenBook(b.id)}>
                    {b.title}
                  </button>
                </td>
                <td>
                  <button type="button" onClick={() => onOpenAuthor(b.author_id)}>
                    {b.author_name}
                  </button>
                </td>
                <td>{b.narrators.join(", ") || "—"}</td>
                <td>
                  {b.has_asset
                    ? formatDurationSeconds(b.asset_total_duration_seconds)
                    : formatDurationMinutes(b.duration_minutes)}
                </td>
                <td>
                  {b.asset_format
                    ? `${b.asset_format}${b.asset_has_chapters ? " · Ch" : ""}`
                    : "—"}
                </td>
                <td>{b.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fill, minmax(240px, 1fr))",
            gap: "0.75rem",
          }}
        >
          {filtered.map((b) => (
            <article
              key={b.id}
              style={{
                border: "1px solid #334155",
                borderRadius: 8,
                padding: "0.75rem",
                display: "flex",
                flexDirection: "column",
                gap: "0.35rem",
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <input
                  type="checkbox"
                  aria-label={`Select ${b.title}`}
                  checked={selectedIds.includes(b.id)}
                  onChange={() => toggleSelect(b.id)}
                />
                <span style={{ fontSize: "0.75rem", opacity: 0.85 }}>{b.status}</span>
              </div>
              <button
                type="button"
                onClick={() => onOpenBook(b.id)}
                style={{ textAlign: "left", fontWeight: 700 }}
              >
                {b.title}
              </button>
              <small>{b.author_name}</small>
              <small>Narrator: {b.narrators.join(", ") || "TBA"}</small>
              <small>
                Runtime:{" "}
                {b.has_asset
                  ? formatDurationSeconds(b.asset_total_duration_seconds)
                  : formatDurationMinutes(b.duration_minutes)}{" "}
                · {b.is_abridged ? "Abridged" : "Unabridged"}
              </small>
              {b.series_name && (
                <small>
                  {b.series_name}
                  {b.series_position ? ` #${b.series_position}` : ""}
                </small>
              )}
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
