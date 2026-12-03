import { useState } from "react";
import type { QualityProfile } from "../../api/client";
import {
  booksApi,
  type AuthorSummary,
  type BookMetadataProfile,
  type BookRootFolder,
} from "./api";

interface Props {
  authors: AuthorSummary[];
  qualityProfiles: QualityProfile[];
  metadataProfiles: BookMetadataProfile[];
  rootFolders: BookRootFolder[];
  onSelectAuthor: (authorId: string) => void;
  onRefresh: () => void;
}

export function AuthorLibraryView({
  authors,
  qualityProfiles,
  metadataProfiles,
  rootFolders,
  onSelectAuthor,
  onRefresh,
}: Props) {
  const [search, setSearch] = useState("");
  const [viewMode, setViewMode] = useState<"grid" | "table">("grid");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [bulkQualityId, setBulkQualityId] = useState("");
  const [bulkMetadataId, setBulkMetadataId] = useState("");
  const [bulkRootId, setBulkRootId] = useState("");
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const filtered = authors.filter(
    (a) => !search.trim() || a.name.toLowerCase().includes(search.trim().toLowerCase()),
  );

  const toggleSelect = (id: string) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const applyBulkEdit = async () => {
    if (!selectedIds.length) return;
    const res = await booksApi.bulkEditAuthors({
      author_ids: selectedIds,
      quality_profile_id: bulkQualityId || undefined,
      metadata_profile_id: bulkMetadataId || undefined,
      root_folder_id: bulkRootId || undefined,
    });
    setStatusMsg(`Updated ${res.updated_count} author(s).`);
    setSelectedIds([]);
    onRefresh();
  };

  const applyBulkDelete = async () => {
    if (!selectedIds.length) return;
    const res = await booksApi.bulkDeleteAuthors(selectedIds, false);
    setStatusMsg(`Removed ${res.deleted_count} author(s) from tracking (files left untouched).`);
    setSelectedIds([]);
    onRefresh();
  };

  return (
    <section aria-label="Author Library">
      <div style={{ display: "flex", gap: "0.5rem", alignItems: "center", marginBottom: "0.75rem", flexWrap: "wrap" }}>
        <input
          type="text"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Filter authors..."
          aria-label="Filter authors"
        />
        <button type="button" onClick={() => setViewMode("grid")} aria-pressed={viewMode === "grid"}>
          Grid
        </button>
        <button type="button" onClick={() => setViewMode("table")} aria-pressed={viewMode === "table"}>
          Table
        </button>
      </div>

      {selectedIds.length > 0 && (
        <div
          style={{
            display: "flex",
            gap: "0.5rem",
            flexWrap: "wrap",
            padding: "0.6rem",
            marginBottom: "0.75rem",
            border: "1px solid #ea580c",
            borderRadius: "6px",
          }}
        >
          <span>{selectedIds.length} selected</span>
          <select value={bulkQualityId} onChange={(e) => setBulkQualityId(e.target.value)}>
            <option value="">Keep Quality Profile</option>
            {qualityProfiles.map((qp) => (
              <option key={qp.profile_id} value={qp.profile_id}>
                {qp.name}
              </option>
            ))}
          </select>
          <select value={bulkMetadataId} onChange={(e) => setBulkMetadataId(e.target.value)}>
            <option value="">Keep Metadata Profile</option>
            {metadataProfiles.map((mp) => (
              <option key={mp.id} value={mp.id}>
                {mp.name}
              </option>
            ))}
          </select>
          <select value={bulkRootId} onChange={(e) => setBulkRootId(e.target.value)}>
            <option value="">Keep Root Folder</option>
            {rootFolders.map((rf) => (
              <option key={rf.id} value={rf.id}>
                {rf.label || rf.path}
              </option>
            ))}
          </select>
          <button type="button" onClick={() => void applyBulkEdit()}>
            Apply Bulk Edit
          </button>
          <button type="button" onClick={() => void applyBulkDelete()}>
            Bulk Delete
          </button>
        </div>
      )}

      {statusMsg && <p style={{ fontSize: "0.85rem", color: "#10b981" }}>{statusMsg}</p>}

      {filtered.length === 0 ? (
        <p style={{ opacity: 0.75 }}>No authors tracked yet. Use Add Book / ISBN to get started.</p>
      ) : viewMode === "grid" ? (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(240px, 1fr))", gap: "0.75rem" }}>
          {filtered.map((a) => (
            <div
              key={a.id}
              style={{
                padding: "0.75rem",
                border: "1px solid #334155",
                borderRadius: "8px",
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <label style={{ display: "flex", alignItems: "center", gap: "0.35rem" }}>
                  <input
                    type="checkbox"
                    checked={selectedIds.includes(a.id)}
                    onChange={() => toggleSelect(a.id)}
                    aria-label={`Select ${a.name}`}
                  />
                  <button
                    type="button"
                    onClick={() => onSelectAuthor(a.id)}
                    style={{ background: "none", border: "none", color: "inherit", fontWeight: 700, cursor: "pointer" }}
                  >
                    {a.name}
                  </button>
                </label>
                <span style={{ fontSize: "0.75rem" }}>{a.monitored ? "Monitored" : "Unmonitored"}</span>
              </div>
              <div style={{ fontSize: "0.8rem", opacity: 0.8, marginTop: "0.35rem" }}>
                Books: {a.owned_book_count} / {a.book_count} owned
              </div>
            </div>
          ))}
        </div>
      ) : (
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead>
            <tr>
              <th align="left">Select</th>
              <th align="left">Author</th>
              <th align="left">Books Owned</th>
              <th align="left">Monitored</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((a) => (
              <tr key={a.id}>
                <td>
                  <input
                    type="checkbox"
                    checked={selectedIds.includes(a.id)}
                    onChange={() => toggleSelect(a.id)}
                  />
                </td>
                <td>
                  <button type="button" onClick={() => onSelectAuthor(a.id)}>
                    {a.name}
                  </button>
                </td>
                <td>
                  {a.owned_book_count} / {a.book_count}
                </td>
                <td>{a.monitored ? "Yes" : "No"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
