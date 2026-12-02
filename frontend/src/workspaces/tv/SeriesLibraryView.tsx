import { useMemo, useState } from "react";
import type { QualityProfile } from "../../api/client";
import {
  tvApi,
  type MonitorNewSeasonsPolicy,
  type SeriesSummary,
  type SeriesType,
  type TvRootFolder,
} from "./api";

interface Props {
  series: SeriesSummary[];
  profiles: QualityProfile[];
  rootFolders: TvRootFolder[];
  onSelectSeries: (id: string) => void;
  onChanged: () => Promise<void>;
}

type ViewMode = "grid" | "table" | "overview";

export function SeriesLibraryView({
  series,
  profiles,
  rootFolders,
  onSelectSeries,
  onChanged,
}: Props) {
  const [viewMode, setViewMode] = useState<ViewMode>("grid");
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [monitoredFilter, setMonitoredFilter] = useState("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [bulkProfileId, setBulkProfileId] = useState("");
  const [bulkRootId, setBulkRootId] = useState("");
  const [bulkMonitored, setBulkMonitored] = useState<"" | "true" | "false">("");
  const [bulkMonitorNew, setBulkMonitorNew] = useState<"" | MonitorNewSeasonsPolicy>("");
  const [bulkSeriesType, setBulkSeriesType] = useState<"" | SeriesType>("");
  const [bulkMoveFiles, setBulkMoveFiles] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return series.filter((s) => {
      if (q && !s.title.toLowerCase().includes(q) && !s.network.toLowerCase().includes(q)) {
        return false;
      }
      if (statusFilter && s.status !== statusFilter) return false;
      if (typeFilter && s.series_type !== typeFilter) return false;
      if (monitoredFilter === "true" && !s.monitored) return false;
      if (monitoredFilter === "false" && s.monitored) return false;
      return true;
    });
  }, [series, search, statusFilter, typeFilter, monitoredFilter]);

  const toggleSelect = (id: string) => {
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    );
  };

  const applyBulkEdit = async () => {
    if (selectedIds.length === 0) return;
    const payload: Record<string, unknown> = {
      series_ids: selectedIds,
      move_files: bulkMoveFiles,
    };
    if (bulkProfileId) payload.quality_profile_id = bulkProfileId;
    if (bulkRootId) payload.root_folder_id = bulkRootId;
    if (bulkMonitored !== "") payload.monitored = bulkMonitored === "true";
    if (bulkMonitorNew !== "") payload.monitor_new_seasons = bulkMonitorNew;
    if (bulkSeriesType !== "") payload.series_type = bulkSeriesType;

    const res = await tvApi.bulkEdit(payload);
    setStatusMsg(`Updated ${res.affected} series atomically.`);
    setSelectedIds([]);
    await onChanged();
  };

  const applyBulkDelete = async () => {
    if (selectedIds.length === 0) return;
    const res = await tvApi.bulkDelete(selectedIds, false);
    setStatusMsg(`Removed ${res.affected} series (files on disk left untouched).`);
    setSelectedIds([]);
    await onChanged();
  };

  return (
    <section aria-label="TV Series Library">
      <div
        style={{
          display: "flex",
          gap: "0.5rem",
          flexWrap: "wrap",
          alignItems: "center",
          marginBottom: "0.75rem",
        }}
      >
        <input
          type="search"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Filter series by title or network..."
          style={{ flex: "1 1 200px" }}
        />
        <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
          <option value="">All Statuses</option>
          <option value="continuing">Continuing</option>
          <option value="ended">Ended</option>
          <option value="upcoming">Upcoming</option>
        </select>
        <select value={typeFilter} onChange={(e) => setTypeFilter(e.target.value)}>
          <option value="">All Types</option>
          <option value="standard">Standard</option>
          <option value="daily">Daily</option>
          <option value="anime">Anime</option>
        </select>
        <select value={monitoredFilter} onChange={(e) => setMonitoredFilter(e.target.value)}>
          <option value="">Monitored: Any</option>
          <option value="true">Monitored Only</option>
          <option value="false">Unmonitored Only</option>
        </select>
        <div style={{ display: "flex", gap: "0.25rem" }}>
          {(["grid", "table", "overview"] as ViewMode[]).map((mode) => (
            <button
              key={mode}
              type="button"
              onClick={() => setViewMode(mode)}
              style={{
                border: viewMode === mode ? "1px solid #06b6d4" : "1px solid #334155",
                fontWeight: viewMode === mode ? 600 : 400,
              }}
            >
              {mode[0].toUpperCase() + mode.slice(1)}
            </button>
          ))}
        </div>
      </div>

      {selectedIds.length > 0 && (
        <div
          style={{
            border: "1px solid #06b6d4",
            borderRadius: 8,
            padding: "0.75rem",
            marginBottom: "0.75rem",
            display: "flex",
            gap: "0.5rem",
            flexWrap: "wrap",
            alignItems: "center",
          }}
        >
          <strong>Bulk Edit ({selectedIds.length} selected):</strong>
          <select value={bulkProfileId} onChange={(e) => setBulkProfileId(e.target.value)}>
            <option value="">Quality Profile (unchanged)</option>
            {profiles.map((p) => (
              <option key={p.profile_id} value={p.profile_id}>
                {p.name}
              </option>
            ))}
          </select>
          <select value={bulkRootId} onChange={(e) => setBulkRootId(e.target.value)}>
            <option value="">Root Folder (unchanged)</option>
            {rootFolders.map((rf) => (
              <option key={rf.id} value={rf.id}>
                {rf.label || rf.path}
              </option>
            ))}
          </select>
          <select
            value={bulkMonitored}
            onChange={(e) => setBulkMonitored(e.target.value as "" | "true" | "false")}
          >
            <option value="">Monitored (unchanged)</option>
            <option value="true">Monitored</option>
            <option value="false">Unmonitored</option>
          </select>
          <select
            value={bulkMonitorNew}
            onChange={(e) => setBulkMonitorNew(e.target.value as "" | MonitorNewSeasonsPolicy)}
          >
            <option value="">Monitor New Seasons (unchanged)</option>
            <option value="all">All New Seasons</option>
            <option value="none">No New Seasons</option>
          </select>
          <select
            value={bulkSeriesType}
            onChange={(e) => setBulkSeriesType(e.target.value as "" | SeriesType)}
          >
            <option value="">Series Type (unchanged)</option>
            <option value="standard">Standard</option>
            <option value="daily">Daily</option>
            <option value="anime">Anime</option>
          </select>
          <label style={{ display: "inline-flex", gap: "0.25rem", alignItems: "center" }}>
            <input
              type="checkbox"
              checked={bulkMoveFiles}
              onChange={(e) => setBulkMoveFiles(e.target.checked)}
            />
            Move files on Root change
          </label>
          <button type="button" onClick={() => void applyBulkEdit()}>
            Apply Bulk Edit
          </button>
          <button type="button" onClick={() => void applyBulkDelete()}>
            Bulk Remove
          </button>
        </div>
      )}

      {statusMsg && (
        <p role="status" style={{ color: "#22d3ee", marginBottom: "0.5rem" }}>
          {statusMsg}
        </p>
      )}

      {filtered.length === 0 ? (
        <p>No TV series tracked yet. Use Add Series or Library Import to get started.</p>
      ) : viewMode === "table" ? (
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead>
            <tr>
              <th align="left">Sel</th>
              <th align="left">Series</th>
              <th align="left">Type</th>
              <th align="left">Network</th>
              <th align="left">Status</th>
              <th align="left">Episodes</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((s) => (
              <tr key={s.id} style={{ borderTop: "1px solid #334155" }}>
                <td>
                  <input
                    type="checkbox"
                    checked={selectedIds.includes(s.id)}
                    onChange={() => toggleSelect(s.id)}
                  />
                </td>
                <td>
                  <button
                    type="button"
                    onClick={() => onSelectSeries(s.id)}
                    style={{ background: "none", border: "none", color: "#22d3ee", cursor: "pointer" }}
                  >
                    {s.title} {s.year ? `(${s.year})` : ""}
                  </button>
                </td>
                <td>{s.series_type}</td>
                <td>{s.network || "—"}</td>
                <td>{s.status}</td>
                <td>
                  {s.downloaded_episodes}/{s.total_episodes} ({s.percent_complete}%)
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div
          style={{
            display: "grid",
            gridTemplateColumns:
              viewMode === "overview"
                ? "1fr"
                : "repeat(auto-fill, minmax(230px, 1fr))",
            gap: "0.75rem",
          }}
        >
          {filtered.map((s) => (
            <article
              key={s.id}
              style={{
                border: "1px solid #334155",
                borderRadius: 8,
                padding: "0.75rem",
                display: "flex",
                flexDirection: "column",
                gap: "0.4rem",
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <label style={{ display: "inline-flex", gap: "0.35rem", alignItems: "center" }}>
                  <input
                    type="checkbox"
                    checked={selectedIds.includes(s.id)}
                    onChange={() => toggleSelect(s.id)}
                  />
                  <strong
                    onClick={() => onSelectSeries(s.id)}
                    style={{ cursor: "pointer", color: "#22d3ee" }}
                  >
                    {s.title}
                  </strong>
                </label>
                <span style={{ fontSize: "0.75rem", opacity: 0.8 }}>{s.series_type}</span>
              </div>
              <div style={{ fontSize: "0.85rem", opacity: 0.8 }}>
                {s.year ?? "—"} · {s.network || "Unknown Network"} · {s.status}
              </div>
              {viewMode === "overview" && s.overview && (
                <p style={{ margin: "0.25rem 0", fontSize: "0.85rem", opacity: 0.9 }}>{s.overview}</p>
              )}
              <div>
                <div style={{ fontSize: "0.8rem", marginBottom: "0.2rem" }}>
                  Episodes: {s.downloaded_episodes}/{s.total_episodes} ({s.percent_complete}%)
                </div>
                <div style={{ height: 6, background: "#1e293b", borderRadius: 4, overflow: "hidden" }}>
                  <div
                    style={{
                      width: `${Math.min(100, s.percent_complete)}%`,
                      height: "100%",
                      background: "#06b6d4",
                    }}
                  />
                </div>
              </div>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
