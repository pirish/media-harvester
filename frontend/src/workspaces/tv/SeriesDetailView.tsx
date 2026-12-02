import { useCallback, useEffect, useState } from "react";
import {
  tvApi,
  type SeriesDetail,
  type TvHistoryItem,
  type TvInteractiveCandidate,
  type TvRenamePreviewItem,
} from "./api";

interface Props {
  seriesId: string;
  onBack: () => void;
  onDeleted: () => Promise<void>;
}

export function SeriesDetailView({ seriesId, onBack, onDeleted }: Props) {
  const [detail, setDetail] = useState<SeriesDetail | null>(null);
  const [collapsedSeasons, setCollapsedSeasons] = useState<Record<number, boolean>>({});
  const [activeSubTab, setActiveSubTab] = useState<"seasons" | "mappings" | "history">("seasons");
  const [history, setHistory] = useState<TvHistoryItem[]>([]);
  const [candidates, setCandidates] = useState<TvInteractiveCandidate[] | null>(null);
  const [searchScopeLabel, setSearchScopeLabel] = useState("");
  const [renameItems, setRenameItems] = useState<TvRenamePreviewItem[] | null>(null);
  const [sceneSeason, setSceneSeason] = useState("");
  const [targetSeason, setTargetSeason] = useState("");
  const [epOffset, setEpOffset] = useState("0");
  const [absOffset, setAbsOffset] = useState("0");
  const [mapNote, setMapNote] = useState("");
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    try {
      const d = await tvApi.getSeries(seriesId);
      setDetail(d);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load series");
    }
  }, [seriesId]);

  useEffect(() => {
    void reload();
  }, [reload]);

  useEffect(() => {
    if (activeSubTab === "history") {
      void tvApi.listHistory().then(setHistory);
    }
  }, [activeSubTab]);

  if (!detail) {
    return <p>{error ?? "Loading series details..."}</p>;
  }

  const handleRefresh = async () => {
    setError(null);
    const updated = await tvApi.refreshSeries(detail.id);
    setDetail(updated);
    setStatusMsg("Series metadata refreshed.");
  };

  const handleDelete = async (deleteFiles: boolean) => {
    await tvApi.deleteSeries(detail.id, deleteFiles);
    await onDeleted();
  };

  const handleInteractiveSearch = async (seasonNumber?: number, episodeId?: string) => {
    setError(null);
    setSearchScopeLabel(
      episodeId ? "Episode" : seasonNumber !== undefined ? `Season ${seasonNumber}` : "Series",
    );
    const res = await tvApi.interactiveSearch(detail.id, { seasonNumber, episodeId });
    setCandidates(res.candidates);
  };

  const handleGrab = async (c: TvInteractiveCandidate) => {
    await tvApi.grabRelease(detail.id, {
      indexer_id: c.indexer_id,
      title: c.title,
      protocol: c.protocol,
      download_url: c.download_url,
      size_bytes: c.size_bytes,
      season_number: c.season_number,
      force: !c.approved,
    });
    setStatusMsg(`Grabbed "${c.title}" -> delegated to external download client.`);
  };

  const handleRenamePreview = async (seasonNumber?: number) => {
    const items = await tvApi.renamePreview(detail.id, seasonNumber);
    setRenameItems(items);
  };

  const handleRenameApply = async () => {
    const res = await tvApi.renameApply(detail.id);
    setStatusMsg(`Renamed ${res.renamed} file(s), skipped ${res.skipped}.`);
    setRenameItems(null);
    await reload();
  };

  const handleAddSceneMapping = async (e: React.FormEvent) => {
    e.preventDefault();
    await tvApi.createSceneMapping(detail.id, {
      scene_season: sceneSeason ? Number(sceneSeason) : null,
      target_season: targetSeason ? Number(targetSeason) : null,
      episode_offset: Number(epOffset || "0"),
      absolute_offset: Number(absOffset || "0"),
      note: mapNote,
    });
    setSceneSeason("");
    setTargetSeason("");
    setEpOffset("0");
    setAbsOffset("0");
    setMapNote("");
    await reload();
  };

  return (
    <section aria-label="TV Series Detail">
      <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.75rem" }}>
        <button type="button" onClick={onBack}>
          ← Back to Library
        </button>
        <button type="button" onClick={() => void handleRefresh()}>
          Refresh Metadata
        </button>
        <button type="button" onClick={() => void handleInteractiveSearch()}>
          Interactive Search
        </button>
        <button type="button" onClick={() => void handleRenamePreview()}>
          Organize / Rename Preview
        </button>
        <button type="button" onClick={() => void handleDelete(false)}>
          Remove Series
        </button>
      </div>

      <header style={{ marginBottom: "1rem" }}>
        <h3 style={{ margin: "0 0 0.25rem", color: "#22d3ee" }}>
          {detail.title} {detail.year ? `(${detail.year})` : ""}
        </h3>
        <div style={{ fontSize: "0.85rem", opacity: 0.85 }}>
          Type: <strong>{detail.series_type}</strong> · Status: <strong>{detail.status}</strong> ·
          Network: {detail.network || "—"} · Monitor New Seasons:{" "}
          <strong>{detail.monitor_new_seasons}</strong> · Episodes:{" "}
          {detail.downloaded_episodes}/{detail.total_episodes} ({detail.percent_complete}%)
        </div>
        {detail.overview && <p style={{ marginTop: "0.5rem" }}>{detail.overview}</p>}
      </header>

      {statusMsg && (
        <p role="status" style={{ color: "#22d3ee" }}>
          {statusMsg}
        </p>
      )}
      {error && (
        <p role="alert" style={{ color: "#f87171" }}>
          {error}
        </p>
      )}

      {renameItems && (
        <div
          style={{
            border: "1px solid #06b6d4",
            borderRadius: 8,
            padding: "0.75rem",
            marginBottom: "1rem",
          }}
        >
          <h4 style={{ marginTop: 0 }}>Organize / Rename Dry-Run Preview</h4>
          {renameItems.length === 0 ? (
            <p>No episode files tracked for rename.</p>
          ) : (
            <ul>
              {renameItems.map((r) => (
                <li key={r.episode_file_id} style={{ fontSize: "0.85rem" }}>
                  {r.existing_path} → <strong>{r.new_path}</strong> ({r.changed ? "rename" : "unchanged"})
                </li>
              ))}
            </ul>
          )}
          <div style={{ display: "flex", gap: "0.5rem" }}>
            <button type="button" onClick={() => void handleRenameApply()}>
              Apply Rename
            </button>
            <button type="button" onClick={() => setRenameItems(null)}>
              Close
            </button>
          </div>
        </div>
      )}

      {candidates && (
        <div
          style={{
            border: "1px solid #06b6d4",
            borderRadius: 8,
            padding: "0.75rem",
            marginBottom: "1rem",
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h4 style={{ margin: 0 }}>Interactive Search ({searchScopeLabel})</h4>
            <button type="button" onClick={() => setCandidates(null)}>
              Close
            </button>
          </div>
          {candidates.length === 0 ? (
            <p>No candidates returned by enabled TV indexers.</p>
          ) : (
            <table style={{ width: "100%", borderCollapse: "collapse", marginTop: "0.5rem" }}>
              <thead>
                <tr>
                  <th align="left">Release</th>
                  <th align="left">Quality</th>
                  <th align="left">CF</th>
                  <th align="left">Status</th>
                  <th align="left">Action</th>
                </tr>
              </thead>
              <tbody>
                {candidates.map((c, idx) => (
                  <tr key={`${c.indexer_id}-${idx}`} style={{ borderTop: "1px solid #334155" }}>
                    <td>
                      {c.title}
                      {c.is_season_pack ? " [Season Pack]" : ""}
                      {c.subgroup ? ` [${c.subgroup}]` : ""}
                      {c.dual_audio ? " [Dual Audio]" : ""}
                    </td>
                    <td>{c.quality_title}</td>
                    <td>{c.custom_format_score}</td>
                    <td>{c.approved ? "Approved" : c.rejection_reasons.join("; ")}</td>
                    <td>
                      <button type="button" onClick={() => void handleGrab(c)}>
                        {c.approved ? "Grab" : "Force Grab"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      <div style={{ display: "flex", gap: "0.5rem", marginBottom: "0.75rem" }}>
        <button type="button" onClick={() => setActiveSubTab("seasons")}>
          Seasons ({detail.seasons.length})
        </button>
        <button type="button" onClick={() => setActiveSubTab("mappings")}>
          Scene Mappings ({detail.scene_mappings.length})
        </button>
        <button type="button" onClick={() => setActiveSubTab("history")}>
          History
        </button>
      </div>

      {activeSubTab === "seasons" && (
        <div style={{ display: "grid", gap: "0.75rem" }}>
          {detail.seasons.map((season) => {
            const collapsed = Boolean(collapsedSeasons[season.season_number]);
            return (
              <div
                key={season.id}
                style={{ border: "1px solid #334155", borderRadius: 8, padding: "0.75rem" }}
              >
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: "0.5rem",
                    flexWrap: "wrap",
                  }}
                >
                  <button
                    type="button"
                    onClick={() =>
                      setCollapsedSeasons((prev) => ({
                        ...prev,
                        [season.season_number]: !prev[season.season_number],
                      }))
                    }
                    style={{ background: "none", border: "none", color: "#22d3ee", fontWeight: 600 }}
                  >
                    {collapsed ? "▶" : "▼"} {season.title} ({season.downloaded_episodes}/
                    {season.total_episodes} · {season.percent_complete}%)
                  </button>
                  <div style={{ display: "flex", gap: "0.4rem", alignItems: "center" }}>
                    <label style={{ display: "inline-flex", gap: "0.25rem", alignItems: "center" }}>
                      <input
                        type="checkbox"
                        checked={season.monitored}
                        onChange={(e) =>
                          void tvApi
                            .toggleSeasonMonitor(detail.id, season.season_number, e.target.checked)
                            .then(setDetail)
                        }
                      />
                      Monitored
                    </label>
                    <button
                      type="button"
                      onClick={() => void handleInteractiveSearch(season.season_number)}
                    >
                      Search Season
                    </button>
                  </div>
                </div>
                {!collapsed && (
                  <table style={{ width: "100%", borderCollapse: "collapse", marginTop: "0.5rem" }}>
                    <thead>
                      <tr>
                        <th align="left">Mon</th>
                        <th align="left">#</th>
                        <th align="left">Title</th>
                        <th align="left">Air Date</th>
                        <th align="left">Status / Quality</th>
                        <th align="left">Search</th>
                      </tr>
                    </thead>
                    <tbody>
                      {season.episodes.map((ep) => (
                        <tr key={ep.id} style={{ borderTop: "1px solid #1e293b" }}>
                          <td>
                            <input
                              type="checkbox"
                              checked={ep.monitored}
                              onChange={(e) =>
                                void tvApi
                                  .toggleEpisodeMonitor(ep.id, e.target.checked)
                                  .then(() => reload())
                              }
                            />
                          </td>
                          <td>
                            {ep.episode_number}
                            {ep.absolute_episode_number ? ` (#${ep.absolute_episode_number})` : ""}
                          </td>
                          <td>{ep.title}</td>
                          <td>
                            {ep.air_date_utc
                              ? new Date(ep.air_date_utc).toLocaleDateString()
                              : "TBA"}
                          </td>
                          <td>
                            {ep.episode_file
                              ? `${ep.episode_file.quality_title} (${ep.status})`
                              : ep.status}
                          </td>
                          <td>
                            <button
                              type="button"
                              onClick={() => void handleInteractiveSearch(ep.season_number, ep.id)}
                            >
                              Search
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            );
          })}
        </div>
      )}

      {activeSubTab === "mappings" && (
        <div>
          <h4>Scene Numbering Mappings</h4>
          <form
            onSubmit={handleAddSceneMapping}
            style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.75rem" }}
          >
            <input
              type="number"
              value={sceneSeason}
              onChange={(e) => setSceneSeason(e.target.value)}
              placeholder="Scene Season"
              style={{ width: 120 }}
            />
            <input
              type="number"
              value={targetSeason}
              onChange={(e) => setTargetSeason(e.target.value)}
              placeholder="Target Season"
              style={{ width: 120 }}
            />
            <input
              type="number"
              value={epOffset}
              onChange={(e) => setEpOffset(e.target.value)}
              placeholder="Ep Offset"
              style={{ width: 100 }}
            />
            <input
              type="number"
              value={absOffset}
              onChange={(e) => setAbsOffset(e.target.value)}
              placeholder="Abs Offset"
              style={{ width: 100 }}
            />
            <input
              type="text"
              value={mapNote}
              onChange={(e) => setMapNote(e.target.value)}
              placeholder="Note (e.g. Split cour)"
            />
            <button type="submit">Add Mapping</button>
          </form>
          <ul>
            {detail.scene_mappings.map((m) => (
              <li key={m.id}>
                Scene S{m.scene_season ?? "*"} → Target S{m.target_season ?? "*"} (ep offset{" "}
                {m.episode_offset}, abs offset {m.absolute_offset}) {m.note}{" "}
                <button
                  type="button"
                  onClick={() =>
                    void tvApi.deleteSceneMapping(detail.id, m.id).then(() => reload())
                  }
                >
                  Delete
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {activeSubTab === "history" && (
        <div>
          <h4>TV Series History</h4>
          {history.length === 0 ? (
            <p>No history events recorded yet.</p>
          ) : (
            <ul>
              {history.slice(0, 25).map((h) => (
                <li key={h.event_id}>
                  <strong>{h.event_type}</strong> — {h.release_title} ({h.quality_id ?? "—"})
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
