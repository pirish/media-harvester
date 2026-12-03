import { useCallback, useEffect, useState } from "react";
import { NotificationsPanel } from "../../components/NotificationsPanel";
import {
  tvApi,
  type MultiEpisodeStyle,
  type TvNamingPreview,
  type TvPreferences,
  type TvRootFolder,
} from "./api";

interface Props {
  isAdmin: boolean;
  rootFolders: TvRootFolder[];
  onChanged: () => Promise<void>;
}

export function TvSettingsView({ isAdmin, rootFolders, onChanged }: Props) {
  const [prefs, setPrefs] = useState<TvPreferences | null>(null);
  const [preview, setPreview] = useState<TvNamingPreview | null>(null);
  const [newRootPath, setNewRootPath] = useState("");
  const [newRootLabel, setNewRootLabel] = useState("");
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadPrefs = useCallback(async () => {
    try {
      const p = await tvApi.getPreferences();
      setPrefs(p);
      const pv = await tvApi.previewNaming(p);
      setPreview(pv);
    } catch {
      // ignore initial load error in partial mocks
    }
  }, []);

  useEffect(() => {
    void loadPrefs();
  }, [loadPrefs]);

  const handleAddRoot = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newRootPath.trim()) return;
    setError(null);
    try {
      await tvApi.createRootFolder(newRootPath.trim(), newRootLabel.trim());
      setNewRootPath("");
      setNewRootLabel("");
      setStatusMsg("Added TV Root Folder.");
      await onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add root folder");
    }
  };

  const handleSavePrefs = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!prefs) return;
    setError(null);
    try {
      const saved = await tvApi.updatePreferences(prefs);
      setPrefs(saved);
      const pv = await tvApi.previewNaming(saved);
      setPreview(pv);
      setStatusMsg("Saved isolated TV Series preferences.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save TV preferences");
    }
  };

  const refreshPreview = async (next: TvPreferences) => {
    setPrefs(next);
    const pv = await tvApi.previewNaming(next).catch(() => null);
    if (pv) setPreview(pv);
  };

  return (
    <section aria-label="Isolated TV Series Settings">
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

      <div
        style={{
          border: "1px solid #334155",
          borderRadius: 8,
          padding: "0.75rem",
          marginBottom: "1rem",
        }}
      >
        <h4 style={{ marginTop: 0 }}>TV Root Folders (Isolated)</h4>
        <ul>
          {rootFolders.map((rf) => (
            <li key={rf.id}>
              <strong>{rf.label || rf.path}</strong> — {rf.path} (
              {rf.accessible ? "accessible" : "inaccessible"}, {rf.series_count} series){" "}
              {isAdmin && (
                <button
                  type="button"
                  onClick={() => void tvApi.deleteRootFolder(rf.id).then(() => onChanged())}
                >
                  Remove
                </button>
              )}
            </li>
          ))}
        </ul>
        {isAdmin && (
          <form onSubmit={handleAddRoot} style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            <input
              type="text"
              value={newRootPath}
              onChange={(e) => setNewRootPath(e.target.value)}
              placeholder="/media/tv"
              style={{ flex: "1 1 220px" }}
            />
            <input
              type="text"
              value={newRootLabel}
              onChange={(e) => setNewRootLabel(e.target.value)}
              placeholder="Label (e.g. TV Library)"
            />
            <button type="submit">Add TV Root Folder</button>
          </form>
        )}
      </div>

      {prefs && (
        <form
          onSubmit={handleSavePrefs}
          style={{
            border: "1px solid #334155",
            borderRadius: 8,
            padding: "0.75rem",
            display: "grid",
            gap: "0.6rem",
          }}
        >
          <h4 style={{ margin: 0 }}>TV Naming Templates, Multi-Episode Style & Categories</h4>
          <label>
            Standard Episode Format:
            <input
              type="text"
              value={prefs.standard_episode_format}
              onChange={(e) =>
                void refreshPreview({ ...prefs, standard_episode_format: e.target.value })
              }
              style={{ width: "100%" }}
            />
          </label>
          <label>
            Daily Episode Format:
            <input
              type="text"
              value={prefs.daily_episode_format}
              onChange={(e) =>
                void refreshPreview({ ...prefs, daily_episode_format: e.target.value })
              }
              style={{ width: "100%" }}
            />
          </label>
          <label>
            Anime Episode Format:
            <input
              type="text"
              value={prefs.anime_episode_format}
              onChange={(e) =>
                void refreshPreview({ ...prefs, anime_episode_format: e.target.value })
              }
              style={{ width: "100%" }}
            />
          </label>
          <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap" }}>
            <label>
              Multi-Episode Style:{" "}
              <select
                value={prefs.multi_episode_style}
                onChange={(e) =>
                  void refreshPreview({
                    ...prefs,
                    multi_episode_style: e.target.value as MultiEpisodeStyle,
                  })
                }
              >
                <option value="extend">Extend (S01E01-02-03)</option>
                <option value="duplicate">Duplicate (S01E01.S01E02.S01E03)</option>
                <option value="repeat">Repeat (S01E01E02E03)</option>
                <option value="scene">Scene (S01E01-E02-E03)</option>
                <option value="range">Range (S01E01-E03)</option>
              </select>
            </label>
            <label>
              Season Pack Min Eligibility (%):{" "}
              <input
                type="number"
                min={0}
                max={100}
                value={prefs.season_pack_min_eligibility_percent}
                onChange={(e) =>
                  setPrefs({ ...prefs, season_pack_min_eligibility_percent: Number(e.target.value) })
                }
                style={{ width: 70 }}
              />
            </label>
            <label>
              TV Categories:{" "}
              <input
                type="text"
                value={prefs.tv_indexer_categories.join(",")}
                onChange={(e) =>
                  setPrefs({
                    ...prefs,
                    tv_indexer_categories: e.target.value.split(",").map((s) => s.trim()),
                  })
                }
                style={{ width: 110 }}
              />
            </label>
            <label>
              Anime Categories:{" "}
              <input
                type="text"
                value={prefs.anime_indexer_categories.join(",")}
                onChange={(e) =>
                  setPrefs({
                    ...prefs,
                    anime_indexer_categories: e.target.value.split(",").map((s) => s.trim()),
                  })
                }
                style={{ width: 110 }}
              />
            </label>
          </div>
          <div style={{ display: "flex", gap: "1rem", flexWrap: "wrap" }}>
            <label>
              <input
                type="checkbox"
                checked={prefs.import_unmonitored_in_season_pack}
                onChange={(e) =>
                  setPrefs({ ...prefs, import_unmonitored_in_season_pack: e.target.checked })
                }
              />{" "}
              Import unmonitored episodes in Season Packs
            </label>
            <label>
              <input
                type="checkbox"
                checked={prefs.unmonitor_deleted_episodes}
                onChange={(e) =>
                  setPrefs({ ...prefs, unmonitor_deleted_episodes: e.target.checked })
                }
              />{" "}
              Unmonitor deleted episodes during Disk Sync
            </label>
            <label>
              <input
                type="checkbox"
                checked={prefs.import_extra_subtitles}
                onChange={(e) => setPrefs({ ...prefs, import_extra_subtitles: e.target.checked })}
              />{" "}
              Import companion external subtitles (.srt/.ass/.sub/.idx)
            </label>
          </div>

          {preview && (
            <div
              style={{
                background: "#0f172a",
                border: "1px solid #06b6d4",
                borderRadius: 6,
                padding: "0.6rem",
                fontSize: "0.82rem",
              }}
            >
              <strong>Live Dry-Run Naming Preview ({preview.multi_episode_style}):</strong>
              <div>Series Folder: {preview.series_folder}</div>
              <div>
                Season / Specials: {preview.season_folder} / {preview.specials_folder}
              </div>
              <div>Standard Single: {preview.standard_single}</div>
              <div>Standard Multi: {preview.standard_multi}</div>
              <div>Daily: {preview.daily_episode}</div>
              <div>Anime: {preview.anime_single}</div>
            </div>
          )}

          {isAdmin && (
            <div>
              <button type="submit">Save TV Settings</button>
            </div>
          )}
        </form>
      )}

      <div style={{ marginTop: "1.25rem" }}>
        <NotificationsPanel mediaType="tv" isAdmin={isAdmin} canMutate={isAdmin} />
      </div>
    </section>
  );
}
