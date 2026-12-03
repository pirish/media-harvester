import { useCallback, useEffect, useState } from "react";
import type { QualityProfile } from "../../api/client";
import { NotificationsPanel } from "../../components/NotificationsPanel";
import {
  musicApi,
  type MusicMetadataProfile,
  type MusicNamingPreviewItem,
  type MusicRootFolder,
  type MusicSettings,
  type PluginInstanceSummary,
} from "./api";

interface Props {
  isAdmin: boolean;
  rootFolders: MusicRootFolder[];
  metadataProfiles: MusicMetadataProfile[];
  qualityProfiles: QualityProfile[];
  onReloadCore: () => void;
}

export function MusicSettingsView({
  isAdmin,
  rootFolders,
  metadataProfiles,
  qualityProfiles,
  onReloadCore,
}: Props) {
  const [settings, setSettings] = useState<MusicSettings | null>(null);
  const [preview, setPreview] = useState<MusicNamingPreviewItem[]>([]);
  const [newRootPath, setNewRootPath] = useState("");
  const [newRootLabel, setNewRootLabel] = useState("");
  const [newMpName, setNewMpName] = useState("");
  const [companionInput, setCompanionInput] = useState(".lrc, .cue, .log");
  const [mbInstance, setMbInstance] = useState<PluginInstanceSummary | null>(null);
  const [mbMirrorUrl, setMbMirrorUrl] = useState("https://musicbrainz.org/ws/2");
  const [mbRateLimit, setMbRateLimit] = useState("1.0");
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const loadSettings = useCallback(async () => {
    try {
      const [s, p, plugins] = await Promise.all([
        musicApi.getSettings(),
        musicApi.previewNaming(),
        musicApi.listPluginInstances().catch(() => []),
      ]);
      setSettings(s);
      setCompanionInput(s.companion_file_extensions.join(", "));
      setPreview(p.examples);
      const mb = plugins.find((inst) => inst.plugin_id === "musicbrainz") || null;
      setMbInstance(mb);
      if (mb) {
        setMbMirrorUrl(String(mb.settings.base_url || "https://musicbrainz.org/ws/2"));
        setMbRateLimit(String(mb.settings.rate_limit_per_second || "1.0"));
      }
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    void loadSettings();
  }, [loadSettings]);

  async function handleAddRootFolder(e: React.FormEvent) {
    e.preventDefault();
    if (!newRootPath.trim()) return;
    try {
      await musicApi.createRootFolder({
        path: newRootPath.trim(),
        label: newRootLabel.trim(),
        create_if_missing: true,
      });
      setNewRootPath("");
      setNewRootLabel("");
      setStatusMsg("Added Music Root Folder.");
      onReloadCore();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Failed adding root folder");
    }
  }

  async function handleCreateMetadataProfile(e: React.FormEvent) {
    e.preventDefault();
    if (!newMpName.trim()) return;
    try {
      await musicApi.createMetadataProfile({
        name: newMpName.trim(),
        primary_types: ["Album", "EP"],
        allowed_secondary_types: ["Studio"],
        excluded_secondary_types: ["Live", "Compilation", "Soundtrack", "Remix", "Demo", "DJ-mix"],
      });
      setNewMpName("");
      setStatusMsg("Created Music Metadata Profile.");
      onReloadCore();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Failed creating metadata profile");
    }
  }

  async function handleSaveSettings() {
    if (!settings) return;
    try {
      const exts = companionInput
        .split(",")
        .map((x) => x.trim())
        .filter(Boolean);
      const updated = await musicApi.updateSettings({
        artist_folder_format: settings.artist_folder_format,
        album_folder_format: settings.album_folder_format,
        standard_track_format: settings.standard_track_format,
        multi_disc_track_format: settings.multi_disc_track_format,
        various_artists_track_format: settings.various_artists_track_format,
        colon_replacement: settings.colon_replacement,
        ...(isAdmin ? { companion_file_extensions: exts } : {}),
      });
      setSettings(updated);
      const prev = await musicApi.previewNaming(updated);
      setPreview(prev.examples);
      setStatusMsg("Saved isolated Music Naming & Companion Settings.");
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Failed saving settings");
    }
  }

  async function handleSaveMusicBrainz() {
    if (!mbInstance) return;
    try {
      await musicApi.updatePluginInstance(mbInstance.instance_id, {
        ...mbInstance.settings,
        base_url: mbMirrorUrl.trim(),
        rate_limit_per_second: Number(mbRateLimit) || 1.0,
      });
      setStatusMsg("Updated MusicBrainz mirror URL & rate limit via declarative Plugin API.");
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Failed updating MusicBrainz settings");
    }
  }

  return (
    <section aria-label="Isolated Music Settings" style={{ display: "grid", gap: "1.25rem" }}>
      {statusMsg && <p style={{ color: "#10b981", margin: 0 }}>{statusMsg}</p>}

      <div>
        <h4>Music Root Folders</h4>
        <ul>
          {rootFolders.map((rf) => (
            <li key={rf.id}>
              <code>{rf.path}</code> {rf.label ? `(${rf.label})` : ""}{" "}
              {rf.is_default ? "[Default]" : ""} · {rf.artist_count} artist(s)
              {isAdmin && (
                <button
                  type="button"
                  style={{ marginLeft: "0.5rem" }}
                  onClick={() =>
                    void musicApi.deleteRootFolder(rf.id).then(() => onReloadCore())
                  }
                >
                  Remove
                </button>
              )}
            </li>
          ))}
        </ul>
        {isAdmin && (
          <form onSubmit={handleAddRootFolder} style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
            <input
              type="text"
              placeholder="/media/music"
              value={newRootPath}
              onChange={(e) => setNewRootPath(e.target.value)}
            />
            <input
              type="text"
              placeholder="Label (optional)"
              value={newRootLabel}
              onChange={(e) => setNewRootLabel(e.target.value)}
            />
            <button type="submit">Add Music Root Folder</button>
          </form>
        )}
      </div>

      <div>
        <h4>Metadata Profiles (Release Type Filtering)</h4>
        <ul>
          {metadataProfiles.map((mp) => (
            <li key={mp.id}>
              <strong>{mp.name}</strong> {mp.is_default ? "[Default]" : ""} — Primary:{" "}
              {mp.primary_types.join(", ")} · Excluded:{" "}
              {mp.excluded_secondary_types.join(", ") || "None"}
            </li>
          ))}
        </ul>
        <form onSubmit={handleCreateMetadataProfile} style={{ display: "flex", gap: "0.4rem" }}>
          <input
            type="text"
            placeholder="New Metadata Profile name"
            value={newMpName}
            onChange={(e) => setNewMpName(e.target.value)}
          />
          <button type="submit">Create Metadata Profile</button>
        </form>
      </div>

      <div>
        <h4>Audio Quality Profiles ({qualityProfiles.length})</h4>
        <ul>
          {qualityProfiles.map((qp) => (
            <li key={qp.profile_id}>
              <strong>{qp.name}</strong> {qp.is_default ? "[Default]" : ""} — Cutoff:{" "}
              <code>{qp.cutoff_quality_id}</code>
            </li>
          ))}
        </ul>
      </div>

      {settings && (
        <div>
          <h4>Music Naming Templates &amp; Companion Release Files</h4>
          <div style={{ display: "grid", gap: "0.5rem", maxWidth: "640px" }}>
            <label>
              Artist Folder Format
              <input
                type="text"
                value={settings.artist_folder_format}
                onChange={(e) =>
                  setSettings({ ...settings, artist_folder_format: e.target.value })
                }
                style={{ width: "100%" }}
              />
            </label>
            <label>
              Album Folder Format
              <input
                type="text"
                value={settings.album_folder_format}
                onChange={(e) =>
                  setSettings({ ...settings, album_folder_format: e.target.value })
                }
                style={{ width: "100%" }}
              />
            </label>
            <label>
              Standard Track Format (Single-Disc)
              <input
                type="text"
                value={settings.standard_track_format}
                onChange={(e) =>
                  setSettings({ ...settings, standard_track_format: e.target.value })
                }
                style={{ width: "100%" }}
              />
            </label>
            <label>
              Multi-Disc Track Format (medium_count &gt; 1)
              <input
                type="text"
                value={settings.multi_disc_track_format}
                onChange={(e) =>
                  setSettings({ ...settings, multi_disc_track_format: e.target.value })
                }
                style={{ width: "100%" }}
              />
            </label>
            <label>
              Various Artists Track Format
              <input
                type="text"
                value={settings.various_artists_track_format}
                onChange={(e) =>
                  setSettings({ ...settings, various_artists_track_format: e.target.value })
                }
                style={{ width: "100%" }}
              />
            </label>
            {isAdmin && (
              <label>
                Allowlisted Pre-Existing Companion Files (never writes .nfo/artwork)
                <input
                  type="text"
                  value={companionInput}
                  onChange={(e) => setCompanionInput(e.target.value)}
                  style={{ width: "100%" }}
                />
              </label>
            )}
            <button type="button" onClick={() => void handleSaveSettings()}>
              Save Naming &amp; Update Preview
            </button>
          </div>

          {preview.length > 0 && (
            <div style={{ marginTop: "0.75rem" }}>
              <strong>Live Dry-Run Preview:</strong>
              <ul>
                {preview.map((ex) => (
                  <li key={ex.scenario} style={{ fontSize: "0.85rem" }}>
                    <strong>{ex.scenario}:</strong> <code>{ex.relative_path}</code>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {isAdmin && mbInstance && (
        <div>
          <h4>MusicBrainz Provider &amp; Custom Mirror Settings</h4>
          <div style={{ display: "grid", gap: "0.5rem", maxWidth: "560px" }}>
            <label>
              MusicBrainz WS/2 Base URL
              <input
                type="text"
                aria-label="MusicBrainz Base URL"
                value={mbMirrorUrl}
                onChange={(e) => setMbMirrorUrl(e.target.value)}
                style={{ width: "100%" }}
              />
            </label>
            <label>
              Rate Limit (requests/sec)
              <input
                type="number"
                step="0.5"
                min="0.1"
                max="100"
                aria-label="MusicBrainz Rate Limit"
                value={mbRateLimit}
                onChange={(e) => setMbRateLimit(e.target.value)}
              />
            </label>
            <button type="button" onClick={() => void handleSaveMusicBrainz()}>
              Save MusicBrainz Mirror Settings
            </button>
          </div>
        </div>
      )}

      <div style={{ marginTop: "1.25rem" }}>
        <NotificationsPanel mediaType="music" isAdmin={isAdmin} canMutate={isAdmin} />
      </div>
    </section>
  );
}
