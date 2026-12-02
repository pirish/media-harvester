import { useState } from "react";
import type { QualityProfile } from "../../api/client";
import {
  tvApi,
  type MonitoringPolicy,
  type MonitorNewSeasonsPolicy,
  type SeriesType,
  type TvLookupItem,
  type TvRootFolder,
} from "./api";

interface Props {
  profiles: QualityProfile[];
  rootFolders: TvRootFolder[];
  onAdded: (seriesId: string) => Promise<void>;
}

const POLICIES: Array<{ value: MonitoringPolicy; label: string }> = [
  { value: "all", label: "All Episodes" },
  { value: "future", label: "Future Episodes" },
  { value: "missing", label: "Missing Episodes" },
  { value: "existing", label: "Existing Episodes" },
  { value: "first_season", label: "First Season Only" },
  { value: "latest_season", label: "Latest Season Only" },
  { value: "pilot_only", label: "Pilot Episode Only" },
  { value: "none", label: "None" },
];

export function AddSeriesView({ profiles, rootFolders, onAdded }: Props) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<TvLookupItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [seriesType, setSeriesType] = useState<SeriesType>("standard");
  const [monitoringPolicy, setMonitoringPolicy] = useState<MonitoringPolicy>("all");
  const [monitorNewSeasons, setMonitorNewSeasons] = useState<MonitorNewSeasonsPolicy>("all");
  const [seasonFolder, setSeasonFolder] = useState(true);
  const [qualityProfileId, setQualityProfileId] = useState(profiles[0]?.profile_id ?? "");
  const [rootFolderId, setRootFolderId] = useState(rootFolders[0]?.id ?? "");
  const [searchOnAdd, setSearchOnAdd] = useState(false);

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const hits = await tvApi.lookup(query.trim());
      setResults(Array.isArray(hits) ? hits : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Lookup failed");
    } finally {
      setLoading(false);
    }
  };

  const handleAdd = async (item: TvLookupItem) => {
    setError(null);
    try {
      const created = await tvApi.addSeries({
        tvdb_id: item.tvdb_id,
        tmdb_id: item.tmdb_id,
        imdb_id: item.imdb_id,
        title: item.title,
        year: item.year,
        series_type: seriesType,
        monitoring_policy: monitoringPolicy,
        monitor_new_seasons: monitorNewSeasons,
        season_folder: seasonFolder,
        quality_profile_id: qualityProfileId || null,
        root_folder_id: rootFolderId || null,
        search_on_add: searchOnAdd,
      });
      await onAdded(created.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add series");
    }
  };

  return (
    <section aria-label="Add TV Series">
      <form
        onSubmit={handleSearch}
        style={{ display: "flex", gap: "0.5rem", marginBottom: "0.75rem", flexWrap: "wrap" }}
      >
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search TVDB / TMDB by title, tvdb:ID, tmdb:ID, or ttIMDB..."
          style={{ flex: "1 1 280px" }}
        />
        <button type="submit" disabled={loading}>
          {loading ? "Searching..." : "Search TV Shows"}
        </button>
      </form>

      <div
        style={{
          display: "flex",
          gap: "0.5rem",
          flexWrap: "wrap",
          marginBottom: "1rem",
          padding: "0.6rem",
          border: "1px solid #334155",
          borderRadius: 8,
        }}
      >
        <label>
          Type:{" "}
          <select value={seriesType} onChange={(e) => setSeriesType(e.target.value as SeriesType)}>
            <option value="standard">Standard</option>
            <option value="daily">Daily</option>
            <option value="anime">Anime</option>
          </select>
        </label>
        <label>
          Monitoring:{" "}
          <select
            value={monitoringPolicy}
            onChange={(e) => {
              const p = e.target.value as MonitoringPolicy;
              setMonitoringPolicy(p);
              setMonitorNewSeasons(
                ["all", "future", "missing", "latest_season"].includes(p) ? "all" : "none",
              );
            }}
          >
            {POLICIES.map((p) => (
              <option key={p.value} value={p.value}>
                {p.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Monitor New Seasons:{" "}
          <select
            value={monitorNewSeasons}
            onChange={(e) => setMonitorNewSeasons(e.target.value as MonitorNewSeasonsPolicy)}
          >
            <option value="all">All</option>
            <option value="none">None</option>
          </select>
        </label>
        <label>
          Quality Profile:{" "}
          <select value={qualityProfileId} onChange={(e) => setQualityProfileId(e.target.value)}>
            <option value="">Default</option>
            {profiles.map((p) => (
              <option key={p.profile_id} value={p.profile_id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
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
        <label style={{ display: "inline-flex", gap: "0.25rem", alignItems: "center" }}>
          <input
            type="checkbox"
            checked={seasonFolder}
            onChange={(e) => setSeasonFolder(e.target.checked)}
          />
          Season Folders
        </label>
        <label style={{ display: "inline-flex", gap: "0.25rem", alignItems: "center" }}>
          <input
            type="checkbox"
            checked={searchOnAdd}
            onChange={(e) => setSearchOnAdd(e.target.checked)}
          />
          Search on Add
        </label>
      </div>

      {error && (
        <p role="alert" style={{ color: "#f87171" }}>
          {error}
        </p>
      )}

      <div style={{ display: "grid", gap: "0.75rem" }}>
        {results.map((item, idx) => (
          <article
            key={`${item.provider}-${item.tvdb_id ?? item.tmdb_id ?? idx}`}
            style={{
              border: "1px solid #334155",
              borderRadius: 8,
              padding: "0.75rem",
              display: "flex",
              justifyContent: "space-between",
              gap: "1rem",
              alignItems: "center",
            }}
          >
            <div>
              <strong>
                {item.title} {item.year ? `(${item.year})` : ""}
              </strong>{" "}
              <span style={{ fontSize: "0.8rem", opacity: 0.75 }}>
                [{item.provider}] · {item.network || "Unknown Network"} · {item.status}
              </span>
              {item.overview && (
                <p style={{ margin: "0.25rem 0 0", fontSize: "0.85rem", opacity: 0.85 }}>
                  {item.overview}
                </p>
              )}
            </div>
            <div>
              {item.in_library ? (
                <span style={{ color: "#22d3ee", fontWeight: 600 }}>Already in Library</span>
              ) : (
                <button type="button" onClick={() => void handleAdd(item)}>
                  Add Series
                </button>
              )}
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}
