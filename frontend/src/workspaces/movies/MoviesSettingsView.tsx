import { useEffect, useState } from "react";
import {
  apiClient,
  type MoviesPreferences,
  type MoviesRootFolder,
} from "../../api/client";
import { ImportPipelinePanel } from "../../components/ImportPipelinePanel";
import { NotificationsPanel } from "../../components/NotificationsPanel";
import { QualityProfilesPanel } from "../../components/QualityProfilesPanel";

interface MoviesSettingsViewProps {
  isAdmin: boolean;
  rootFolders: MoviesRootFolder[];
  onRootFoldersChanged: () => Promise<void>;
}

export function MoviesSettingsView({
  isAdmin,
  rootFolders,
  onRootFoldersChanged,
}: MoviesSettingsViewProps) {
  const [tab, setTab] = useState<"media" | "profiles" | "metadata" | "notifications">("media");
  const [newPath, setNewPath] = useState("");
  const [newLabel, setNewLabel] = useState("");
  const [prefs, setPrefs] = useState<MoviesPreferences | null>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  useEffect(() => {
    void apiClient.fetchMoviesPreferences().then(setPrefs);
  }, []);

  const addRootFolder = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newPath.trim()) return;
    setStatusMsg(null);
    try {
      await apiClient.createMoviesRootFolder({
        path: newPath.trim(),
        label: newLabel.trim(),
      });
      setNewPath("");
      setNewLabel("");
      setStatusMsg("Added Movies Root Folder.");
      await onRootFoldersChanged();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Failed to add root folder");
    }
  };

  const removeRootFolder = async (id: string) => {
    setStatusMsg(null);
    try {
      await apiClient.deleteMoviesRootFolder(id);
      await onRootFoldersChanged();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Cannot remove root folder");
    }
  };

  const savePrefs = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!prefs) return;
    setStatusMsg(null);
    try {
      const updated = await apiClient.updateMoviesPreferences(prefs);
      setPrefs(updated);
      setStatusMsg("Saved Movies preferences.");
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Failed to save preferences");
    }
  };

  return (
    <section aria-label="Movies Settings">
      <h3>Isolated Movies Settings</h3>
      <div role="tablist" style={{ display: "flex", gap: "0.5rem", marginBottom: "1rem" }}>
        <button type="button" role="tab" aria-selected={tab === "media"} onClick={() => setTab("media")}>
          Media Management & Root Folders
        </button>
        <button type="button" role="tab" aria-selected={tab === "profiles"} onClick={() => setTab("profiles")}>
          Quality Profiles & Definitions
        </button>
        <button type="button" role="tab" aria-selected={tab === "metadata"} onClick={() => setTab("metadata")}>
          Metadata & Availability
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "notifications"}
          onClick={() => setTab("notifications")}
        >
          Notifications & Hooks
        </button>
      </div>

      {statusMsg && <p role="status">{statusMsg}</p>}

      {tab === "media" && (
        <div style={{ display: "grid", gap: "1rem" }}>
          <div style={{ border: "1px solid #334155", borderRadius: "8px", padding: "1rem" }}>
            <h4>Movies Root Folders</h4>
            {rootFolders.length === 0 ? (
              <p>No Movies root folders configured yet.</p>
            ) : (
              <ul>
                {rootFolders.map((rf) => (
                  <li key={rf.root_folder_id} style={{ display: "flex", justifyContent: "space-between", gap: "0.5rem", marginBottom: "0.35rem" }}>
                    <span>
                      <strong>{rf.label || rf.path}</strong> ({rf.path}) — {rf.accessible ? "Accessible" : "Inaccessible"} · {rf.movie_count} movie(s)
                    </span>
                    {isAdmin && (
                      <button type="button" onClick={() => void removeRootFolder(rf.root_folder_id)}>
                        Remove
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            )}
            {isAdmin ? (
              <form onSubmit={(e) => void addRootFolder(e)} style={{ display: "flex", gap: "0.5rem", marginTop: "0.75rem" }}>
                <input
                  aria-label="New root folder path"
                  placeholder="/media/movies"
                  value={newPath}
                  onChange={(e) => setNewPath(e.target.value)}
                />
                <input
                  aria-label="Root folder label"
                  placeholder="Label (e.g. HD Movies)"
                  value={newLabel}
                  onChange={(e) => setNewLabel(e.target.value)}
                />
                <button type="submit">Add Root Folder</button>
              </form>
            ) : (
              <small>Administrator privileges are required to modify Movies Root Folders.</small>
            )}
          </div>

          <ImportPipelinePanel mediaType="movies" displayName="Movies" isAdmin={isAdmin} />
        </div>
      )}

      {tab === "profiles" && (
        <QualityProfilesPanel mediaType="movies" displayName="Movies" />
      )}

      {tab === "metadata" && prefs && (
        <form onSubmit={(e) => void savePrefs(e)} style={{ border: "1px solid #334155", borderRadius: "8px", padding: "1rem", display: "grid", gap: "0.75rem" }}>
          <h4>Movies Availability, Subtitles & Category Preferences</h4>
          <label>
            Post-Cinema Release Fallback Window (days)
            <input
              type="number"
              disabled={!isAdmin}
              value={prefs.release_delay_days}
              onChange={(e) => setPrefs({ ...prefs, release_delay_days: Number(e.target.value) })}
            />
          </label>
          <label>
            <input
              type="checkbox"
              disabled={!isAdmin}
              checked={prefs.import_extra_subtitles}
              onChange={(e) => setPrefs({ ...prefs, import_extra_subtitles: e.target.checked })}
            />{" "}
            Import companion external subtitles (.srt, .ass, .sub, .idx)
          </label>
          <label>
            Download Client Movies Category
            <input
              disabled={!isAdmin}
              value={prefs.download_client_category}
              onChange={(e) => setPrefs({ ...prefs, download_client_category: e.target.value })}
            />
          </label>
          {isAdmin ? (
            <button type="submit">Save Movies Preferences</button>
          ) : (
            <small>Administrator privileges are required to edit Movies preferences.</small>
          )}
        </form>
      )}

      {tab === "notifications" && (
        <NotificationsPanel mediaType="movies" isAdmin={isAdmin} canMutate={isAdmin} />
      )}
    </section>
  );
}
